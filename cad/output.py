"""Adapters for the pinned U-C4N backend and Puran's isolated plot checker."""

import asyncio
import os
import shutil
import subprocess
import sys
import tempfile
from math import isclose
from pathlib import Path

import ezdxf

from cad.design import bounds
from cad.program import guides, measure

ROOT = Path(__file__).resolve().parents[1]
WORK = Path(os.environ.get("CAD_AGENT_WORK", r"E:\codex work\CAD-Agent"))
os.environ.setdefault("ACADMCP_STATE_DIR", str(WORK / "state"))
os.environ.setdefault("CAD_PROGID", "AutoCAD.Application.25")
os.environ.setdefault("MPLCONFIGDIR", str(WORK / "mpl"))
sys.path.insert(0, str(ROOT / "upstream/u-c4n-autocad-mcp"))
from backends.ezdxf_backend import EzdxfBackend


def checks(d):
    issues = list(d.review)
    display = list(guides(d))
    seen = set()
    for s in d.items:
        v = tuple(round(c, 5) for c in s.v)
        if s.kind == "line":
            v = min(v, v[2:] + v[:2])
        key = (s.kind, v, s.text)
        if key in seen:
            issues.append("存在重复图元")
        seen.add(key)
    if not seen:
        issues.append("无图元")
    return dict(
        status="review" if issues or d.reference else "pass",
        issues=list(dict.fromkeys(issues)),
        entities=len(d.items),
        bounds=bounds(d.items + display),
        guides=[s.model_dump() for s in display],
        stats=measure(d) if d.kind == "program" else d.stats,
    )


def annotations(doc, d):
    m = doc.modelspace()
    p = d.params
    x, y, X, Y = bounds(d.items)
    size = max(X - x, Y - y, 1)
    a = size / 13
    doc.styles.get("Standard").dxf.font = "simhei.ttf"
    for dim in d.dimensions:
        from math import atan2, degrees

        u, v, U, V, c, e = dim.v
        h = dim.height
        if dim.type in ("diameter", "radius", "angle"):
            style = dict(
                override={"dimtxt": h, "dimasz": h * 0.65, "dimdec": 3, "dimzin": 8},
                dxfattribs={"layer": "标注"},
            )
            if dim.type == "angle":
                x0, y0 = dim.vertex
                p, q = (u, v), (U, V)
                if (u - x0) * (V - y0) < (v - y0) * (U - x0):
                    p, q = q, p
                result = m.add_angular_dim_3p((c, e), dim.vertex, p, q, **style)
            elif dim.type == "diameter":
                result = m.add_diameter_dim(
                    ((u + U) / 2, (v + V) / 2),
                    radius=dim.value / 2,
                    location=(c, e),
                    **style,
                )
            else:
                result = m.add_radius_dim(
                    (u, v), radius=dim.value, location=(c, e), **style
                )
            result.render()
            continue
        m.add_linear_dim(
            base=(c, e),
            p1=(u, v),
            p2=(U, V),
            angle={"x": 0, "y": 90}.get(dim.type, degrees(atan2(V - v, U - u))),
            override={
                "dimtxt": h,
                "dimasz": h * 0.65,
                "dimexo": h * 0.2,
                "dimexe": h * 0.4,
                "dimgap": h * 0.32,
                "dimdec": 3,
                "dimzin": 8,
                "dimtad": 1,
            },
            dxfattribs={"layer": "标注"},
        ).render()
    if d.kind in ("plate", "flange", "rooms"):
        attrs = {"layer": "标注"}
        ov = {
            "dimtxt": a * 0.24,
            "dimasz": a * 0.15,
            "dimexo": a * 0.08,
            "dimexe": a * 0.12,
            "dimgap": a * 0.08,
            "dimdec": 3,
            "dimzin": 8,
            "dimtad": 1,
        }

        def linear(a, b, base, angle=0):
            m.add_linear_dim(
                base=base, p1=a, p2=b, angle=angle, override=ov.copy(), dxfattribs=attrs
            ).render()

        linear((x, y), (X, y), (x, y - a))
        if d.kind != "flange":
            linear((x, y), (x, Y), (x - a, y), 90)
        if d.kind == "plate" and (b := p.get("hole_edge_distance")):
            linear((0, Y), (b, Y - b), (0, Y + a * 0.6))
        for layer, angle in (("安装孔", 36), ("中孔", 0)):
            hole = next(
                (s for s in d.items if s.layer == layer and s.kind == "circle"), None
            )
            if hole:
                cx, cy, r = hole.v
                m.add_diameter_dim(
                    center=(cx, cy),
                    radius=r,
                    angle=angle,
                    override=ov.copy(),
                    dxfattribs=attrs,
                ).render()
        if d.kind == "plate" and (r := p.get("corner_radius")):
            m.add_radius_dim(
                center=(X - r, Y - r),
                radius=r,
                angle=45,
                override=ov.copy(),
                dxfattribs=attrs,
            ).render()
        m.add_text(
            {"plate": "带孔板 · 毫米", "flange": "法兰 · 毫米", "rooms": "房间概念图"}[
                d.kind
            ],
            dxfattribs={"height": a * 0.31, "layer": "文字"},
        ).set_placement((x, Y + a * 1.35))
    if d.reference and d.kind != "program":
        m.add_text(
            "参考图 / 尺寸待核", dxfattribs={"height": a * 0.3, "layer": "待确认"}
        ).set_placement((x, y - a * 2))
    from ezdxf import zoom

    zoom.extents(m, factor=1.2)


