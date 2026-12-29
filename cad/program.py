"""Portable drawing instructions. No expression is compiled or executed by Python."""

import ast
import math
import operator
import re
from functools import lru_cache
from typing import Literal

from pydantic import Field

from cad.design import Design, Dimension, Model, Shape, bounds
from cad.tools import ARITY, GeometryError, outline, place

NOTICE = "概念方案，未进行结构计算，不供施工"
Expr = float | str
OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
}
FUNCS = dict(
    sin=math.sin,
    cos=math.cos,
    tan=math.tan,
    sqrt=math.sqrt,
    atan2=math.atan2,
    abs=abs,
    min=min,
    max=max,
    round=lambda x: float(round(x)),
    hypot=math.hypot,
    rad=math.radians,
    deg=math.degrees,
)


@lru_cache(maxsize=1024)
def parse(s):
    if len(s) > 200:
        raise ValueError("表达式过长")
    try:
        root = ast.parse(s, mode="eval").body
    except (SyntaxError, RecursionError):
        raise ValueError("表达式无效") from None
    if sum(1 for _ in ast.walk(root)) > 90:
        raise ValueError("请拆分复杂表达式")
    return root


def number(expr, env):
    def walk(n):
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            v = float(n.value)
        elif isinstance(n, ast.Name) and n.id in env:
            v = env[n.id]
        elif isinstance(n, ast.BinOp) and type(n.op) in OPS:
            v = OPS[type(n.op)](walk(n.left), walk(n.right))
        elif isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            v = walk(n.operand) * (-1 if isinstance(n.op, ast.USub) else 1)
        elif (
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Name)
            and n.func.id in FUNCS
            and not n.keywords
        ):
            v = FUNCS[n.func.id](*(walk(arg) for arg in n.args))
        else:
            raise ValueError(f"不支持的表达式或未定义变量 {expr}")
        if not math.isfinite(v) or abs(v) > 1e16:
            raise ValueError("计算超出范围")
        return v

    try:
        if isinstance(expr, str):
            return walk(parse(expr.strip()))
        if abs(expr) <= 1e16:
            return expr
        raise ValueError("数值超出范围")
    except (ArithmeticError, TypeError):
        raise ValueError(f"算式无法计算 {expr}") from None


class Step(Model):
    op: Literal[
        "line",
        "rect",
        "corners",
        "slot",
        "tube",
        "tangent",
        "polyline",
        "polygon",
        "circle",
        "arc",
        "arc3",
        "text",
        "dim",
    ]
    v: list[Expr] = Field(min_length=3, max_length=256)
    id: str = Field("", max_length=36, pattern=r"^[\w-]*$")
    view: str = Field("主图", max_length=64)
    layer: str = Field("轮廓", max_length=64)
    text: str = Field("", max_length=256)
    repeat: Expr = 1.0
    transform: Literal["rotate", "translate", "mirror"] | None = None
    transform_v: list[Expr] = Field(default_factory=list, max_length=4)


class Program(Model):
    overall: bool = False
    title: str = Field(min_length=1, max_length=64)
    params: dict[str, float] = Field(max_length=60)
    labels: dict[str, str] = {}
    let: dict[str, Expr] = Field({}, max_length=120)
    views: dict[str, list[Expr]] = Field(
        default_factory=lambda: {"主图": [0.0, 0.0]}, max_length=25
    )
    steps: list[Step] = Field(min_length=1, max_length=600)
    assumptions: list[str] = Field([], max_length=24)
    # Each entry binds a dimension to geometry, independently of annotation text.
    measures: dict[str, dict[str, str]] = Field({}, max_length=60)


def arc3(a, b, c):
    x, y = a
    u, v = b[0] - x, b[1] - y
    w, z = c[0] - x, c[1] - y
    det = 2 * (u * z - v * w)
    if abs(det) < 1e-9:
        raise ValueError("圆弧三点重合或共线")
    cx = x + ((u * u + v * v) * z - (w * w + z * z) * v) / det
    cy = y + ((w * w + z * z) * u - (u * u + v * v) * w) / det
    s, t, e = [math.degrees(math.atan2(q - cy, p - cx)) % 360 for p, q in [a, b, c]]
    if (t - s) % 360 > (e - s) % 360:
        s, e = e, s
    return [cx, cy, math.hypot(x - cx, y - cy), s, e]


