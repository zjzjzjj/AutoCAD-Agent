"""Single-user loopback API. Immutable snapshots and version-bound previews."""

import asyncio
import hashlib
import json
import os
import secrets
import sqlite3
import sys
import threading
import uuid
from contextlib import closing
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from fastapi import APIRouter, FastAPI, HTTPException, Request, UploadFile, WebSocket
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend import cloud
from backend.tasks import install
from backend.workflow import install_v3
from cad.design import Design, Model, Shape, build, interpret
from cad.output import WORK, checks, export
from cad.program import rebuild
from recognition.faithful import comparison, read_faithful
from recognition.read import read

DATA = Path(os.environ.get("CAD_AGENT_DATA", str(WORK / "local")))
DATA.mkdir(parents=True, exist_ok=True)
TOKEN = os.environ.get("CAD_AGENT_TOKEN") or secrets.token_urlsafe(36)
DB = DATA / "projects.sqlite"
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
)
api = APIRouter(prefix="/api/v1")
lock = threading.RLock()
file_lock = threading.Lock()
jobs = {}
previews = {}


def uid():
    return uuid.uuid4().hex


def sql(q, *args):
    with closing(sqlite3.connect(DB)) as c, c:
        return c.execute(q, args).fetchall()


sql("CREATE TABLE IF NOT EXISTS project(id TEXT PRIMARY KEY,name TEXT,consent INTEGER)")
sql(
    "CREATE TABLE IF NOT EXISTS versions(id TEXT,rev INTEGER,op TEXT UNIQUE,design TEXT,description TEXT,PRIMARY KEY(id,rev))"
)
sql("CREATE TABLE IF NOT EXISTS files(id TEXT PRIMARY KEY,project TEXT,suffix TEXT)")
sql("CREATE TABLE IF NOT EXISTS receipts(op TEXT PRIMARY KEY,result TEXT)")


@app.middleware("http")
async def auth(req: Request, call_next):
    local = "http://127.0.0.1:18763"
    if req.headers.get("origin") and req.headers["origin"] != local:
        return JSONResponse({"detail": "来源无效"}, 401)
    if (
        req.method == "GET"
        and req.headers.get("host") == "127.0.0.1:18763"
        and req.url.path
        in ("/", "/studio.js", "/board.js", "/studio.css", "/session", "/redraw.js")
    ):
        headers = {
            "Cache-Control": "no-store",
            "X-Frame-Options": "DENY",
            "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'",
            "Cross-Origin-Resource-Policy": "same-origin",
        }
        if req.url.path == "/session":
            if req.headers.get("x-cad-client") != "web":
                return Response(status_code=403)
            return JSONResponse({"token": TOKEN}, headers=headers)
        name = "index.html" if req.url.path == "/" else req.url.path[1:]
        return FileResponse(
            Path(__file__).resolve().parents[1] / "apps" / "web" / name, headers=headers
        )
    if req.headers.get("origin"):
        if req.headers.get("host") != "127.0.0.1:18763":
            return Response(status_code=401)
    if not secrets.compare_digest(
        req.headers.get("authorization", ""), "Bearer " + TOKEN
    ):
        return JSONResponse({"detail": "本地凭证无效"}, 401)
    return await call_next(req)


@app.exception_handler(ValueError)
async def invalid(req, exc):
    return JSONResponse({"detail": str(exc)[:600]}, 422)


class Project(Model):
    name: str = Field("未命名", max_length=100)
    consent: bool = False


class Task(Model):
    reader: (
        Literal[
            "custom",
            "mimo-v2.6-flash",
            "mimo-v2.6-pro",
            "deepseek/deepseek-v4.1-flash-1214",
        ]
        | None
    ) = None
    mimo: (
        Literal["mimo-v2.6-flash", "mimo-v2.6-pro", "deepseek/deepseek-v4.1-flash-1214"]
        | None
    ) = None
    project: str
    revision: int
    operation: str = Field(default_factory=uid, min_length=1, max_length=100)
    text: str = Field("", max_length=8000)
    source: str = ""
    page: int = Field(1, ge=1)
    conversion: Literal["faithful", "engineering", "smart"] = "engineering"
    budget: Literal["quick", "standard", "deep"] = "standard"
    token_budget: int = Field(0, ge=0)
    mode: Literal[
        "text", "cloud", "vision", "edit", "parameters", "scale", "restore", "import"
    ] = "text"
    params: dict[str, float] = {}
    items: list[Shape] = Field(default_factory=list, max_length=25000)
    ratio: float = Field(1, gt=0, le=1e6)
    restore: int = 0
    preview: str = ""
    format: Literal["dxf", "pdf", "png", "dwg"] = "dxf"


