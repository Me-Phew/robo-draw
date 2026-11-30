"""Obrys ciemnego rysunku z PNG albo JPG."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import svgpathtools

from .base import Drawing

# Dłuższy bok przy skali 1, zanim --setup wpasuje rysunek w kartkę.
LONG_SIDE_MM = 200.0
MAX_SIDE_PX = 700


class RasterDrawing(Drawing):
    def __init__(self, max_side_px: int = MAX_SIDE_PX):
        self._max_side_px = max_side_px

    def load(self, path: Path) -> list:
        """Zamienia ciemny tusz na zamknięte obrysy. Jasne tło zostaje puste."""
        gray = _load_gray(path)
        height, width = gray.shape[:2]
        long_side = max(height, width)
        if long_side > self._max_side_px:
            factor = self._max_side_px / long_side
            gray = cv2.resize(
                gray,
                (max(1, int(width * factor)), max(1, int(height * factor))),
                interpolation=cv2.INTER_AREA,
            )
        if float(np.mean(gray)) < 80.0:
            gray = 255 - gray

        blurred = cv2.GaussianBlur(gray, (5, 5), 0)
        _level, ink = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        contours, _hierarchy = cv2.findContours(ink, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        paths = []
        for contour in contours:
            length = cv2.arcLength(contour, True)
            if length < 8.0 or cv2.contourArea(contour) < 6.0:
                continue
            approx = cv2.approxPolyDP(contour, max(1.0, 0.004 * length), True)
            if len(approx) < 3:
                continue
            points = [complex(float(point[0][0]), float(point[0][1])) for point in approx]
            if abs(points[0] - points[-1]) > 1e-6:
                points.append(points[0])
            segments = [svgpathtools.Line(start, end) for start, end in zip(points, points[1:])]
            if segments:
                paths.append(svgpathtools.Path(*segments))
        if not paths:
            raise ValueError(
                f"W {path.name} nie ma ciemnego rysunku na jasnym tle. "
                "Zdjęcie z dużą ilością szarości zamienia się w plamę, a nie w kreskę."
            )

        height, width = gray.shape[:2]
        mm_per_px = LONG_SIDE_MM / max(height, width)
        return [item.scaled(mm_per_px) for item in paths]


def _load_gray(path: Path) -> np.ndarray:
    image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if image is None:
        raise ValueError(f"Nie da się odczytać obrazu {path}.")
    if image.ndim == 2:
        return image
    if image.shape[2] == 4:
        color = image[:, :, :3].astype(np.float32)
        alpha = image[:, :, 3:4].astype(np.float32) / 255.0
        flattened = color * alpha + 255.0 * (1.0 - alpha)
        image = flattened.astype(np.uint8)
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