def measure(d):
    result = {}
    grouped = {}
    for s in d.items:
        if s.uid:
            grouped.setdefault(s.uid.split(":")[0], []).append(s)
    for key, checks in d.program.get("measures", {}).items():
        if key not in d.params or not checks:
            raise ValueError(
                f"measures 中的 {key} 须对应 params 中已定义的参数，且必须绑定测量对象"
            )
        for name, mode in checks.items():
            shapes = grouped.get(name, [])
            if not shapes or any(s.kind == "text" for s in shapes):
                raise ValueError("实测对象无效 " + name)
            x, y, X, Y = bounds(shapes)
            s = shapes[0]
            values = dict(
                dx=X - x,
                dy=Y - y,
                count=len(shapes),
                instances=len({s.uid.split(":")[1] for s in shapes}),
            )
            if s.kind == "circle":
                values.update(radius=s.v[2], diameter=s.v[2] * 2)
            if s.kind == "line":
                values["length"] = math.dist(s.v[:2], s.v[2:])
                values["angle"] = math.degrees(
                    math.atan2(abs(s.v[3] - s.v[1]), abs(s.v[2] - s.v[0]))
                )
                if len(shapes) >= 2 and shapes[1].kind == "line":
                    side = shapes[1]
                    values["thickness"] = math.dist(side.v[:2], side.v[2:])
            if mode not in values:
                raise ValueError("实测方法无效 " + mode)
            actual = values[mode]
            if abs(actual - d.params[key]) > 0.001:
                raise ValueError(
                    f"{name} 实测 {actual:g} 与 {key} 要求 {d.params[key]:g} 不一致"
                )
            label = d.program["labels"].get(key, key)
            result[f"{s.view} · {label}"] = round(actual, 5)
    return result


def compile_program(raw, origins=None, source="本地几何设计", *, partial=False):
    p = Program.model_validate(raw)
    if len(p.model_dump_json()) > 100000:
        raise ValueError("绘图程序过长")
    env = {"pi": math.pi}
    for key, expr in [*p.params.items(), *p.let.items()]:
        if (
            not re.fullmatch("[A-Za-z][A-Za-z0-9_]{0,31}", key)
            or key in env
            or key in FUNCS
            or key == "i"
        ):
            raise ValueError("重复或无效变量 " + key)
        env[key] = number(expr, env)
    views = {}
    for name, xy in p.views.items():
        if len(xy) != 2:
            raise ValueError("视图需要二维原点")
        views[name] = [number(n, env) for n in xy]
    d = Design(
        kind="program",
        params=p.params,
        program=p.model_dump(),
        source=source,
        reference=True,
        review=[NOTICE, *p.assumptions],
        origins={k: (origins or {}).get(k, "设计假设") for k in p.params},
    )
    ids = set()
    measured = set()
    for ix, step in enumerate(p.steps):
        key = step.id or f"s{ix}"
        if key in ids or step.view not in views:
            raise ValueError("重复构件名或未定义视图 " + key)
        ids.add(key)
        x, y = views[step.view]
        n = number(step.repeat, env)
        if n != int(n) or not 1 <= n <= 720:
            raise ValueError("重复次数应为 1 至 720 的整数")
        op = step.op
        for i in range(int(n)):
            env["i"] = i
            v = [number(a, env) for a in step.v]
            size = len(v)
            if op in ("polyline", "polygon"):
                if size % 2 or size < (4 if op == "polyline" else 6):
                    raise ValueError("多段线需要成对坐标")
            elif size not in ARITY[op]:
                raise GeometryError(
                    "ARITY", key, i, v, f"{op} 参数数量错误，需要 {ARITY[op]}"
                )
            tr = [number(a, env) for a in step.transform_v]
            if max(map(abs, v)) > 1e8:
                raise ValueError("图元越界")
            if op == "dim":
                if step.transform or tr:
                    raise ValueError("请直接使用变换后的端点标注")
                for k in (0, 2, 4):
                    v[k] += x
                    v[k + 1] += y
                dim = Dimension(v=v[:6], height=v[6], view=step.view)
                endpoints = (step.view, tuple(sorted((tuple(v[0:2]), tuple(v[2:4])))))
                if endpoints in measured and source.startswith("分步设计"):
                    continue
                measured.add(endpoints)
                if dim.value < 1e-6 or len(d.dimensions) >= 128:
                    raise ValueError("尺寸为零或标注过多")
                d.dimensions.append(dim)
                continue
            if op in ("rect", "slot", "corners", "tube", "tangent"):
                try:
                    items = outline(op, v, key, i)
                except GeometryError as exc:
                    if op == "rect" and not step.transform:
                        exc.issue["bounds"] = [v[0] + x, v[1] + y, v[2], v[3]]
                    raise
            elif op in ("polygon", "polyline"):
                if op == "polygon" and v[:2] != v[-2:]:
                    v.extend(v[:2])
                items = [
                    Shape(kind="line", v=v[j : j + 4]) for j in range(0, len(v) - 2, 2)
                ]
            elif op == "text":
                if not step.text.strip() or any(ord(c) < 32 for c in step.text):
                    raise ValueError("无效文字")
                items = [
                    Shape(
                        kind="text",
                        v=v[:3],
                        text=step.text,
                        rotation=v[3] if size == 4 else 0,
                    )
                ]
            else:
                item = Shape(
                    kind="arc" if op == "arc3" else op,
                    v=arc3(v[:2], v[2:4], v[4:]) if op == "arc3" else v,
                )
                if item.kind == "arc" and abs((item.v[4] - item.v[3]) % 360) < 1e-8:
                    raise ValueError("弧长为零")
                items = [item]
            place(items, step.transform, tr, x, y)
            for j, item in enumerate(items):
                d.items.append(
                    Shape(
                        **{
                            **item.model_dump(),
                            "view": step.view,
                            "uid": f"{key}:{i}:{j}",
                            "layer": step.layer,
                        }
                    )
                )
            if len(d.items) > 24000:
                raise ValueError("图元数量超限")
        env.pop("i", None)
    if not any(s.kind != "text" for s in d.items):
        raise ValueError("没有可绘制的几何")
    d.stats = measure(d)
    if p.overall:
        for view in views:
            objects = [
                s
                for s in d.items
                if s.view == view
                and s.kind != "text"
                and s.layer not in ("辅助", "中心线")
            ]
            if not objects:
                continue
            x, y, X, Y = bounds(objects)
            h = max(X - x, Y - y) / 55
            for v in ([x, y, X, y, x, y - 6 * h], [X, y, X, Y, X + 6 * h, y]):
                if math.dist(v[:2], v[2:4]) < 1e-6:
                    continue
                axis = 0 if v[0] != v[2] else 1
                if any(
                    dim.view == view
                    and dim.v[1 - axis] == dim.v[3 - axis]
                    and sorted([dim.v[axis], dim.v[axis + 2]]) == [v[axis], v[axis + 2]]
                    for dim in d.dimensions
                ):
                    continue
                if len(d.dimensions) >= 128:
                    raise ValueError("标注过多")
                d.dimensions.append(Dimension(view=view, v=v, height=h))
    if partial:
        return d
    x, y, X, Y = bounds(d.items + list(guides(d)))
    a = max(X - x, Y - y, 1) / 85
    d.items.append(
        Shape(kind="text", layer="说明", v=[x, y - 4 * a, a], text=NOTICE, uid="notice")
    )
    return d


