"""Resolve semantic witnesses against dimension equations in mm, with image priors only for free axes."""

import math
from typing import Literal

import numpy as np
from pydantic import Field, model_validator
from scipy.optimize import least_squares
from shapely.geometry import LineString, Polygon

from cad.design import Design, Dimension, Model, Shape

Kind = Literal["x", "y", "aligned", "diameter", "radius", "angle"]
Point = tuple[float, float]
Base = tuple[Kind, str, str, float, float, float, float]


class Graph(Model):
    points: dict[str, Point] = Field(min_length=1, max_length=160)
    paths: list[list[str]] = Field(default_factory=list, max_length=60)
    lines: list[tuple[str, str]] = Field(default_factory=list, max_length=160)
    circles: list[tuple[str, float]] = Field(default_factory=list, max_length=60)
    arcs: list[tuple[str, float, float, float]] = Field(
        default_factory=list, max_length=60
    )
    regular: list[tuple[str, str, str, int]] = Field(
        default_factory=list, max_length=30
    )
    dims: list[Base | tuple[Kind, str, str, float, float, float, float, str]] = Field(
        default_factory=list, max_length=160
    )
    texts: list[tuple[str, float, float, float, float]] = Field(
        default_factory=list, max_length=80
    )
    box: list[float] = Field(default_factory=list, max_length=4)
    issues: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def valid(self):
        ids = set(self.points)
        if any(len(i) > 32 or not i for i in ids) or any(
            abs(c) > 1e5 for p in self.points.values() for c in p
        ):
            raise ValueError("原图定位点无效")
        for path in self.paths:
            if len(path) < 3 or len(set(path)) != len(path) or not set(path) <= ids:
                raise ValueError("闭合轮廓需使用不同的已有顶点")
        polygons = [Polygon([self.points[p] for p in path]) for path in self.paths]
        for i, polygon in enumerate(polygons):
            if any(polygon.equals(other) for other in polygons[:i]):
                raise ValueError("重复闭合轮廓，请将同一粗线的内外边缘合并为一个轮廓")
        edges = set()
        for path in self.paths:
            for a, b in zip(path, path[1:] + path[:1]):
                edges.add(frozenset((self.points[a], self.points[b])))
        for a, b in self.lines:
            if a == b or not {a, b} <= ids:
                raise ValueError("独立线端点无效")
            edge = frozenset((self.points[a], self.points[b]))
            if edge in edges:
                raise ValueError("已在轮廓中表示的线段不能重复绘制")
            edges.add(edge)
        for c, l, r, n in self.regular:
            if not {c, l, r} <= ids or len({c, l, r}) != 3 or n % 2 or not 4 <= n <= 32:
                raise ValueError("正多边形无效")
        for c, r, *_ in self.circles + self.arcs:
            if c not in ids or r <= 0:
                raise ValueError("圆心或半径无效")
        if len({c for c, *_ in self.circles + self.arcs}) != len(
            self.circles + self.arcs
        ):
            raise ValueError("同心圆需独立中心编号")
        for index, (k, a, b, v, x, y, q, *vertex) in enumerate(self.dims, 1):
            if not {a, b, *vertex} <= ids:
                raise ValueError(f"第 {index} 条标注引用了不存在的端点，请重新选择")
            if not (0 < v <= 1e7 and 0 <= q <= 1):
                raise ValueError(f"第 {index} 条标注的数值或置信度超出范围")
            if k == "angle" and (len({a, b, *vertex}) != 3 or v >= 180):
                raise ValueError("角度需两个端点和独立顶点")
            if k in ("diameter", "radius") and a not in {
                c for c, *_ in self.circles + self.arcs
            }:
                raise ValueError("直径或半径必须指向圆心")
            if k not in ("diameter", "radius") and a == b:
                raise ValueError("尺寸端点重合")
        return self


