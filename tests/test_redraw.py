"""Regression tests for semantic imports. No cloud endpoint or CAD install required."""

import os
import tempfile
import time
from io import BytesIO
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image

os.environ.setdefault("CAD_AGENT_DATA", tempfile.mkdtemp())
from backend import reconstruction as rc
from backend import service
from cad.sheets import build_plan
from recognition.evidence import prepare
from recognition.redraw import Graph, solve


def rectangle():
    return Graph(
        points={
            "A": [10, 70],
            "B": [110, 70],
            "C": [110, 10],
            "D": [10, 10],
            "O": [60, 40],
        },
        paths=[["A", "B", "C", "D"]],
        circles=[["O", 18]],
        dims=[
            ["x", "A", "B", 50, 60, 80, 0.98],
            ["y", "B", "C", 30, 120, 40, 0.97],
            ["x", "D", "O", 25, 35, 3, 0.95],
            ["y", "A", "O", 15, 2, 55, 0.96],
            ["diameter", "O", "O", 9, 82, 25, 0.97],
        ],
        texts=[["单位 mm", 30, 88, 3, 0]],
    )


def test_native_entities(tmp_path):
    d, rows, *_ = solve(rectangle())
    assert not d.reference and len(rows) == 5
    assert d.stats["未约束自由度"] == 0
    plan, _ = build_plan(d, "sample", "00000000", 1, tmp_path)
    entries = plan["entries"]
    assert [s.get("kind") for s in entries[:5]] == [
        "polyline",
        "circle",
        "line",
        "line",
        "text",
    ]
    assert entries[0]["v"] == [0, 0, 50, 0, 50, 30, 0, 30]
    assert entries[1]["v"] == [25, 15, 4.5]
    assert entries[-1]["type"] == "diameter"
    assert entries[0]["weight"] > entries[-1]["weight"]
    assert all("text" not in item for item in entries[-5:])


def test_angle_and_rank():
    g = Graph(
        points={"A": [0, 80], "B": [50, 80], "C": [90, 10], "D": [0, 10]},
        paths=[list("ABCD")],
        dims=[
            ["x", "A", "B", 25, 25, 90, 1],
            ["angle", "A", "C", 120, 36, 58, 1, "B"],
            ["y", "A", "D", 35, 3, 48, 1],
        ],
    )
    d, *_ = solve(g)
    assert not d.reference
    assert d.dimensions[1].value == pytest.approx(120)
    x, y, X, Y, *_ = d.dimensions[1].v
    u, v = d.dimensions[1].vertex
    assert (x - u) * (Y - v) > (y - v) * (X - u)
    assert d.items[1].v[2] == pytest.approx(25 + 35 / (3**0.5))
    g.dims.pop()
    d, *_ = solve(g)
    assert d.reference and d.stats["未约束自由度"] == 1


def test_conflict_does_not_override_dimension():
    g = rectangle()
    g.dims.append(("x", "D", "C", 60, 60, 4, 0.98))
    d, rows, *_ = solve(g)
    assert d.reference and any(r["status"] == "冲突" for r in rows)
    assert all(dim.value != 60 for dim in d.dimensions)


def test_pdf_page_choice(tmp_path):
    from reportlab.pdfgen.canvas import Canvas

    file = tmp_path / "parts.pdf"
    c = Canvas(str(file))
    for i in (1, 2):
        c.drawString(20, 80, "page " + str(i))
        c.rect(30, 40, 80, 50)
        c.showPage()
    c.save()
    result = prepare(file, 2, tmp_path / "2.png")
    assert "page 2" in result["pdf_text"] and "page 1" not in result["pdf_text"]
    assert result["pdf_objects"] >= 2
    assert len(result["pdf_lines"]) >= 2
    assert any(label[0] == "page 2" for label in result["pdf_labels"])


