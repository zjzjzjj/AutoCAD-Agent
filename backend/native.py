"""Single-writer AutoCAD 2026 transport. No model strings are executable."""

import json
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path

import win32crypt

ROOT = Path(os.environ["LOCALAPPDATA"]) / "CadAgent" / "Bridge"
EXE = Path(r"C:\Program Files\Autodesk\AutoCAD 2026\acad.exe")
BUNDLE = (
    Path(os.environ["PROGRAMDATA"])
    / "Autodesk/ApplicationPlugins/CadAgent.bundle/Contents/CadAgentPlugin.dll"
)
gate = threading.RLock()
launched = None


class Uncertain(RuntimeError):
    pass


def unpack(path):
    return json.loads(
        win32crypt.CryptUnprotectData(path.read_bytes(), None, None, None, 1)[1]
    )


def protocols():
    peers = {}
    for path in ROOT.glob("*.alive"):
        try:
            if time.time() - path.stat().st_mtime < 10:
                info = unpack(path)
                if info["pid"] == path.stem and info["version"] in (3, 4, 5):
                    peers[path.stem] = info["version"]
        except Exception:
            continue
    return peers


def connected():
    return sorted(protocols())


def start():
    global launched
    with gate:
        peers = connected()
        if peers:
            return peers[0]
        if not EXE.exists() or not BUNDLE.exists():
            raise ValueError(
                "请先安装 AutoCAD 2026 和 CAD Agent 插件（install-plugin.ps1）"
            )
        if launched is None or launched.poll() is not None:
            env = {
                k: v
                for k, v in os.environ.items()
                if not k.endswith(("_API_KEY", "_TOKEN"))
            }
            script = Path(os.environ["TEMP"]) / f"cad-agent-{uuid.uuid4().hex}.scr"
            with script.open("x", encoding="mbcs") as f:
                f.write(f'_.NETLOAD "{BUNDLE.as_posix()}"\n')
            launched = subprocess.Popen(
                [str(EXE), "/nologo", "/b", str(script)],
                cwd=os.environ["TEMP"],
                env=env,
            )
        return str(launched.pid)


def wait(pid, check=lambda: None):
    for _ in range(360):
        if pid in connected():
            return
        check()
        time.sleep(0.5)
    raise ValueError("未连接原生插件，请检查 AutoCAD 启动窗口和加载提示，再继续")


def send(pid, job, timeout=120):
    with gate:
        if pid not in connected():
            raise ValueError("AutoCAD 连接已断开，请核实工作图")
        nonce = uuid.uuid4().hex
        tmp = ROOT / (nonce + ".tmp")
        target = ROOT / (pid + ".request")
        msg = {**job, "pid": pid, "nonce": nonce, "expires": int(time.time()) + timeout}
        tmp.write_bytes(
            win32crypt.CryptProtectData(
                json.dumps(msg, ensure_ascii=False).encode(), None, None, None, None, 1
            )
        )
        try:
            tmp.rename(target)
        except FileExistsError:
            raise ValueError("已有待执行的绘图操作")
        reply = ROOT / (nonce + ".response")
        claimed = ROOT / (nonce + ".claimed")
        until = time.monotonic() + timeout
        while not reply.is_file():
            if time.monotonic() > until:
                try:
                    target.unlink()
                except FileNotFoundError:
                    raise Uncertain("执行中断，需核实图内标记")
                raise ValueError("AutoCAD 正在执行其他命令，请退出当前命令后继续")
            time.sleep(0.12)
        data = unpack(reply)
        if data.get("nonce") != nonce:
            raise Uncertain("任务回执不匹配")
        reply.unlink(missing_ok=True)
        claimed.unlink(missing_ok=True)
        if "error" in data:
            raise ValueError(data["error"] + " " + (data.get("where") or ""))
        return data
