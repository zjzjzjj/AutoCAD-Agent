"""Explicit AutoCAD Core Console test. Never lower SECURELOAD to run this test."""

import json
import os
import subprocess
import uuid
from pathlib import Path

import pytest

from cad.design import interpret
from cad.output import checks, export


@pytest.mark.skipif(
    os.environ.get("CAD_AGENT_NATIVE") != "1",
    reason="Requires locally trusted .NET build directory and AutoCAD 2026",
)
def test_native(tmp_path):
    exe = Path(r"C:\Program Files\Autodesk\AutoCAD 2026\accoreconsole.exe")
    folder = tmp_path / "probe"
    env = os.environ.copy()
    env["CAD_AGENT_PROBE"] = str(tmp_path / "plans.json")
    if not os.getenv("CAD_AGENT_WORK"):
        raise RuntimeError("Set CAD_AGENT_WORK before compiling")
    subprocess.run(
        [
            "dotnet",
            "build",
            "apps/autocad-plugin",
            "-p:Probe=true",
            "-c",
            "Release",
            "-o",
            str(folder),
        ],
        check=True,
    )
    source = tmp_path / "probe.dwg"
    export(source, interpret("画一个直径100的圆"))
    d = interpret("总长20m宽5m的拱桥")
    projects = [
        dict(
            project="test", id=uuid.uuid4().hex, design=a.model_dump(), check=checks(a)
        )
        for a in (d, interpret("把拱顶提高1米", d))
    ]
    Path(env["CAD_AGENT_PROBE"]).write_text(json.dumps(projects), encoding="utf-8")
    dll = (folder / "CadAgentPlugin.dll").as_posix()
    script = tmp_path / "native.scr"
    script.write_text(
        f'_.NETLOAD\n"{dll}"\nCADAGENTPROBE\n_.QUIT\n_Y\n', encoding="utf8"
    )
    result = subprocess.run(
        [exe, "/i", source, "/s", script],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        creationflags=0x08000000,
        timeout=90,
    )
    log = result.stdout.decode("utf-16le", errors="replace")
    (tmp_path / "native.log").write_text(log, encoding="utf-8")
    assert "CAD_AGENT_NATIVE_OK" in log and log.count("CAD_AGENT_DIM") == 2, log[-2200:]
