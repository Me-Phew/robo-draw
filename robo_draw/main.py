from pathlib import Path

import typer

from . import DrawOptions, RoboDrawer, RoboDrawerSettings
from .core.drawings import drawing_for
from .core.joint_path import joint_waypoints
from .core.log import get_logger
from .core.planner import JOIN_MM, motion_lengths_mm, motions_to_svg, plan_drawing
from .core.sheet_setup import fit_paths, load_sheet, sheet_bounds

app = typer.Typer(help="RoboDraw - SVG drawing application for robots")


@app.command()
def draw(
    drawing: Path | None = typer.Argument(None, help="SVG, PNG, or JPG file to draw"),
    svg_path: Path | None = typer.Option(None, "--svg-path", help="Same file, if you prefer a flag"),
    run_on_robot: bool = typer.Option(False, help="Whether to run the drawing on the robot"),
    force_robot: bool = typer.Option(False, help="Whether to force runnning on the robot"),
    robot_name: str = typer.Option("Hanwha HCR-3A", help="Name of the robot in RoboDK"),
    frame_item_name: str = typer.Option("Drawing Frame", help="Name of the refrence frame item for drawing"),
    tool_item_name: str = typer.Option("Drawing Tool", help="Name of the drawing tool item"),
    use_visual_simulation: bool = typer.Option(
        False, help="Whether to use visual simulation (requires additional items)"
    ),
    pixel_item_name: str = typer.Option("Pixel", help="Name of the pixel item for visual simulation"),
    board_item_name: str = typer.Option("Drawing Board", help="Name of the board item for visual simulation"),
    approach_dist: int = typer.Option(
        10, help="How high the pen lifts above the sheet, in mm. Positive Z of the drawing frame."
    ),
    scale: float | None = typer.Option(
        None, help="Drawing scale. Omit this with --setup to fit the drawing to the sheet."
    ),
    resolution: float = typer.Option(1.0, help="Resolution in mm per point"),
    join_mm: float = typer.Option(JOIN_MM, help="Gaps up to this width are drawn, not jumped"),
    setup: Path | None = typer.Option(None, help="JSON from the sheet and pen setup"),
    joint_moves: bool = typer.Option(
        False, help="Drive only with MoveJ: IK solved on the PC, strokes split into short steps"
    ),
    dry_run: bool = typer.Option(False, help="Plan the drawing and write an SVG preview, without RoboDK"),
    preview: Path | None = typer.Option(None, help="Where to write the dry-run preview SVG"),
):
    """Draw an SVG, PNG, or JPG file."""
    source = _drawing_source(drawing, svg_path)
    if scale is not None and scale <= 0:
        raise typer.BadParameter("scale must be positive")
    if resolution <= 0:
        raise typer.BadParameter("resolution must be positive")
    if join_mm < 0:
        raise typer.BadParameter("join must be zero or positive")

    settings: RoboDrawerSettings = RoboDrawerSettings(_env_file=".env", _env_file_encoding="utf-8")

    if dry_run:
        joint_settings = settings if joint_moves else None
        _run_dry_run(source, scale, resolution, join_mm, setup, preview, approach_dist, joint_settings)
        return

    logger = get_logger(__name__, settings.LOG_LEVEL)

    logger.info("Starting RoboDraw application.")

    logger.debug("Creating RoboDrawer instance.")
    drawer: RoboDrawer = RoboDrawer(settings)

    logger.debug("Connecting to robot.")
    drawer.connect_robot(run_on_robot, robot_name, force_robot)

    sheet_width = sheet_height = None
    sheet_y_sign = 1.0
    if setup is not None:
        sheet = load_sheet(setup)
        drawer.apply_sheet(sheet)
        frame_item_name = sheet["frame_item_name"]
        tool_item_name = sheet["tool_item_name"]
        approach_dist = int(sheet["approach_dist"])
        bounds = sheet_bounds(sheet)
        if bounds is not None:
            sheet_width, sheet_height, sheet_y_sign = bounds

    logger.debug("Preparing draw options.")
    draw_options: DrawOptions = DrawOptions(
        svg_path=source,
        frame_item_name=frame_item_name,
        tool_item_name=tool_item_name,
        use_visual_simulation=use_visual_simulation,
        pixel_item_name=pixel_item_name,
        board_item_name=board_item_name,
        approach_dist=approach_dist,
        scale=1.0 if scale is None else scale,
        resolution=resolution,
        join_mm=join_mm,
        joint_moves=joint_moves,
        sheet_width_mm=sheet_width,
        sheet_height_mm=sheet_height,
        sheet_y_sign=sheet_y_sign,
        requested_scale=scale,
    )

    logger.debug("Starting drawing process.")
    try:
        return drawer.draw(draw_options)
    except KeyboardInterrupt:
        print("Stopped.")
        raise typer.Exit(code=130)