def verify_geometry(d, entities):
    if len(entities) != len(d.items):
        raise ValueError(f"文件回读数量不一致 {len(entities)} / {len(d.items)}")
    for s, (kind, layer, values) in zip(d.items, entities):
        if (
            s.kind != kind
            or layer != s.layer
            or len(s.v) != len(values)
            or any(
                not isclose(a, b, abs_tol=0.0001, rel_tol=0)
                and not (
                    i >= 3 and kind == "arc" and abs((a - b + 180) % 360 - 180) < 0.0001
                )
                for i, (a, b) in enumerate(zip(s.v, values))
            )
        ):
            raise ValueError(f"回读几何不匹配 {s.kind} / {values}")


def read_dxf(path, d):
    doc = ezdxf.readfile(path)
    if doc.audit().errors:
        raise ValueError("DXF 审核失败")
    data = []
    for e in list(doc.modelspace())[: len(d.items)]:
        t = e.dxftype().lower()
        a = e.dxf
        if t == "line":
            v = [*tuple(a.start)[:2], *tuple(a.end)[:2]]
        elif t == "text":
            v = [*tuple(a.insert)[:2], a.height]
        else:
            v = [*tuple(a.center)[:2], a.radius]
            if t == "arc":
                v.extend((a.start_angle, a.end_angle))
        data.append((t, a.layer, v))
    verify_geometry(d, data)
    dims = list(doc.modelspace().query("DIMENSION"))
    if d.dimensions and (
        len(dims) != len(d.dimensions)
        or any(
            not isclose(abs(e.get_measurement()), dim.value, abs_tol=0.001, rel_tol=0)
            or e.dxf.text not in ("", "<>")
            for e, dim in zip(dims, d.dimensions)
        )
    ):
        raise ValueError("标注实测值与设计不一致")
    return len(dims)


async def write_dxf(path, d):
    b = EzdxfBackend()
    await b.connect()
    try:
        await b.drawing_new()
        doc = b._doc
        doc.units = 0 if d.reference and d.kind == "general" else 4
        for name, color in zip(
            (
                "轮廓",
                "安装孔",
                "中孔",
                "文字",
                "标注",
                "辅助",
                "草绘",
                "待确认",
                "墙体",
                "门窗",
            ),
            (7, 3, 4, 7, 2, 8, 6, 1, 7, 3),
        ):
            doc.layers.add(name, color=color)
        ops = {
            "line": b.entity_create_line,
            "circle": b.entity_create_circle,
            "arc": b.entity_create_arc,
        }
        for s in d.items:
            if s.layer not in doc.layers:
                doc.layers.add(
                    s.layer,
                    color={"拱轴": 3, "中心线": 4, "投影示意": 8, "图名": 5}.get(
                        s.layer, 7
                    ),
                )
            if s.kind == "text":
                x, y, h = s.v
                doc.modelspace().add_text(
                    s.text,
                    dxfattribs={"height": h, "layer": s.layer, "rotation": s.rotation},
                ).set_placement((x, y))
            else:
                await ops[s.kind](*s.v, layer=s.layer)
        annotations(doc, d)
        await b.drawing_save(str(path))
    finally:
        await b.disconnect()
    return read_dxf(path, d)


