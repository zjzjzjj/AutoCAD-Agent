"""Build paper-space instructions in mm, independent of the user's drawing scale."""

import textwrap
from datetime import date
from pathlib import Path

from cad.design import LABELS, Dimension, bounds
from cad.intent import validate
from cad.program import NOTICE, compile_program, guides


def detail(d, level):
    """Parametric railing, section and arch band for the local single span concept."""
    if level == "quick" or not d.program or d.program["title"] != "圆弧拱桥":
        return d
    steps = d.program["steps"].copy()
    if (
        not {"length", "width", "rise", "deck", "inset"} <= d.params.keys()
        or not {"a", "c", "R"} <= d.program.get("let", {}).keys()
        or not {"立面", "平面", "横断面"} <= d.program.get("views", {}).keys()
        or any(s.get("layer") == "栏杆" for s in steps)
    ):
        return d

    def add(view, layer, op, v, n=1):
        steps.append(
            {
                "view": view,
                "layer": layer,
                "op": op,
                "v": v,
                "repeat": n,
                "id": "component" + str(len(steps)),
            }
        )

    add(
        "立面",
        "拱圈",
        "arc3",
        ["inset", "-a", "length/2", "rise-a", "length-inset", "-a"],
    )
    add("立面", "拱圈", "line", ["inset+i*c", 0, "inset+i*c", "-a"], 2)
    add("立面", "桥面", "line", [0, "deck-a", "length", "deck-a"])
    add("立面", "桥面", "line", ["i*length", "deck-a", "i*length", "deck"], 2)
    add("横断面", "桥面", "polyline", [0, 0, 0, "-a", "width", "-a", "width", 0])
    n = "max(2,round(length/1600)+1)"
    x = "a+i*(length-2*a)/(" + n + "-1)"
    add("立面", "栏杆", "line", [x, "deck", x, "deck+900"], n)
    add(
        "立面", "栏杆", "line", ["a", "deck+(i+1)*450", "length-a", "deck+(i+1)*450"], 2
    )
    add(
        "平面",
        "栏杆",
        "line",
        ["a", "a+i*(width-2*a)", "length-a", "a+i*(width-2*a)"],
        2,
    )
    for y in ("a", "width-a"):
        add("平面", "栏杆", "circle", [x, y, "a/4"], n)
    add("横断面", "栏杆", "line", ["a+i*(width-2*a)", 0, "a+i*(width-2*a)", 900], 2)
    for y in (450, 900):
        add("横断面", "栏杆", "circle", ["a+i*(width-2*a)", y, 25], 2)
    if level == "deep":
        add(
            "立面",
            "构造细节",
            "line",
            [
                "inset+c*(i+1)/8",
                "rise-R+sqrt(R*R-c*c*((i-3)/8)*((i-3)/8))",
                "inset+c*(i+1)/8",
                "rise-a-R+sqrt(R*R-c*c*((i-3)/8)*((i-3)/8))",
            ],
            7,
        )
        add("横断面", "标注", "dim", ["a", 0, "a", 900, "-3*a", 0, "a"])
    raw = {
        **d.program,
        "steps": steps,
        "assumptions": d.program["assumptions"]
        + ["栏杆高 900 mm，拱圈与桥面厚度按总长的 1/80 示意，均待核定。"],
    }
    return validate(compile_program(raw, d.origins, d.source))


def annotate(d):
    if d.dimensions or d.kind not in ("plate", "flange", "rooms"):
        return
    x, y, X, Y = bounds(d.items)
    a = max(X - x, Y - y) / 40

    def add(v):
        d.dimensions.append(Dimension(view="主图", v=v, height=a * 0.67))

    add([x, y, X, y, x, y - 3 * a])
    if d.kind != "flange":
        add([x, y, x, Y, x - 3 * a, y])
    if d.params.get("hole_edge_distance"):
        b = d.params["hole_edge_distance"]
        add([x, Y, x + b, Y, x, Y + 2 * a])


