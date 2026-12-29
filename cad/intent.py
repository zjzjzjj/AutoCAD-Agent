"""Offline composition of profiles, projections, supports and polar patterns."""

import math
import re

from cad.design import bounds
from cad.program import compile_program, measure, rebuild

UNITS = {"米": 1000, "m": 1000, "cm": 10, "厘米": 10}
NUM = r"(\d+(?:\.\d+)?)(毫米|厘米|mm|cm|米|m)?"
KEYS = dict(
    wheelbase="轴距",
    wheel_diameter="车轮外径|车轮直径|轮径",
    length="总长|长度?|桥长",
    width="总宽|宽度?|桥宽",
    rise="矢高|拱高|拱顶(?:高度)?",
    inset="拱脚内缩|端距",
    deck="桥面高度|桥面标高|水平线高度",
    radius="外接圆半径|半径",
    diameter="直径|外径",
    count="数量|个数|边数|孔数",
    pitch="分布圆直径|分度圆直径|节圆直径",
    hole="孔径|孔直径",
)
LABELS = dict(
    length="总长",
    width="总宽",
    rise="矢高",
    inset="拱脚内缩",
    deck="桥面标高",
    diameter="直径",
    count="数量",
    pitch="分布圆直径",
    hole="孔径",
)
CHANGE = r"(增加到|增加至|减少到|减少至|提高|抬高|增加|加长|加宽|降低|减少|缩短|缩小|改成|修改为|调整为|改为|设为|为|是|=|:|：|到|至)?"


def clean(text):
    return re.sub(r"\s+", "", text.lower()).replace("毫米", "mm")


def extract(s, keys, old=None):
    found = {}

    def add(key, value, unit, action=None):
        v = float(value) * UNITS.get(unit, 1)
        if action in (
            "提高",
            "抬高",
            "增加",
            "加长",
            "加宽",
            "降低",
            "减少",
            "缩短",
            "缩小",
        ):
            if not old or key not in old.params:
                raise ValueError("请先指定修改前的尺寸")
            v = old.params[key] + (
                -v if action in ("降低", "减少", "缩短", "缩小") else v
            )
        if key in found and abs(found[key] - v) > 0.001:
            raise ValueError(f"{key} 存在冲突，请确认")
        found[key] = v

    patterns = {}
    for k in keys:
        label = old.program.get("labels", {}).get(k, "") if old else ""
        names = [re.escape(k.lower()), KEYS.get(k, ""), re.escape(label.lower())]
        patterns[k] = "|".join(filter(None, names))
    parts = "|".join(f"(?P<k{i}>{name})" for i, name in enumerate(patterns.values()))
    if parts:
        for m in re.finditer("(?:" + parts + ")" + CHANGE + NUM, s):
            key = list(patterns)[next(i for i in range(len(patterns)) if m[f"k{i}"])]
            action, value, unit = m.groups()[-3:]
            add(key, value, unit, action)
    pair = re.search(NUM + "[x×*]" + NUM, s)
    if pair and {"length", "width"} <= set(keys):
        a, u, b, v = pair.groups()
        add("length", a, u or v)
        add("width", b, v or u)
    return found


