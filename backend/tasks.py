"""Durable previews with an explicit handoff to a single native writer."""

import asyncio
import json
import sqlite3
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from typing import Literal

from fastapi import APIRouter, HTTPException, WebSocket
from pydantic import Field

from cad.design import Design, Model
from cad.output import checks


class Session(Model):
    client: Literal["desktop", "autocad", "web"]
    document: str = Field(min_length=1, max_length=300)
    space: Literal["model"] = "model"
    unit: Literal["mm", "reference"] = "mm"


class Action(Model):
    session: str
    action: Literal["confirm", "cancel", "pause", "resume"]
    preview: str = ""


class Receipt(Model):
    session: str
    document: str
    operation: str
    revision: int
    handles: list[str] = Field(max_length=25200)
    dimensions: list[float] = Field(max_length=128)
    committed: bool = True


def install(app, Submission, db, sql, lock, present, propose, token):
    router = APIRouter(prefix="/api/v2")
    workers = ThreadPoolExecutor(max_workers=3)
    sql(
        "CREATE TABLE IF NOT EXISTS sessions2(id TEXT PRIMARY KEY,client TEXT,document TEXT,config TEXT)"
    )
    sql("""CREATE TABLE IF NOT EXISTS tasks2(id TEXT PRIMARY KEY,project TEXT,session TEXT,request TEXT,state TEXT,
          draft TEXT,preview TEXT,message TEXT,receipt TEXT)""")
    sql(
        "CREATE TABLE IF NOT EXISTS events2(seq INTEGER PRIMARY KEY AUTOINCREMENT,task TEXT,state TEXT,message TEXT,at REAL)"
    )
    sql(
        "UPDATE tasks2 SET state='interrupted',message='计算已中断，请用新操作号重新生成' WHERE state IN ('queued','planning','paused')"
    )

    def change(c, op, state, msg):
        c.execute("UPDATE tasks2 SET state=?,message=? WHERE id=?", (state, msg, op))
        c.execute(
            "INSERT INTO events2(task,state,message,at) VALUES(?,?,?,?)",
            (op, state, msg, time.time()),
        )

    def fetch(op):
        rows = sql(
            """SELECT t.session,t.request,t.state,t.draft,t.preview,t.message,t.receipt,s.client,s.document
            FROM tasks2 t JOIN sessions2 s ON t.session=s.id WHERE t.id=?""",
            op,
        )
        if not rows:
            raise HTTPException(404, "任务不存在")
        return rows[0]

    def conflict(message):
        raise HTTPException(409, message)

    def state_of(op):
        return sql("SELECT state FROM tasks2 WHERE id=?", op)[0][0]

    def checkpoint(op, message=None):
        while (state := state_of(op)) == "paused":
            time.sleep(0.2)
        if state == "cancelled":
            raise ValueError("已取消")
        if message:
            with lock, closing(sqlite3.connect(db)) as c, c:
                if state_of(op) == "planning":
                    change(c, op, "planning", message)
                    return
            checkpoint(op)

    def compute(t):
        op = t.operation
        try:
            with lock, closing(sqlite3.connect(db)) as c, c:
                if state_of(op) == "cancelled":
                    return
                if state_of(op) == "queued":
                    change(
                        c,
                        op,
                        "planning",
                        "正在提取图元" if t.mode == "import" else "正在生成几何与尺寸",
                    )
            checkpoint(op)
            old = Design.model_validate(present(t.project, t.revision)["design"])
            design = propose(t, old, lambda message=None: checkpoint(op, message))
            if not design.items and t.mode not in ("restore", "edit"):
                raise ValueError("没有生成有效图元")
            checks(design)
            while True:
                checkpoint(op)
                with lock, closing(sqlite3.connect(db)) as c, c:
                    if state_of(op) == "paused":
                        continue
                    if state_of(op) == "cancelled":
                        return
                    c.execute(
                        "UPDATE tasks2 SET draft=?,preview=? WHERE id=?",
                        (design.model_dump_json(), uuid.uuid4().hex, op),
                    )
                    change(
                        c,
                        op,
                        "preview",
                        f"已生成 {len(design.items)} 个图元、{len(design.dimensions)} 个标注",
                    )
                    return
        except Exception as e:
            with lock, closing(sqlite3.connect(db)) as c, c:
                if state_of(op) != "cancelled":
                    change(
                        c,
                        op,
                        "failed",
                        str(e)[:600]
                        if isinstance(e, ValueError)
                        else "生成中断，请核对输入和服务连接",
                    )

    @router.post("/sessions")
    def session(s: Session):
        sid = uuid.uuid4().hex
        sql(
            "INSERT INTO sessions2 VALUES(?,?,?,?)",
            sid,
            s.client,
            s.document,
            s.model_dump_json(),
        )
        return {"session": sid}

    @router.post("/tasks")
    def submit(t: Submission):
        if t.preview:
            raise ValueError("请使用任务操作确认预览")
        with lock:
            prev = sql("SELECT request FROM tasks2 WHERE id=?", t.operation)
            if prev:
                if prev[0][0] != t.model_dump_json():
                    conflict("操作号冲突")
                return {"id": t.operation}
            if not sql("SELECT 1 FROM sessions2 WHERE id=?", t.session):
                raise ValueError("会话不存在")
            if sql("SELECT 1 FROM versions WHERE op=?", t.operation):
                conflict("操作号已使用")
            if present(t.project)["revision"] != t.revision:
                conflict("版本过期")
            with closing(sqlite3.connect(db)) as c, c:
                c.execute(
                    "INSERT INTO tasks2 VALUES(?,?,?,?,'queued',NULL,NULL,'',NULL)",
                    (t.operation, t.project, t.session, t.model_dump_json()),
                )
                change(c, t.operation, "queued", "已接收")
            workers.submit(compute, t)
            return {"id": t.operation}

    @router.get("/tasks/{op}")
    def get(op: str):
        sid, req, state, draft, key, msg, receipt, client, doc = fetch(op)
        t = Submission.model_validate_json(req)
        row = dict(
            id=op,
            session=sid,
            document=doc,
            state=state,
            project=t.project,
            revision=t.revision + int(state == "done"),
            message=msg,
            preview=key,
            receipt=json.loads(receipt) if receipt else None,
        )
        if draft and state in ("preview", "writing", "done"):
            d = Design.model_validate_json(draft)
            row.update(design=d.model_dump(), check=checks(d))
        return row

    def save(c, t, draft, receipt=None):
        c.execute(
            "INSERT INTO versions VALUES(?,?,?,?,?)",
            (t.project, t.revision + 1, t.operation, draft, t.text or t.mode),
        )
        c.execute("UPDATE tasks2 SET receipt=? WHERE id=?", (receipt, t.operation))
        change(c, t.operation, "done", "已保存新版本")

    @router.post("/tasks/{op}/actions")
    def act(op: str, a: Action):
        with lock:
            sid, req, state, draft, key, msg, receipt, client, doc = fetch(op)
            t = Submission.model_validate_json(req)
            if sid != a.session:
                conflict("会话不匹配")
            with closing(sqlite3.connect(db)) as c, c:
                if a.action == "cancel" and state in (
                    "queued",
                    "planning",
                    "paused",
                    "preview",
                ):
                    change(c, op, "cancelled", "已取消，未提交")
                elif a.action == "pause" and state in ("queued", "planning"):
                    change(c, op, "paused", "已暂停，当前计算可能仍在结束")
                elif a.action == "resume" and state == "paused":
                    change(c, op, "planning", "继续计算")
                elif a.action == "confirm" and state == "preview" and key == a.preview:
                    if present(t.project)["revision"] != t.revision:
                        conflict("预览已过期")
                    if sql(
                        """SELECT 1 FROM tasks2 t JOIN sessions2 s ON t.session=s.id
                        WHERE state='writing' AND (t.project=? OR s.document=?)
                        UNION ALL SELECT 1 FROM native_jobs WHERE project=? AND state NOT IN ('done','cancelled')""",
                        t.project,
                        doc,
                        t.project,
                    ):
                        conflict("已有未核实的写入，请先检查图内标记")
                    if client == "autocad":
                        change(c, op, "writing", "等待原生回执，禁止自动重试")
                    else:
                        save(c, t, draft)
                else:
                    conflict("状态已变化，请重新核实")
            return get(op)

    @router.post("/tasks/{op}/receipts")
    def accept(op: str, r: Receipt):
        with lock:
            sid, req, state, draft, key, msg, receipt, client, doc = fetch(op)
            t = Submission.model_validate_json(req)
            if receipt and receipt == r.model_dump_json():
                return get(op)
            if state != "writing" or (sid, doc, op, t.revision) != (
                r.session,
                r.document,
                r.operation,
                r.revision,
            ):
                conflict("回执与待写任务不匹配")
            with closing(sqlite3.connect(db)) as c, c:
                if not r.committed:
                    if r.handles or r.dimensions:
                        conflict("回滚回执包含实体")
                    c.execute(
                        "UPDATE tasks2 SET receipt=? WHERE id=?",
                        (r.model_dump_json(), op),
                    )
                    change(c, op, "failed", "事务已回滚")
                else:
                    d = Design.model_validate_json(draft)
                    if (
                        len(set(r.handles)) != len(r.handles)
                        or len(r.handles) != len(d.items) + len(d.dimensions)
                        or len(d.dimensions) != len(r.dimensions)
                        or any(
                            abs(v - dim.value) > 0.001
                            for dim, v in zip(d.dimensions, r.dimensions)
                        )
                    ):
                        conflict("实测结果异常，请核实图内实体")
                    save(c, t, draft, r.model_dump_json())
            return get(op)

    @router.websocket("/events")
    async def stream(ws: WebSocket, after: int = 0):
        if ws.headers.get("authorization") != "Bearer " + token or ws.headers.get(
            "origin"
        ):
            await ws.close(code=1008)
            return
        await ws.accept()
        while True:
            rows = sql(
                "SELECT * FROM events2 WHERE seq>? ORDER BY seq LIMIT 100", after
            )
            for seq, op, state, msg, at in rows:
                await ws.send_json(
                    dict(seq=seq, task=op, state=state, message=msg, at=at)
                )
                after = seq
            await asyncio.sleep(0.35)

    app.include_router(router)
