"""A drawing loaded from SVG paths."""

from __future__ import annotations

from pathlib import Path

import svgpathtools

from .base import Drawing


class SvgDrawing(Drawing):
    def load(self, path: Path) -> list:
        paths, *_rest = svgpathtools.svg2paths(str(path))
        segments = []
        for path_item in paths:
            segments.extend(_split_discontinuous(path_item))
        return segments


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