def rebuild(old, changes):
    if not changes.keys() <= old.params.keys():
        raise ValueError("修改目标参数不存在")
    raw = {**old.program, "params": {**old.params, **changes}}
    from cad.intent import validate

    return validate(
        compile_program(
            raw, {**old.origins, **dict.fromkeys(changes, "用户确认")}, old.source
        )
    )


def guides(d):
    """Expand aligned dimensions into display strokes only. CAD gets real DIMENSIONs."""
    for dim in d.dimensions:
        x, y, X, Y, a, b = dim.v
        h = dim.height
        if dim.type in ("angle", "radius", "diameter"):
            import math as geo

            if dim.type == "angle":
                i, j = dim.vertex
                angles = [
                    geo.degrees(geo.atan2(q - j, p - i)) for p, q in [(x, y), (X, Y)]
                ]
                if (angles[1] - angles[0]) % 360 > 180:
                    angles.reverse()
                yield Shape(
                    kind="arc",
                    layer="标注",
                    v=[i, j, max(h, geo.hypot(a - i, b - j)), *angles],
                )
                label = f"{dim.value:.6g}°"
            else:
                yield Shape(kind="line", layer="标注", v=[x, y, X, Y])
                label = ("Ø" if dim.type == "diameter" else "R") + f"{dim.value:.6g}"
            yield Shape(kind="text", layer="标注", v=[a, b, h], text=label)
            continue
        u, v = (X - x) / dim.value, (Y - y) / dim.value
        if dim.type == "x":
            u, v = 1, 0
        if dim.type == "y":
            u, v = 0, 1
        off = (b - y) * u - (a - x) * v
        l, m, r, n = x - v * off, y + u * off, X - v * off, Y + u * off
        for coords in [[x, y, l, m], [X, Y, r, n], [l, m, r, n]] + [
            [c - h * 0.3, t - h * 0.3, c + h * 0.3, t + h * 0.3]
            for c, t in [(l, m), (r, n)]
        ]:
            if coords[:2] != coords[2:]:
                yield Shape(kind="line", layer="标注", v=coords)
        label = f"{dim.value:.8g}"
        shift = 0.55 if abs(v) > 0.7 else -len(label) * 0.3
        yield Shape(
            kind="text",
            layer="标注",
            v=[(l + r) / 2 + h * shift, (m + n) / 2 + h * 0.4, h],
            text=label,
        )
