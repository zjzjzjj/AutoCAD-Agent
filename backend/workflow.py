"""Versioned web to native AutoCAD workflow. Persist only verified revisions."""

import asyncio
import hashlib
import json
import os
import re
import sqlite3
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from typing import Literal

import pypdfium2 as pdf
from fastapi import APIRouter, HTTPException, WebSocket
from fastapi.responses import FileResponse
from pydantic import Field
from win32com.shell import shell, shellcon

from backend import components, native, reconstruction
from cad.design import Design, Dimension, Model
from cad.intent import validate
from cad.output import checks
from cad.sheets import build_plan, detail


class Hold(Exception):
    pass


class Control(Model):
    component: str = ""
    action: Literal["omit", "pause", "cancel", "resume", "reference", "fork", "confirm"]
    token_budget: int | None = Field(None, ge=0)
    supplement: str = Field("", max_length=1800)
    keep_frame: bool | None = None
    ratio: float | None = Field(None, gt=0, le=1e6)
    crop: tuple[float, float, float, float] | None = None


class Settings(Model):
    folder: str = Field("", max_length=400)
    company: str = Field("", max_length=72)


def signature(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def slug(value):
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value).strip(" .")[:60].rstrip(" .")
    return (
        safe
        if safe and not re.fullmatch(r"(?i:CON|AUX|PRN|NUL|COM\d|LPT\d)(\..*)?", safe)
        else "CAD项目"
    )


def render(sheet):
    src = Path(sheet["pdf"])
    with pdf.PdfDocument(src) as doc:
        page = doc[0]
        if len(doc) != 1 or any(
            abs(v * 25.4 / 72 - expected) > 1
            for v, expected in zip(page.get_size(), (sheet["w"], sheet["h"]))
        ):
            raise ValueError("AutoCAD 打印图幅或方向错误")
        im = page.render(scale=2).to_pil().convert("L")
        if im.getextrema()[0] > 200:
            raise ValueError("打印结果为空白")
        im.save(src.with_suffix(".png"))


def check_reply(plan, indices, data):
    rows = data.get("readback", [])
    if [n["i"] for n in rows] != indices or len({n["handle"] for n in rows}) != len(
        indices
    ):
        raise ValueError("AutoCAD 实体回执不完整")
    for n in rows:
        item = plan["entries"][n["i"]]
        if "kind" not in item:
            target = Dimension.model_validate(
                {k: v for k, v in item.items() if k != "weight"}
            )
            if abs(n["measurement"] - target.value) > 0.001:
                raise ValueError("尺寸回读不一致")


class Meter:
    def __init__(self, j, notify):
        self.j = j
        self.notify = notify
        self.usage = j["usage"]

    def pending(self):
        if self.j.get("partial"):
            return Design.model_validate(self.j["partial"]), self.j["todo"]

    def before(self):
        u = self.usage
        cap = self.j["budget"]
        if cap and u["input_tokens"] + u["output_tokens"] >= cap:
            raise Hold("已达自选 Token 预算，请提高预算后继续")
        u["calls"] += 1
        self.notify(
            f"模型请求 {u['calls']} · "
            + ("读图与复核" if "reconstruction" in self.j else "设计与校核")
        )

    def tokens(self, u):
        for src, k in [
            ("prompt_tokens", "input_tokens"),
            ("completion_tokens", "output_tokens"),
        ]:
            self.usage[k] += int(u.get(src, 0))
        if not u:
            self.usage["unreported"] += 1

    def failed(self, reason):
        self.usage["failed"] += 1
        self.notify("校核未通过 · " + reason[:140])

    def batch(self, d, todo):
        self.j.update(partial=d.model_dump(), todo=todo)
        self.notify(f"子任务通过 · 已确认 {len(d.items)} 个图元")


