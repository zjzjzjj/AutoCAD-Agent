import json
import os
import tempfile
import time
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("CAD_AGENT_DATA", tempfile.mkdtemp())
from backend import cloud, native, service, workflow
from cad.design import Design, interpret
from cad.sheets import build_plan, detail


def test_thirty_batches(monkeypatch, tmp_path):
    path = tmp_path / "model.bin"
    cloud.save(path, cloud.Account(model="test", key="test"))
    job = {
        "budget": 0,
        "usage": {
            "input_tokens": 0,
            "output_tokens": 0,
            "failed": 0,
            "calls": 0,
            "unreported": 0,
        },
    }
    tracker = workflow.Meter(job, lambda msg: None)

    def respond(url, **kw):
        i = job["usage"]["calls"]
        assert i <= 30
        raw = {"steps": [{"id": "part" + str(i), "op": "line", "v": [0, i, 100, i]}]}
        if i == 1:
            raw.update(
                title="组合图",
                params={"length": 100},
                measures={"length": {"part1": "dx"}},
            )
        if i < 30:
            raw["more"] = "绘制下一构件"
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "usage": {"prompt_tokens": 20, "completion_tokens": 10},
                "choices": [{"message": {"content": json.dumps(raw)}}],
            },
        )

    monkeypatch.setattr(httpx, "post", respond)
    d = cloud.propose(path, "绘制等距组合线条", Design(), tracker=tracker)
    assert len(d.items) == 31 and d.usage["calls"] == 30
    assert job["usage"]["output_tokens"] == 300
    job["budget"] = 900
    with pytest.raises(workflow.Hold):
        tracker.before()


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b'{"choices":[{"message":{"content":""}}]}',
        b'{"choices":[{"message":{"content":"bad"}}]}',
    ],
)
def test_no_progress(monkeypatch, tmp_path, payload):
    path = tmp_path / "model.bin"
    cloud.save(path, cloud.Account(model="test", key="test"))
    attempts = []

    def respond(url, **kw):
        attempts.append(1)
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            content=payload,
        )

    monkeypatch.setattr(httpx, "post", respond)
    job = {
        "budget": 0,
        "usage": {
            "input_tokens": 0,
            "output_tokens": 0,
            "failed": 0,
            "calls": 0,
            "unreported": 0,
        },
    }
    with pytest.raises(ValueError, match="3 次没有进展"):
        cloud.propose(
            path, "画图", Design(), tracker=workflow.Meter(job, lambda msg: None)
        )
    assert len(attempts) == 3
    assert job["usage"]["failed"] == 3


def test_paper_space(tmp_path):
    d = detail(interpret("画一个长20m宽5m的拱桥"), "standard")
    assert len(d.items) > 100
    plan, stages = build_plan(d, "测试", "A", 1, tmp_path)
    assert sorted(plan["order"]) == list(range(len(d.items) + 5))
    assert plan["sheets"][0]["paper"] == "A3"
    assert len(plan["sheets"][0]["fields"]) == 13
    assert stages[-1]["kind"] == "save"
    new = interpret("把桥长增加到30米，桥宽改成8米", d)
    plan, _ = build_plan(new, "测试", "A", 2, tmp_path)
    assert new.params["length"] == 30000 and new.params["width"] == 8000
    assert "30000" in str(plan["sheets"])
    assert plan["sheets"][0]["paper"] == "A2"
    new.review += ["测试说明" * 26] * 10
    new.review += [str(i) + " 说明内容" * 30 for i in range(30)]
    assert len(build_plan(new, "测试", "A", 2, tmp_path)[0]["sheets"]) > 1


def test_recalibrate_dimensions(tmp_path):
    d = interpret("钢板长500宽300圆角R20安装孔直径20边距40中孔直径100")
    build_plan(d, "测试", "A", 1, tmp_path)
    original = d.dimensions[0].value
    scaled = service.scaled(d, 2)
    assert scaled.dimensions[0].value == original * 2


def test_pending_not_replayed(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(native, "connected", lambda: ["test"])

    def fail(pid, job):
        calls.append(job["kind"])
        raise native.Uncertain("状态未知")

    monkeypatch.setattr(native, "send", fail)
    with TestClient(
        service.app, headers={"authorization": "Bearer " + service.TOKEN}
    ) as c:
        pid = c.post("/api/v1/projects", json={"name": "测试"}).json()["project"]
        assert (
            c.post(
                "/api/v3/drawings/" + pid + "/settings", json={"folder": str(tmp_path)}
            ).status_code
            == 200
        )
        t = {
            "project": pid,
            "revision": 0,
            "operation": uuid.uuid4().hex,
            "text": "帮我画长20m宽5m的拱桥",
        }
        url = "/api/v3/tasks/" + t["operation"]

        def check():
            for i in range(150):
                if c.get(url).json()["state"] == "paused":
                    return
                time.sleep(0.05)
            pytest.fail("worker not paused")

        assert c.post("/api/v3/tasks", json=t).status_code == 200
        check()
        assert c.post("/api/v3/tasks", json=t).status_code == 200
        c.post(url + "/actions", json={"action": "resume"})
        check()
        assert calls == ["begin"]
        assert c.get("/api/v1/projects/" + pid).json()["revision"] == 0
        assert (
            c.post(url + "/actions", json={"action": "cancel"}).json()["state"]
            == "cancelled"
        )
