"""Extract PDF path geometry; use contour fitting for scanned pages and sketches."""

import re
from ctypes import byref, c_float
from math import atan2, degrees, dist, hypot

import cv2
import numpy as np
import pypdfium2 as pdf
import pypdfium2.raw as raw

from cad.design import LABELS, Design, Shape, build

MM = 25.4 / 72


def path_shapes(obj, transform):
    pts = []
    for i in range(raw.FPDFPath_CountSegments(obj)):
        seg = raw.FPDFPath_GetPathSegment(obj, i)
        x, y = c_float(), c_float()
        raw.FPDFPathSegment_GetPoint(seg, byref(x), byref(y))
        p = transform(x.value, y.value)
        typ = raw.FPDFPathSegment_GetType(seg)
        pts.append((typ, p, bool(raw.FPDFPathSegment_GetClose(seg))))
    lines = []
    start = last = None
    controls = []
    for typ, pt, close in pts:
        if typ == raw.FPDF_SEGMENT_MOVETO:
            start = last = pt
        elif typ == raw.FPDF_SEGMENT_BEZIERTO and last:
            controls.append(pt)
            if len(controls) < 3:
                continue
            a, b, c, d = map(np.array, [last, *controls])
            controls = []
            samples = np.array(
                [
                    (1 - t) ** 3 * a
                    + 3 * (1 - t) ** 2 * t * b
                    + 3 * t * t * (1 - t) * c
                    + t**3 * d
                    for t in np.linspace(0, 1, 13)
                ]
            )
            x, y = samples.T
            cx, cy, k = np.linalg.lstsq(
                np.c_[2 * x, 2 * y, np.ones(len(x))], x * x + y * y, rcond=None
            )[0]
            r = hypot(cx - a[0], cy - a[1])
            if r > 0 and max(abs(np.hypot(x - cx, y - cy) - r)) < r * 0.001:
                u, v = [degrees(atan2(q[1] - cy, q[0] - cx)) % 360 for q in [a, d]]
                if (v - u) % 360 > 180:
                    u, v = v, u
                lines.append(Shape(kind="arc", v=[cx, cy, r, u, v]))
            else:
                lines.extend(
                    Shape(kind="line", v=[*u, *v])
                    for u, v in zip(samples, samples[1:])
                    if dist(u, v) > 0.0001
                )
            last = pt
        elif last:
            if dist(last, pt) > 0.0001:
                lines.append(Shape(kind="line", v=[*last, *pt]))
            last = pt
        if close and start and dist(last, start) > 0.001:
            lines.append(Shape(kind="line", v=[*last, *start]))
            last = start
    if len(lines) >= 3 and all(o.kind == "arc" for o in lines):
        values = np.array([o.v for o in lines])
        cx, cy, r = values[:, :3].mean(axis=0)
        if (
            np.max(np.ptp(values[:, :3], axis=0)) < r * 0.002
            and abs(sum((b - a) % 360 for a, b in values[:, 3:]) - 360) < 1
        ):
            return [Shape(kind="circle", v=[cx, cy, r])]
    return lines


def vectors(page):
    items = []
    forms = {}
    textpage = page.get_textpage()
    text = textpage.get_text_bounded()
    images = False
    for obj in page.get_objects(textpage=textpage):
        matrices = [obj.get_matrix()] + [forms[i] for i in reversed(range(obj.level))]

        def transform(x, y):
            for m in matrices:
                x, y = m.on_point(x, y)
            return (x * MM, y * MM)

        if obj.type == raw.FPDF_PAGEOBJ_FORM:
            forms[obj.level] = matrices[0]
        elif obj.type == raw.FPDF_PAGEOBJ_IMAGE:
            images = True
        elif obj.type == raw.FPDF_PAGEOBJ_PATH:
            items += path_shapes(obj, transform)
        elif obj.type == raw.FPDF_PAGEOBJ_TEXT:
            t = obj.extract().strip()
            if t:
                a, b = transform(0, 0)
                h = dist((a, b), transform(0, obj.get_font_size()))
                items.append(
                    Shape(
                        kind="text", v=[a, b, max(h, 0.01)], text=t[:512], layer="文字"
                    )
                )
        if len(items) > 25000:
            raise ValueError("请分区域处理大图")
    return items, text, images