def test_disputed_crop_cannot_silently_change_dimension():
    from recognition.evidence import align

    raw = rectangle().model_dump(mode="json")
    evidence = {
        "profiles": [],
        "width": 145,
        "height": 100,
        "rulers": [
            ["x", 10, 110, 80],
            ["y", 10, 70, 120],
            ["x", 10, 60, 3],
            ["y", 40, 70, 2],
        ],
    }
    disputes = []
    graph = align(raw, evidence, [52, 30, 25, 15], disputes)
    assert disputes == [{"position": ["x", 60, 80], "whole": [50.0], "crop": 52.0}]
    rec = {
        "graph": graph,
        "source": "page/1",
        "locks": [],
        "evidence": evidence,
        "disputes": disputes,
    }
    d = rc.recalc(rec)
    assert d.reference and not rc.deliverable(rec)
    assert rec["rows"][0]["status"] == "待核实"
    assert "52" in rec["rows"][0]["evidence"]
    rec["locks"] = [0]
    rec["graph"]["dims"][0][3] = 50
    rc.recalc(rec)
    assert rc.deliverable(rec)
    assert raw["dims"][0][3] == 50


def test_missing_first_reading_falls_back_to_matching_global_dimension():
    from recognition.evidence import align

    raw = rectangle().model_dump(mode="json")
    evidence = {
        "profiles": [],
        "width": 145,
        "height": 100,
        "rulers": [
            ["x", 10, 110, 80],
            ["y", 10, 70, 120],
            ["x", 10, 60, 3],
            ["y", 40, 70, 2],
        ],
    }
    g = Graph.model_validate(align(raw, evidence, [None, 30, 25, 15]))
    assert g.dims[0][3] == 50
    assert solve(g)[0].stats["未约束自由度"] == 0


def test_region_lock_and_changes():
    rec = {
        "graph": rectangle().model_dump(mode="json"),
        "source": "x/1",
        "version": 0,
        "past": [],
        "future": [],
        "locks": [],
        "evidence": {"width": 145, "height": 100},
    }
    rc.recalc(rec)
    dims = rectangle().model_dump(mode="json")["dims"]
    dims[0][3] = 55
    rc.edit(rec, rc.Change(version=0, action="edit", dims=dims, locks=[0]))
    assert rec["rows"][0]["actual"] == 55 and rec["locks"] == [0]
    with pytest.raises(ValueError, match="锁定"):
        rc.edit(rec, rc.Change(version=1, action="reread", rect=(0, 10, 5, 50)))
    rc.edit(rec, rc.Change(version=1, action="undo"))
    assert rec["rows"][0]["actual"] == 50
    rc.edit(rec, rc.Change(version=2, action="redo"))
    assert rec["rows"][0]["actual"] == 55


def test_review_endpoint_no_trace(monkeypatch):
    monkeypatch.setattr(rc, "recognize", lambda _: [])
    monkeypatch.setattr(
        rc, "config", lambda *args: SimpleNamespace(model="offline-test")
    )

    def fake(*args):
        g = rectangle()
        g.issues = ["核对底部尺寸"]
        return g.model_dump(mode="json")

    monkeypatch.setattr(rc, "request", fake)
    with TestClient(
        service.app, headers={"Authorization": "Bearer " + service.TOKEN}
    ) as client:
        project = client.post(
            "/api/v1/projects", json={"name": "review", "consent": True}
        ).json()["project"]
        im = BytesIO()
        Image.new("RGB", (145, 100), "white").save(im, "PNG")
        src = client.post(
            "/api/v1/imports",
            params={"project": project},
            files={"file": ("test.png", im.getvalue())},
        ).json()
        task = client.post(
            "/api/v3/tasks",
            json=dict(
                project=project, revision=0, mode="import", conversion="smart", **src
            ),
        ).json()
        url = "/api/v3/tasks/" + task["id"]
        for _ in range(200):
            task = client.get(url).json()
            if task["state"] in ("paused", "review"):
                break
            time.sleep(0.05)
        assert task["reason"] == "dimensions", task
        rec = "/api/v4/reconstruction/" + task["id"]
        state = client.get(rec).json()
        assert len(state["rows"]) == 5
        body = {
            "action": "edit",
            "version": state["version"],
            "dims": state["graph"]["dims"],
            "locks": [1],
        }
        assert client.post(rec, json=body).is_success
        assert client.post(rec, json=body).status_code == 409
        assert client.post(url + "/actions", json={"action": "cancel"}).is_success