def install_v3(app, svc):
    router = APIRouter(prefix="/api/v3")
    sql, lock = svc.sql, svc.lock
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="autocad")
    sql(
        "CREATE TABLE IF NOT EXISTS native_jobs(id TEXT PRIMARY KEY,project TEXT,state TEXT,payload TEXT)"
    )
    sql(
        "CREATE TABLE IF NOT EXISTS native_files(project TEXT,rev INTEGER,job TEXT,file TEXT,digest TEXT,sheets TEXT,PRIMARY KEY(project,rev))"
    )
    sql(
        "CREATE TABLE IF NOT EXISTS native_settings(project TEXT PRIMARY KEY,config TEXT)"
    )
    sql(
        "CREATE TABLE IF NOT EXISTS native_events(seq INTEGER PRIMARY KEY,job TEXT,at REAL,state TEXT,msg TEXT)"
    )
    sql(
        "UPDATE native_jobs SET state='paused' WHERE state NOT IN ('done','cancelled','review','paused')"
    )
    signals = {}
    sql(
        "CREATE TABLE IF NOT EXISTS verified_imports(fingerprint TEXT PRIMARY KEY,graph TEXT NOT NULL)"
    )

    def get(op):
        rows = sql("SELECT state,payload FROM native_jobs WHERE id=?", op)
        if not rows:
            raise HTTPException(404, "未找到绘图任务")
        state, payload = rows[0]
        j = json.loads(payload)
        if j["state"] != state:
            j.update(state=state, message="服务曾中断，继续前将检查绘图记录")
        return j

    def store(j, state, msg):
        with lock:
            j.update(state=state, message=msg)
            sql(
                "INSERT OR REPLACE INTO native_jobs VALUES(?,?,?,?)",
                j["id"],
                j["project"],
                state,
                json.dumps(j, ensure_ascii=False),
            )
            sql(
                "INSERT INTO native_events(job,at,state,msg) VALUES(?,?,?,?)",
                j["id"],
                time.time(),
                state,
                msg,
            )

    def settings(pid):
        rows = sql("SELECT config FROM native_settings WHERE project=?", pid)
        return Settings.model_validate_json(rows[0][0]) if rows else Settings()

    def folder(pid):
        cfg = settings(pid)
        name = sql("SELECT name FROM project WHERE id=?", pid)[0][0]
        return (
            Path(cfg.folder)
            if cfg.folder
            else Path(shell.SHGetFolderPath(0, shellcon.CSIDL_PERSONAL, 0, 0))
            / "CAD Agent"
            / slug(name)
        )

    def output(pid, rev=None):
        if rev is None:
            rev = svc.present(pid)["revision"]
        rows = sql(
            "SELECT file,digest,sheets FROM native_files WHERE project=? AND rev=?",
            pid,
            rev,
        )
        if not rows:
            return None
        path, digest, sheets = rows[0]
        return Path(path), digest, json.loads(sheets)

    def status(j):
        result = {
            k: j[k]
            for k in (
                "id",
                "project",
                "revision",
                "state",
                "message",
                "usage",
                "step",
                "labels",
                "budget",
                "count",
                "reason",
                "elapsed",
                "started",
            )
        }

        result["components"] = components.summary(j)
        result["smart"] = j["request"].get("conversion") == "smart"
        result["cloud"] = result["smart"] or j["request"]["mode"] in ("cloud", "vision")
        result["migrate"] = (
            not j["step"]
            and "strategy" not in j
            and not j.get("draft")
            and not j.get("assembly")
            and "自行车" in j["request"]["text"]
        )
        result["protocol"] = j.get("protocol")
        return result

    def work(op):
        try:
            while run_batch(op):
                pass
        finally:
            signals.pop(op, None)

    def run_batch(op):
        j = get(op)
        timer = time.monotonic()
        elapsed = j["elapsed"]

        def stop():
            if signals.get(op):
                raise Hold("已在最近检查点暂停")

        def notify(msg, state="planning"):
            stop()
            j["elapsed"] = elapsed + round(time.monotonic() - timer, 2)
            store(j, state, msg)

        def conflict():
            if svc.present(pid)["revision"] != t.revision:
                raise Hold("项目已更新，请取消过期任务并刷新")

        try:
            t = svc.Task.model_validate(j["request"])
            pid = t.project
            conflict()
            old = Design.model_validate(svc.present(pid, t.revision)["design"])
            part = None
            if j.get("prompt"):
                t.text = j["prompt"]
            if not j.get("draft") or j.get("next_part"):
                if not j.get("assembly"):
                    notify("分析需求与设计条件")
                if (
                    t.mode in ("text", "cloud")
                    and not j.get("assembly")
                    and not j.get("partial")
                ):
                    if t.mode == "cloud":
                        if not sql("SELECT consent FROM project WHERE id=?", pid)[0][0]:
                            raise Hold("请重新授权发送本次需求")
                        notify("检查 AutoCAD 插件", "connecting")
                        j["peer"] = native.start()
                        native.wait(j["peer"], stop)
                    a = components.start(
                        t, old, svc.DATA / "account.bin", Meter(j, notify)
                    )
                    if a:
                        j["assembly"] = a
                if t.mode == "import" and t.conversion == "smart":
                    if not sql("SELECT consent FROM project WHERE id=?", pid)[0][0]:
                        raise Hold("请重新授权识别当前页")
                    design = reconstruction.read(svc, j, t, Meter(j, notify), notify)
                    if design is None:
                        j["reason"] = "dimensions"
                        store(j, "review", "请核对标注与图形的对应关系")
                        return
                    j.update(confirmed=True, reason="")
                elif j.get("assembly"):
                    design, part = components.advance(
                        j, t, svc.DATA / "account.bin", Meter(j, notify), notify
                    )
                elif (
                    t.mode in ("cloud", "text")
                    and old.source == "分步设计 · 自行车"
                    and re.search("轴距|轮径|中轴|脚踏圆角", t.text)
                    and re.search("改|调|设为|增加|减少", t.text)
                ):
                    from cad.intent import compose

                    design = compose(t.text, old)
                    if not design:
                        raise Hold("请明确需要修改的尺寸")
                elif t.mode in ("cloud", "vision"):
                    if not sql("SELECT consent FROM project WHERE id=?", pid)[0][0]:
                        raise Hold("请重新授权发送本次需求")
                    if t.mode == "vision":
                        svc.input_file(t)
                    tracker = Meter(j, notify)
                    design = svc.cloud.propose(
                        svc.DATA / "account.bin",
                        j.get("prompt", t.text),
                        old,
                        svc.image(t) if t.mode == "vision" else None,
                        t.budget,
                        notify,
                        t.mimo,
                        tracker,
                    )
                else:
                    if j.get("prompt"):
                        t.text = j["prompt"]
                    design = svc.propose(t, old)
                if t.mode in ("text", "cloud") and not j.get("assembly"):
                    design = detail(design, t.budget)
                if not design.items:
                    raise Hold("未能识别有效图形，请补充设计条件")
                design.usage = j["usage"].copy()
                if t.mode in ("restore", "parameters", "scale"):
                    previous = output(
                        pid, t.restore if t.mode == "restore" else t.revision
                    )
                    if previous and previous[2]:
                        j["keep_frame"] = not previous[2][0]["fields"]
                    else:
                        j["keep_frame"] = design.source.startswith("原样复刻")
                j.update(draft=design.model_dump(), partial=None)
            design = Design.model_validate(j["draft"])
            if t.mode == "import" and not j.get("confirmed"):
                j["reason"] = "reference"
                store(
                    j,
                    "review",
                    "请确认原图是否已有图框，核对裁切范围并校准比例，或先绘制参考图",
                )
                return
            if j.get("crop"):
                x, y, X, Y = j["crop"]
                if design.kind != "general":
                    raise Hold("参数化重建不支持局部裁切，请调整输入文件")
                design.items = [
                    s
                    for s in design.items
                    if all(x <= a <= X and y <= b <= Y for a, b in s.extent())
                ]
                if not design.items:
                    raise Hold("所选范围内没有完整图元")
            if j.get("ratio"):
                design = svc.scaled(design, j["ratio"])
            validate(design)
            if "plan" not in j or j.get("next_part"):
                name = sql("SELECT name FROM project WHERE id=?", pid)[0][0]
                parent = folder(pid)
                stem = (
                    slug(design.program.get("title") or name)
                    + f"_R{t.revision + 1:03d}"
                )
                file = parent / (stem + ".dwg")
                if file.exists() or file.with_suffix(".dxf").exists():
                    file = parent / (stem + "_" + op[:8] + ".dwg")
                if j.get("file"):
                    file = Path(j["file"])
                out = file.parent / "出图文件" / (file.stem + "_" + op[:6])
                out.mkdir(exist_ok=True, parents=True)
                if j.get("assembly"):
                    plan, stages = components.stages_for(
                        j, design, part, out, name, settings(pid).company
                    )
                    j.update(next_part=False, current=part["id"] if part else None)
                else:
                    plan, stages = build_plan(
                        design,
                        name,
                        pid,
                        t.revision + 1,
                        out,
                        j["keep_frame"],
                        settings(pid).company,
                    )
                j.update(
                    crop=None,
                    ratio=None,
                    plan=plan,
                    stages=stages,
                    labels=[s["label"] for s in stages],
                    file=str(file),
                    draft=design.model_dump(),
                )
            plan = j["plan"]
            file = Path(j["file"])
            cp = svc.DATA / "checkpoints" / op
            cp.mkdir(parents=True, exist_ok=True)
            notify("连接 AutoCAD 2026，等待插件就绪", "connecting")
            peer = j.get("peer")
            if peer not in native.connected():
                peer = native.start()
            native.wait(peer, stop)
            j["peer"] = peer
            j["protocol"] = native.protocols().get(peer, 3)
            if design.source.startswith("智能重绘") and j["protocol"] < 5:
                raise Hold("智能重绘需新版插件，请保存工作并重启 AutoCAD 2026")
            if not j.get("fork"):
                prior = output(pid, t.revision)
                if prior:
                    path, digest, _ = prior
                    j["reason"] = "conflict"
                    if not path.is_file() or signature(path) != digest:
                        raise Hold("上一版 DWG 已被修改或移走，请保留原图并另建版本")
                    for p in native.connected():
                        native.send(p, {"id": op, "file": str(path), "kind": "check"})
                    j["reason"] = ""
            while j["step"] < len(j["stages"]):
                n = j["step"]
                stage = j["stages"][n]
                conflict()
                checkpoint = cp / f"stage-{n:03d}.dwg"
                prev = cp / f"stage-{n - 1:03d}.dwg"
                if n and signature(prev) != j["checkpoint_hash"]:
                    raise Hold("检查点文件发生变化，请核实")
                command = dict(
                    **stage,
                    step=n,
                    id=op,
                    file=str(file),
                    checkpoint=str(checkpoint),
                    previous=str(prev),
                    plan=plan,
                )
                if j.get("pending"):
                    if checkpoint.exists():
                        if j["protocol"] < 4:
                            raise Hold("恢复需新版插件检查几何，禁止盲目重发")
                        command["kind"] = "recover"
                        command["committed"] = [
                            i
                            for s in j["stages"][: n + 1]
                            for i in s.get("indices", [])
                        ]
                    elif n == plan["last"] and file.exists():
                        command["kind"] = "inspect"
                    else:
                        raise Hold(
                            "写入状态未知，未发现完整检查点，禁止重发。请核实 AutoCAD 文档后取消并另建任务"
                        )
                stop()
                if command["kind"] == "draw" and j["protocol"] >= 4:
                    command["plan"] = {
                        "batch": {str(i): plan["entries"][i] for i in stage["indices"]},
                        "bounds": plan["bounds"],
                    }
                j["pending"] = True
                store(j, "writing", stage["label"])
                try:
                    reply = native.send(peer, command)
                except ValueError as exc:
                    if "已切换文档" in str(exc) or "正在执行其他命令" in str(exc):
                        j["pending"] = False
                    raise
                if reply.get("step") != n:
                    raise Hold("AutoCAD 回执与当前步骤不一致")
                if n < plan["last"]:
                    j["checkpoint_hash"] = signature(checkpoint)
                    if command["kind"] == "recover":
                        check_reply(plan, command["committed"], reply)
                    if "indices" in stage:
                        if command["kind"] != "recover":
                            check_reply(plan, stage["indices"], reply)
                        plan.setdefault("handles", {}).update(
                            {str(r["i"]): r["handle"] for r in reply["readback"]}
                        )
                        j["count"] += len(stage["indices"])
                else:
                    check_reply(plan, plan["order"], reply)
                    if reply.get("file") != str(file) or reply.get("layouts") != len(
                        plan["sheets"]
                    ):
                        raise Hold("DWG 回读不完整")
                    j["receipt"] = reply
                j.update(step=n + 1, pending=False)
                store(j, "writing", stage["label"] + " · 已核实")
            if j.get("current"):
                p = next(p for p in j["assembly"]["parts"] if p["id"] == j["current"])
                p["state"] = "verified"
                j.update(next_part=True, current=None)
                store(j, "planning", p["name"] + " · 构件回读通过")
                return True
            notify("核对打印结果与文件版本", "verifying")
            for sheet in plan["sheets"]:
                render(sheet)
            if "reconstruction" in j:
                notify("对比原图与 AutoCAD 打印结果", "verifying")
                if sql("SELECT consent FROM project WHERE id=?", pid)[0][0]:
                    reconstruction.audit(svc, t, j, Meter(j, notify))
                else:
                    j["reconstruction"]["audit"] = ["授权已关闭，未视觉复核"]
                design.usage = j["usage"].copy()
                design.review.extend(j["reconstruction"]["audit"])
            if not file.read_bytes().startswith(b"AC10"):
                raise Hold("DWG 文件无效")
            with lock, closing(sqlite3.connect(svc.DB)) as c, c:
                conflict()
                digest = signature(file)
                c.execute(
                    "INSERT INTO versions VALUES(?,?,?,?,?)",
                    (
                        pid,
                        t.revision + 1,
                        op,
                        design.model_dump_json(),
                        j.get("prompt", t.text) or t.mode,
                    ),
                )
                c.execute(
                    "INSERT INTO native_files VALUES(?,?,?,?,?,?)",
                    (
                        pid,
                        t.revision + 1,
                        op,
                        str(file),
                        digest,
                        json.dumps(plan["sheets"]),
                    ),
                )
                rec = j.get("reconstruction")
                if key := reconstruction.verified_key(rec):
                    c.execute(
                        "INSERT OR REPLACE INTO verified_imports VALUES(?,?)",
                        (
                            key,
                            json.dumps(
                                {"graph": rec["graph"], "values": rec.get("values", [])}
                            ),
                        ),
                    )
                j.update(
                    state="done",
                    message=f"已保存并回读 {file.name}"
                    + (
                        " · 视觉复核有待确认项"
                        if j.get("reconstruction", {}).get("audit")
                        else ""
                    ),
                    elapsed=elapsed + round(time.monotonic() - timer, 2),
                )
                c.execute(
                    "UPDATE native_jobs SET state='done',payload=? WHERE id=?",
                    (json.dumps(j), op),
                )
                c.execute(
                    "INSERT INTO native_events(job,at,state,msg) VALUES(?,?,?,?)",
                    (op, time.time(), "done", j["message"]),
                )
        except Exception as exc:
            if signals.get(op) == "cancel":
                store(j, "cancelled", "已停止，原始图纸及已核实版本保留")
            else:
                store(j, "paused", str(exc)[:450] or "执行中断，请核实后继续")

    @router.get("/autocad/status")
    def connection():
        return {
            "installed": native.BUNDLE.exists() and native.EXE.exists(),
            "connected": bool(native.connected()),
        }

    @router.post("/autocad/start")
    def start():
        return {"process": native.start()}

    @router.get("/tasks/{op}")
    def read(op: str):
        return status(get(op))

    @router.get("/tasks/{op}/preview")
    def preview(op: str):
        j = get(op)
        if not j.get("draft"):
            raise HTTPException(409, "尚无可预览的图纸")
        d = Design.model_validate(j["draft"])
        if j.get("plan"):
            order = {
                i
                for stage in j["stages"][: j["step"]]
                for i in stage.get("indices", [])
            }
            if d.source.startswith("智能重绘"):
                entries = j["plan"]["entries"]
                loops = {entries[i].get("uid") for i in order}
                order = {i for i, s in enumerate(d.items) if s.uid in loops} | {
                    len(d.items) + i - (len(entries) - len(d.dimensions))
                    for i in order
                    if "kind" not in entries[i]
                }
            elif "keys" in j["plan"]:
                order = {
                    int(k[1:]) + (len(d.items) if k[0] == "d" else 0)
                    for k in (j["plan"]["keys"][n] for n in order)
                }
            d.dimensions = [
                dim for i, dim in enumerate(d.dimensions, len(d.items)) if i in order
            ]
            d.items = [s for i, s in enumerate(d.items) if i in order]
            d.kind = "general"
        return {"design": d.model_dump(), "check": checks(d)}

    @router.get("/tasks/{op}/reference")
    def reference(op: str):
        j = get(op)
        if (
            j["state"] != "paused"
            or not j["count"]
            or j.get("pending")
            or j["step"] > j["plan"]["last"]
        ):
            raise HTTPException(409, "当前没有可用的已核实工作图")
        path = svc.DATA / "checkpoints" / j["id"] / f"stage-{j['step'] - 1:03d}.dwg"
        if not path.is_file() or signature(path) != j.get("checkpoint_hash"):
            raise HTTPException(409, "检查点已变化，停止交付")
        return FileResponse(path, filename=f"未完成参考图-{op[:8]}.dwg")

    @router.get("/tasks/{op}/log")
    def events(op: str):
        return [
            {"at": a, "state": s, "message": m}
            for a, s, m in sql(
                "SELECT at,state,msg FROM native_events WHERE job=? ORDER BY seq", op
            )
        ]

    @router.post("/tasks")
    def submit(t: svc.Task):
        return enqueue(t)

    def enqueue(t, rec=None):
        with lock:
            op = t.operation
            if not re.fullmatch("[0-9a-f]{32}", op) or t.mode == "edit":
                raise ValueError("无效任务")
            if sql("SELECT 1 FROM native_jobs WHERE id=?", op):
                j = get(op)
                if svc.Task.model_validate(j["request"]) != t:
                    raise HTTPException(409, "任务号重复")
                return status(j)
            if svc.present(t.project)["revision"] != t.revision:
                raise HTTPException(409, "项目版本已更新")
            if active(t.project) or sql(
                "SELECT 1 FROM tasks2 WHERE project=? AND state='writing'", t.project
            ):
                raise HTTPException(409, "该项目已有进行中的任务")
            j = {
                "id": op,
                "strategy": "components",
                "project": t.project,
                "revision": t.revision,
                "request": t.model_dump(),
                "budget": t.token_budget,
                "started": time.time(),
                "elapsed": 0,
                "step": 0,
                "labels": [],
                "reason": "",
                "count": 0,
                "keep_frame": t.conversion == "faithful",
                "usage": {
                    "calls": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "unreported": 0,
                    "failed": 0,
                },
            }
            if rec is not None:
                j["reconstruction"] = rec
            store(j, "queued", "任务已排队")
            executor.submit(work, op)
            return status(j)

    def active(pid):
        ids = sql(
            "SELECT id FROM native_jobs WHERE project=? AND state NOT IN ('done','cancelled')",
            pid,
        )
        return status(get(ids[0][0])) if ids else None

    @router.post("/tasks/{op}/actions")
    def act(op: str, a: Control):
        with lock:
            j = get(op)
            if j["state"] in ("done", "cancelled"):
                return status(j)
            idle = j["state"] in ("paused", "review")
            if a.action in ("pause", "cancel"):
                if idle:
                    if a.action == "cancel":
                        store(j, "cancelled", "任务已停止")
                else:
                    signals[op] = a.action
                return status(j)
            if not idle:
                raise HTTPException(409, "任务已经在执行")
            if j["state"] == "review" and j["reason"] == "dimensions":
                raise HTTPException(409, "请在尺寸复核面板继续")
            if a.token_budget is not None:
                j["budget"] = a.token_budget
            if j.get("reason") == "component":
                components.retry(j, a)
            elif a.supplement and not j.get("draft"):
                prompt = j.get("prompt", j["request"]["text"]) + "\n" + a.supplement
                if len(prompt) > 8000:
                    raise HTTPException(422, "补充后需求不能超过 8000 个字符")
                j["prompt"] = prompt
                j.pop("partial", None)
            if j["reason"] == "reference":
                if a.action not in ("reference", "confirm"):
                    raise ValueError("请确认图纸比例")
                if a.crop:
                    x, y, X, Y = a.crop
                    shapes = Design.model_validate(j["draft"]).items
                    if not (x < X and y < Y) or not any(
                        all(x <= u <= X and y <= v <= Y for u, v in shape.extent())
                        for shape in shapes
                    ):
                        raise HTTPException(422, "裁切区域没有完整图元，请重新框选")
                j.update(
                    confirmed=True,
                    keep_frame=bool(a.keep_frame),
                    ratio=a.ratio,
                    crop=a.crop,
                    reason="",
                )
            elif a.action == "fork" and j["reason"] == "conflict":
                j.update(fork=True, reason="")
            signals.pop(op, None)
            store(j, "queued", "正在从检查点继续")
            executor.submit(work, op)
            return status(j)

    @app.get("/api/v4/reconstruction/{op}")
    def inspect_redraw(op: str):
        j = get(op)
        r = j.get("reconstruction")
        if not r or "rows" not in r:
            raise HTTPException(409, "尚无识别结果")
        return {
            **{
                k: v
                for k, v in r.items()
                if k
                not in (
                    "raw",
                    "past",
                    "future",
                    "values",
                    "evidence",
                    "indexed",
                    "last_invalid",
                    "fingerprint",
                )
            },
            "state": j["state"],
            "can_generate": reconstruction.deliverable(r),
            "can_realign": bool(
                r.get("raw")
                and not (
                    r["past"]
                    or r["future"]
                    or r["locks"]
                    or r.get("indexed", {}).get("complete")
                )
            ),
            "evidence": {
                k: r["evidence"].get(k)
                for k in (
                    "width",
                    "height",
                    "rulers",
                    "pdf_objects",
                    "pdf_labels",
                    "pdf_images",
                    "ocr",
                )
            },
            "readings": r.get("values", []),
            "original_dims": r.get("raw", {}).get("dims", []),
            "verified_entities": [
                {k: entity.get(k) for k in ("i", "handle", "measurement")}
                for entity in j.get("receipt", {}).get("readback", [])
            ],
            "undo": bool(r["past"]),
            "redo": bool(r["future"]),
        }

    @app.post("/api/v4/reconstruction/{op}")
    def change_redraw(op: str, a: reconstruction.Change):
        with lock:
            j = get(op)
            rec = j.get("reconstruction")
            if not rec or a.version != rec["version"]:
                raise HTTPException(409, "读图版本已更新")
            if a.action == "reopen" and j["state"] == "done":
                t = svc.Task.model_validate(j["request"])
                if svc.present(t.project)["revision"] != t.revision + 1:
                    raise HTTPException(409, "请先刷新当前版本")
                t.revision += 1
                t.operation = uuid.uuid4().hex
                rec.update(manual=True, version=rec["version"] + 1)
                for key in ("approval", "audit", "readback"):
                    rec.pop(key, None)
                return enqueue(t, rec)
            if j["state"] != "review" or j["reason"] != "dimensions":
                raise HTTPException(409, "任务已离开复核阶段")
            reconstruction.edit(rec, a)
            if a.action in ("reread", "generate", "reference"):
                store(j, "queued", "继续智能重绘")
                executor.submit(work, op)
            else:
                store(j, "review", "已重新计算尺寸和轮廓")
            return status(j)

    @router.get("/drawings/{pid}/sheets")
    def drawing(pid: str):
        result = output(pid)
        records = sql(
            "SELECT job FROM native_files WHERE project=? AND rev=?",
            pid,
            svc.present(pid)["revision"],
        )
        return {
            "redraw": records[0][0]
            if records and get(records[0][0]).get("reconstruction")
            else None,
            "components": components.summary(get(records[0][0])) if records else [],
            "active": active(pid),
            "folder": str(folder(pid)),
            "default_folder": not settings(pid).folder,
            "company": settings(pid).company,
            "file": str(result[0]) if result else None,
            "sheets": [{"name": s["name"], "paper": s["paper"]} for s in result[2]]
            if result
            else [],
        }

    @router.post("/drawings/{pid}/settings")
    def config(pid: str, cfg: Settings):
        svc.present(pid)
        if cfg.folder:
            p = Path(cfg.folder)
            if not p.is_absolute() or p.drive.startswith("\\") or not p.is_dir():
                raise ValueError("请输入现有的本机文件夹")
            cfg.folder = str(p.resolve())
        sql(
            "INSERT OR REPLACE INTO native_settings VALUES(?,?)",
            pid,
            cfg.model_dump_json(),
        )
        return drawing(pid)

    @router.get("/drawings/{pid}/file")
    def download(
        pid: str,
        format: Literal["dwg", "pdf", "png", "dxf"] = "dwg",
        sheet: int = 0,
        rev: int | None = None,
    ):
        result = output(pid, rev)
        if not result:
            raise ValueError("当前版本没有已核实的原生文件")
        file, digest, sheets = result
        if not file.is_file() or digest != signature(file):
            raise HTTPException(409, "DWG 文件已变化，请先核实")
        if not 0 <= sheet < len(sheets):
            raise ValueError("布局不存在")
        base = Path(sheets[sheet]["pdf"]) if format in ("png", "pdf") else file
        path = base.with_suffix("." + format)
        if not path.is_file():
            raise ValueError("该输出文件暂不可用")
        return FileResponse(path, filename=path.name)

    @router.post("/drawings/{pid}/{action}")
    def show(pid: str, action: Literal["open", "folder"]):
        result = output(pid)
        if action == "folder":
            path = result[0].parent if result else folder(pid)
            path.mkdir(parents=True, exist_ok=True)
            os.startfile(path)
        else:
            if not result or not result[0].is_file():
                raise ValueError("当前版本没有 DWG")
            peer = native.start()
            native.wait(peer)
            native.send(
                peer, {"kind": "open", "id": uuid.uuid4().hex, "file": str(result[0])}
            )
        return {"ok": True}

    @router.websocket("/events")
    async def stream(ws: WebSocket, after: int = 0):
        if ws.headers.get("authorization") != "Bearer " + svc.TOKEN or ws.headers.get(
            "origin"
        ):
            await ws.close(code=1008)
            return
        await ws.accept()
        while True:
            for seq, op, at, state, msg in sql(
                "SELECT * FROM native_events WHERE seq>? ORDER BY seq LIMIT 100", after
            ):
                await ws.send_json(
                    {"seq": seq, "task": op, "at": at, "state": state, "message": msg}
                )
                after = seq
            await asyncio.sleep(0.5)

    app.include_router(router)