def dedup(items):
    unique = {}
    for s in items:
        key = tuple(round(v, 4) for v in s.v)
        if s.kind == "line":
            key = min(key, key[2:] + key[:2])
        unique[s.kind, key, s.text] = s
    return list(unique.values())


def pdf_template(items, text):
    # Accept visible dimension labels only if the measured paths agree.
    p = {}
    for k, label in LABELS.items():
        m = re.search(label + r"\s*(\d+(?:\.\d+)?)", text)
        if m:
            p[k] = float(m[1])
    kind = "plate" if "矩形钢板" in text else "flange" if "法兰端视图" in text else None
    if not kind or "参考图" in text:
        return
    try:
        d = build(kind, p, "PDF 文字与路径")
    except ValueError:
        return
    want = [s for s in d.items if s.kind == "circle"]
    got = [s for s in items if s.kind == "circle"]
    if not want or len(want) != len(got):
        return
    dx, dy = [min(s.v[i] for s in got) - min(s.v[i] for s in want) for i in range(2)]
    for s in d.items:
        x, y, *q = s.v
        if s.kind == "line":
            q[0] += dx
            q[1] += dy
        if not any(
            t.kind == s.kind
            and dist(t.v[:3], (x + dx, y + dy, *q)[:3]) < 0.08
            and (s.kind != "line" or abs(t.v[3] - q[1]) < 0.08)
            for t in items
        ):
            return
    d.overlay = [-dx, -dy]
    return d


def rectify(im):
    gray = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
    for c in sorted(
        cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0],
        key=cv2.contourArea,
        reverse=True,
    )[:1]:
        if not 0.35 * gray.size < cv2.contourArea(c) < 0.96 * gray.size:
            break
        a = cv2.approxPolyDP(c, cv2.arcLength(c, True) * 0.02, True).reshape(-1, 2)
        if len(a) != 4:
            break
        s = a.sum(axis=1)
        d = a[:, 1] - a[:, 0]
        p = a[[s.argmin(), d.argmin(), s.argmax(), d.argmax()]].astype(np.float32)
        w, h = int(dist(p[0], p[1])), int(dist(p[1], p[2]))
        if min(w, h) < 80:
            break
        matrix = cv2.getPerspectiveTransform(
            p, np.float32([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]])
        )
        return cv2.warpPerspective(im, matrix, (w, h))
    return im


