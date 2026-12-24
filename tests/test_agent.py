import os
import tempfile
from pathlib import Path

os.environ["CAD_AGENT_DATA"] = tempfile.mkdtemp()
import asyncio

import cv2
import httpx
import numpy as np
import pytest

from backend import service
from cad.design import interpret
from cad.output import export, read_dxf
from recognition.read import read

PROMPT = "绘制一块长 500 mm、宽 300 mm 的矩形钢板，四角圆角 R20，四个安装孔直径 20 mm，孔中心距离相邻边缘各 40 mm，中央开直径 100 mm 的孔，自动进行尺寸标注。"
EDIT = "长度修改为 600 mm，四个安装孔直径修改为 25 mm，其他要求保持不变。"


def test_plate():
    d = interpret(PROMPT)
    assert [s.v for s in d.items if s.kind == "circle"] == [
        [40, 40, 10],
        [460, 40, 10],
        [40, 260, 10],
        [460, 260, 10],
        [250, 150, 50],
    ]
    assert len([s for s in d.items if s.kind == "arc"]) == 4
    m = interpret(EDIT, d)
    assert m.items[-1].v == [300, 150, 50] and m.items[-2].v == [560, 260, 12.5]
    assert d.params["length"] == 500
    assert interpret("法兰 外径200 内径100 分度圆直径160 孔数8 安装孔直径18").items[
        1
    ].v == [180, 100, 9]
    assert interpret("长12米、宽8米的单层实验室").stats["房间投影面积合计 m²"] == 96


@pytest.mark.parametrize(
    "text",
    [
        "长20宽10圆角R15",
        "长80宽30中孔直径40",
        "长50长60宽20",
        "长5",
        "长80宽60安装孔直径10",
        "长100宽50四个安装孔",
    ],
)
def test_reject(text):
    with pytest.raises(ValueError):
        interpret(text)


def test_export(tmp_path):
    d = interpret(PROMPT)
    assert export(tmp_path / "中文.dxf", d) == 6
    assert read_dxf(tmp_path / "中文.dxf", d) == 6
    with pytest.raises(ValueError):
        export(tmp_path / "中文.dxf", d)
    export(tmp_path / "图纸.pdf", d)
    r = read(tmp_path / "图纸.pdf", 1, tmp_path / "preview.png")
    assert r.params == d.params and r.items == d.items
    r = read(tmp_path / "preview.png", 1, tmp_path / "back.png")
    assert r.reference and r.kind == "plate"
    assert abs(r.params["width"] / r.params["length"] - 0.6) < 0.01


def test_sketch(tmp_path):
    im = np.full((380, 580, 3), 255, np.uint8)
    cv2.rectangle(im, (40, 40), (540, 340), (0, 0, 0), 3)
    for x, y, r in [
        (80, 80, 10),
        (80, 300, 10),
        (500, 80, 10),
        (500, 300, 10),
        (290, 190, 50),
    ]:
        cv2.circle(im, (x, y), r, (0, 0, 0), 3)
    src = tmp_path / "scan.png"
    cv2.imencode(".png", im)[1].tofile(src)
    d = read(src, 1, tmp_path / "preview.png")
    assert d.kind == "plate" and d.reference
    assert abs(d.params["length"] - 500) < 3