def validate(d):
    """Check actual geometry of longitudinal and transverse projections."""
    if d.kind != "program":
        return d
    rows = {s.uid.split(":")[0]: s for s in d.items}
    if d.source == "分步设计 · 自行车":
        from cad.cycle import check_cycle

        check_cycle(d, rows)
    if d.source == "本地几何设计":
        p = d.params
        if min(p.values(), default=0) <= 0:
            raise ValueError("绘图参数须为正数")
        if "sides" in p and not 3 <= p["sides"] <= 360:
            raise ValueError("边数应为 3 至 360")
        limit = p.get("diameter", min(p.get("length", 1e8), p.get("width", 1e8)))
        if "sides" in p:
            limit *= math.cos(math.pi / p["sides"])
        if p.get("inner", 0) >= limit:
            raise ValueError("内孔超出轮廓")
        if "hole" in p:
            if p["pitch"] + p["hole"] >= limit or p["pitch"] - p["hole"] <= p.get(
                "inner", 0
            ):
                raise ValueError("孔阵列超出边界或与内孔相交")
            if (
                p["count"] > 1
                and p["pitch"] * math.sin(math.pi / p["count"]) <= p["hole"]
            ):
                raise ValueError("阵列孔过密，发生重叠或相切")
    if {"axis", "deckTop", "outline", "cross"} <= rows.keys():
        p = d.params
        x, y, X, Y = rows["deckTop"].v
        a, b, r, t, u = rows["axis"].v
        pts = [
            (a + r * math.cos(math.radians(q)), b + r * math.sin(math.radians(q)))
            for q in (u, t)
        ]
        x0, y0, x1, y1 = bounds([s for s in d.items if s.uid.startswith("outline:")])
        # Check expanded instances, including repeats driven by expressions.
        arrays = {s.uid.split(":")[0] for s in d.items if ":1:" in s.uid}
        for shape in d.items:
            key = shape.uid.split(":")[0]
            if key not in arrays or shape.layer in {
                "中心线",
                "辅助",
                "断面索引",
                "支承",
            }:
                continue
            if shape.view not in {"立面", "平面", "横断面"}:
                continue
            left, right = rows["cross"].v[::2] if shape.view == "横断面" else (x0, x1)
            xmin, ymin, xmax, ymax = bounds([shape])
            if (
                xmin < left - 0.001
                or xmax > right + 0.001
                or (shape.view == "平面" and (ymin < y0 - 0.001 or ymax > y1 + 0.001))
            ):
                raise ValueError(
                    f"{shape.view} {key} 阵列超出桥面范围。repeat=N 时 i 从 0 到 N-1，"
                    "沿桥长等距分布可用 a+i*(length-2*a)/(N-1)，请同步检查其他视图。"
                )
        if (
            not 0 < p["inset"] < p["length"] / 2
            or not 0 < p["rise"] < (X - x) / 2 - p["inset"]
            or max(
                abs(x0 - x),
                abs(x1 - X),
                abs(y - Y),
                abs(a - (x + X) / 2),
                abs(pts[0][0] - x - p["inset"]),
                abs(pts[1][0] - X + p["inset"]),
                abs(pts[0][1]),
                abs(pts[1][1]),
                abs(b + r - p["rise"]),
            )
            > 0.001
        ):
            raise ValueError("拱脚、跨中或投影不一致，请检查矢高和拱脚内缩")
        if b + r >= y - 0.001:
            raise ValueError(
                f"拱顶 {b + r:g} mm 与锁定桥面 {y:g} mm 冲突，请降低矢高或明确调整桥面标高"
            )
    d.stats = measure(d)
    return d


