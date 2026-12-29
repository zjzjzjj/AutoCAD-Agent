"""Local image evidence for a vision reader. Never emit CAD from pixels."""

from itertools import pairwise

import cv2
import numpy as np
import pypdfium2 as pdf
from PIL import Image, ImageOps

from recognition.faithful import page_geometry


def pdf_evidence(page, img):
    """Use the same rotated page transform as PDF export, never trace bitmaps."""
    try:
        items, _, images, w, h = page_geometry(page, include_images=False)
    except (ValueError, pdf.PdfiumError, ZeroDivisionError):
        return {}
    evidence = {
        "pdf_labels": [],
        "pdf_lines": [],
        "pdf_curves": [],
        "pdf_images": images,
    }

    def px(x, y):
        return [round(x * img.width / w, 1), round((1 - y / h) * img.height, 1)]

    for item in items:
        a, b, t, *rest = item.v
        pt = px(a, b)
        if not (0 <= a <= w and 0 <= b <= h):
            continue
        if item.kind == "text" and len(evidence["pdf_labels"]) < 100:
            evidence["pdf_labels"].append(
                [item.text[:60], *pt, round(item.rotation, 1)]
            )
        elif (
            item.kind == "line"
            and len(evidence["pdf_lines"]) < 100
            and item.layer != "填充边界"
        ):
            end = px(t, rest[0])
            if max(abs(end[i] - pt[i]) for i in (0, 1)) > max(img.size) * 0.025:
                evidence["pdf_lines"].append(pt + end)
        elif item.kind in ("circle", "arc") and len(evidence["pdf_curves"]) < 40:
            evidence["pdf_curves"].append(
                [
                    item.kind,
                    *pt,
                    round(t * img.width / w, 1),
                    *[round(v, 2) for v in rest],
                ]
            )
    return evidence


def prepare(path, page, preview):
    info = {}
    if path.suffix.lower() == ".pdf":
        with pdf.PdfDocument(path) as doc:
            if page > len(doc):
                raise ValueError("PDF 页码超出范围")
            p = doc[page - 1]
            img = (
                p.render(scale=min(4, 3000 / max(p.get_size()))).to_pil().convert("RGB")
            )
            info["pdf_text"] = p.get_textpage().get_text_bounded()[:3000]
            info["pdf_objects"] = sum(1 for _ in p.get_objects())
            info.update(pdf_evidence(p, img))
    else:
        with Image.open(path) as original:
            try:
                original.seek(page - 1)
            except EOFError:
                raise ValueError("图片页码超出范围，请检查导入页码") from None
            if original.width * original.height > 50000000:
                raise ValueError("图像过大，请裁切至 5000 万像素以内")
            src = ImageOps.exif_transpose(original).convert("RGBA")
            img = Image.new("RGB", src.size, "white")
            img.paste(src, mask=src.getchannel("A"))
            img.thumbnail((3600, 3600))
    img.save(preview)
    gray = np.array(ImageOps.autocontrast(img.convert("L")))
    if np.median(gray) > 127:
        gray = 255 - gray
    ink = cv2.threshold(gray, 0, 255, cv2.THRESH_OTSU)[1]
    info.update(
        width=img.width, height=img.height, profiles=profiles(ink), rulers=rulers(ink)
    )
    return info