def test_api():
    async def run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=service.app),
            base_url="http://localhost/api/v1/",
        ) as c:
            assert (await c.get("projects")).status_code == 401
            c.headers["authorization"] = "Bearer " + service.TOKEN
            pid = (await c.post("projects", json={})).json()["project"]
            cmd = dict(project=pid, revision=0, text=PROMPT, operation="first")
            start = (await c.post("drawings/generate", json=cmd)).json()
            assert start["revision"] == 1
            compare = (
                await c.post(
                    "designs/alternatives", json={"project": pid, "revision": 1}
                )
            ).json()
            assert compare["parameter"] == "hole_edge_distance"
            assert [a["value"] for a in compare["options"]] == [40, 36, 44]
            assert (await c.post("drawings/generate", json=cmd)).json() == start
            assert (
                await c.post("drawings/generate", json=dict(cmd, text=EDIT))
            ).status_code == 409
            assert (
                await c.post("drawings/apply", json=dict(cmd, operation="stale"))
            ).status_code == 409
            p = (
                await c.post(
                    "drawings/preview", json=dict(project=pid, revision=1, text=EDIT)
                )
            ).json()
            assert (await c.get("projects/" + pid)).json()["revision"] == 1
            result = (
                await c.post(
                    "drawings/apply",
                    json=dict(project=pid, revision=1, preview=p["preview"]),
                )
            ).json()
            assert result["design"]["params"]["length"] == 600
            assert (
                await c.post(
                    "drawings/apply",
                    json=dict(project=pid, revision=2, preview=p["preview"]),
                )
            ).status_code == 409
            restore = (
                await c.post(
                    "drawings/apply",
                    json=dict(project=pid, revision=2, mode="restore", restore=1),
                )
            ).json()
            assert restore["revision"] == 3 and restore["design"] == start["design"]
            assert (
                await c.post(
                    "drawings/generate",
                    json=dict(project=pid, revision=3, mode="cloud"),
                )
            ).status_code == 422
            pdf = (
                await c.post(
                    "drawings/export", json=dict(project=pid, revision=3, format="pdf")
                )
            ).json()
            src = (
                await c.post(
                    "imports?project=" + pid,
                    files={"file": ("part.pdf", Path(pdf["path"]).read_bytes())},
                )
            ).json()
            readback = (
                await c.post(
                    "drawings/reconstruct", json=dict(project=pid, revision=3, **src)
                )
            ).json()
            assert readback["design"]["items"] == start["design"]["items"]

    asyncio.run(run())


def test_confirm_sketch(tmp_path):
    # No metadata. Hand-like broken symmetry, slightly skewed outline, four holes and bore.
    im = np.full((760, 1160, 3), 255, np.uint8)
    cv2.polylines(
        im,
        [np.array([[80, 80], [1083, 82], [1080, 680], [77, 683]])],
        True,
        (20, 20, 20),
        5,
    )
    for x, y, r in [
        (161, 159, 20),
        (160, 599, 19),
        (999, 161, 21),
        (1002, 601, 20),
        (581, 382, 100),
    ]:
        cv2.circle(im, (x, y), r, (20, 20, 20), 4)
    pic = tmp_path / "sketch.png"
    cv2.imencode(".png", im)[1].tofile(pic)
    sketch = read(pic, 1, tmp_path / "scan.png")
    assert sketch.kind == "plate" and sketch.reference
    d = interpret(PROMPT)
    export(tmp_path / "plate.pdf", d)
    pdf = read(tmp_path / "plate.pdf", 1, tmp_path / "plate.png")
    screenshot = read(tmp_path / "plate.png", 1, tmp_path / "screen.png")
    for draft in (sketch, screenshot):
        assert draft.reference
        draft = service.scaled(draft, 500 / draft.params["length"])
        assert abs(draft.params["width"] - 300) < 5
        assert abs(draft.params["hole_edge_distance"] - 40) < 4
        assert abs(draft.params["hole_diameter"] - 20) < 4
        task = service.Task(
            project="test", revision=0, mode="parameters", params=d.params
        )
        result = service.propose(task, draft)
        assert not result.reference
        assert result.items == pdf.items == d.items


def test_cloud_contract(tmp_path, monkeypatch):
    from backend import cloud

    path = tmp_path / "model.bin"
    cloud.save(path, cloud.Account(model="example", key="mock-key-only"))
    assert b"mock-key-only" not in path.read_bytes()

    def fake(url, **options):
        assert url.endswith("/chat/completions")
        assert "tools" not in options["json"]
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "choices": [
                    {
                        "message": {
                            "content": '{"kind":"plate","params":{"length":500,"width":300}}'
                        }
                    }
                ]
            },
        )

    monkeypatch.setattr(httpx, "post", fake)
    d = cloud.propose(path, "板", service.Design())
    assert d.reference and len(d.items) == 4