def describe(d, uncalibrated):
    title = d.program.get("title") or {
        "plate": "带孔板",
        "flange": "法兰端视图",
        "rooms": "房间平面布置图",
    }.get(d.kind, "图纸复刻" if d.overlay else "通用工程图")
    if title == "圆弧拱桥":
        title += "总体布置图"
    layers = list(
        dict.fromkeys(
            s.layer
            for s in d.items
            if s.kind != "text" and s.layer not in ("辅助", "中心线")
        )
    )
    names = {**LABELS, **d.program.get("labels", {})}
    notes = [
        "01   设计概要",
        title
        + "。"
        + ("参照输入图纸重建，须与原件复核。" if d.overlay else "本图为方案示意。"),
        "02   主要尺寸及来源",
    ]
    if uncalibrated:
        notes.append("比例未校准，坐标为参考值，禁止按图量取实际尺寸。")
    elif not d.params:
        x, y, X, Y = bounds(d.items)
        notes.append(f"几何范围 {X - x:g} × {Y - y:g} mm（图元实测）")
    for k, v in d.params.items():
        src = d.origins.get(k, "待核定")
        label = names.get(k, k)
        unit = (
            "°"
            if "angle" in k.lower() or label.endswith(("倾角", "角度", "夹角"))
            else ""
            if k in ("count", "sides") or label.endswith(("数量", "个数"))
            else " mm"
        )
        notes.append(f"{label}  {v:g}{unit}  /  {src}")
    notes += [
        "03   构造及图示",
        "图示内容包括" + "、".join(layers[:9]) + "。",
        "04   设计假设与待确认项",
    ]
    notes += list(dict.fromkeys(m for m in d.review if m and m != NOTICE))
    notes.append("材料、构件连接及使用条件需另行核定。")
    notes.append(NOTICE + "。")
    return title, notes


def sheet_plan(d, project, code, rev, out, keep=False, company=""):
    uncalibrated = (
        d.reference and bool(d.overlay) and not any("比例已调整" in m for m in d.review)
    )
    title, notes = describe(d, uncalibrated)
    b = bounds(d.items + list(guides(d)))
    x, y, X, Y = b
    dx, dy = max(1, X - x), max(1, Y - y)

    def make(w, h):
        width = w - (36 if keep else 164)
        height = h - (36 if keep else 92)
        ratio = max(dx / width, dy / height)
        scale = next(
            (
                m * 10**k
                for k in range(-2, 10)
                for m in (1, 1.25, 1.5, 2, 2.5, 3, 4, 5, 6, 7.5, 8)
                if m * 10**k >= ratio
            ),
            1e10,
        )
        return width, height, scale

    w, h = 420, 297
    width, height, scale = make(w, h)
    if d.dimensions and min(dim.height for dim in d.dimensions) / scale < 1.9:
        w, h = 594, 420
        width, height, scale = make(w, h)
    lines = [line for note in notes for line in textwrap.wrap(note, 23)]
    size = int((h - 96) / 6.3)
    pages = (
        [lines[i : i + size] for i in range(0, len(lines), size)] if not keep else [[]]
    )
    sheets = []
    for index, rows in enumerate(pages, 1):
        name = f"{index:02d}-" + ("总体图" if index == 1 else "说明续页")
        page = {
            "name": name,
            "paper": "A3" if w == 420 else "A2",
            "w": w,
            "h": h,
            "lines": [],
            "texts": [],
            "fields": [],
            "ports": [],
            "pdf": str(Path(out) / f"{name}.pdf"),
        }
        sheets.append(page)

        def line(x1, y1, x2, y2, frame=0):
            page["lines"].append([x1, y1, x2, y2, frame])

        def text(a, b, s, sz=3.2, width=108, limit=7):
            page["texts"].append(
                {"x": a, "y": b, "width": width, "height": sz, "max": limit, "text": s}
            )

        if index == 1:
            page["ports"].append(
                [
                    w / 2 if keep else 24 + width / 2,
                    h / 2 if keep else 64 + height / 2,
                    width + 6,
                    height + 6,
                    (x + X) / 2,
                    (y + Y) / 2,
                    1 / scale,
                ]
            )
        if keep:
            if uncalibrated:
                text(16, 10, "参考图 · 比例未校准", 3.2)
            continue
        for a, bx, c, dy1 in [(15, 9, w - 9, h - 9), (18, 12, w - 12, h - 12)]:
            for pts in (
                (a, bx, c, bx),
                (c, bx, c, dy1),
                (c, dy1, a, dy1),
                (a, dy1, a, bx),
            ):
                line(*pts, int(a == 18))
        line(18, 55, w - 12, 55)
        note_x = w - 129 if index == 1 else 28
        if index == 1:
            line(note_x - 6, 55, note_x - 6, h - 12)
        text(note_x, h - 21, "设计说明" + ("（续）" if index > 1 else ""), 5, 105, 10)
        line(note_x, h - 31, w - 20, h - 31)
        for i, s in enumerate(rows):
            text(note_x, h - 36 - i * 6.3, s, 3.3 if s[:2].isdigit() else 3.0, 112)
        text(25, 46, title[:30], 5.2, w - 229, 17)
        text(
            25,
            26,
            "概念设计   /   "
            + ("参考图，比例未校准" if uncalibrated else "未进行结构计算，不供施工"),
            3.3,
            163,
        )
        x0 = w - 211
        line(x0, 12, x0, 55)
        for j in range(1, 4):
            line(x0, 12 + j * 10.75, w - 12, 12 + j * 10.75)
        ratio = (
            "待校准"
            if uncalibrated
            else (f"1:{scale:g}" if scale >= 1 else f"{1 / scale:g}:1")
        )
        fields = [
            [
                ("项目", "PROJECT", project, 115),
                ("图号", "NUMBER", code + f"-{index:02d}", 84),
            ],
            [
                ("图名", "TITLE", title, 115),
                ("图幅", "PAPER", page["paper"], 40),
                ("比例", "SCALE", ratio, 44),
            ],
            [
                ("单位", "COMPANY", company, 80),
                ("日期", "DATE", date.today().isoformat(), 55),
                ("版本", "REV", f"R{rev:03d}", 32),
                ("页", "PAGE", f"{index}/{len(pages)}", 32),
            ],
            [
                ("设计", "DESIGN", "", 50),
                ("校核", "CHECK", "", 50),
                ("审核", "REVIEW", "", 50),
                ("尺寸", "UNIT", "待核" if uncalibrated else "mm", 49),
            ],
        ]
        for j, group in enumerate(fields):
            left = x0
            bottom = 12 + (3 - j) * 10.75
            for label, tag, val, length in group:
                if left > x0:
                    line(left, bottom, left, bottom + 10.75)
                line(left + 13, bottom, left + 13, bottom + 10.75)
                text(left + 2, bottom + 7, label, 3, 10)
                page["fields"].append(
                    {
                        "tag": tag,
                        "value": val or "—",
                        "x": left + 15,
                        "y": bottom + 3.7,
                        "width": length - 17,
                    }
                )
                left += length
    return sheets, b, uncalibrated