def raster(im):
    gray = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    if gray.mean() < 115:
        gray = 255 - gray
    bw = cv2.threshold(
        cv2.GaussianBlur(gray, (3, 3), 0),
        0,
        255,
        cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU,
    )[1]
    contours, _ = cv2.findContours(bw, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    circles = []
    lines = []
    rects = []
    outlines = []
    H, W = gray.shape
    for c in sorted(contours, key=cv2.contourArea, reverse=True)[:3500]:
        area = cv2.contourArea(c)
        if area < 20:
            continue
        x, y, w, h = cv2.boundingRect(c)
        if w > 0.99 * W and h > 0.99 * H:
            continue
        (cx, cy), r = cv2.minEnclosingCircle(c)
        a = area / (np.pi * r * r)
        if 0.85 < w / h < 1.17 and a > 0.8:
            center = (cx, H - cy)
            old = next(
                (
                    s
                    for s in circles
                    if dist(s.v[:2], center) < max(3, r * 0.07)
                    and abs(s.v[2] - r) < max(5, r * 0.23)
                ),
                None,
            )
            if old:
                old.v[2] = (old.v[2] + r) / 2
            else:
                circles.append(Shape(kind="circle", v=[*center, r]))
        else:
            if area > 0.81 * w * h and w * h > gray.size * 0.065:
                rects.append((x, H - y - h + 1, w - 1, h - 1))
                outlines.append(c.reshape(-1, 2))
            poly = cv2.approxPolyDP(c, max(1.5, min(w, h) * 0.006), True).reshape(-1, 2)
            for u, v in zip(poly, np.roll(poly, -1, axis=0)):
                if dist(u, v) > 4:
                    lines.append(Shape(kind="line", v=[u[0], H - u[1], v[0], H - v[1]]))
    if rects and len(circles) >= 4:
        x, y, L, B = rects[0]
        if len(rects) > 1 and dist(rects[0], rects[1]) < min(L, B) * 0.08:
            x, y, L, B = np.mean(rects[:2], axis=0)
        outer = [
            s
            for s in circles
            if x < s.v[0] < x + L
            and y < s.v[1] < y + B
            and dist(s.v[:2], (x + L / 2, y + B / 2)) > min(L, B) * 0.23
        ]
        if len(outer) == 4:
            margins = [
                min(a - x, x + L - a, b - y, y + B - b)
                for a, b, r in [s.v for s in outer]
            ]
            if min(margins) > 0 and np.std(margins) < 0.04 * L:
                # Estimate fillet from 45-degree contour intercepts at all corners.
                radii = []
                xx, yy = outlines[0].T
                for u in (x, x + L):
                    for v in (H - y, H - y - B):
                        radii.append(np.min(abs(xx - u) + abs(yy - v)) / (2 - 2**0.5))
                center = [
                    s.v[2]
                    for s in circles
                    if dist(s.v[:2], (x + L / 2, y + B / 2)) < 0.05 * L
                ]
                p = dict(
                    length=L,
                    width=B,
                    corner_radius=max(0, np.median(radii)),
                    hole_edge_distance=np.mean(margins),
                    hole_diameter=2 * np.median([s.v[2] for s in outer]),
                    center_hole_diameter=2 * max(center, default=0),
                )
                try:
                    d = build("plate", p, "图像像素估算")
                    d.overlay = [-x, -y]
                    return d
                except ValueError:
                    pass
    if len(circles) >= 2 and circles[0].v[2] > 0.15 * min(W, H):
        x, y, r = circles[0].v
        inside = [s for s in circles[1:] if dist(s.v[:2], (x, y)) < 0.06 * r]
        holes = [s for s in circles[1:] if s not in inside]
        if len(inside) == 1 and (not holes or len(holes) >= 3):
            p = dict(outside=2 * r, center_hole_diameter=2 * inside[0].v[2])
            if holes:
                p.update(
                    pitch=2 * np.mean([dist(s.v[:2], (x, y)) for s in holes]),
                    count=len(holes),
                    hole_diameter=2 * np.mean([s.v[2] for s in holes]),
                )
            try:
                d = build("flange", p, "图像像素估算")
                d.overlay = [r - x, r - y]
                return d
            except ValueError:
                pass
    if not circles and not lines:
        raise ValueError("未找到清晰轮廓，请裁切、补充尺寸或使用视觉识别")
    return Design(items=dedup(circles + lines), source="图像轮廓")


def read(path, page_no, preview):
    d = None
    if path.suffix == ".pdf":
        with pdf.PdfDocument(path) as f:
            if not 1 <= page_no <= len(f):
                raise ValueError(f"共 {len(f)} 页，页码无效")
            page = f[page_no - 1]
            W, H = page.get_size()
            im = page.render(scale=min(4, 2600 / max(W, H))).to_numpy().copy()
            items, text, images = vectors(page)
            if items and (not images or sum(s.kind != "text" for s in items) > 4):
                d = pdf_template(items, text)
                if d:
                    d.overlay += [W * MM, H * MM]
                else:
                    d = Design(
                        items=dedup(items),
                        source="PDF 路径",
                        reference=True,
                        overlay=[0, 0, W * MM, H * MM],
                        review=["按纸面毫米提取，请核实比例、曲线、标注和填充"]
                        + (["混合 PDF 中位图仅显示在底图"] if images else []),
                    )
    else:
        im = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
        if im is None:
            raise ValueError("图片解码失败")
        if max(im.shape) > 2600:
            im = cv2.resize(im, None, fx=2600 / max(im.shape), fy=2600 / max(im.shape))
        im = rectify(im)
    cv2.imencode(".png", im)[1].tofile(preview)
    if not d:
        d = raster(im)
        d.reference = True
        d.review = ["像素估算，须校准并核对全部参数；细节可能遗漏"]
        d.overlay = (d.overlay or [0, 0]) + [im.shape[1], im.shape[0]]
    return d
