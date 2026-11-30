import math

import svgpathtools

from robo_draw.core.planner import plan_drawing


def _circle_path(radius: float, center: complex = 0j) -> svgpathtools.Path:
    """A full circle made of four arcs, the way a typical emoji is built."""
    arcs = []
    for i in range(4):
        a0 = i * math.pi / 2
        a1 = (i + 1) * math.pi / 2
        start = center + complex(radius * math.cos(a0), radius * math.sin(a0))
        end = center + complex(radius * math.cos(a1), radius * math.sin(a1))
        arcs.append(svgpathtools.Arc(start, radius + radius * 1j, 0, False, True, end))
    return svgpathtools.Path(*arcs)


def _smile() -> svgpathtools.Path:
    return svgpathtools.Path(svgpathtools.Arc(complex(-10, 0), 10 + 10j, 0, False, True, complex(10, 0)))


def test_emoji_primitives_and_order():
    eye = _circle_path(4, complex(-12, 8))
    other = _circle_path(4, complex(12, 8))
    face = _circle_path(30)
    smile = _smile()
    speck = svgpathtools.Path(svgpathtools.Line(0j, 0.2 + 0.1j))
    plan = plan_drawing([face, eye, smile, speck, other], scale=1.0, resolution=1.0)

    kinds = [stroke.kind for stroke in plan.strokes]
    assert kinds.count("circle") == 3
    assert "arc" in kinds
    assert "point" in kinds

    circle_moves = [motion for motion in plan.motions if motion.kind == "arc"]
    assert len(circle_moves) >= 6

    travels = [motion for motion in plan.motions if motion.kind == "travel"]
    assert travels
    assert plan.motions[-1].kind == "retract"


def test_mesh_keeps_boundary_only():
    triangles = []
    for i in range(6):
        for j in range(4):
            x, y = float(i * 10), float(j * 10)
            a, b, c, d = complex(x, y), complex(x + 10, y), complex(x + 10, y + 10), complex(x, y + 10)
            triangles.append(svgpathtools.Path(svgpathtools.Line(a, b), svgpathtools.Line(b, c), svgpathtools.Line(c, a)))
            triangles.append(svgpathtools.Path(svgpathtools.Line(a, c), svgpathtools.Line(c, d), svgpathtools.Line(d, a)))

    plan = plan_drawing(triangles, scale=1.0, resolution=1.0)
    assert len(plan.strokes) < 20
    assert all(stroke.kind in ("line", "polyline") for stroke in plan.strokes)
    drawn = sum(1 for motion in plan.motions if motion.pen_down)
    assert drawn < 40


def test_sheet_frame_points_up():
    from robo_draw.core.sheet_setup import frame_matrix

    flat = frame_matrix((0, 0, 10), (100, 0, 10), (0, 80, 10))
    assert abs(flat[0][3]) < 1e-6
    assert abs(flat[2][3] - 10) < 1e-6
    assert flat[0][0] > 0.99
    assert flat[2][2] > 0.99

    mirrored = frame_matrix((0, 0, 0), (50, 0, 0), (0, -40, 0))
    assert mirrored[2][2] > 0.99


def test_sheet_size_and_fit():
    from robo_draw.core.sheet_setup import fit_paths, sheet_bounds, sheet_extents

    width, height, sign = sheet_extents((0, 0, 10), (200, 0, 10), (0, 100, 10))
    assert abs(width - 200) < 1e-6
    assert abs(height - 100) < 1e-6
    assert sign == 1.0

    width, height, sign = sheet_extents((0, 0, 0), (50, 0, 0), (0, -40, 0))
    assert abs(width - 50) < 1e-6
    assert abs(height - 40) < 1e-6
    assert sign == -1.0

    stored = sheet_bounds(
        {"points_mm": {"origin": [0, 0, 10], "x": [200, 0, 10], "y": [0, 100, 10]}}
    )
    assert stored is not None
    assert abs(stored[0] - 200) < 1e-6

    drawing = svgpathtools.Path(svgpathtools.Line(10 + 20j, 110 + 70j))
    fitted, scale, inset, svg_w, svg_h = fit_paths([drawing], 200, 100, None, margin=0)
    assert abs(svg_w - 100) < 1e-6
    assert abs(svg_h - 50) < 1e-6
    assert abs(scale - 2.0) < 1e-6
    assert inset == 0
    assert abs(fitted[0].start) < 1e-6

    _, capped, _, _, _ = fit_paths([drawing], 200, 100, 5.0, margin=0)
    assert abs(capped - 2.0) < 1e-6

    _, smaller, _, _, _ = fit_paths([drawing], 200, 100, 0.5, margin=0)
    assert abs(smaller - 0.5) < 1e-6


def test_straight_stroke_is_one_line():
    path = svgpathtools.Path(svgpathtools.Line(0j, 40 + 0j))
    plan = plan_drawing([path], scale=1.0)
    assert [stroke.kind for stroke in plan.strokes] == ["line"]
    assert [motion.kind for motion in plan.motions] == ["travel", "line", "retract"]


