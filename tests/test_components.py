import math
import os
import tempfile
from types import SimpleNamespace

import pytest

os.environ.setdefault("CAD_AGENT_DATA", tempfile.mkdtemp())
from backend import cloud, components, workflow
from cad.cycle import bicycle
from cad.intent import compose
from cad.program import compile_program
from cad.tools import GeometryError


def draw(op, v, **kw):
    return compile_program(
        dict(title="几何验证", params={}, steps=[dict(id="sample", op=op, v=v, **kw)]),
        partial=True,
    )


def test_rigid_transforms():
    d = draw("rect", [-50, -10, 100, 20], transform="rotate", transform_v=[0, 0, 30])
    a, b = d.items[:2]
    assert math.dist(a.v[:2], a.v[2:]) == pytest.approx(100)
    assert math.dist(b.v[:2], b.v[2:]) == pytest.approx(20)
    assert math.degrees(math.atan2(a.v[3] - a.v[1], a.v[2] - a.v[0])) == pytest.approx(
        30
    )
    assert draw(
        "arc", [10, 0, 5, 0, 90], transform="mirror", transform_v=[0, 0, 0, 10]
    ).items[0].v == pytest.approx([-10, 0, 5, 90, 180])
    assert draw("circle", [0, 3, 4], transform="translate", transform_v=[4, 5]).items[
        0
    ].v == [4, 8, 4]
    with pytest.raises(ValueError):
        draw("line", [1, 2, 3, 4], transform="rotate")


def test_rect_errors():
    with pytest.raises(GeometryError) as e:
        draw("rect", [0, 0, 90, 20, "i+3"], repeat=8)
    assert (
        e.value.issue["instance"] == 7 and e.value.issue["code"] == "RECT_RADIUS_LIMIT"
    )
    with pytest.raises(GeometryError):
        draw("rect", [10, 10, -1, 2])
    assert len(draw("corners", [10, 10, -1, 2]).items) == 4
    assert len(draw("slot", [0, 0, 90, 20]).items) == 6
    with pytest.raises(ValueError):
        draw("tangent", [0, 0, 10, 5, 0, 2, 1])


def test_cycle_retry_and_edit(tmp_path):
    a = bicycle("自行车脚踏圆角12mm", "standard", False)
    j = dict(assembly=a, project="p", revision=0)
    t = SimpleNamespace(mode="text")
    seen = []

    def run():
        while True:
            d, p = components.advance(j, t, None, None, lambda msg: None)
            j["plan"], j["stages"] = components.stages_for(
                j, d, p, tmp_path, "test", ""
            )
            if not p:
                return d
            p["state"] = "verified"
            seen.append(p["id"])

    with pytest.raises(RuntimeError, match="踏"):
        run()
    assert "spokes" in seen and "drive" not in seen
    with pytest.raises(ValueError):
        components.retry(j, workflow.Control(action="omit"))
    components.retry(j, workflow.Control(action="resume", supplement="脚踏圆角改为4mm"))
    d = run()
    assert seen.count("wheels") == 1 and seen[-1] == "drive"
    assert len(j["plan"]["keys"]) == len(d.items) + len(d.dimensions)
    m = compose("把轴距改为1100mm，保持后轮位置和轮径", d)
    assert m.items[0].v == d.items[0].v == [0, 340, 340]
    assert m.items[4].v == [1100, 340, 340]
    assert m.dimensions[0].value == 1100
    assert len([s for s in d.items if s.uid == "notice"]) == 1


def test_generic_scheduler(monkeypatch):
    spec = dict(
        title="手推车",
        params={"width": 100},
        parts=[
            dict(id="base", name="平台", goal="底板", bind=["width"]),
            dict(id="post", name="立柱", goal="支杆", depends=["base"]),
            dict(id="handle", name="扶手", goal="手柄", depends=["post"]),
            dict(id="wheel", name="轮子", goal="轮子", depends=["base"]),
        ],
    )
    a = components.outline(spec, "宽100mm")
    calls = []

    def ask(cfg, instruction, req, meter):
        name = req["构件"]["name"]
        calls.append(name)
        if name == "平台":
            return {
                "steps": [dict(op="rect", id="box", v=[0, 0, 100, 15])],
                "measures": {"width": {"box": "dx"}},
            }
        if name == "立柱":
            return {"steps": [dict(op="rect", v=[0, 0, 4, 10, 12])]}
        return {"steps": [dict(op="circle", v=[20, -10, 10])]}

    monkeypatch.setattr(components, "ask", ask)
    monkeypatch.setattr(cloud, "account", lambda *a: None)
    monkeypatch.setattr(
        cloud, "compile_remote", lambda *args, build: components.expand(**build)
    )
    t = SimpleNamespace(mode="cloud", text="手推车", mimo=None, budget="standard")
    j = dict(assembly=a)
    with pytest.raises(RuntimeError, match="立柱"):
        while True:
            d, p = components.advance(
                j, t, None, SimpleNamespace(failed=lambda msg: None), lambda msg: None
            )
            p["state"] = "verified"
            j["draft"] = d.model_dump()
    assert calls == ["平台", "立柱", "立柱", "立柱", "轮子"]
    assert a["parts"][2]["state"] == "waiting"
    spec["parts"][0]["depends"] = ["wheel"]
    with pytest.raises(ValueError):
        components.outline(spec, "宽100mm")


def test_rounding_repair_is_limited():
    extra = {
        "steps": [dict(id="arm", op="rect", v=[0, 0, 90, 20, 12])],
        "assumptions": [],
    }
    issue = GeometryError("RECT_RADIUS_LIMIT", "arm", 0, [0, 0, 90, 20, 12], "半径")
    assert not components.auto_repair({}, extra, issue, "圆角R12")
    assert components.auto_repair({}, extra, issue, "画台灯")
    assert extra["steps"][0]["v"] == [0, 0, 90, 20, 5]
    extra["steps"][0]["v"][-1] = "radius"
    assert not components.auto_repair({}, extra, issue, "画台灯")


def test_overall_recomputes_after_parameter_change():
    from cad.program import rebuild

    raw = dict(
        title="灯",
        overall=True,
        params={"length": 90},
        steps=[
            dict(op="rect", v=[0, 0, "length", 20]),
            dict(op="dim", v=[0, 0, "length", 0, 0, -8, 1]),
        ],
    )
    d = compile_program(raw, source="分步设计 · 云端")
    assert [x.value for x in d.dimensions] == [90, 20]
    assert [x.value for x in rebuild(d, {"length": 100}).dimensions] == [100, 20]