def present(pid, rev=None):
    rows = sql(
        "SELECT rev,design,description FROM versions WHERE id=? AND (rev=? OR ? IS NULL) ORDER BY rev DESC LIMIT 1",
        pid,
        rev,
        rev,
    )
    if not rows:
        raise ValueError("找不到项目或版本")
    version, body, desc = rows[0]
    d = Design.model_validate_json(body)
    return dict(
        project=pid,
        revision=version,
        design=d.model_dump(),
        description=desc,
        check=checks(d),
    )


@api.post("/projects")
def create(p: Project):
    pid = uid()
    sql("INSERT INTO project VALUES(?,?,?)", pid, p.name, int(p.consent))
    sql(
        "INSERT INTO versions VALUES(?,?,?,?,?)",
        pid,
        0,
        uid(),
        Design().model_dump_json(),
        "新建",
    )
    return present(pid)


@api.get("/projects")
def projects():
    return [
        dict(project=p, name=n, consent=bool(c), revision=v)
        for p, n, c, v in sql(
            "SELECT project.id,name,consent,max(rev) FROM project JOIN versions ON project.id=versions.id GROUP BY project.id ORDER BY max(versions.rowid) DESC"
        )
    ]


@api.get("/projects/{pid}")
def get_project(pid: str):
    return present(pid)


@api.post("/projects/{pid}/consent")
def consent(pid: str, p: Project):
    sql("UPDATE project SET consent=? WHERE id=?", int(p.consent), pid)
    return {"consent": p.consent}


@api.get("/projects/{pid}/history")
def history(pid: str):
    return [
        dict(revision=r, description=t)
        for r, t in sql(
            "SELECT rev,description FROM versions WHERE id=? ORDER BY rev DESC", pid
        )
    ]


@api.post("/settings")
def configure(a: cloud.Account):
    cloud.save(DATA / "account.bin", a)
    sql("UPDATE project SET consent=0")
    return {"saved": True}


@api.get("/capabilities")
def capabilities():
    provider = ""
    vision_ready = False
    if (DATA / "account.bin").exists():
        try:
            cfg = cloud.load_account(DATA / "account.bin")
            provider = urlparse(cfg.url).hostname
            vision_ready = bool(cfg.vision.strip())
        except Exception:
            pass
    return dict(
        version="0.5",
        vision_ready=vision_ready,
        provider=provider,
        tokenplus_ready=(DATA / "tokenplus.bin").exists(),
        mimo_ready=bool(os.getenv("OPENAI_API_KEY", "").strip()),
        planning=[
            "line",
            "rect",
            "polyline",
            "polygon",
            "arc",
            "arc3",
            "text",
            "circle",
            "dim",
        ],
        levels=cloud.LEVELS,
        formats=["pdf", "dxf", "png", "dwg"],
        configured=(DATA / "account.bin").exists(),
        autocad=Path(r"C:\Program Files\Autodesk\AutoCAD 2026\acad.exe").exists(),
    )


@api.post("/imports")
def upload(project: str, file: UploadFile):
    present(project)
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in [".pdf", ".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"]:
        raise ValueError("仅支持 PDF 或图片")
    raw = file.file.read(32 * 1024**2 + 1)
    if len(raw) > 32 * 1024**2:
        raise ValueError("文件超过32 MB")
    key = uid()
    (DATA / (key + suffix)).write_bytes(raw)
    sql("INSERT INTO files VALUES(?,?,?)", key, project, suffix)
    return {"source": key}


def input_file(t):
    rows = sql("SELECT suffix FROM files WHERE id=? AND project=?", t.source, t.project)
    if not rows:
        raise ValueError("请先导入源文件")
    return DATA / (t.source + rows[0][0])


def image(t):
    return (
        DATA
        / f"{t.source}-{t.page}{'-smart' if t.conversion == 'smart' else '-trace' if t.conversion == 'faithful' else ''}.png"
    )


@api.get("/image/{source}/{page}")
def overlay(source: uuid.UUID, page: int, trace: bool = False, smart: bool = False):
    return FileResponse(
        DATA
        / f"{source.hex}-{page}{'-smart' if smart else '-trace' if trace else ''}.png"
    )


@api.get("/comparison/{project}/{revision}")
def compare_image(project: str, revision: int):
    d = Design.model_validate(present(project, revision)["design"])
    if not d.overlay or "|" not in d.source:
        raise ValueError("此版本没有底图")
    source, no = d.source.split("|")[-1].strip().split("/")
    t = Task(
        project=project,
        revision=revision,
        source=source,
        page=int(no),
        conversion="smart"
        if d.source.startswith("智能重绘")
        else "faithful"
        if d.source.startswith("原样复刻")
        else "engineering",
    )
    input_file(t)
    return Response(comparison(d, image(t)), media_type="image/png")


