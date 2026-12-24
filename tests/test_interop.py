"""Manual opt-in. Starts AutoCAD 2026 and opens only disposable, generated files."""

import os

import pytest

from cad.design import interpret
from cad.output import export


@pytest.mark.skipif(
    os.environ.get("CAD_AGENT_LIVE") != "1", reason="explicit AutoCAD integration run"
)
def test_dwg_readback(tmp_path):
    d = interpret("长500宽300圆角R20安装孔直径20边距40中孔直径100")
    edited = interpret("长600安装孔直径25", d)
    for drawing, name in [(d, "样件"), (edited, "加长板")]:
        output = tmp_path / (name + ".dwg")
        assert export(output, drawing) == 6
        assert output.read_bytes()[:6] == b"AC1032"
