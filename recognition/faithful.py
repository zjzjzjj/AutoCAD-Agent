"""Trace visible boundaries without normalising the source into an object template."""

from ctypes import byref, c_float, c_int
from math import atan2, degrees, dist, hypot

import cv2
import numpy as np
import pypdfium2 as pdf
import pypdfium2.raw as raw

from cad.design import Design, Shape
from recognition.read import MM, path_shapes


def ink(im):
    if im.ndim == 2:
        gray = im
    elif im.shape[2] == 4:
        a = im[:, :, 3].astype(float) / 255
        gray = (cv2.cvtColor(im, cv2.COLOR_BGRA2GRAY) * a + 255 * (1 - a)).astype(
            np.uint8
        )
    else:
        gray = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    border = np.hstack([gray[0], gray[-1], gray[:, 0], gray[:, -1]])
    if np.median(border) < 115:
        gray = 255 - gray
    return cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]


def trace(im, transform, tag):
    mask = ink(im)
    contours, tree = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if len(contours) > 30000:
        raise ValueError("照片细节过多，请裁剪到图纸区域")
    items = []
    for ix, c in enumerate(contours):
        if cv2.arcLength(c, True) < 2:
            continue
        poly = cv2.approxPolyDP(c, 0.9, True).reshape(-1, 2)
        if len(poly) < 2:
            continue
        layer = "内轮廓" if tree[0, ix, 3] >= 0 else "外轮廓"
        pts = [transform(float(x) + 0.5, float(y) + 0.5) for x, y in poly]
        seen = set()
        for j, (u, v) in enumerate(zip(pts, pts[1:] + pts[:1])):
            if dist(u, v) < 1e-7 or (v, u) in seen:
                continue
            seen.add((u, v))
            items.append(
                Shape(kind="line", v=[*u, *v], uid=f"{tag}:{ix}:{j}", layer=layer)
            )
            if len(items) > 25000:
                raise ValueError("提取超过 25000 个实体，请分区转换")
    return items


def dash(obj, paths, scale):
    count = raw.FPDFPageObj_GetDashCount(obj)
    if count <= 0 or count > 100:
        return paths
    if any(s.kind != "line" for s in paths):
        return paths
    values = (c_float * count)()
    phase = c_float()
    if not raw.FPDFPageObj_GetDashArray(obj, values, count):
        return paths
    raw.FPDFPageObj_GetDashPhase(obj, byref(phase))
    pattern = [max(0.01, v * scale) for v in values] * (2 if count % 2 else 1)
    offset = phase.value * scale % sum(pattern)
    index = 0
    while offset >= pattern[index]:
        offset -= pattern[index]
        index = (index + 1) % len(pattern)
    remaining = pattern[index] - offset
    result = []
    for row in paths:
        x, y, X, Y = row.v
        size = hypot(X - x, Y - y)
        if size / min(pattern) > 1e6:
            raise ValueError("虚线密度过高")
        pos = 0
        while pos < size:
            step = min(remaining, size - pos)
            if index % 2 == 0 and step > 1e-7:
                a, b = pos / size, (pos + step) / size
                result.append(
                    Shape(
                        kind="line",
                        v=[
                            x + (X - x) * a,
                            y + (Y - y) * a,
                            x + (X - x) * b,
                            y + (Y - y) * b,
                        ],
                        layer="虚线",
                    )
                )
                if len(result) > 25000:
                    raise ValueError("虚线超出数量上限")
            pos += step
            remaining -= step
            if remaining <= 1e-7:
                index = (index + 1) % len(pattern)
                remaining = pattern[index]
    return result