def compose(text, old=None):
    s = clean(text)
    if not s:
        raise ValueError("请输入设计需求")
    if re.search(r"[-−]\d", s):
        raise ValueError("尺寸不能为负")
    if (
        old
        and old.kind == "program"
        and re.search(
            "改|调|设为|增加|抬高|提高|降低|减少|缩小|缩短|保持|加宽|加长|=", s
        )
        and not re.search("新建|重新绘|生成|帮我画|画一个|绘制|设计一", s)
    ):
        changes = extract(s, old.params, old)
        if changes:
            for key in changes:
                if (
                    re.search(
                        "(?:保持)?(?:"
                        + KEYS.get(key, re.escape(key))
                        + ")(?:保持)?不变",
                        s,
                    )
                    and old.params[key] != changes[key]
                ):
                    raise ValueError("同时要求保留和改变同一尺寸，请确认")
            return rebuild(old, changes)
    curve = bool(re.search("拱桥|拱形桥|拱门|弧形顶棚|拱形顶棚|拱廊|拱形通道", s))
    platform = bool(
        re.search(
            "拱桥|拱形桥|平桥|平板桥|直桥|平台|栈桥|人行桥|天桥|步行桥|通道|顶棚|拱廊",
            s,
        )
    )
    if curve or platform:
        if re.search(
            "净跨|跨径|双跨|多跨|斜拉|悬索|[二三四五六七八九2-9]跨|配筋|施工图|承载|荷载",
            s,
        ):
            raise ValueError(
                "本地仅支持单跨概念投影。请明确总长、总宽或使用开放式设计。结构计算需另行复核。"
            )
        fields = ["length", "width", "deck"] + (["rise", "inset"] if curve else [])
        p = extract(s, fields)
        if not platform and "width" in p and "length" not in p:
            p["length"] = p.pop("width")
        if not p.get("length") or platform and not p.get("width"):
            raise ValueError("请给出总长、总宽和单位")
        stated = dict.fromkeys(p, "用户输入")
        p.setdefault("deck", p["length"] * 0.22)
        if curve:
            p.setdefault("inset", p["length"] * 0.06)
            p.setdefault("rise", p["length"] * 0.12)
        if min(p.values()) <= 0:
            raise ValueError("长度、宽度及示意高度须为正")
        views = {"立面": [0, 0]}
        let = {"a": "length/80"}
        steps = []
        measures = {"length": {"deckTop": "length"}}

        def draw(op, v, layer="轮廓", key="", text="", repeat=1):
            steps.append(
                dict(
                    op=op, v=v, layer=layer, id=key, text=text, view=view, repeat=repeat
                )
            )

        def caption(label, x, y):
            draw("text", [x, y, "1.35*a"], "图名", text=label)

        view = "立面"
        caption("01   立面图", 0, "deck+9*a")
        draw(
            "line",
            [0, "deck", "length", "deck"],
            "桥面" if "桥" in s else "基准线",
            "deckTop",
        )
        draw("dim", [0, "deck", "length", "deck", 0, "deck+4*a", "a"])
        notes = ["单跨、水平投影。支承仅示意，材料、截面、荷载与基础未知。"]
        if curve:
            notes += ["圆弧拱轴左右对称。拱脚按端部内缩定位，净跨及计算跨径未定。"]
            let.update(c="length-2*inset", R="c*c/(8*rise)+rise/2")
            draw(
                "arc3",
                ["inset", 0, "length/2", "rise", "length-inset", 0],
                "拱轴",
                "axis",
            )
            measures["rise"] = {"axis": "dy"}
            draw("dim", ["length/2", 0, "length/2", "rise", "length/2", 0, "a"])
            draw("line", ["inset", 0, "length-inset", 0], "辅助")
            draw(
                "line",
                [
                    "inset+c*(i+1)/8",
                    "rise-R+sqrt(R*R-c*c*((i-3)/8)*((i-3)/8))",
                    "inset+c*(i+1)/8",
                    "deck",
                ],
                "投影示意",
                "posts",
                repeat=7,
            )
        else:
            let.update(inset="length*.06", c="length-2*inset")
        let.update(k="inset")
        draw(
            "polyline",
            ["k+i*c", 0, "k+i*c-1.5*a", "-2*a", "k+i*c+1.5*a", "-2*a", "k+i*c", 0],
            "支承",
            "supports",
            repeat=2,
        )
        draw("line", ["k+i*c-2*a", "-2*a", "k+i*c+2*a", "-2*a"], "支承", repeat=2)
        draw("line", ["k+i*c", 0, "k+i*c", "deck"], "支承", repeat=2)
        if platform:
            views.update(
                {"平面": [0, "-width-16*a"], "横断面": ["length+16*a", "deck"]}
            )
            view = "平面"
            caption("02   平面图", 0, "width+7*a")
            draw(
                "rect",
                [0, 0, "length", "width"],
                "桥面" if "桥" in s else "轮廓",
                "outline",
            )
            draw(
                "line",
                ["(i*4-1)*a", "width/2", "(i*4+2)*a", "width/2"],
                "中心线",
                repeat=21,
            )
            draw("line", ["k+i*c", "-a", "k+i*c", "width+a"], "辅助", repeat=2)
            draw(
                "line", ["length/2", "-2*a", "length/2", "width+2*a"], "断面索引", "cut"
            )
            draw("text", ["length/2+a", "width+2*a", "1.3*a"], "断面索引", text="A")
            draw("text", ["length/2+a", "-2*a", "1.3*a"], "断面索引", text="A")
            draw("dim", [0, 0, "length", 0, 0, "-5*a", "a"])
            draw("dim", ["length", 0, "length", "width", "length+5*a", 0, "a"])
            measures["length"]["outline"] = "dx"
            measures["width"] = {"outline": "dy", "cross": "length"}
            view = "横断面"
            caption("03   A-A 横断面", 0, "9*a")
            draw("line", [0, 0, "width", 0], "桥面" if "桥" in s else "轮廓", "cross")
            draw("line", ["width/2", "-4*a", "width/2", "2*a"], "中心线")
            draw("dim", [0, 0, "width", 0, 0, "4*a", "a"])
            draw("text", [0, "-8*a", "a"], "说明", text="取样位置  /  纵向中点")
        title = ("圆弧拱" if curve else "平直") + ("桥" if "桥" in s else "轮廓")
        return validate(
            compile_program(
                dict(
                    title=title,
                    params=p,
                    labels={k: LABELS[k] for k in p},
                    let=let,
                    views=views,
                    steps=steps,
                    assumptions=notes,
                    measures=measures,
                ),
                stated,
            )
        )
    # Compose a contour and optional evenly distributed holes without a part class.
    polygon = re.search(r"正?([三四五六七八九十]|\d+)边形", s)
    primitive = re.search(
        r"圆环|圆形|一个圆|画圆|矩形|长方形|正方形|圆周阵列|(?:的|mm|cm|米|\d)圆(?:$|[，,。])",
        s,
    )
    if (polygon or primitive) and not re.search(
        "板|法兰|房间|孔中心边距|实验室|圆角", s
    ):
        s = re.sub(r"直径(" + NUM + r")的(?:圆|安装)?孔", r"孔径\1", s)
        s = re.sub(r"(\d+)个(?:直径|孔径)", r"孔数\1,孔径", s)
        p = extract(
            s, ["length", "width", "radius", "diameter", "pitch", "hole", "count"]
        )
        steps = []
        metrics = {}
        if "radius" in p:
            p["diameter"] = 2 * p.pop("radius")
        if "正方形" in s and (m := re.search("边长" + NUM, s)):
            p.update(
                length=float(m[1]) * UNITS.get(m[2], 1),
                width=float(m[1]) * UNITS.get(m[2], 1),
            )
        if polygon:
            k = polygon[1]
            p["sides"] = int(k) if k.isdigit() else "〇一二三四五六七八九十".index(k)
            if not 3 <= p["sides"] <= 360:
                raise ValueError("边数超出范围")
            if not p.get("diameter"):
                raise ValueError("请指定外接圆直径")
            steps.append(
                dict(
                    op="line",
                    repeat="sides",
                    v=["r*cos(i*t)", "r*sin(i*t)", "r*cos((i+1)*t)", "r*sin((i+1)*t)"],
                    id="edges",
                )
            )
            metrics["sides"] = {"edges": "count"}
        elif "length" in p and "width" in p:
            steps.append(
                dict(
                    op="rect",
                    v=["-length/2", "-width/2", "length", "width"],
                    id="outer",
                )
            )
            metrics.update(length={"outer": "dx"}, width={"outer": "dy"})
        elif "diameter" in p:
            steps.append(dict(op="circle", v=[0, 0, "diameter/2"], id="rim"))
            metrics["diameter"] = {"rim": "diameter"}
        if m := re.search("内径" + NUM, s):
            p["inner"] = float(m[1]) * UNITS.get(m[2], 1)
            if p["inner"] >= p.get("diameter", 0):
                raise ValueError("内径必须小于外径")
            steps.append(dict(op="circle", v=[0, 0, "inner/2"], id="inner"))
            metrics["inner"] = {"inner": "diameter"}
        if re.search("中心|中央|正中", s) and p.get("hole") and not p.get("pitch"):
            p["inner"] = p.pop("hole")
            steps.append(
                dict(op="circle", v=[0, 0, "inner/2"], layer="中孔", id="bore")
            )
            metrics["inner"] = {"bore": "diameter"}
        elif "孔" in s or "阵列" in s:
            if m := re.search(r"(\d+)个(?:圆|安装)?孔", s):
                p["count"] = int(m[1])
            if not all(p.get(k) for k in ("pitch", "hole", "count")):
                raise ValueError("请给出孔径、孔数和分布圆直径")
            steps.append(
                dict(
                    op="circle",
                    v=[
                        "pitch/2*cos(i*2*pi/count)",
                        "pitch/2*sin(i*2*pi/count)",
                        "hole/2",
                    ],
                    layer="安装孔",
                    repeat="count",
                    id="holes",
                )
            )
            metrics.update(count={"holes": "count"}, hole={"holes": "diameter"})
        if not steps:
            raise ValueError("请补充直径或长宽")
        return validate(
            compile_program(
                dict(
                    title="几何组合",
                    params=p,
                    steps=steps,
                    labels={**LABELS, "inner": "内径", "sides": "边数"},
                    measures=metrics,
                    let={"r": "diameter/2", "t": "2*pi/sides"} if polygon else {},
                ),
                dict.fromkeys(p, "用户输入"),
            )
        )
    return None
