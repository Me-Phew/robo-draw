import tempfile
from pathlib import Path

import cv2
import numpy as np
import svgpathtools

from robo_draw.core.drawings import RasterDrawing, SvgDrawing, drawing_for


def test_png_rectangle_becomes_one_outline():
    image = np.full((80, 120, 3), 255, dtype=np.uint8)
    cv2.rectangle(image, (30, 20), (90, 60), (0, 0, 0), thickness=-1)
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "block.png"
        cv2.imwrite(str(path), image)
        drawing = drawing_for(path)
        assert isinstance(drawing, RasterDrawing)
        paths = drawing.load(path)
    assert len(paths) == 1
    assert abs(paths[0].start - paths[0].end) < 1.0
    xmin, xmax, ymin, ymax = paths[0].bbox()
    assert xmax - xmin > ymax - ymin


def test_jpeg_line_and_rejected_suffix():
    image = np.full((40, 40, 3), 255, dtype=np.uint8)
    cv2.line(image, (5, 20), (35, 20), (0, 0, 0), thickness=3)
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "stroke.jpg"
        cv2.imwrite(str(path), image)
        assert RasterDrawing().load(path)

    try:
        drawing_for(Path("notatka.txt"))
    except ValueError as exc:
        assert "JPG" in str(exc)
    else:
        raise AssertionError("zły sufiks powinien paść")


def test_svg_splits_a_gap():
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "two.svg"
        path.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg">'
            '<path d="M0 0 L10 0 M0 5 L10 5"/>'
            "</svg>",
            encoding="utf-8",
        )
        paths = SvgDrawing().load(path)
    assert len(paths) == 2
    assert all(isinstance(item, svgpathtools.Path) for item in paths)