def test_reject_double_strokes_and_skip_credit():
    g = rectangle()
    with pytest.raises(ValueError, match="重复"):
        Graph.model_validate({**g.model_dump(), "paths": [list("ABCD"), list("DCBA")]})
    with pytest.raises(ValueError, match="重复"):
        Graph.model_validate({**g.model_dump(), "lines": [["B", "A"]]})
    g.texts.append(("@credit", 20, 20, 10, 0))
    d, *_ = solve(g)
    assert [s.text for s in d.items if s.kind == "text"] == ["单位 mm"]


def test_isolate_bad_anchor_repeat_and_invalid_reading():
    from recognition.evidence import align

    raw = rectangle().model_dump(mode="json")
    raw["paths"][0].extend(["D", "A"])
    raw["dims"].extend([["x", "missing", "D", 8, 14, 20, 0.91], ["y", "A"]])
    matched = align(raw, {"profiles": [], "rulers": []}, [])
    graph = Graph.model_validate(rc.checked_graph(matched))
    assert graph.paths == [list("ABCD")]
    d, *_ = solve(graph)
    assert d.reference and len(d.dimensions) == 5
    assert not any("input_value" in msg for msg in d.review)
    assert any("端点" in msg for msg in d.review)


def test_hex_requires_both_closed_profile_and_dimension():
    from recognition.evidence import align

    raw = rectangle().model_dump(mode="json")
    raw["points"].update(L=[23, 38], R=[43, 38])
    raw["dims"].append(["x", "L", "R", 10, 33, 50, 0.98])
    ev = {"profiles": [["hex", 33, 38, 20]], "rulers": []}
    found = align(raw, ev, [])
    assert found["regular"] == [["hex0", "L", "R", 6]]
    assert Graph.model_validate(found).points["hex0"] == (33, 38)
    assert not align(raw, {**ev, "profiles": []}, [])["regular"]
    raw["dims"].pop()
    assert not align(raw, ev, [])["regular"]


def test_saved_crop_results_survive_invalid_model_reply(monkeypatch):
    ev = {
        "width": 145,
        "height": 100,
        "profiles": [
            [[10, 70], [110, 70], [110, 10], [10, 10]],
            ["circle", 60, 40, 18],
        ],
        "rulers": [
            ["x", 10, 110, 80],
            ["y", 10, 70, 120],
            ["x", 10, 60, 3],
            ["y", 40, 70, 2],
        ],
    }
    rec = {
        "source": "file/1",
        "locks": [],
        "evidence": ev,
        "values": [50, 30, None, 15],
    }
    calls = []

    def request(*args):
        calls.append(args[2])
        if len(calls) == 1:
            raise ValueError("回复不是完整 JSON")
        return {
            "complete": True,
            "keep": [0, 1],
            "readings": {"2": 25},
            "holes": [[1, "diameter", 9, 82, 25]],
        }

    monkeypatch.setattr(rc, "request", request)
    d = rc.read_graph(
        rec, None, None, SimpleNamespace(failed=lambda msg: None), lambda msg: None, ""
    )
    assert len(calls) == 2 and rc.LABELS not in calls
    assert not d.reference
    assert [round(dim.value, 5) for dim in d.dimensions] == [50, 30, 25, 15, 9]
    assert rec["values"][2] is None