def profiles(ink):
    # Two kernels distinguish thin annotation strokes from closed material edges.
    out = []
    for kind in (1, 0):
        width = max(3, round(max(ink.shape) / 500))
        mask = cv2.morphologyEx(
            ink, cv2.MORPH_OPEN, cv2.getStructuringElement(kind, (width, width))
        )
        mask = cv2.morphologyEx(
            mask, cv2.MORPH_CLOSE, np.ones((width, width), np.uint8)
        )
        contours, tree = cv2.findContours(mask, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
        for i, c in enumerate(contours):
            if tree[0, i, 2] < 0 or cv2.contourArea(c) < ink.size * 0.0006:
                continue
            if max(
                cv2.contourArea(contours[j]) for j in np.where(tree[0, :, 3] == i)[0]
            ) < 0.45 * cv2.contourArea(c):
                continue
            x, y, w, h = cv2.boundingRect(c)
            if any(
                abs(x - a) + abs(y - b) + abs(w - u) + abs(h - v) < width * 5
                for a, b, u, v, _ in out
            ):
                continue
            poly = cv2.approxPolyDP(c, width * 2.8, True).reshape(-1, 2)
            if len(poly) > 45:
                continue
            fine = cv2.approxPolyDP(c, width * 0.65, True)
            mid = (x + w // 2, y + h // 2)
            if (
                0.92 < w / h < 1.08
                and len(fine) >= 8
                and 4 * np.pi * cv2.contourArea(c) / cv2.arcLength(c, True) ** 2 > 0.73
            ):
                hint = ["circle", *mid, round((w + h) / 2 - width)]
            elif len(poly) == 6 and 0.8 < w / h < 1.3:
                hint = ["hex", *mid, w - width]
            else:
                hint = poly.tolist()
            out.append((x, y, w, h, hint))
    return [r[-1] for r in sorted(out, key=lambda r: -r[2] * r[3])[:32]]


def rulers(ink):
    runs = []
    size = max(12, round(max(ink.shape) / 55))
    for image in (ink, ink.T):
        lines = cv2.morphologyEx(image, cv2.MORPH_OPEN, np.ones((1, size), np.uint8))
        runs.append(
            [
                (y + h // 2, x, x + w - 1, h)
                for x, y, w, h in map(
                    cv2.boundingRect,
                    cv2.findContours(lines, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[
                        0
                    ],
                )
                if h <= size * 0.4
            ]
        )
    result = []
    for k, image in enumerate((ink, ink.T)):
        for y, l, r, h in runs[k][:500]:
            if h > max(1, size * 0.16):
                continue
            ticks = sorted(
                x
                for x, a, b, _ in runs[1 - k]
                if l - 1 <= x <= r + 1 and a - 1 <= y <= b + 1
            )
            for a, b in pairwise(ticks):
                if b - a < size * 0.65 or min(y, len(image) - y) < 4:
                    continue
                # Both ends must have ink on the shoulders of a thin line.
                if not all(
                    np.count_nonzero(
                        image[
                            y - h : y + h + 1 : 2 * h, max(0, x - 8 * h) : x + 8 * h + 1
                        ]
                    )
                    >= 8 * h
                    for x in (a, b)
                ):
                    continue
                result.append(["xy"[k], a, b, y])
    return result[:120]


def strips(image, rulers):
    # Turn vertical lettering upright. Keep the entire span for short dimensions.
    import PIL.ImageDraw as draw

    sheet = Image.new("RGB", (4 * 340, ((len(rulers) + 3) // 4) * 118), "white")
    pen = draw.Draw(sheet)
    for i, (axis, a, b, y) in enumerate(rulers):
        pad = max(22, round(max(image.size) / 25))
        rect = (
            [a - pad, y - pad, b + pad * 2, y + 5]
            if axis == "x"
            else [y - pad, a - pad * 2, y + 5, b + pad]
        )
        # Mask adjacent labels where the number fits between the arrows.
        area = image.crop(
            (a, y - pad, b, y - 5) if axis == "x" else (y - pad, a, y - 5, b)
        )
        if area.width > 6 and area.height > 6:
            bw = np.asarray(area.convert("L"))
            foreground = np.abs(bw.astype(int) - np.median(bw)) > 90
            if np.count_nonzero(foreground[3:-3, 3:-3]) > 15:
                if axis == "x":
                    rect[0], rect[2] = a - 2, b + 2
                else:
                    rect[1], rect[3] = a - 2, b + 2
        crop = image.crop(rect)
        if axis == "y":
            crop = crop.transpose(Image.Transpose.ROTATE_270)
        crop = crop.resize((crop.width * 4, crop.height * 4))
        crop.thumbnail((285, 105))
        x = i % 4 * 340
        y = i // 4 * 118
        pen.text((x + 2, y + 40), str(i), fill="blue", font_size=24)
        sheet.paste(crop, (x + 43, y + 4))
    return sheet


def align(graph, info, values, disputes=None):
    """Match visual features to measured extension-line endpoints. No raster paths are emitted."""
    import copy
    import math
    from statistics import median

    graph = copy.deepcopy(graph)
    points = graph["points"].copy()
    # Filter malformed rows before indexing or doing arithmetic. Unknown
    # feature IDs are handled later, after geometric reassociation.
    from pydantic import TypeAdapter, ValidationError

    from recognition.redraw import Base, Kind

    reader = TypeAdapter(Base | tuple[Kind, str, str, float, float, float, float, str])
    parsed = []
    for i, row in enumerate(graph.get("dims", []), 1):
        try:
            parsed.append(list(reader.validate_python(row)))
        except ValidationError:
            graph.setdefault("issues", []).append(f"第 {i} 条标注格式异常，请核对原图")
    graph["dims"] = parsed
    # A model can swap the corners of a notch. Match the cyclic order to the
    # independent image evidence before fitting exact dimensions.
    profiles = info["profiles"]
    for path in graph.get("paths", []):
        if not path:
            continue
        # Some readers explicitly repeat the first vertex to close a loop.
        path[:] = [key for j, key in enumerate(path) if j == 0 or key != path[j - 1]]
        if len(path) > 1 and path[-1] == path[0]:
            path.pop()
        if any(key not in points for key in path):
            raise ValueError("轮廓引用了不存在的顶点，请核对点表")
        # Remove a spurious extension only if every other vertex of the loop
        # matches a distinct corner of an independently detected closed feature.
        for profile in profiles:
            if isinstance(profile[0], str) or len(profile) + 1 != len(path):
                continue
            matched = [
                min(path, key=lambda key: math.dist(points[key], p)) for p in profile
            ]
            if len(set(matched)) == len(profile) and all(
                math.dist(points[key], p) < 4 for key, p in zip(matched, profile)
            ):
                path[:] = matched
                break
        best = None
        for profile in profiles:
            if isinstance(profile[0], str) or len(profile) != len(path):
                continue
            for seq in (profile, profile[::-1]):
                for i in range(len(path)):
                    option = seq[i:] + seq[:i]
                    distances = [
                        math.dist(points[key], p) for key, p in zip(path, option)
                    ]
                    score = median(distances) + max(distances) * 0.05
                    if not best or score < best[0]:
                        best = (score, option)
        if best and best[0] < max(5, info["width"] * 0.008):
            points.update(zip(path, best[1]))
    used = {
        key
        for group in ("paths", "lines")
        for row in graph.get(group, [])
        for key in row
    }
    used.update(row[0] for k in ("circles", "arcs") for row in graph.get(k, []))
    used.update(key for row in graph.get("regular", []) for key in row[:3])
    # The reader can report a hole's width and vertices but omit its feature
    # record. Recover it only with matching endpoint AND closed-profile evidence.
    for i, profile in enumerate(profiles):
        if profile[0] != "hex":
            continue
        _, cx, cy, width = profile
        tol = max(3, width * 0.06)
        center = f"hex{i}"
        if center in points or any(
            math.dist(points[p], [cx, cy]) <= tol for p, *_ in graph.get("regular", [])
        ):
            continue
        for dim in graph.get("dims", []):
            if len(dim) < 3 or dim[0] != "x":
                continue
            a, b = dim[1:3]
            if a not in points or b not in points or a in used or b in used:
                continue
            left, right = sorted([a, b], key=lambda key: points[key][0])
            if (
                math.dist(points[left], [cx - width / 2, cy]) <= tol
                and math.dist(points[right], [cx + width / 2, cy]) <= tol
            ):
                points[center] = [cx, cy]
                graph.setdefault("regular", []).append([center, left, right, 6])
                used.update((center, left, right))
                break
    points = {k: v for k, v in points.items() if k in used}
    graph["points"] = points
    for d in graph.get("dims", []):
        if d[0] != "angle":
            continue
        options = []
        for path in graph.get("paths", []):
            for a, c, b in zip(path[-1:] + path[:-1], path, path[1:] + path[:1]):
                x, y = points[c]
                u, v = [math.atan2(points[p][1] - y, points[p][0] - x) for p in (a, b)]
                if (
                    abs(abs(math.degrees(math.remainder(u - v, 2 * math.pi))) - d[3])
                    < 4
                ):
                    options.append((math.dist([x, y], d[4:6]), a, b, c))
        if options:
            dist, a, b, c = min(options)
            if dist < max(info["width"], info["height"]) * 0.18:
                d[1:3] = [a, b]
                d[7:] = [c]
    return bind_rulers(graph, info, values, disputes)


def bind_rulers(graph, info, values, disputes=None, whole=None):
    """Resolve projected distances against real vertices, never scale numbers from pixels."""
    from statistics import median

    points = graph["points"]
    rulers = info["rulers"]
    if len(values) != len(rulers) or len(rulers) < 3:
        return graph
    values = [
        float(v) if v and str(v).replace(".", "", 1).isdigit() else None for v in values
    ]
    ratios = [(b - a) / v for (_, a, b, _), v in zip(rulers, values) if v]
    if not ratios:
        return graph
    scale = median(ratios)
    found = []
    disputed = []

    def nearest(t, axis, line):
        def score(key):
            p = points[key]
            return abs(p[axis] - t) + min(5, abs(p[1 - axis] - line) * 0.035)

        return min(points, key=score)

    for index, ((k, a, b, line), val) in enumerate(zip(rulers, values)):
        axis = int(k == "y")
        start, end = nearest(a, axis, line), nearest(b, axis, line)
        local_value = val
        global_values = {
            float(d[3])
            for d in graph["dims"]
            if d[0] == k
            and {d[1], d[2]} == {start, end}
            and not any(
                other == k
                and abs(d[5 - axis] - baseline) + 5 < abs(d[5 - axis] - line)
                and lo - 3 <= d[4 + axis] <= hi + 3
                and abs((hi - lo) - d[3] * scale) < 4
                for other, lo, hi, baseline in rulers
            )
        }
        if whole and index in whole:
            global_values.add(whole[index])
        if whole is None and (
            not val or abs(b - a - val * scale) > max(3.5, val * scale * 0.04)
        ):
            options = {
                float(d[3])
                for d in graph["dims"]
                if d[0] == k
                and (
                    abs(float(d[5 - axis]) - line) < 24 or {d[1], d[2]} == {start, end}
                )
                and abs(float(d[3]) * scale - (b - a)) < 4
            }
            if len(options) == 1:
                val = options.pop()
            if not val:
                continue

        if not val:
            continue
        if start == end or max(
            abs(points[key][axis] - t) for key, t in [(start, a), (end, b)]
        ) > max(4, 0.006 * info["width"]):
            if whole is not None:
                graph["issues"].append(
                    f"第 {index + 1} 个候选标注 {val:g} 无法找到两个端点"
                )
            continue
        if (
            found
            and (k, line, val) == (found[-1][0], found[-1][5 - axis], found[-1][3])
            and found[-1][2] == start
            and b - a < scale * val * 1.6
            and val * scale < 12
        ):
            continue
        conf = (
            0.96 if abs(b - a - val * scale) <= max(3.5, val * scale * 0.04) else 0.55
        )
        x, y = [(a + b) / 2, line] if not axis else [line, (a + b) / 2]
        if local_value and global_values and global_values != {local_value}:
            # Geometric scale can select a proposal, but cannot settle two
            # explicit readings of the same pair of extension lines.
            conf = 0.5
            disputed.append(
                {
                    "position": [k, x, y],
                    "whole": sorted(global_values),
                    "crop": local_value,
                }
            )
        found.append([k, start, end, val, x, y, conf])
    linear = [d for d in graph["dims"] if d[0] in ("x", "y")]
    if len(found) < max(3, 0.8 * len(linear)):
        return graph
    if disputes is not None:
        disputes.extend(disputed)
    if len(found) < len(linear):
        graph.setdefault("issues", []).append(
            "整图与局部识别的尺寸数量不一致，请检查遗漏或重复。"
        )
    graph["dims"] = found + [d for d in graph["dims"] if d[0] not in ("x", "y")]
    return graph
