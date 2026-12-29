"""A dimensioned example for the shared assembly scheduler. Millimetres, side elevation."""

import re

from cad.intent import clean, extract


def bicycle(text, level, remote):
    p = {
        "wheelbase": 1050,
        "wheel_diameter": 680,
        "hub_height": 275,
        "crank_x": 420,
        "pedal_radius": 4,
    }
    labels = {
        "wheelbase": "轴距",
        "wheel_diameter": "轮径",
        "hub_height": "中轴高度",
        "crank_x": "中轴水平位置",
        "pedal_radius": "脚踏圆角",
    }
    s = clean(text)
    if re.search(
        "山地越野|折叠|三轮|双人|电动|童车|竞速|装配|零件图|多视图|三视图|俯视|正视|配合|加工|公差|制造|载荷|车架图",
        s,
    ):
        if remote:
            return None
        raise ValueError(
            "本地支持普通双轮自行车侧视概念图，其他车型、视图或用途请使用云端并明确尺寸"
        )
    from cad.design import Design

    explicit = extract(s, p, Design(program={"labels": labels}))
    if re.findall(r"\d+(?:\.\d+)?", s) and len(explicit) != len(
        re.findall(r"\d+(?:\.\d+)?", s)
    ):
        if remote:
            return None
        raise ValueError(
            "请标明轴距、轮径、中轴高度、中轴水平位置或脚踏圆角，其他尺寸请选云端"
        )
    p.update(explicit)
    program = dict(
        title="自行车侧视概念图",
        params=p,
        labels=labels,
        let={
            "r": "wheel_diameter/2",
            "b": "wheelbase",
            "cx": "crank_x",
            "cy": "hub_height",
            "sx": "cx-130",
            "sy": "r+415",
            "hx": "b-200",
            "hy": "r+440",
            "fx": "b-150",
            "fy": "r+300",
        },
        views={"右侧视图": [0, 0]},
        steps=[],
        measures={},
        assumptions=[
            "普通双轮车侧视方案。车架管宽、传动和附件轮廓为示意，材料与装配间隙待核定。",
            "轮圈与轮胎同心，以后轮接地点为原点。",
        ],
    )
    parts = []

    def part(id, name, *deps):
        parts.append(
            dict(id=id, name=name, depends=list(deps), steps=[], state="waiting")
        )

    def add(id, op, *values, **kwargs):
        parts[-1]["steps"].append(
            dict(
                id=id,
                op=op,
                v=list(values),
                layer=parts[-1]["name"],
                view="右侧视图",
                **kwargs,
            )
        )

    part("wheels", "车轮")
    for prefix, x in [("rear", 0), ("front", "b")]:
        for k, radius in [("Tyre", "r"), ("Rim", "r-32"), ("Hub", 19), ("Axle", 7)]:
            add(prefix + k, "circle", x, "r", radius)
    add("span", "line", 0, "r", "b", "r")
    parts[-1]["steps"][-1]["layer"] = "中心线"
    parts[-1]["measures"] = {
        "wheelbase": {"span": "length"},
        "wheel_diameter": {"rearTyre": "diameter", "frontTyre": "diameter"},
    }
    part("frame", "车架", "wheels")
    for key, a, b, w in [
        ("stay", [0, "r"], ["sx", "sy"], 18),
        ("chainstay", [0, "r"], ["cx", "cy"], 17),
        ("seatTube", ["cx", "cy"], ["sx", "sy"], 32),
        ("topTube", ["sx", "sy"], ["hx", "hy"], 31),
        ("downTube", ["cx", "cy"], ["fx", "fy"], 40),
        ("head", ["fx", "fy"], ["hx", "hy"], 43),
    ]:
        add(key, "tube", *a, *b, w)
    add("bottom", "circle", "cx", "cy", 25)
    part("fork", "转向", "frame")
    add("forkLeg", "tube", "fx", "fy", "b", "r", 26)
    add("stem", "tube", "hx", "hy", "hx-24", "hy+76", 24)
    add("handle", "tube", "hx-24", "hy+76", "hx+102", "hy+112", 19)
    add("grip", "circle", "hx+102", "hy+112", 18)
    part("seat", "坐垫", "frame")
    add("post", "tube", "sx", "sy", "sx-30", "sy+102", 22)
    add(
        "saddle",
        "polygon",
        "sx-135",
        "sy+136",
        "sx+95",
        "sy+130",
        "sx+105",
        "sy+116",
        "sx-30",
        "sy+95",
        "sx-124",
        "sy+108",
    )
    if level != "quick":
        part("drive", "传动与脚踏", "frame")
        add("ring", "circle", "cx", "cy", 92)
        add("ringInner", "circle", "cx", "cy", 76)
        add("gear", "circle", 0, "r", 39)
        for i in (-1, 1):
            add("chain" + str(i), "tangent", 0, "r", 39, "cx", "cy", 92, i)
        add("arm", "tube", "cx", "cy", "cx+135", "cy-95", 18)
        add("pedal", "rect", "cx+90", "cy-105", 90, 20, "pedal_radius")
        part("spokes", "辐条", "wheels")
        for key, x in [("a", "0"), ("b", "b")]:
            add(
                key + "Spokes",
                "line",
                x + "+19",
                "r",
                x + "+r-32",
                "r",
                repeat=32 if level == "deep" else 24,
                transform="rotate",
                transform_v=[x, "r", "i*11.25" if level == "deep" else "i*15"],
            )
    if remote:
        part("details", "配件细节", "frame", "fork", "seat")
        parts[-1].update(
            remote=True,
            optional=True,
            goal="根据需求补充前灯、反光片或车把细节。不得重复主体，使用已有车架锚点。",
        )
    part("annotation", "尺寸标注", "wheels", "frame")
    add("wheelbaseDim", "dim", 0, "r", "b", "r", 0, -94, 19)
    add("wheelDim", "dim", 0, 0, 0, "2*r", "-r-90", 0, 19)
    add("crankDim", "dim", "cx", 0, "cx", "cy", "cx-105", 0, 16)
    add("title", "text", 0, "hy+240", 30, text="自行车  /  右侧视图")
    return dict(program=program, parts=parts, explicit=explicit, cycle=True)


def check_cycle(d, rows):
    p = d.params
    b, r = p["wheelbase"], p["wheel_diameter"] / 2
    if (
        b <= 2 * r
        or r <= 51
        or not 100 < p["hub_height"] < r + 415
        or not 130 < p["crank_x"] < b - 200
    ):
        raise ValueError("轮径、轴距或中轴位置冲突，请核对车轮分离及车架空间")
    for prefix, x in (("rear", 0), ("front", b)):
        for k in ("Tyre", "Rim", "Hub", "Axle"):
            s = rows[prefix + k]
            if s.v[:2] != [x, r] or k == "Tyre" and abs(s.v[1] - s.v[2]) > 0.001:
                raise ValueError("车轮不同心或接地点错误")
    if "bottom" in rows and rows["bottom"].v[:2] != [p["crank_x"], p["hub_height"]]:
        raise ValueError("中轴位置错误")
