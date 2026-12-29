import json
import os
import tempfile
import time

import cv2
import ezdxf
import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from reportlab.pdfgen.canvas import Canvas

os.environ.setdefault("CAD_AGENT_DATA", tempfile.mkdtemp())
from backend import cloud, service
from cad.design import Design, interpret
from cad.intent import validate
from cad.output import export, read_dxf
from cad.program import compile_program, measure, number
from recognition.faithful import comparison, read_faithful

START = "帮我生成一个长20m、宽5m的拱桥"
EDIT = "把拱顶提高 1 m，桥面宽度保持不变。"


def test_views_and_edits(tmp_path):
    d = interpret(START)
    m = interpret(EDIT, d)
    assert d.params == {
        "length": 20000,
        "width": 5000,
        "deck": 4400,
        "inset": 1200,
        "rise": 2400,
    }
    assert m.params == {**d.params, "rise": 3400}
    for design in [d, m]:
        assert {s.view for s in design.items if s.view} == {"立面", "平面", "横断面"}
        assert [a.value for a in design.dimensions] == [
            20000,
            design.params["rise"],
            20000,
            5000,
            5000,
        ]
        path = tmp_path / f"桥-{design.params['rise']}.dxf"
        assert export(path, design) == read_dxf(path, design) == 5
        doc = ezdxf.readfile(path)
        arc = doc.modelspace().query("ARC")[0]
        assert arc.start_point.x == pytest.approx(18800)
        assert arc.end_point.x == pytest.approx(1200)
        assert arc.dxf.center.y + arc.dxf.radius == pytest.approx(design.params["rise"])
        assert "不供施工" in doc.modelspace().query("TEXT")[-1].dxf.text
    assert [s for s in d.items if s.view != "立面"] == [
        s for s in m.items if s.view != "立面"
    ]
    with pytest.raises(ValueError, match="冲突"):
        interpret("拱顶提高3m", d)
    with pytest.raises(ValueError):
        interpret("帮我画长20m宽5m的热气球", d)
    m.items[1].v[2] -= 0.01
    with pytest.raises(ValueError):
        measure(m)


def test_bridge_detail_array_must_fit_deck():
    base = interpret(START)
    post = dict(
        id="rail",
        op="circle",
        view="平面",
        layer="栏杆",
        repeat=13,
        v=["a+(i+1)*(length-2*a)/12", "a", "0.7*a"],
    )
    raw = cloud.add_details(base, {"steps": [post]})
    with pytest.raises(ValueError, match="rail 阵列超出桥面"):
        validate(compile_program(raw))
    post["v"][0] = "a+i*(length-2*a)/12"
    assert validate(compile_program(raw)).params == base.params


@pytest.mark.parametrize(
    "finish,content", [("length", ""), ("stop", "  "), ("stop", "invalid")]
)
def test_failed_cloud_reply_stops_early(monkeypatch, tmp_path, finish, content):
    path = tmp_path / "test.bin"
    cloud.save(path, cloud.Account(key="dummy", model="mock"))
    sent = []

    def reply(url, **kwargs):
        sent.append(kwargs["json"]["messages"].copy())
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "choices": [{"finish_reason": finish, "message": {"content": content}}]
            },
        )

    monkeypatch.setattr(httpx, "post", reply)
    with pytest.raises(ValueError, match="停止重试"):
        cloud.propose(path, START, Design(), budget="standard")
    assert len(sent) == 2
    if not content.strip():
        assert all(m["role"] != "assistant" for m in sent[1])


def test_detail_recovery(monkeypatch, tmp_path):
    path = tmp_path / "test.bin"
    cloud.save(path, cloud.Account(key="dummy", model="mock"))
    detail = {
        "steps": [
            {
                "id": "rail",
                "view": "立面",
                "op": "line",
                "v": [0, "deck+a", "length", "deck+a"],
            }
        ]
    }
    answers = iter(
        [("length", None), ("stop", "```json\n" + json.dumps(detail) + "\n```")]
    )

    def reply(url, **kwargs):
        finish, content = next(answers)
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "choices": [{"finish_reason": finish, "message": {"content": content}}]
            },
        )

    monkeypatch.setattr(httpx, "post", reply)
    events = []
    d = cloud.propose(
        path, START + "，细节完善一些", Design(), checkpoint=events.append
    )
    original = interpret(START)
    assert d.params == original.params and d.dimensions == original.dimensions
    assert len(d.items) == len(original.items) + 1
    assert d.usage["calls"] == len(events) == 2