def solve(g, locks=()):
    # Each coordinate is a variable. Only the origin and engineering constraints
    # enter the rank check. Pixel distances never masquerade as hard constraints.
    ix = {p: 2 * i for i, p in enumerate(g.points)}
    coords = np.array(list(g.points.values()))
    origin = np.array([min(coords[:, 0]), max(coords[:, 1])])

    def xy(pt):
        return (np.array(pt) - origin) * [1, -1]

    radii = {c: d / 2 for c, d in g.circles}
    radii.update({c: r for c, r, *_ in g.arcs})
    ri = {p: i + len(ix) * 2 for i, p in enumerate(radii)}
    raw = np.r_[xy(coords).ravel(), list(radii.values())]

    def pt(z, p):
        return z[ix[p] : ix[p] + 2]

    def measure(z, d):
        k, a, b, *_ = d
        if k in ("diameter", "radius"):
            return z[ri[a]] * (2 if k == "diameter" else 1)
        u, v = pt(z, a), pt(z, b)
        if k in ("x", "y"):
            i = int(k == "y")
            return (v[i] - u[i]) * (1 if pt(raw, b)[i] >= pt(raw, a)[i] else -1)
        if k == "aligned":
            return math.dist(u, v)
        w = pt(z, d[7])
        return abs(
            math.degrees(
                math.remainder(
                    math.atan2(*(u - w)[::-1]) - math.atan2(*(v - w)[::-1]), 2 * math.pi
                )
            )
        )

    scales = [
        measure(raw, d) / d[3]
        for d in g.dims
        if d[0] != "angle" and measure(raw, d) > 0
    ]
    scale = float(np.median(scales)) if scales else 1.0
    if not 1e-6 < scale < 1e6:
        raise ValueError("标注比例异常")
    initial = raw / scale
    edges = list(g.lines)
    for path in g.paths:
        edges.extend(zip(path, path[1:] + path[:1]))
    equal = []
    for a, b in edges:
        dx, dy = abs(pt(raw, b) - pt(raw, a))
        if min(dx, dy) <= max(0.1, min(3, 0.16 * max(dx, dy))):
            axis = int(dx > dy)
            equal.append((ix[a] + axis, ix[b] + axis))

    def hard(z):
        out = [
            z[2 * np.argmin(raw[: len(ix) * 2 : 2])],
            z[2 * np.argmin(raw[1 : len(ix) * 2 : 2]) + 1],
        ]
        out.extend(z[a] - z[b] for a, b in equal)
        for c, l, r, _ in g.regular:
            out.extend(2 * pt(z, c) - pt(z, l) - pt(z, r))
            out.append(pt(z, l)[1] - pt(z, r)[1])
        out.extend(
            (measure(z, d) - d[3]) * (100 if i in locks else 1)
            for i, d in enumerate(g.dims)
        )
        return out

    if not edges and not g.regular and not radii:
        raise ValueError("未读到可重建的实体")
    fit = least_squares(
        lambda z: np.r_[hard(z), (z - initial) * 1e-6],
        initial,
        method="lm",
        max_nfev=50,
    )
    z = np.round(fit.x, 9)
    jac = fit.jac[: -len(z)]
    _, s, vh = np.linalg.svd(jac, full_matrices=True)
    free = vh[np.count_nonzero(s > 1e-6) :]
    unresolved = [p for p, i in ix.items() if np.any(abs(free[:, i : i + 2]) > 1e-5)]
    unresolved.extend(
        "R(" + p + ")" for p, i in ri.items() if np.any(abs(free[:, i]) > 1e-5)
    )
    issues = list(g.issues)
    if not scales:
        issues.append("未识别到有效长度尺寸，请添加基准尺寸")
    if unresolved:
        issues.append("尺寸不足，无法唯一定位：" + "、".join(unresolved))
    if g.arcs:
        issues.append("圆弧起止角需要核实")
    for path in g.paths:
        if any(
            math.dist(pt(z, a), pt(z, b)) < 0.001
            for a, b in zip(path, path[1:] + path[:1])
        ):
            raise ValueError("轮廓包含重合顶点，请核对端点")
    if max(map(abs, hard(z)), default=0) > 0.001:
        issues.append("尺寸链或几何约束冲突，请修正端点或读数")
    d = Design(source="智能重绘", program={"title": "单视图零件图"})

    def add(kind, v, layer, uid="", **kw):
        d.items.append(
            Shape(kind=kind, v=v, layer=layer, uid=uid or f"e{len(d.items)}", **kw)
        )

    def loop(points, n):
        if not Polygon(points).is_valid:
            raise ValueError(f"轮廓 {n + 1} 自交或退化")
        for a, b in zip(points, points[1:] + points[:1]):
            add("line", [*a, *b], "轮廓", f"loop-{n}")

    for i, path in enumerate(g.paths):
        loop([pt(z, p) for p in path], i)
    for a, b in g.lines:
        add("line", [*pt(z, a), *pt(z, b)], "轮廓")
    for c, _ in g.circles:
        add("circle", [*pt(z, c), z[ri[c]]], "圆孔")
    for c, _, a, b in g.arcs:
        add("arc", [*pt(z, c), z[ri[c]], a, b], "轮廓")
    marks = {c: z[ri[c]] for c, _ in g.circles}
    for i, (c, l, r, n) in enumerate(g.regular, len(g.paths)):
        radius = math.dist(pt(z, c), pt(z, r))
        marks[c] = radius
        loop(
            [
                pt(z, c) + radius * np.array([math.cos(a), math.sin(a)])
                for a in np.arange(n) * 2 * math.pi / n
            ],
            i,
        )
    h = (
        max(
            1.0,
            max(np.ptp(xy(coords), axis=0)) / scale,
            2 * max(marks.values(), default=0),
        )
        / 42
    )
    for c, r in marks.items():
        for axis in np.eye(2):
            offset = (r + h) * axis
            add("line", [*(pt(z, c) - offset), *(pt(z, c) + offset)], "中心线")
    for value, x, y, height, rotation in g.texts:
        if not value.strip() or value.strip().startswith(
            ("©", "@", "水印", "知乎 @", "知乎@")
        ):
            continue
        add(
            "text",
            [*(xy([x, y]) / scale), height / scale],
            "说明",
            text=value,
            rotation=rotation,
        )
    walls = [LineString([s.v[:2], s.v[2:]]) for s in d.items if s.layer == "轮廓"]
    rows = []
    occupied = []
    for i, row in enumerate(g.dims):
        k, a, b, val, x, y, q, *vertex = row
        u, v = pt(z, a), pt(z, b)
        center = pt(z, vertex[0]) if vertex else None
        place = xy([x, y]) / scale
        actual = measure(z, row)
        if abs(actual - val) > 0.001:
            status = "冲突"
        elif q < 0.85 and i not in locks:
            status = "待核实"
            issues.append(f"第 {i + 1} 条读数待核实")
        else:
            status = "已锁定" if i in locks else "已校核"
        if k in ("diameter", "radius"):
            delta = place - u
            if abs(delta[0]) > h:
                # Test the label and leader against the actual solved outline.
                for factor in (1, 0.75, 0.55, 0.35, -0.35, -0.55, -0.75):
                    candidate = u + delta * [1, factor]
                    leader = LineString([u, candidate])
                    if all(wall.distance(leader) > h * 2 for wall in walls):
                        place = candidate
                        delta = place - u
                        break
            offset = z[ri[a]] * delta / max(np.linalg.norm(delta), 1e-9)
            if not np.any(offset):
                offset = np.array([z[ri[a]], 0])
            v = u + offset
            if k == "diameter":
                u = u - offset
        if k == "angle":
            e1, e2 = u - center, v - center
            # AutoCAD chooses the sector containing ArcPoint. Some DXF readers
            # measure CCW from the first ray regardless of that anchor.
            if e1[0] * e2[1] < e1[1] * e2[0]:
                u, v = v, u
                e1, e2 = e2, e1
            bisector = e1 / max(math.dist(u, center), 1e-9) + e2 / max(
                math.dist(v, center), 1e-9
            )
            place = center + max(h * 3, math.dist(place, center)) * bisector / max(
                np.linalg.norm(bisector), 1e-9
            )
        if k in ("x", "y"):
            axis = int(k == "y")
            place[axis] = (u[axis] + v[axis]) / 2
            for _ in range(10):
                if all(math.dist(place, p) > 2 * h for p in occupied):
                    break
                place[1 - axis] += (
                    2.4 * h * (-1 if place[1 - axis] < u[1 - axis] else 1)
                )
        occupied.append(place.copy())
        dim = Dimension(
            type=k, v=[*u, *v, *place], height=h, vertex=center, view="主图"
        )
        rows.append(
            {"index": i, "status": status, "actual": round(dim.value, 6), "v": dim.v}
        )
        if status != "冲突" and abs(dim.value - val) < 0.001:
            d.dimensions.append(dim)
    d.review = list(dict.fromkeys(issues))
    d.reference = bool(d.review)
    d.stats = {
        "原生标注": len(d.dimensions),
        "闭合轮廓": len(g.paths) + len(g.regular),
        "未约束自由度": len(free),
    }
    return d, rows, scale, origin