def scaled(old, ratio):
    if old.kind == "program":
        raise ValueError("设计图已使用毫米，请直接修改设计参数")
    for item in old.items:
        item.v = [
            v * ratio if item.kind == "line" or i < 3 else v
            for i, v in enumerate(item.v)
        ]
    for dimension in old.dimensions:
        dimension.v = [v * ratio for v in dimension.v]
        if dimension.vertex:
            dimension.vertex = tuple(v * ratio for v in dimension.vertex)
        dimension.height *= ratio
    old.params = {k: v * ratio if k != "count" else v for k, v in old.params.items()}
    old.overlay = [v * ratio for v in old.overlay]
    old.reference = True
    old.review = ["比例已调整，请确认几何与尺寸"]
    if old.kind != "general":
        old.stats = build(old.kind, old.params).stats
    return Design.model_validate(old.model_dump())


def propose(t, old, checkpoint=None):
    if t.mode == "restore":
        return Design.model_validate(present(t.project, t.restore)["design"])
    if t.mode == "import":
        with file_lock:
            if t.conversion == "smart":
                raise ValueError("智能重绘请使用原生任务接口")
            reader = read_faithful if t.conversion == "faithful" else read
            d = reader(input_file(t), t.page, image(t))
            d.source += f" | {t.source}/{t.page}"
            return d
    if t.mode == "scale":
        return scaled(old, t.ratio)
    if t.mode == "parameters":
        if old.kind == "program":
            return rebuild(
                old, {k: v for k, v in t.params.items() if old.params.get(k) != v}
            )
        if not old.items:
            raise ValueError("请先绘图或导入图纸")
        if old.kind == "general":
            old.review = ["用户已确认参考比例，线稿仍需复核"]
            old.reference = False
            return old
        d = build(old.kind, {**old.params, **t.params}, "用户确认")
        d.overlay = old.overlay
        axis = "outside" if old.kind == "flange" else "length"
        if old.reference and d.overlay and old.params.get(axis):
            d.overlay = [v * d.params[axis] / old.params[axis] for v in d.overlay]
        if "|" in old.source:
            d.source += " |" + old.source.split("|")[-1]
        return d
    if t.mode == "edit":
        return Design(
            items=t.items,
            source=old.source,
            review=old.review,
            reference=old.reference,
            overlay=old.overlay,
        )
    if t.mode in ("vision", "cloud"):
        if not sql("SELECT consent FROM project WHERE id=?", t.project)[0][0]:
            raise ValueError("项目尚未授权云端传输")
        if t.mode == "vision":
            input_file(t)
            if not image(t).exists():
                raise ValueError("请先执行本地识别")
        return cloud.propose(
            DATA / "account.bin",
            t.text,
            old,
            image(t) if t.mode == "vision" else None,
            t.budget,
            checkpoint,
            t.mimo,
        )
    d = interpret(t.text, old)
    if old.reference and old.kind == d.kind and old.kind not in ("rooms", "program"):
        d.reference = True
        d.review = old.review
        d.overlay = old.overlay
        d.source = old.source
    return d


@api.post("/designs/alternatives")
def alternatives(t: Task):
    """Vary the mounting pattern only. Use clearances as geometric comparisons."""
    saved = present(t.project)
    if saved["revision"] != t.revision:
        raise HTTPException(409, "版本已变化")
    d = Design.model_validate(saved["design"])
    p = d.params
    diameter = p.get("hole_diameter", 0)
    if d.reference or d.kind not in {"plate", "flange"} or not diameter:
        raise ValueError("请选择尺寸已确认且带有安装孔的板或法兰")
    import math

    from cad.design import LABELS

    key = "pitch" if d.kind == "flange" else "hole_edge_distance"
    options = []
    for factor in (1, 0.9, 1.1):
        value = p[key] if factor == 1 else round(p[key] * factor, 2)
        if any(row["value"] == value for row in options):
            continue
        try:
            candidate = build(d.kind, {**p, key: value}, "孔位比选")
        except ValueError:
            continue
        holes = [s.v for s in candidate.items if s.layer == "安装孔"]
        if d.kind == "plate":
            r = p.get("corner_radius", 0)
            gap = value if value >= r else r - math.sqrt(2) * (r - value)
        else:
            gap = (p["outside"] - value) / 2
        spacing = min(
            (math.dist(u[:2], v[:2]) for i, u in enumerate(holes) for v in holes[:i]),
            default=None,
        )
        label = f"{LABELS[key]} {value:g} mm · 至外缘净距 {gap - diameter / 2:.2f} mm"
        if spacing is not None:
            label += f" · 最小孔心距 {spacing:.2f} mm"
        options.append(dict(value=value, label=label))
    return dict(parameter=key, options=options)