@pytest.mark.parametrize(
    "expr",
    [
        "open('x')",
        "a.b",
        "[1][0]",
        "5**9",
        "round(1,2)",
        "1/0",
        "1e309",
        "pi()",
        "lambda:1",
    ],
)
def test_reject(expr):
    with pytest.raises(ValueError):
        number(expr, {})


def test_geometry():
    d = interpret("画一个外径120的正六边形，分度圆直径80，6个孔，孔径8")
    assert len([s for s in d.items if s.kind == "circle"]) == 6
    assert len([s for s in d.items if s.kind == "line"]) == 6
    with pytest.raises(ValueError):
        compile_program(
            dict(title="错误", params={}, steps=[dict(op="arc3", v=[0, 0, 1, 1, 2, 2])])
        )
    with pytest.raises(ValueError):
        compile_program(
            dict(
                title="错误",
                params={},
                steps=[dict(op="circle", v=[0, 0, 1], repeat=721)],
            )
        )


def test_open_program(monkeypatch, tmp_path):
    cfg = tmp_path / "api.bin"
    cloud.save(cfg, cloud.Account(key="dummy", model="mock"))
    raw = {
        "title": "折线齿条",
        "params": {"length": 240, "teeth": 8},
        "labels": {"length": "长度", "teeth": "齿数"},
        "let": {"p": "length/teeth"},
        "steps": [
            dict(
                id="rack",
                op="polyline",
                repeat="teeth",
                v=["i*p", 0, "i*p+p/2", 12, "i*p+p", 0],
            )
        ],
        "measures": {"length": {"rack": "dx"}, "teeth": {"rack": "instances"}},
    }
    plans = iter(
        [
            {**raw, "params": {"length": 120, "teeth": 8}},
            raw,
            {"changes": {"teeth": 10}},
        ]
    )

    def send(url, **kw):
        assert "折线齿条" not in kw["json"]["messages"][0]["content"]
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"choices": [{"message": {"content": json.dumps(next(plans))}}]},
        )

    monkeypatch.setattr(httpx, "post", send)
    d = cloud.propose(cfg, "画总长24厘米的折线齿条", Design(), budget="quick")
    assert len(d.items) == 17 and d.usage["calls"] == 2
    revised = cloud.propose(cfg, "把齿数改为10", d)
    assert len(revised.items) == 21 and revised.params["length"] == 240


def sheet(path):
    # Created without the CAD exporter, using only a PDF canvas and an image insert.
    im = np.full((100, 200, 3), 255, np.uint8)
    cv2.circle(im, (87, 44), 31, (0, 0, 0), 9)
    cv2.line(im, (20, 20), (40, 60), (0, 0, 0), 1)
    image = path.with_suffix(".jpg")
    cv2.imencode(".jpg", im)[1].tofile(image)
    c = Canvas(str(path), pagesize=(500, 400))
    c.setDash([8, 4])
    c.line(10, 10, 200, 10)
    c.setDash([])
    c.bezier(10, 50, 70, 130, 150, 250, 250, 60)
    c.rect(170, 160, 40, 20, fill=1)
    c.drawImage(str(image), 210, 200, width=200, height=100)
    c.translate(300, 40)
    c.rotate(45)
    c.drawString(0, 0, "SAMPLE")
    c.save()


def test_mixed_source(tmp_path):
    path = tmp_path / "混合.pdf"
    sheet(path)
    d = read_faithful(path, 1, tmp_path / "bg.png")
    assert d.reference and d.kind == "general"
    assert any(s.layer == "内轮廓" and s.v[0] > 210 * 25.4 / 72 for s in d.items)
    assert any(s.layer == "填充边界" for s in d.items)
    assert sum(s.layer == "虚线" for s in d.items) == 16
    assert any(s.text == "SAMPLE" and abs(s.rotation - 45) < 0.01 for s in d.items)
    assert comparison(d, tmp_path / "bg.png").startswith(b"\x89PNG")
    export(tmp_path / "out.dxf", d)
    assert (
        abs(
            ezdxf.readfile(tmp_path / "out.dxf")
            .modelspace()
            .query("TEXT")[0]
            .dxf.rotation
            - 45
        )
        < 0.001
    )