def test_square_keeps_corners():
    square = svgpathtools.Path(
        svgpathtools.Line(0j, 100 + 0j),
        svgpathtools.Line(100 + 0j, 100 + 100j),
        svgpathtools.Line(100 + 100j, 100j),
        svgpathtools.Line(100j, 0j),
    )
    plan = plan_drawing([square], scale=1.0, resolution=1.0)
    points = plan.strokes[0].points
    assert any(abs(point - 100) < 1e-6 for point in points)
    assert any(abs(point - (100 + 100j)) < 1e-6 for point in points)


def test_zigzag_keeps_vertices():
    corners = [complex(index * 5, 5 if index % 2 else 0) for index in range(200)]
    path = svgpathtools.Path(*[svgpathtools.Line(a, b) for a, b in zip(corners, corners[1:])])
    plan = plan_drawing([path], scale=1.0, resolution=1.0)
    assert plan.strokes[0].kind == "polyline"
    assert len(plan.strokes[0].points) >= 190


def test_resolution_still_changes_a_long_curve():
    from robo_draw.core.planner import _samples

    curve = svgpathtools.Path(svgpathtools.CubicBezier(0j, 30 + 80j, 70 - 80j, 100 + 0j))
    coarse = _samples(curve, 1.0, 20.0)
    fine = _samples(curve, 1.0, 1.0)
    assert len(fine) > len(coarse)
    assert abs(fine[0]) < 1e-6
    assert abs(fine[-1] - 100) < 1e-6


def test_parallel_lines_are_not_joined_across_a_gap():
    first = svgpathtools.Path(svgpathtools.Line(0j, 50 + 0j))
    second = svgpathtools.Path(svgpathtools.Line(2.5j, 50 + 2.5j))
    plan = plan_drawing([first, second], scale=1.0, join_mm=0.4)
    kinds = [motion.kind for motion in plan.motions]
    assert kinds == ["travel", "line", "travel", "line", "retract"]
    assert abs(plan.motions[2].target - (50 + 2.5j)) < 1e-6
    assert abs(plan.motions[3].target - 2.5j) < 1e-6


def test_small_gap_is_drawn_and_a_dot_is_not_swallowed():
    line = svgpathtools.Path(svgpathtools.Line(0j, 50 + 0j))
    nearby = svgpathtools.Path(svgpathtools.Line(50 + 0.2j, 50.1 + 0.2j))
    connected = plan_drawing(
        [line, svgpathtools.Path(svgpathtools.Line(50 + 0.2j, 80 + 0.2j))],
        scale=1.0,
        join_mm=0.4,
    )
    pen_down = [motion for motion in connected.motions if motion.pen_down]
    assert any(abs(motion.target - (50 + 0.2j)) < 1e-6 for motion in pen_down)

    dotted = plan_drawing([line, nearby], scale=1.0, join_mm=0.4)
    travels = [motion for motion in dotted.motions if motion.kind == "travel"]
    assert len(travels) == 2


def test_order_starts_near_the_corner_and_a_circle_starts_near_the_cursor():
    far = svgpathtools.Path(svgpathtools.Line(80 + 80j, 90 + 80j))
    near = svgpathtools.Path(svgpathtools.Line(1 + 0j, 8 + 0j))
    plan = plan_drawing([far, near], scale=1.0)
    assert abs(plan.strokes[0].start - (1 + 0j)) < 1e-6

    circle = _circle_path(5, 40 + 0j)
    lead = svgpathtools.Path(svgpathtools.Line(0j, 20 + 0j))
    plan = plan_drawing([circle, lead], scale=1.0)
    assert plan.strokes[0].kind == "line"
    assert plan.strokes[1].kind == "circle"
    assert abs(plan.strokes[1].start - (35 + 0j)) < 0.5


def test_scale_must_be_positive():
    path = svgpathtools.Path(svgpathtools.Line(0j, 10 + 0j))
    try:
        plan_drawing([path], scale=0)
    except ValueError as exc:
        assert "positive" in str(exc)
    else:
        raise AssertionError("scale 0 should fail")


def test_sheet_centers_and_rotates():
    from robo_draw.core.sheet_setup import fit_paths

    block = svgpathtools.Path(svgpathtools.Line(0j, 10 + 10j))
    fitted, scale, _inset, _w, _h = fit_paths([block], 100, 80, None, margin=0)
    assert abs(scale - 8.0) < 1e-6
    assert abs(fitted[0].start.real - 1.25) < 1e-6
    assert abs(fitted[0].start.imag) < 1e-6

    wide = svgpathtools.Path(svgpathtools.Line(0j, 100 + 0j))
    fitted, scale, *_rest = fit_paths([wide], 40, 120, None, margin=0)
    assert scale > 1.0
    span = fitted[0].end - fitted[0].start
    assert abs(span.imag) > abs(span.real)


def test_preview_reports_pen_down_length():
    from robo_draw.core.planner import motion_lengths_mm, motions_to_svg

    path = svgpathtools.Path(svgpathtools.Line(0j, 40 + 0j))
    plan = plan_drawing([path], scale=2.0)
    drawn, travel = motion_lengths_mm(plan.motions, 2.0)
    assert abs(drawn - 80.0) < 1e-6
    assert travel == 0.0
    assert "stroke=\"#111\"" in motions_to_svg(plan.motions)