@api.post("/designs")
@api.post("/drawings/preview")
def preview(t: Task):
    snap = present(t.project)
    if snap["revision"] != t.revision:
        raise HTTPException(409, "版本已变化")
    d = propose(t, Design.model_validate(snap["design"]))
    key = uid()
    with lock:
        if len(previews) >= 64:
            previews.pop(next(iter(previews)))
        previews[key] = (t.project, t.revision, d, t.text or t.mode)
    return dict(
        preview=key,
        project=t.project,
        revision=t.revision,
        design=d.model_dump(),
        check=checks(d),
    )


def run(t, action):
    stamp = hashlib.sha256((action + t.model_dump_json()).encode()).hexdigest()
    with lock:
        saved = sql("SELECT result FROM receipts WHERE op=?", t.operation)
        if saved:
            entry = json.loads(saved[0][0])
            if entry.get("request_id") != stamp:
                raise HTTPException(409, "操作编号冲突")
            return entry
        if t.operation in jobs:
            raise HTTPException(409, "请先核对之前的执行状态")
        snap = present(t.project)
        if snap["revision"] != t.revision:
            raise HTTPException(409, "基准版本过期，请重新加载")
        jobs[t.operation] = {
            "status": "running",
            "operation": t.operation,
            "action": action,
        }
    try:
        old = Design.model_validate(snap["design"])
        if action == "export":
            path = (
                DATA / "exports" / t.project / f"R{t.revision}-{uid()[:10]}.{t.format}"
            )
            with file_lock:
                dims = export(path, old)
            result = dict(
                path=str(path), dimensions=dims, project=t.project, revision=t.revision
            )
        else:
            if t.preview:
                pid, v, d, desc = previews.get(t.preview, (None, None, None, None))
                if (pid, v) != (t.project, t.revision):
                    raise HTTPException(409, "预览已失效")
            else:
                if action == "reconstruct":
                    t.mode = "import"
                d = propose(t, old)
                desc = t.text or t.mode
            with lock:
                if sql(
                    """SELECT 1 FROM tasks2 WHERE project=? AND state='writing'
                    UNION ALL SELECT 1 FROM native_jobs WHERE project=? AND state NOT IN ('done','cancelled')""",
                    t.project,
                    t.project,
                ):
                    raise HTTPException(409, "请先核实 AutoCAD 写入结果")
                if present(t.project)["revision"] != t.revision:
                    raise HTTPException(409, "项目已被修改")
                sql(
                    "INSERT INTO versions VALUES(?,?,?,?,?)",
                    t.project,
                    t.revision + 1,
                    t.operation,
                    d.model_dump_json(),
                    desc,
                )
                result = present(t.project)
        result["operation"] = t.operation
        result["request_id"] = stamp
        sql(
            "INSERT INTO receipts VALUES(?,?)",
            t.operation,
            json.dumps(result, ensure_ascii=False),
        )
        jobs[t.operation]["status"] = "done"
        return result
    except Exception:
        jobs[t.operation]["status"] = "failed"
        raise


@api.post("/drawings/{action}")
def draw(
    action: Literal["generate", "reconstruct", "apply", "verify", "export"], t: Task
):
    if action == "verify":
        return present(t.project)["check"]
    return run(t, action)


@api.get("/jobs/{operation}")
def job(operation: str):
    r = sql("SELECT result FROM receipts WHERE op=?", operation)
    return (
        {"status": "done", "result": json.loads(r[0][0])}
        if r
        else jobs.get(operation, {"status": "unknown"})
    )


@api.get("/download/{operation}")
def download(operation: uuid.UUID):
    result = job(operation.hex).get("result", {})
    if not result.get("path"):
        raise HTTPException(404, "未找到导出文件")
    path = Path(result["path"]).resolve()
    if not path.is_relative_to((DATA / "exports").resolve()) or not path.is_file():
        raise HTTPException(404, "文件已失效")
    return FileResponse(path, filename=path.name)


@api.websocket("/events")
async def events(ws: WebSocket):
    if ws.headers.get("authorization") != "Bearer " + TOKEN or ws.headers.get("origin"):
        await ws.close(code=1008)
        return
    await ws.accept()
    while True:
        await ws.send_json(list(jobs.values())[-10:])
        await asyncio.sleep(1)


app.include_router(api)


class Submission(Task):
    session: str
    conversion: Literal["faithful", "engineering"] = "faithful"


install(app, Submission, DB, sql, lock, present, propose, TOKEN)
install_v3(app, sys.modules[__name__])
if __name__ == "__main__":
    import uvicorn
    import win32crypt

    (DATA / "session.bin").write_bytes(
        win32crypt.CryptProtectData(TOKEN.encode(), None, None, None, None, 1)
    )
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=18763, access_log=False)
    )

    def watch():
        import time

        flag = Path(os.environ["CAD_AGENT_STOP"])
        while not flag.exists():
            time.sleep(0.4)
        flag.unlink(missing_ok=True)
        server.should_exit = True

    if "CAD_AGENT_STOP" in os.environ:
        threading.Thread(target=watch, daemon=True).start()
    server.run()