@pytest.mark.parametrize("step", ["crops", "ids", "incomplete"])
def test_optional_pass_cannot_exhaust_retries(step, monkeypatch):
    ev = {
        "width": 145,
        "height": 100,
        "profiles": [[[10, 70], [110, 70], [110, 10], [10, 10]]],
        "rulers": [
            ["x", 10, 110, 80],
            ["y", 10, 70, 120],
            ["x", 10, 60, 3],
            ["y", 40, 70, 2],
        ],
    }
    rec = {"source": "file/1", "locks": [], "evidence": ev}
    if step != "crops":
        rec["values"] = [50, 30, 25, 15]
    calls = []

    def request(cfg, images, prompt, meter):
        calls.append(prompt)
        if prompt.startswith(rc.READ):
            return rectangle().model_dump(mode="json")
        if step == "crops":
            assert prompt == rc.LABELS
            return {"values": [50]}
        assert "features" in prompt
        if step == "incomplete":
            return {"complete": False, "keep": []}
        return {"complete": True, "keep": [77]}

    monkeypatch.setattr(rc, "request", request)
    d = rc.read_graph(
        rec,
        Image.new("RGB", (145, 100)),
        None,
        SimpleNamespace(failed=lambda msg: None),
        lambda msg: None,
        "",
    )
    assert len(calls) == (2 if step == "incomplete" else 3)
    assert not d.reference and len(d.dimensions) == 5
    assert not rec.get("indexed", {}).get("complete")


def test_realign_respects_manual_edits():
    rec = {
        "source": "file/1",
        "version": 0,
        "locks": [],
        "past": [],
        "future": [],
        "evidence": {"profiles": [], "rulers": [], "width": 145, "height": 100},
        "raw": rectangle().model_dump(mode="json"),
    }
    rc.edit(rec, rc.Change(version=0, action="realign"))
    assert rec["version"] == 1 and rc.deliverable(rec)
    rc.edit(
        rec, rc.Change(version=1, action="edit", dims=rec["graph"]["dims"], locks=[1])
    )
    with pytest.raises(ValueError, match="未经人工修改"):
        rc.edit(rec, rc.Change(version=2, action="realign"))
    assert rec["locks"] == [1] and rec["version"] == 2


def test_cache_reuse_requires_exact_source_and_verified_delivery(tmp_path, monkeypatch):
    from threading import Lock

    source = tmp_path / "image.png"
    Image.new("RGB", (145, 100), "white").save(source)
    t = service.Task(
        project="new", source="copy", revision=0, mode="import", conversion="smart"
    )
    cfg = SimpleNamespace(model="reader")
    key = rc.fingerprint(source, t, cfg)
    rec = {
        "source": "first/1",
        "graph": rectangle().model_dump(mode="json"),
        "locks": [],
        "evidence": {"width": 145, "height": 100},
        "fingerprint": key,
    }
    rc.recalc(rec)
    assert not rc.verified_key(rec)
    rec.update(audit=[], readback=10)
    assert rc.verified_key(rec) == key
    for field, value in [
        ("audit", ["待核实"]),
        ("past", [[1]]),
        ("locks", [0]),
        ("approval", "reference"),
    ]:
        assert not rc.verified_key({**rec, field: value})
    import json

    saved = json.dumps({"graph": rec["graph"], "values": []})
    svc = SimpleNamespace(
        input_file=lambda _: source,
        image=lambda _: tmp_path / "preview.png",
        file_lock=Lock(),
        sql=lambda q, k: [(saved,)] if k == key else [],
    )
    monkeypatch.setattr(rc, "config", lambda *_: cfg)
    monkeypatch.setattr(rc, "request", lambda *_: pytest.fail("重复请求模型"))
    j = {}
    d = rc.read(svc, j, t, None, lambda _: None)
    assert j["reconstruction"]["cached"] and d.source.endswith("copy/1")
    assert len(d.dimensions) == 5
    assert rc.fingerprint(source, t.model_copy(update={"page": 2}), cfg) != key
    assert not rc.fingerprint(source, t.model_copy(update={"text": "修改孔径"}), cfg)
    Image.new("RGB", (145, 100), "black").save(source)
    assert rc.fingerprint(source, t, cfg) != key