def page_geometry(page, *, include_images=True):
    x0, y0, x1, y1 = page.get_bbox()
    angle = page.get_rotation()
    w, h = page.get_size()
    forms = {}
    items = []
    notes = []
    textpage = page.get_textpage()
    images = 0
    for ix, obj in enumerate(page.get_objects(textpage=textpage)):
        matrices = [obj.get_matrix()] + [forms[i] for i in reversed(range(obj.level))]

        def point(x, y):
            for m in matrices:
                x, y = m.on_point(x, y)
            X, Y = {
                0: (x - x0, y - y0),
                90: (y - y0, x1 - x),
                180: (x1 - x, y1 - y),
                270: (y1 - y, x - x0),
            }[angle]
            return X * MM, Y * MM

        tag = f"pdf-{ix}"
        if obj.type == raw.FPDF_PAGEOBJ_FORM:
            forms[obj.level] = matrices[0]
        elif obj.type == raw.FPDF_PAGEOBJ_PATH:
            fill, stroke = c_int(), c_int()
            if (
                raw.FPDFPath_GetDrawMode(obj, byref(fill), byref(stroke))
                and not fill.value
                and not stroke.value
            ):
                continue
            rows = path_shapes(obj, point)
            if fill.value:
                notes.append("填充仅恢复边界，请核对孔洞及遮挡")
                for s in rows:
                    s.layer = "填充边界"
            if raw.FPDFPageObj_GetDashCount(obj) > 0 and any(
                r.kind != "line" for r in rows
            ):
                notes.append("曲线虚线按连续曲线保留")
            for j, s in enumerate(dash(obj, rows, dist(point(0, 0), point(1, 0)))):
                s.uid = f"{tag}:{j}"
                items.append(s)
        elif obj.type == raw.FPDF_PAGEOBJ_TEXT:
            t = obj.extract().strip()
            if not t:
                continue
            x, y = point(0, 0)
            u, v = point(1, 0)
            height = dist((x, y), point(0, obj.get_font_size()))
            items.append(
                Shape(
                    kind="text",
                    text=t[:512],
                    v=[x, y, max(0.01, height)],
                    layer="文字",
                    rotation=degrees(atan2(v - y, u - x)),
                    uid=tag,
                )
            )
            if len(t) > 512:
                notes.append("超长文字存在截断")
        elif obj.type == raw.FPDF_PAGEOBJ_IMAGE:
            images += 1
            if not include_images:
                continue
            try:
                bitmap = obj.get_bitmap()
                im = bitmap.to_numpy().copy()
                H, W = im.shape[:2]
                if max(H, W) > 3000:
                    im = cv2.resize(im, None, fx=3000 / max(W, H), fy=3000 / max(W, H))
                    H, W = im.shape[:2]
                items += trace(im, lambda x, y: point(x / W, 1 - y / H), tag)
            except (pdf.PdfiumError, cv2.error, ValueError):
                notes.append(
                    "未转换图片区域，左下基准 (%.2f, %.2f) 纸面 mm" % point(0, 0)
                )
        else:
            notes.append("有不支持的 PDF 页面对象，请查看差异")
        if len(items) > 25000:
            raise ValueError("超过 25000 个实体，请分区转换")
    return items, list(dict.fromkeys(notes)), images, w * MM, h * MM


def read_faithful(path, page_no, preview):
    notes = []
    if path.suffix.lower() == ".pdf":
        with pdf.PdfDocument(path) as doc:
            if not 1 <= page_no <= len(doc):
                raise ValueError(f"共 {len(doc)} 页，页码无效")
            page = doc[page_no - 1]
            im = (
                page.render(scale=min(4, 2600 / max(page.get_size()))).to_numpy().copy()
            )
            items, notes, images, w, h = page_geometry(page)
            source = "原样复刻 · PDF" + (" 含位图" if images else "")
            notes.insert(0, "单位为纸面 mm，请校准实物比例。遮挡、裁切及字体需复核。")
    else:
        im = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
        if im is None:
            raise ValueError("图片解码失败")
        if im.dtype != np.uint8:
            im = cv2.convertScaleAbs(im, alpha=255 / np.iinfo(im.dtype).max)
        h, w = im.shape[:2]
        if max(w, h) > 4200:
            im = cv2.resize(im, None, fx=4200 / max(w, h), fy=4200 / max(w, h))
            notes.append("按缩略图提取，坐标换算为原图像素")
        items = trace(
            im, lambda x, y: (x * w / im.shape[1], h - y * h / im.shape[0]), "raster"
        )
        source = "原样复刻 · 图片"
        notes.insert(0, "单位为像素，请用已知距离校准。保留笔画边界，文字按轮廓处理。")
    if not items:
        raise ValueError("未能提取有效图元，请检查页面、对比度或裁剪范围")
    cv2.imencode(".png", im)[1].tofile(preview)
    return Design(
        items=items,
        source=source,
        overlay=[0, 0, w, h],
        review=notes,
        reference=True,
        stats={
            "线段": sum(s.kind == "line" for s in items),
            "曲线": sum(s.kind in ("arc", "circle") for s in items),
            "可编辑文字": sum(s.kind == "text" for s in items),
        },
    )


def comparison(d, path):
    im = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
    src = ink(im)
    shape = np.zeros_like(src)
    h, w = shape.shape
    x, y, W, H = d.overlay

    def pt(u, v):
        return (round((u - x) * w / W), round(h - (v - y) * h / H))

    for item in d.items:
        a, b, r, *tail = item.v
        if item.kind == "line":
            cv2.line(shape, pt(a, b), pt(r, tail[0]), 255)
        if item.kind in ("arc", "circle"):
            start, end = tail or [0, 360]
            if end < start:
                end += 360
            cv2.ellipse(
                shape,
                pt(a, b),
                (round(r * w / W), round(r * h / H)),
                0,
                -end,
                -start,
                255,
            )
    # Compare edge pixels, not filled interiors. Text remains highlighted for inspection.
    edge = cv2.subtract(src, cv2.erode(src, np.ones((3, 3), np.uint8)))
    tol = np.ones((5, 5), np.uint8)
    diff = np.zeros((h, w, 4), np.uint8)
    diff[(edge > 0) & (cv2.dilate(shape, tol) == 0)] = [40, 85, 255, 255]
    diff[(shape > 0) & (cv2.dilate(src, tol) == 0)] = [255, 190, 0, 255]
    return cv2.imencode(".png", diff)[1].tobytes()