@app.command()
def setup(
    output: Path = typer.Option(Path("sheet.json"), help="Where to write the JSON"),
    robot_name: str = typer.Option("Hanwha HCR-3A", help="Name of the robot in RoboDK"),
    frame_item_name: str = typer.Option("Drawing Frame", help="Name of the reference frame"),
    tool_item_name: str = typer.Option("Drawing Tool", help="Name of the pen tool"),
    approach_dist: int = typer.Option(10, help="Pen lift above the sheet, in mm"),
    apply: bool = typer.Option(False, help="Put an existing JSON into the station, without teaching"),
):
    """Teach the sheet corner and the X/Y directions, or load a saved JSON into RoboDK."""
    settings: RoboDrawerSettings = RoboDrawerSettings(_env_file=".env", _env_file_encoding="utf-8")
    drawer = RoboDrawer(settings)
    drawer.connect_robot(False, robot_name, False)
    if apply:
        drawer.apply_sheet(load_sheet(output))
        print(f"Loaded {output} into the station.")
        return
    drawer.teach_sheet(output, frame_item_name, tool_item_name, approach_dist)


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", help="Host address to bind to"),
    port: int = typer.Option(8000, help="Port to listen on"),
):
    """Start the API server to receive SVG files remotely."""
    from .api import run_server

    print(f"Starting RoboDraw API server on {host}:{port}")
    print(f"Documentation available at http://{host}:{port}/docs")
    run_server(host=host, port=port)


def _drawing_source(drawing: Path | None, svg_path: Path | None) -> Path:
    if drawing is not None and svg_path is not None and drawing != svg_path:
        raise typer.BadParameter("Pass the drawing either as a path or with --svg-path, not both.")
    source = drawing or svg_path
    if source is None:
        raise typer.BadParameter("Pass the SVG, PNG, or JPG to draw.")
    return source


def _run_dry_run(
    source: Path,
    scale: float | None,
    resolution: float,
    join_mm: float,
    setup: Path | None,
    preview: Path | None,
    approach_dist: int,
    joint_settings: RoboDrawerSettings | None,
) -> None:
    paths = drawing_for(source).load(source)
    used_scale = 1.0 if scale is None else scale
    margin = 0.0
    if setup is not None:
        sheet = load_sheet(setup)
        approach_dist = int(sheet["approach_dist"])
        bounds = sheet_bounds(sheet)
        if bounds is not None:
            width, height, _sign = bounds
            paths, used_scale, margin, svg_w, svg_h = fit_paths(paths, width, height, scale)
            print(f"Sheet {width:.1f} x {height:.1f} mm, drawing {svg_w:.1f} x {svg_h:.1f}, scale {used_scale:.4f}.")
    plan = plan_drawing(paths, scale=used_scale, resolution=resolution, join_mm=join_mm)
    drawn, travel = motion_lengths_mm(plan.motions, used_scale)
    counts = ", ".join(f"{kind}={count}" for kind, count in sorted(plan.counts().items()))
    destination = preview or source.with_suffix(".preview.svg")
    destination.write_text(motions_to_svg(plan.motions), encoding="utf-8")
    print(f"Strokes: {len(plan.strokes)} ({counts})")
    print(f"Pen down {drawn:.1f} mm, travel {travel:.1f} mm")
    if joint_settings is not None:
        waypoints = joint_waypoints(
            plan.motions,
            lambda point: complex(margin + point.real * used_scale, margin + point.imag * used_scale),
            abs(float(approach_dist)),
            joint_settings.JOINT_ENTRY_MM,
            joint_settings.JOINT_DRAW_STEP_MM,
            joint_settings.JOINT_TRAVEL_STEP_MM,
        )
        on_paper = sum(1 for waypoint in waypoints if waypoint.pen_down)
        print(f"Joint moves: {len(waypoints)} MoveJ ({on_paper} on paper)")
    print(f"Preview: {destination}")


def main():
    app()


if __name__ == "__main__":
    main()