async def dwg(path, d, source):
    from math import degrees

    from backends.com_backend import ComBackend, _acad_doc

    b = ComBackend()
    await b.connect()
    try:

        def current(expected):
            doc = _acad_doc()
            if Path(doc.FullName) != expected:
                raise ValueError("当前图纸已切换，停止操作")
            return doc

        def reread():
            doc = current(path)
            rows = []
            for i in range(len(d.items)):
                e = doc.ModelSpace.Item(i)
                t = e.ObjectName[4:].lower()
                if t == "line":
                    v = [*e.StartPoint[:2], *e.EndPoint[:2]]
                elif t == "text":
                    v = [*e.InsertionPoint[:2], e.Height]
                else:
                    v = [*e.Center[:2], e.Radius]
                    if t == "arc":
                        v.extend((degrees(e.StartAngle), degrees(e.EndAngle)))
                rows.append((t, e.Layer, v))
            verify_geometry(d, rows)

        await b.drawing_open(str(source))
        await b._run(lambda: bool(current(source).Name))
        await b.drawing_export_dwg(str(path), "R2018")
        await b._run(lambda: bool(current(path).Name))
        await b.drawing_close(save=False)
        await b.drawing_open(str(path))
        await b._run(reread)
        await b.drawing_close(save=False)
    finally:
        await b.disconnect()


def render(path, d):
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen.canvas import Canvas

    from cad.design import LABELS

    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    display = d.items + list(guides(d))
    x, y, X, Y = bounds(display)
    w, h = X - x, Y - y
    k = min(72 / 25.4, 3500 / max(w, h, 1))
    W, H = max(w * k + 140, 580), max(h * k + 200, 400)
    c = Canvas(str(path), pagesize=(W, H))
    c.setTitle("CAD Agent | 2D")
    program = d.kind == "program"
    header = max(15, W / 93) if program else 15
    c.setFont("STSong-Light", header)
    c.drawString(
        35,
        H - header - 19,
        {
            "plate": "矩形钢板",
            "flange": "法兰端视图",
            "general": "通用图形",
            "program": d.program.get("title", "概念设计"),
            "rooms": "空间布局",
        }[d.kind]
        + (
            "   /   概念图     单位 mm"
            if program
            else "   /   参考图，尺寸待核"
            if d.reference
            else "   /   mm"
        ),
    )
    c.setFont("STSong-Light", header * 2 / 3)
    c.drawString(
        35,
        22,
        "     ".join(
            f"{d.program.get('labels', {}).get(key, LABELS.get(key, key))} {val:g}"
            + ("（假设）" if d.origins.get(key) == "设计假设" else "")
            for key, val in d.params.items()
        ),
    )
    c.translate((W - k * w) / 2 - k * x, (H - k * h) / 2 - k * y)
    c.scale(k, k)
    c.setLineWidth(1 / k)
    for s in display:
        a, b, r, *tail = s.v
        if d.kind == "program":
            color = {
                "拱轴": "#08786F",
                "辅助": "#738491",
                "投影示意": "#667988",
                "中心线": "#389B97",
                "标注": "#346AA3",
                "说明": "#855020",
            }.get(s.layer, "#142F41")
            c.setStrokeColor(color)
            c.setFillColor(color)
            c.setLineWidth({"拱轴": 5, "桥面": 4, "支承": 3}.get(s.layer, 1.7) / k)
        if s.kind == "circle":
            c.circle(a, b, r)
        elif s.kind == "line":
            c.line(*s.v)
        elif s.kind == "text":
            c.setFont("STSong-Light", r)
            c.saveState()
            c.translate(a, b)
            c.rotate(s.rotation)
            c.drawString(0, 0, s.text)
            c.restoreState()
        else:
            c.arc(a - r, b - r, a + r, b + r, tail[0], (tail[1] - tail[0]) % 360)
    if d.kind in ("plate", "rooms", "flange"):
        c.setLineWidth(0.5 / k)
        c.setFont("Helvetica", 11 / k)
        c.line(x, y - 32 / k, X, y - 32 / k)
        for u in (x, X):
            c.line(u, y - 39 / k, u, y - 8 / k)
        c.drawCentredString((x + X) / 2, y - 28 / k, f"{w:g}")
        if d.kind != "flange":
            c.line(x - 36 / k, y, x - 36 / k, Y)
            for v in (y, Y):
                c.line(x - 42 / k, v, x - 8 / k, v)
            c.drawCentredString(x - 36 / k, Y + 6 / k, f"{h:g}")
    c.showPage()
    c.save()
    checker = WORK / "puran/Scripts/python.exe"
    result = subprocess.run(
        [
            checker,
            "-c",
            "from autocad_mcp.revision import pdf_draw_operators;import sys,pathlib;sys.exit(pdf_draw_operators(pathlib.Path(sys.argv[1]).read_bytes())<1)",
            path,
        ],
        capture_output=True,
        timeout=45,
        creationflags=0x08000000,
    )
    if result.returncode:
        raise ValueError("Puran PDF 绘制检查失败")
    import pypdfium2 as pdf

    with pdf.PdfDocument(path) as f:
        im = f[0].render(scale=min(2, 2400 / max(W, H))).to_pil().convert("RGB")
        if im.convert("L").getextrema()[0] > 245:
            raise ValueError("PDF 页面空白")
        return im


