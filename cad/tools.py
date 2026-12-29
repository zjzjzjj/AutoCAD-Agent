"""Deterministic tools. All input coordinates are local, in millimetres."""

import math

from cad.design import Shape, box

ARITY = {
    "line": (4,),
    "rect": (4, 5),
    "corners": (4, 5),
    "slot": (4,),
    "tube": (5,),
    "tangent": (7,),
    "circle": (3,),
    "arc": (5,),
    "arc3": (6,),
    "text": (3, 4),
    "dim": (7,),
}


class GeometryError(ValueError):
    def __init__(self, code, step, instance, values, reason):
        self.issue = {
            "code": code,
            "step": step,
            "instance": instance,
            "values": values,
            "reason": reason,
        }
        super().__init__(f"{step} 第 {instance + 1} 个实例 · {reason}")


def outline(op, v, key, i):
    x, y, a, b, *tail = v
    if op in ("tube", "tangent"):
        if op == "tangent":
            x, y, r, a, b, s, side = v
        length = math.hypot(a - x, b - y)
        if length < 1e-8:
            raise ValueError("两基准点不能重合")
        u, w = (a - x) / length, (b - y) / length
        if op == "tangent":
            if min(r, s) <= 0 or abs(r - s) >= length or side not in [-1, 1]:
                raise ValueError("外公切线要求正半径、圆心距大于半径差、侧别为 ±1")
            c = (r - s) / length
            t = math.sqrt(1 - c * c) * side
            dx, dy = c * u - t * w, c * w + t * u
            return [
                Shape(kind="line", v=[x + r * dx, y + r * dy, a + s * dx, b + s * dy])
            ]
        if tail[0] <= 0:
            raise ValueError("管宽须为正数")
        dx, dy = -w * tail[0] / 2, u * tail[0] / 2
        points = [
            [x + dx, y + dy],
            [a + dx, b + dy],
            [a - dx, b - dy],
            [x - dx, y - dy],
        ]
        return [
            Shape(kind="line", v=p + points[(n + 1) % 4]) for n, p in enumerate(points)
        ]
    if op == "corners":
        x, y, a, b = min(x, a), min(y, b), abs(a - x), abs(b - y)
    if min(a, b) <= 0:
        raise GeometryError(
            "RECT_SIZE",
            key,
            i,
            v,
            f"矩形尺寸或圆角无效，宽 {a:g}、高 {b:g} 必须均为正。两角点请用 corners",
        )
    r = tail[0] if tail else 0
    if op == "slot":
        if a == b:
            return [Shape(kind="circle", v=[x + a / 2, y + b / 2, a / 2])]
        r = min(a, b) / 2
    elif not 0 <= 2 * r < min(a, b):
        raise GeometryError(
            "RECT_RADIUS_LIMIT",
            key,
            i,
            v,
            f"矩形尺寸或圆角无效，宽 {a:g} 高 {b:g}，R{r:g} 应满足 0 ≤ R < {min(a, b) / 2:g} mm",
        )
    return box(x, y, a, b, r)


def place(items, transform, values, x, y):
    """Apply a single rigid transform, then the view origin."""
    count = {"rotate": 3, "translate": 2, "mirror": 4, None: 0}[transform]
    if len(values) != count:
        raise ValueError(f"{transform} 变换需要 {count} 个参数")
    if not transform and not x and not y:
        return
    cx = cy = tx = ty = angle = 0
    mirror = transform == "mirror"
    if mirror:
        cx, cy, a, b = values
        if (a, b) == (cx, cy):
            raise ValueError("镜像轴需两个不同点")
        angle = 2 * math.degrees(math.atan2(b - cy, a - cx))
    elif transform == "rotate":
        cx, cy, angle = values
    elif transform == "translate":
        tx, ty = values
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    sign = -1 if mirror else 1

    def point(a, b):
        u, v = a - cx, (b - cy) * sign
        return [cx + c * u - s * v + tx + x, cy + s * u + c * v + ty + y]

    for item in items:
        v = item.v
        v[:2] = point(*v[:2])
        if item.kind == "line":
            v[2:] = point(*v[2:])
        if item.kind == "arc":
            angles = [(angle + sign * t) % 360 for t in v[3:]]
            v[3:] = angles[::-1] if mirror else angles
        if item.kind == "text":
            item.rotation = (angle + sign * item.rotation) % 360
            if mirror and 90 < item.rotation <= 270:
                item.rotation -= 180
