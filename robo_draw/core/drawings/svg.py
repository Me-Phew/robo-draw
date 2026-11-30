"""A drawing loaded from SVG paths."""

from __future__ import annotations

from pathlib import Path

import svgpathtools

from .base import Drawing

_UNIT_TO_MM = {
    "mm": 1.0,
    "cm": 10.0,
    "in": 25.4,
    "pt": 25.4 / 72.0,
    "pc": 25.4 / 6.0,
}


class SvgDrawing(Drawing):
    def load(self, path: Path) -> list:
        document = svgpathtools.Document(str(path))
        paths = list(document.paths())
        paths = _apply_document_units(paths, document.root)
        segments = []
        for path_item in paths:
            segments.extend(_split_discontinuous(path_item))
        return segments


def _apply_document_units(paths: list, root) -> list:
    """Map user units onto millimetres when the file states a physical width or height.

    A missing unit, or px, is left alone: many drawings already use 1 unit = 1 mm.
    Group transforms are already flattened by Document.paths().
    """
    viewbox = root.get("viewBox")
    if not viewbox:
        return paths
    parts = [float(value) for value in viewbox.replace(",", " ").split()]
    if len(parts) != 4 or parts[2] == 0 or parts[3] == 0:
        return paths
    vb_x, vb_y, vb_w, vb_h = parts
    scales = []
    width_mm = _length_to_mm(root.get("width") or "")
    height_mm = _length_to_mm(root.get("height") or "")
    if width_mm is not None:
        scales.append(width_mm / vb_w)
    if height_mm is not None:
        scales.append(height_mm / vb_h)
    if not scales:
        return paths
    scale = sum(scales) / len(scales)
    shift = complex(-vb_x * scale, -vb_y * scale)
    return [path.scaled(scale).translated(shift) for path in paths]


def _length_to_mm(value: str) -> float | None:
    text = value.strip().lower()
    if not text:
        return None
    for unit, factor in _UNIT_TO_MM.items():
        if text.endswith(unit):
            try:
                return float(text[: -len(unit)].strip()) * factor
            except ValueError:
                return None
    return None


def _split_discontinuous(path: svgpathtools.Path) -> list:
    """Split a path where a later segment does not start at the previous segment's end."""
    if not path:
        return []

    subpaths = []
    current = svgpathtools.Path()
    current.append(path[0])
    for index in range(1, len(path)):
        if abs(path[index - 1].end - path[index].start) > 1e-5:
            subpaths.append(current)
            current = svgpathtools.Path()
        current.append(path[index])
    subpaths.append(current)
    return subpaths
