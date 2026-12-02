import math

import svgpathtools

from robo_draw.core.joint_path import Waypoint, arc_points, joint_waypoints
from robo_draw.core.planner import Motion, plan_drawing


def _identity(point: complex) -> complex:
    return point


def _steps(points: list[Waypoint]) -> list[float]:
    return [
        math.dist((a.x, a.y, a.z), (b.x, b.y, b.z))
        for a, b in zip(points, points[1:])
    ]


def test_line_is_split_on_paper_and_lifted_between_strokes():
    motions = [
        Motion("travel", 0j),
        Motion("line", 10 + 0j, pen_down=True),
        Motion("travel", 10 + 40j),
        Motion("line", 0 + 40j, pen_down=True),
        Motion("retract", 0 + 40j),
    ]
    points = joint_waypoints(motions, _identity, clearance=10, entry=50, draw_step=2, travel_step=20)

    assert points[0] == Waypoint(0, 0, 60)
    assert points[-1] == Waypoint(0, 40, 60)
    on_paper = [p for p in points if p.pen_down]
    assert len(on_paper) == 1 + 5 + 1 + 5
    assert all(p.z >= 0 for p in points)

    for a, b in zip(points, points[1:]):
        step = math.dist((a.x, a.y, a.z), (b.x, b.y, b.z))
        limit = 2 if a.pen_down and b.pen_down else 20
        assert step <= limit + 1e-9

    # Between the two strokes the pen goes up at (10, 0), across at clearance, and down at (10, 40).
    first_end = points.index(Waypoint(10, 0, 0))
    assert points[first_end + 1] == Waypoint(10, 0, 10)
    assert Waypoint(10, 40, 10) in points
    assert all(p.z == 10 for p in points[first_end + 1 : points.index(Waypoint(10, 40, 10)) + 1])


def test_arc_points_follow_the_circle_in_the_via_direction():
    start, via, end = 10 + 0j, 10j, -10 + 0j
    points = arc_points(start, via, end, step=1.0)
    assert points[-1] == end
    assert all(abs(abs(p) - 10) < 1e-9 for p in points)
    assert all(p.imag >= -1e-9 for p in points)
    assert max(abs(b - a) for a, b in zip([start] + points, points)) <= 1.0 + 1e-9

    lower = arc_points(start, -10j, end, step=1.0)
    assert all(p.imag <= 1e-9 for p in lower)


def test_collinear_arc_falls_back_to_a_line():
    points = arc_points(0j, 5 + 0j, 10 + 0j, step=2.0)
    assert points == [2 + 0j, 4 + 0j, 6 + 0j, 8 + 0j, 10 + 0j]


def test_mapping_and_circle_plan():
    radius = 20
    arcs = []
    for i in range(4):
        a0, a1 = i * math.pi / 2, (i + 1) * math.pi / 2
        arcs.append(
            svgpathtools.Arc(
                complex(radius * math.cos(a0), radius * math.sin(a0)),
                radius + radius * 1j,
                0,
                False,
                True,
                complex(radius * math.cos(a1), radius * math.sin(a1)),
            )
        )
    plan = plan_drawing([svgpathtools.Path(*arcs)], scale=1.0)

    def to_mm(point: complex) -> complex:
        return complex(100 + point.real * 2, -(100 + point.imag * 2))

    points = joint_waypoints(plan.motions, to_mm, clearance=10, entry=50, draw_step=1, travel_step=20)
    on_paper = [p for p in points if p.pen_down]
    center = complex(100, -100)
    assert all(abs(abs(complex(p.x, p.y) - center) - 2 * radius) < 1e-6 for p in on_paper)
    assert len(on_paper) >= math.ceil(2 * math.pi * 2 * radius)
