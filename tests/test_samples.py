"""Deterministic synthetic acceptance fixtures; these do not measure real-image F1."""

import math

import pytest

from cad.design import Design, Shape, build, interpret
from cad.output import export, read_dxf


@pytest.mark.parametrize("i", range(100))
def test_sample(i, tmp_path):
    if i < 30:
        d = build(
            "plate",
            dict(
                length=160 + 11 * i,
                width=100 + 3 * i,
                corner_radius=i % 12,
                center_hole_diameter=10 + i,
                hole_diameter=6,
                hole_edge_distance=12,
            ),
        )
        assert d.items[-1].v == [(160 + 11 * i) / 2, (100 + 3 * i) / 2, (10 + i) / 2]
    elif i < 50:
        count = 4 + i % 12
        d = build(
            "flange",
            dict(
                outside=200 + i,
                center_hole_diameter=90,
                pitch=165,
                hole_diameter=9 + i % 6,
                count=count,
            ),
        )
        assert len(d.items) == count + 2
        for c in d.items[1:-1]:
            assert math.isclose(math.dist(c.v[:2], [(200 + i) / 2] * 2), 82.5)
    elif i < 70:
        d = Design(
            items=[
                Shape(kind="line", v=[-i, 0, 2 * i, i]),
                Shape(kind="arc", v=[0, 0, i, 10, 270]),
                Shape(kind="circle", v=[2 * i, i, i / 4]),
            ]
        )
    elif i < 85:
        d = interpret(f"长{i}米宽8米的四房实验室")
        assert d.reference and d.stats["房间投影面积合计 m²"] == i * 8
    else:
        with pytest.raises(ValueError):
            interpret(
                [
                    f"长{i}宽20安装孔直径10",
                    f"长{i}宽20中孔直径100",
                    f"长{i}宽20长{i + 1}",
                ][i % 3]
            )
        return
    path = tmp_path / f"验收{i}.dxf"
    export(path, d)
    read_dxf(path, d)