def build_plan(d, project, pid, rev, out, keep=False, company=""):
    annotate(d)
    sheets, b, uncalibrated = sheet_plan(
        d, project, pid[:8].upper(), rev, out, keep, company
    )
    entries = [s.model_dump() for s in [*d.items, *d.dimensions]]
    if d.source.startswith("智能重绘"):
        merged = []
        for i, item in enumerate(entries):
            if "kind" not in item:
                merged.append(dict(item, weight=18))
            elif item["uid"].startswith("loop-"):
                if not merged or merged[-1].get("uid") != item["uid"]:
                    merged.append(dict(item, kind="polyline", v=[], weight=50))
                merged[-1]["v"].extend(item["v"][:2])
            else:
                merged.append(
                    dict(item, weight=18 if item["layer"] in ("中心线", "说明") else 50)
                )
        entries = merged
    groups = {}
    for i, item in enumerate(entries):
        label = "尺寸标注" if "kind" not in item else item.get("view") or "主体图形"
        if d.overlay and "kind" in item:
            label = item.get("layer") or label
        if item.get("kind") == "text":
            label = "图名与文字"
        groups.setdefault(label, []).append(i)
    stages = [{"kind": "begin", "label": "创建原生文档"}]
    order = []
    for group, indices in groups.items():
        for start in range(0, len(indices), 600):
            batch = indices[start : start + 600]
            stages.append({"kind": "draw", "label": "绘制" + group, "indices": batch})
            order.extend(batch)
    for i, page in enumerate(sheets):
        stages.append(
            {"kind": "sheet", "sheet": i, "label": "布局与说明 · " + page["name"]}
        )
    stages.append({"kind": "save", "label": "打印、保存 DWG 并回读"})
    return {
        "entries": entries,
        "bounds": b,
        "sheets": sheets,
        "order": order,
        "uncalibrated": uncalibrated,
        "last": len(stages) - 1,
    }, stages
