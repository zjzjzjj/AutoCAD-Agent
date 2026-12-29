"""Pure geometry in millimetres, WCS. Values without a reliable scale stay in review."""

import math
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

LABELS = dict(
    length="长度",
    width="宽度",
    corner_radius="圆角",
    hole_diameter="安装孔直径",
    hole_edge_distance="孔中心边距",
    center_hole_diameter="中孔直径",
    outside="外径",
    pitch="分度圆直径",
    count="孔数",
    thickness="厚度",
)


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Shape(Model):
    kind: Literal["line", "circle", "arc", "text"]
    v: list[float]
    layer: str = Field("轮廓", min_length=1, max_length=64, pattern=r"^[\w .\-]+$")
    text: str = Field("", max_length=512)
    rotation: float = Field(0, ge=-360, le=360)
    uid: str = Field("", max_length=128)
    view: str = Field("", max_length=64)

    @model_validator(mode="after")
    def bounds(self):
        if (
            len(self.v) != {"line": 4, "circle": 3, "arc": 5, "text": 3}[self.kind]
            or max(map(abs, self.v)) > 1e8
        ):
            raise ValueError("坐标或数量异常")
        if (
            not self.layer.strip()
            or self.layer.strip() != self.layer
            or self.layer.lower() in {"defpoints", "0"}
        ):
            raise ValueError("图层名称无效")
        if self.kind == "line":
            if self.v[:2] == self.v[2:]:
                raise ValueError("零长度线")
        elif self.v[2] <= 0:
            raise ValueError("半径或字高须为正数")
        return self

    def extent(self):
        x, y, r, *tail = self.v
        if self.kind == "line":
            return [(x, y), (r, tail[0])]
        if self.kind == "text":
            t = math.radians(self.rotation)
            return [
                (
                    x + a * math.cos(t) - b * math.sin(t),
                    y + a * math.sin(t) + b * math.cos(t),
                )
                for a in (0, len(self.text) * r)
                for b in (0, r)
            ]
        if self.kind == "arc":
            a, b = tail
            angles = [a, b] + [
                t for t in range(0, 360, 90) if (t - a) % 360 <= (b - a) % 360
            ]
            return [
                (x + r * math.cos(math.radians(t)), y + r * math.sin(math.radians(t)))
                for t in angles
            ]
        return [(x - r, y - r), (x + r, y + r)]


def bounds(items):
    if not items:
        return [0, 0, 500, 300]
    x, y = zip(*(pt for s in items for pt in s.extent()))
    return [min(x), min(y), max(x), max(y)]


class Dimension(Model):
    type: Literal["aligned", "x", "y", "diameter", "radius", "angle"] = "aligned"
    vertex: tuple[float, float] | None = None
    v: list[float] = Field(min_length=6, max_length=6)
    height: float = Field(gt=0)
    view: str

    @property
    def value(self):
        if self.type == "x":
            return abs(self.v[2] - self.v[0])
        if self.type == "y":
            return abs(self.v[3] - self.v[1])
        if self.type == "angle":
            u, w = self.vertex
            a, b = [math.atan2(self.v[i + 1] - w, self.v[i] - u) for i in (0, 2)]
            return abs(math.degrees(math.remainder(a - b, 2 * math.pi)))
        return math.dist(self.v[:2], self.v[2:4])


class Design(Model):
    kind: Literal["plate", "flange", "general", "rooms", "program"] = "general"
    program: dict = {}
    dimensions: list[Dimension] = []
    usage: dict[str, int] = {}
    params: dict[str, float] = {}
    items: list[Shape] = Field(default_factory=list, max_length=25000)
    source: str = "本地"
    origins: dict[str, str] = {}
    review: list[str] = []
    reference: bool = False
    overlay: list[float] = []
    stats: dict[str, float] = {}


def box(x, y, w, h, r=0, layer="轮廓"):
    corners = [
        (x + r, y + r, 180),
        (x + w - r, y + r, 270),
        (x + w - r, y + h - r, 0),
        (x + r, y + h - r, 90),
    ]
    lines = [
        [x + r, y, x + w - r, y],
        [x + w, y + r, x + w, y + h - r],
        [x + w - r, y + h, x + r, y + h],
        [x, y + h - r, x, y + r],
    ]
    a = [Shape(kind="line", v=q, layer=layer) for q in lines if q[:2] != q[2:]]
    if r:
        a += [
            Shape(kind="arc", v=[cx, cy, r, t, t + 90], layer=layer)
            for cx, cy, t in corners
        ]
    return a


