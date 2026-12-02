"""Dense sheet-frame waypoints for driving the arm with joint moves only.

A joint move between two poses does not follow a straight line, so every motion of the plan is
split into short steps. Each step is later solved with IK on the PC and sent as MoveJ.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

from .planner import Motion


@dataclass(frozen=True)
class Waypoint:
    """Pen tip in the sheet frame, in millimetres. Z = 0 is the paper."""

    x: float
    y: float
    z: float

    @property
    def pen_down(self) -> bool:
        return abs(self.z) < 1e-9


def joint_waypoints(
    motions: list[Motion],
    to_mm: Callable[[complex], complex],
    clearance: float,
    entry: float,
    draw_step: float,
    travel_step: float,
) -> list[Waypoint]:
    """Turn plan motions into waypoints no further apart than draw_step on paper and travel_step in the air.

    The first and last waypoints sit `entry` mm above the travel height, so the long joint move
    from and to home ends well above the paper.
    """
    if draw_step <= 0 or travel_step <= 0:
        raise ValueError("steps must be positive")

    points: list[Waypoint] = []
    last: complex | None = None
    pen_down = False

    def go(xy: complex, z: float, step: float) -> None:
        if not points:
            points.append(Waypoint(xy.real, xy.imag, z))
            return
        start = points[-1]
        dx, dy, dz = xy.real - start.x, xy.imag - start.y, z - start.z
        count = math.ceil(math.sqrt(dx * dx + dy * dy + dz * dz) / step - 1e-9)
        for index in range(1, count + 1):
            t = index / count
            points.append(Waypoint(start.x + dx * t, start.y + dy * t, start.z + dz * t))

    for motion in motions:
        target = to_mm(motion.target)
        if motion.kind == "travel":
            if last is None:
                go(target, clearance + entry, travel_step)
            elif pen_down:
                go(last, clearance, travel_step)
            go(target, clearance, travel_step)
            go(target, 0.0, travel_step)
            pen_down = True
        elif motion.kind == "line":
            go(target, 0.0, draw_step)
        elif motion.kind == "arc" and last is not None and motion.via is not None:
            for point in arc_points(last, to_mm(motion.via), target, draw_step):
                points.append(Waypoint(point.real, point.imag, 0.0))
        elif motion.kind == "retract":
            if pen_down and last is not None:
                go(last, clearance, travel_step)
            pen_down = False
        last = target

    if points:
        end = points[-1]
        go(complex(end.x, end.y), clearance + entry, travel_step)
    return points


def arc_points(start: complex, via: complex, end: complex, step: float) -> list[complex]:
    """Points after `start` up to `end` on the circle through all three, at most `step` apart."""
    center = _circumcenter(start, via, end)
    if center is None:
        count = max(1, math.ceil(abs(end - start) / step - 1e-9))
        return [start + (end - start) * (index / count) for index in range(1, count + 1)]

    radius = abs(start - center)
    a0 = math.atan2(start.imag - center.imag, start.real - center.real)
    a1 = math.atan2(via.imag - center.imag, via.real - center.real)
    a2 = math.atan2(end.imag - center.imag, end.real - center.real)
    to_end = (a2 - a0) % (2 * math.pi)
    to_via = (a1 - a0) % (2 * math.pi)
    sweep = to_end if to_via <= to_end else to_end - 2 * math.pi

    count = max(1, math.ceil(abs(sweep) * radius / step - 1e-9))
    points = []
    for index in range(1, count):
        angle = a0 + sweep * index / count
        points.append(complex(center.real + radius * math.cos(angle), center.imag + radius * math.sin(angle)))
    points.append(end)
    return points


def _circumcenter(a: complex, b: complex, c: complex) -> complex | None:
    d = 2 * (a.real * (b.imag - c.imag) + b.real * (c.imag - a.imag) + c.real * (a.imag - b.imag))
    if abs(d) < 1e-9:
        return None
    a2, b2, c2 = abs(a) ** 2, abs(b) ** 2, abs(c) ** 2
    x = (a2 * (b.imag - c.imag) + b2 * (c.imag - a.imag) + c2 * (a.imag - b.imag)) / d
    y = (a2 * (c.real - b.real) + b2 * (a.real - c.real) + c2 * (b.real - a.real)) / d
    return complex(x, y)
