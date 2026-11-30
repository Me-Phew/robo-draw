"""Wybór klasy rysunku po rozszerzeniu pliku."""

from __future__ import annotations

from pathlib import Path

from .base import Drawing
from .raster import RasterDrawing
from .svg import SvgDrawing

_BY_SUFFIX: dict[str, type[Drawing]] = {
    ".svg": SvgDrawing,
    ".png": RasterDrawing,
    ".jpg": RasterDrawing,
    ".jpeg": RasterDrawing,
}


def drawing_for(path: Path) -> Drawing:
    drawing_type = _BY_SUFFIX.get(path.suffix.lower())
    if drawing_type is None:
        raise ValueError(f"Plik {path.name} musi być SVG, PNG albo JPG.")
    return drawing_type()


__all__ = ["Drawing", "RasterDrawing", "SvgDrawing", "drawing_for"]