def build(kind, params, source="用户输入", origins=None):
    p = {k: float(v) for k, v in params.items() if v is not None}
    if any(
        k not in LABELS or not math.isfinite(v) or not 0 <= v <= 1e7
        for k, v in p.items()
    ):
        raise ValueError("参数无效，尺寸应为非负有限值")
    base = ["length", "width"] if kind != "flange" else ["outside"]

    def require(keys):
        missing = [LABELS[k] for k in keys if not p.get(k)]
        if missing:
            raise ValueError("请补充正数尺寸（mm）：" + "、".join(missing))

    require(base)
    d = Design(
        kind=kind,
        params=p,
        source=source,
        origins={k: (origins or {}).get(k, source) for k in p},
    )
    h = p.get("hole_diameter", 0) / 2
    mid = p.get("center_hole_diameter", 0) / 2
    if kind == "rooms":
        L, W = p["length"], p["width"]
        if min(L, W) < 4000:
            raise ValueError("四房示例要求长宽至少 4000 mm")
        d.items = box(0, 0, L, W, layer="墙体")
        for i, name in enumerate(("设备间", "操作间", "储藏间", "办公室")):
            x, y = (i % 2) * L / 2, (i // 2) * W / 2
            d.items.append(
                Shape(
                    kind="text",
                    v=[x + L * 0.18, y + W * 0.24, W * 0.025],
                    text=name,
                    layer="文字",
                )
            )
        for q in [
            [L / 2, 0, L / 2, W * 0.25 - 450],
            [L / 2, W * 0.25 + 450, L / 2, W * 0.75 - 450],
            [L / 2, W * 0.75 + 450, L / 2, W],
            [0, W / 2, L * 0.25 - 450, W / 2],
            [L * 0.25 + 450, W / 2, L * 0.75 - 450, W / 2],
            [L * 0.75 + 450, W / 2, L, W / 2],
        ]:
            d.items.append(Shape(kind="line", v=q, layer="墙体"))
        d.stats = {"房间投影面积合计 m²": L * W / 1e6}
        d.review = ["四等分空间概念图，开口为示意，未校核门窗、疏散及承载。"]
        d.reference = True
        return d
    holes = []
    if kind == "plate":
        L, W = p["length"], p["width"]
        r = p.get("corner_radius", 0)
        b = p.get("hole_edge_distance", 0)
        if 2 * r >= min(L, W) and r:
            raise ValueError("圆角过大")
        if 2 * mid >= min(L, W):
            raise ValueError("中孔越界")
        cx, cy = L / 2, W / 2
        if h or b or p.get("count"):
            require(["hole_diameter", "hole_edge_distance"])
            if p.get("count", 4) != 4:
                raise ValueError("带孔板模板仅支持四角四孔")
            if (
                b <= h
                or b + h >= min(cx, cy)
                or (b < r and math.sqrt(2) * (r - b) + h >= r)
            ):
                raise ValueError("安装孔越界、相切或重叠，请检查边距及直径")
            holes = [(x, y) for y in (b, W - b) for x in (b, L - b)]
        d.items = box(0, 0, L, W, r)
        area = L * W - (4 - math.pi) * r * r
    elif kind == "flange":
        R = p["outside"] / 2
        cx = cy = R
        if mid >= R:
            raise ValueError("中孔越界")
        d.items = [Shape(kind="circle", v=[R, R, R])]
        if h or p.get("pitch") or p.get("count"):
            require(["hole_diameter", "pitch", "count"])
            n = int(p["count"])
            a = p["pitch"] / 2
            if n != p["count"] or not 1 <= n <= 360:
                raise ValueError("孔数应为 1 至 360 的整数")
            if a + h >= R or (n > 1 and a * math.sin(math.pi / n) <= h):
                raise ValueError("孔阵列越界或重叠")
            holes = [
                (R + a * math.cos(i * math.tau / n), R + a * math.sin(i * math.tau / n))
                for i in range(n)
            ]
        area = math.pi * R * R
    else:
        raise ValueError("未知模板")
    for x, y in holes:
        if mid and math.hypot(x - cx, y - cy) <= mid + h:
            raise ValueError("安装孔和中孔重叠")
        d.items.append(Shape(kind="circle", v=[x, y, h], layer="安装孔"))
    if mid:
        d.items.append(Shape(kind="circle", v=[cx, cy, mid], layer="中孔"))
    area -= math.pi * (h * h * len(holes) + mid * mid)
    d.stats = {"净面积 mm²": round(area, 3)}
    if p.get("thickness"):
        d.stats["净体积 mm³"] = round(area * p["thickness"], 3)
    return d


def interpret(text, old=None):
    from cad.intent import compose

    drawing = compose(text, old)
    if drawing is not None:
        return drawing
    s = (
        re.sub(r"\s+", "", text.lower())
        .replace("毫米", "mm")
        .replace("φ", "ø")
        .replace("孔中心边距", "边距")
    )
    s = re.sub(
        r"(?:孔中心)?距(?:离)?(?:两侧|相邻)?边(?:缘|线)?(?:均为|均|各为|各|为)?(?=\d)",
        "边距",
        s,
    )
    if re.search(r"[-−]\d", s):
        raise ValueError("尺寸不能为负")
    if "实验室" in s or "房间" in s:
        kind = "rooms"
    elif re.search("法兰|垫片|外径|圆盘", s):
        kind = "flange"
    elif "板" in s:
        kind = "plate"
    else:
        if (
            old
            and old.kind in ("plate", "flange", "rooms")
            and re.search("改|调整|增加|保持|设为", s)
        ):
            kind = old.kind
        elif re.search("孔|圆角|边距", s) or re.fullmatch(
            r"[\d长宽厚米厘米mcm.x×*，、,]+", s
        ):
            kind = "plate"
        else:
            raise ValueError(
                "本地尚不能理解这个对象。请在模型设置中配置 API 并选择开放式设计，或描述基础几何组合。"
            )
    reuse = old and old.kind == kind and not re.search("新建|重新绘制", s)
    p = old.params.copy() if reuse else {}
    origins = old.origins.copy() if reuse else {}
    changed = {}

    def insert(k, v, u=""):
        val = float(v) * {"米": 1000, "m": 1000, "cm": 10, "厘米": 10}.get(u, 1)
        if k in changed and abs(changed[k] - val) > 1e-6:
            raise ValueError(LABELS[k] + "存在冲突，请确认")
        changed[k] = val

    num = r"(\d+(?:\.\d+)?)(mm|cm|厘米|米|m)?"
    pair = re.search(num + r"[x×*]" + num, s)
    if pair and kind != "flange":
        a, u, b, v = pair.groups()
        insert("length", a, u or v)
        insert("width", b, v or u)
    pat = {
        "length": "长度?|板长",
        "width": "宽度?|板宽",
        "corner_radius": "圆角(?:半径)?r?|r",
        "thickness": "厚度?|板厚",
        "outside": "外径|外圆直径",
        "pitch": "分度圆(?:直径)?|节圆(?:直径)?|pcd",
        "count": "孔数|孔数量",
        "center_hole_diameter": "内径|(?:中间|中心|中央|中)(?:开|有)?(?:一个)?(?:圆)?(?:孔)?(?:的)?(?:直径)?",
        "hole_diameter": "安装孔(?:直径|径)?|螺栓孔(?:直径|径)?|孔径",
        "hole_edge_distance": "孔中心距(?:离)?(?:相邻|两侧)?(?:边缘|边|边线)?(?:均|各)?|距(?:离)?(?:两侧|相邻)?(?:边缘|边)(?:各|均)?|边距",
    }
    for k, prefix in pat.items():
        for m in re.finditer(
            "(?:"
            + prefix
            + r")(?:修改为|调整为|改为|设为|为|是|=|:|：)?(?:直径)?[ødr]?"
            + num,
            s,
        ):
            insert(k, *m.groups())
    if kind != "rooms":
        for m in re.finditer(r"(\d+)(?:个(?:安装|螺栓)?孔|[x×*](?=ø))", s):
            insert("count", m[1])
        for m in re.finditer(r"(?:直径|ø)(?:为|修改为|改为)?" + num, s):
            pre = s[: m.start()].split("，")[-1].split(",")[-1][-11:]
            if re.search("分度圆|节圆|外圆", pre):
                continue
            k = (
                "center_hole_diameter"
                if re.search("中央|中间|中心孔|中孔|中心开|中心圆", pre)
                else "hole_diameter"
            )
            insert(k, *m.groups())
        if (
            re.search("四个(?:安装|螺栓)?孔|四角各|四孔", s)
            and not p.get("hole_diameter")
            and "hole_diameter" not in changed
        ):
            raise ValueError("请补充安装孔直径及孔位")
    if not changed:
        raise ValueError("请给出尺寸，例如 长500 宽300 圆角R20；复杂描述可用云端解析")
    p.update(changed)
    origins.update(dict.fromkeys(changed, "用户输入"))
    return build(kind, p, origins=origins)