def core_dwg(path, source, design, expected_dims):
    """Two new, noninteractive AutoCAD sessions. Scripts contain only fixed commands."""
    exe = Path(r"C:\Program Files\Autodesk\AutoCAD 2026\accoreconsole.exe")
    if not exe.is_file():
        raise ValueError("未找到 AutoCAD 2026 Core Console，可先导出 DXF")
    with tempfile.TemporaryDirectory(dir=WORK, prefix="dwg-") as directory:
        folder = Path(directory)

        def convert(start, end, commands):
            script = folder / "convert.scr"
            script.write_text(commands + "_.QUIT\n_Y\n", encoding="ascii")
            try:
                result = subprocess.run(
                    [exe, "/i", start, "/s", script],
                    cwd=folder,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    creationflags=0x08000000,
                    timeout=100,
                )
            except subprocess.TimeoutExpired:
                raise ValueError("AutoCAD 独立出图超时，本次结果未交付") from None
            if result.returncode or not end.is_file():
                raise ValueError(
                    f"AutoCAD 未生成 {end.suffix}，请核对安装和授权（{result.returncode}）"
                )

        start = folder / "input.dxf"
        result = folder / "input.dwg"
        check = folder / "check.dwg"
        back = folder / "check.dxf"
        shutil.copyfile(source, start)
        convert(start, result, "_.SAVEAS\n_2018\n\n")
        with result.open("rb") as f:
            if f.read(6) != b"AC1032":
                raise ValueError("DWG 格式异常")
        shutil.copyfile(result, check)
        convert(check, back, "_.DXFOUT\n\n16\n")
        if read_dxf(back, design) != expected_dims:
            raise ValueError("DWG 尺寸标注回读不一致")
        with result.open("rb") as src, path.open("xb") as dst:
            shutil.copyfileobj(src, dst)


def export(path, d):
    if not d.items:
        raise ValueError("空图不能导出")
    if path.exists():
        raise ValueError("目标文件已存在")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=WORK, prefix="draw-") as folder:
        target = Path(folder) / ("drawing" + path.suffix)
        result = _generate(target, d)
        with target.open("rb") as src, path.open("xb") as dst:
            try:
                shutil.copyfileobj(src, dst)
                dst.flush()
            except OSError:
                dst.close()
                path.unlink(missing_ok=True)
                raise
        return result


def _generate(path, d):
    if path.suffix in (".dxf", ".dwg"):
        temp = path.with_suffix(".working.dxf")
        dims = asyncio.run(write_dxf(temp, d))
        if path.suffix == ".dwg":
            tmp = path.with_suffix(".working.dwg")
            if os.environ.get("CAD_AGENT_DWG_ENGINE") == "com":
                asyncio.run(dwg(tmp, d, temp))
            else:
                core_dwg(tmp, temp, d, dims)
            temp = tmp
        temp.rename(path)
        return dims
    tmp = path.with_suffix(".working.pdf")
    im = render(tmp, d)
    if path.suffix == ".png":
        tmp = path.with_suffix(".working.png")
        im.save(tmp)
    tmp.rename(path)