@pytest.mark.parametrize("ext", [".png", ".jpg", ".bmp", ".tiff"])
def test_gap(tmp_path, ext):
    src = tmp_path / ("草图" + ext)
    im = np.full((140, 240), 255, np.uint8)
    cv2.line(im, (20, 30), (80, 35), 0, 2)
    cv2.line(im, (120, 40), (210, 50), 0, 2)
    cv2.imencode(ext, im)[1].tofile(src)
    before = src.read_bytes()
    d = read_faithful(src, 1, tmp_path / "bg.png")
    assert d.reference and not d.params and src.read_bytes() == before
    assert all(max(s.v[::2]) < 90 or min(s.v[::2]) > 110 for s in d.items)
    assert any(abs(s.v[1] - s.v[3]) >= 4 for s in d.items)


def test_web_session_and_request_limits():
    origin = "http://127.0.0.1:18763"
    with TestClient(service.app, base_url=origin) as browser:
        page = browser.get("/")
        assert page.status_code == 200
        for name in ("快速草图", "完整工程图", "深度设计", "Token 预算"):
            assert name in page.text
        assert "最多 5 次" not in page.text
        assert browser.get("/session").status_code == 403
        headers = {"X-Cad-Client": "web"}
        assert (
            browser.get(
                "/session", headers={**headers, "Origin": "https://example.org"}
            ).status_code
            == 401
        )
        session = browser.get("/session", headers=headers)
        assert session.headers["cache-control"] == "no-store"
        auth = {"Authorization": "Bearer " + session.json()["token"], "Origin": origin}
        assert browser.get("/api/v1/capabilities", headers=auth).status_code == 200
        assert browser.get("/api/v1/capabilities").status_code == 401


def test_queue(tmp_path):
    with TestClient(
        service.app, headers={"authorization": "Bearer " + service.TOKEN}
    ) as c:

        def post(route, data):
            r = c.post("/api/" + route, json=data)
            assert r.status_code == 200, r.text
            return r.json()

        pid = post("v1/projects", {})["project"]
        sid = post("v2/sessions", dict(client="autocad", document="testdoc"))["session"]

        def plan(rev, **kwargs):
            task = dict(session=sid, project=pid, revision=rev, **kwargs)
            op = post("v2/tasks", task)["id"]
            url = "/api/v2/tasks/" + op
            for _ in range(120):
                row = c.get(url).json()
                if row["state"] not in ("queued", "planning"):
                    break
                time.sleep(0.03)
            assert row["state"] == "preview", row
            return row, url

        row, url = plan(0, text=START)
        assert (
            c.post(
                url + "/actions",
                json=dict(session=sid, preview="stale", action="confirm"),
            ).status_code
            == 409
        )
        assert (
            c.post(
                url + "/actions",
                json=dict(session=sid, preview=row["preview"], action="confirm"),
            ).json()["state"]
            == "writing"
        )
        receipt = dict(
            document="testdoc",
            session=sid,
            operation=row["id"],
            revision=0,
            handles=[],
            dimensions=[20000, 2400, 20000, 5000, 5000],
        )
        assert c.post(url + "/receipts", json=receipt).status_code == 409
        receipt["handles"] = [
            str(i + 1) for i in range(len(row["design"]["items"]) + 5)
        ]
        for _ in range(2):
            assert c.post(url + "/receipts", json=receipt).json()["revision"] == 1
        row, url = plan(1, text=EDIT)
        assert row["design"]["params"]["rise"] == 3400
        assert (
            c.post(url + "/actions", json=dict(session=sid, action="cancel")).json()[
                "state"
            ]
            == "cancelled"
        )
        assert c.get("/api/v1/projects/" + pid).json()["revision"] == 1
        src = tmp_path / "test.pdf"
        sheet(src)
        source = c.post(
            "/api/v1/imports?project=" + pid,
            files={"file": ("test.pdf", src.read_bytes())},
        ).json()["source"]
        row, url = plan(1, source=source, mode="import")
        assert row["design"]["source"].startswith("原样复刻")


def test_composition_and_export_isolation(tmp_path):
    rec = interpret("画一个长200宽100的矩形，中心开直径40的圆孔")
    assert rec.items[4].v == [0, 0, 20]
    with pytest.raises(ValueError):
        interpret("画一个外径120的正六边形，分度圆直径110，6个直径8的孔")
    with pytest.raises(ValueError):
        interpret("宽改为6m，宽保持不变", interpret(START))
    other = tmp_path / "draft.working.dxf"
    other.write_text("keep")
    path = tmp_path / "draft.dxf"
    export(path, rec)
    assert other.read_text() == "keep"
    with pytest.raises(ValueError):
        export(path, rec)
    assert len(ezdxf.readfile(path).modelspace().query("CIRCLE")) == 1
