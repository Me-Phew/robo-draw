import logging
import os
import tempfile
import threading
from contextlib import asynccontextmanager
from enum import Enum
from pathlib import Path
from typing import Optional

import uvicorn
from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, ValidationError

from .core import DrawOptions, RoboDrawer, RoboDrawerSettings
from .core.drawings import drawing_for
from .core.log import get_logger as build_logger
from .core.robo_drawer import DrawingCancelled
from .core.sheet_setup import load_sheet, sheet_bounds


class RobotStatus(str, Enum):
    IDLE = "idle"
    CONNECTING = "connecting"
    DRAWING = "drawing"
    ERROR = "error"
    NOT_CONNECTED = "not_connected"


class StatusResponse(BaseModel):
    status: RobotStatus
    message: str
    current_file: Optional[str] = None
    done: int = 0
    total: int = 0


class DrawResponse(BaseModel):
    success: bool
    message: str


_DRAWING_SUFFIXES = {".svg", ".png", ".jpg", ".jpeg"}

# Global state
_drawer: Optional[RoboDrawer] = None
_status: RobotStatus = RobotStatus.NOT_CONNECTED
_status_message: str = "Robot not connected"
_current_file: Optional[str] = None
_lock = threading.Lock()
_settings: Optional[RoboDrawerSettings] = None
_logger = None


def _display_name(filename: str | None, fallback: Path) -> str:
    name = Path(filename).name if filename else fallback.name
    return name or fallback.name


def _require_drawing_file(filename: str | None) -> None:
    if not filename:
        raise HTTPException(status_code=400, detail="The file must be SVG, PNG, or JPG.")
    try:
        drawing_for(Path(filename))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _write_upload(filename: str | None, content: bytes) -> Path:
    """Store an upload under a generated name. The client filename is never a path."""
    suffix = Path(filename or "").suffix.lower()
    if suffix not in _DRAWING_SUFFIXES:
        suffix = ".svg"
    directory = Path(tempfile.gettempdir()) / "robo_draw"
    directory.mkdir(exist_ok=True)
    handle, raw_name = tempfile.mkstemp(prefix="drawing-", suffix=suffix, dir=directory)
    os.close(handle)
    path = Path(raw_name)
    path.write_bytes(content)
    return path


def _authorized(headers, expected: str) -> bool:
    if not expected:
        return True
    header = headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        supplied = header[7:].strip()
    else:
        supplied = headers.get("x-api-token", "")
    return supplied == expected


def _require_token(request: Request) -> None:
    expected = (_settings.API_TOKEN if _settings is not None else "") or ""
    if _authorized(request.headers, expected):
        return
    raise HTTPException(status_code=401, detail="Unauthorized")


def get_logger():
    global _logger
    if _logger is None:
        level = _settings.LOG_LEVEL if _settings is not None else logging.INFO
        _logger = build_logger("API", level)
    return _logger


def _unlink(path: Path) -> None:
    try:
        if path.exists():
            path.unlink()
    except Exception:
        pass


def _sheet_from_upload(content: bytes) -> tuple[float | None, float | None, float, int | None]:
    directory = Path(tempfile.gettempdir()) / "robo_draw"
    directory.mkdir(exist_ok=True)
    handle, raw_name = tempfile.mkstemp(prefix="sheet-", suffix=".json", dir=directory)
    os.close(handle)
    path = Path(raw_name)
    try:
        path.write_bytes(content)
        sheet = load_sheet(path)
    except (OSError, ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=f"Invalid sheet setup: {exc}") from exc
    finally:
        _unlink(path)
    if _drawer is not None:
        _drawer.apply_sheet(sheet)
    bounds = sheet_bounds(sheet)
    approach = int(sheet["approach_dist"]) if "approach_dist" in sheet else None
    if bounds is None:
        return None, None, 1.0, approach
    return bounds[0], bounds[1], bounds[2], approach


def _build_options(
    temp_path: Path,
    frame_item_name: str,
    tool_item_name: str,
    use_visual_simulation: bool,
    pixel_item_name: str,
    board_item_name: str,
    approach_dist: int,
    scale: float | None,
    resolution: float,
    join_mm: float,
    joint_moves: bool,
    sheet_width: float | None,
    sheet_height: float | None,
    sheet_y_sign: float,
) -> DrawOptions:
    stored_scale = 1.0 if scale is None else scale
    try:
        return DrawOptions(
            svg_path=temp_path,
            frame_item_name=frame_item_name,
            tool_item_name=tool_item_name,
            use_visual_simulation=use_visual_simulation,
            pixel_item_name=pixel_item_name if use_visual_simulation else None,
            board_item_name=board_item_name if use_visual_simulation else None,
            approach_dist=approach_dist,
            scale=stored_scale,
            resolution=resolution,
            join_mm=join_mm,
            joint_moves=joint_moves,
            sheet_width_mm=sheet_width,
            sheet_height_mm=sheet_height,
            sheet_y_sign=sheet_y_sign,
            requested_scale=scale if sheet_width is not None else stored_scale,
        )
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors()) from exc


def _read_sheet(
    sheet_file: UploadFile | None,
) -> tuple[float | None, float | None, float, int | None]:
    if sheet_file is None or not sheet_file.filename:
        return None, None, 1.0, None
    return _sheet_from_upload(sheet_file.file.read())


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _settings
    _settings = RoboDrawerSettings(_env_file=".env", _env_file_encoding="utf-8")
    get_logger().info("RoboDraw API started")
    yield
    get_logger().info("RoboDraw API shutting down")


app = FastAPI(
    title="RoboDraw API",
    description="API for sending drawing files and controlling the drawing robot",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/status", response_model=StatusResponse)
def get_status(_: None = Depends(_require_token)):
    """Get the current robot status."""
    done = total = 0
    if _drawer is not None:
        done = _drawer.progress_done
        total = _drawer.progress_total
    return StatusResponse(
        status=_status,
        message=_status_message,
        current_file=_current_file,
        done=done,
        total=total,
    )


@app.post("/connect")
def connect_robot(
    robot_name: str = Form(default="Hanwha HCR-3A"),
    run_on_robot: bool = Form(default=False),
    force_robot: bool = Form(default=False),
    _: None = Depends(_require_token),
):
    """Connect to the robot."""
    global _drawer, _status, _status_message

    with _lock:
        if _status == RobotStatus.DRAWING:
            raise HTTPException(status_code=409, detail="Robot is currently drawing")

        try:
            _status = RobotStatus.CONNECTING
            _status_message = f"Connecting to robot '{robot_name}'..."

            _drawer = RoboDrawer(_settings)
            _drawer.connect_robot(run_on_robot, robot_name, force_robot)

            _status = RobotStatus.IDLE
            _status_message = f"Connected to robot '{robot_name}'"

            return {"success": True, "message": _status_message}

        except Exception as e:
            _status = RobotStatus.ERROR
            _status_message = f"Connection failed: {str(e)}"
            _drawer = None
            raise HTTPException(status_code=500, detail=_status_message)


def _draw_task(svg_path: Path, draw_options: DrawOptions, display_name: str):
    """Background task to execute drawing."""
    global _status, _status_message, _current_file

    try:
        _status = RobotStatus.DRAWING
        _status_message = f"Drawing {display_name}..."
        _current_file = display_name

        get_logger().info(f"Starting draw task for {display_name}")
        _drawer.draw(draw_options)

        _status = RobotStatus.IDLE
        _status_message = f"Successfully drew {display_name}"
        get_logger().info(f"Draw task completed for {display_name}")

    except DrawingCancelled:
        _status = RobotStatus.IDLE
        _status_message = f"Stopped drawing {display_name}"
        get_logger().info(f"Draw task stopped for {display_name}")

    except Exception as e:
        _status = RobotStatus.ERROR
        _status_message = f"Drawing failed: {str(e)}"
        get_logger().error(f"Draw task failed: {e}")

    finally:
        _current_file = None
        _unlink(svg_path)


def _prepare_draw(
    svg_file: UploadFile,
    sheet_file: UploadFile | None,
    frame_item_name: str,
    tool_item_name: str,
    use_visual_simulation: bool,
    pixel_item_name: str,
    board_item_name: str,
    approach_dist: int,
    scale: float | None,
    resolution: float,
    join_mm: float,
    joint_moves: bool,
) -> tuple[Path, DrawOptions, str]:
    global _status, _status_message, _current_file

    if _drawer is None:
        raise HTTPException(status_code=400, detail="Robot not connected. Call POST /connect first.")

    _require_drawing_file(svg_file.filename)
    content = svg_file.file.read()
    sheet_width, sheet_height, sheet_y_sign, sheet_approach = _read_sheet(sheet_file)
    if sheet_approach is not None:
        approach_dist = sheet_approach

    with _lock:
        if _drawer is None:
            raise HTTPException(status_code=400, detail="Robot not connected. Call POST /connect first.")
        if _status == RobotStatus.DRAWING:
            raise HTTPException(status_code=409, detail="Robot is already drawing. Wait for completion.")

        try:
            temp_path = _write_upload(svg_file.filename, content)
            get_logger().info(f"Saved uploaded drawing to {temp_path}")
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to save uploaded file: {str(e)}") from e

        display_name = _display_name(svg_file.filename, temp_path)
        try:
            options = _build_options(
                temp_path,
                frame_item_name,
                tool_item_name,
                use_visual_simulation,
                pixel_item_name,
                board_item_name,
                approach_dist,
                scale,
                resolution,
                join_mm,
                joint_moves,
                sheet_width,
                sheet_height,
                sheet_y_sign,
            )
        except HTTPException:
            _unlink(temp_path)
            raise

        _status = RobotStatus.DRAWING
        _status_message = f"Drawing {display_name}..."
        _current_file = display_name
        return temp_path, options, display_name


@app.post("/draw", response_model=DrawResponse)
def draw_svg(
    background_tasks: BackgroundTasks,
    svg_file: UploadFile = File(..., description="SVG, PNG, or JPG file to draw"),
    sheet_file: UploadFile | None = File(default=None, description="Optional sheet.json from setup"),
    frame_item_name: str = Form(default="Drawing Frame"),
    tool_item_name: str = Form(default="Drawing Tool"),
    use_visual_simulation: bool = Form(default=False),
    pixel_item_name: str = Form(default="Pixel"),
    board_item_name: str = Form(default="Drawing Board"),
    approach_dist: int = Form(default=10),
    scale: float | None = Form(default=None),
    resolution: float = Form(default=1.0),
    join_mm: float = Form(default=0.4),
    joint_moves: bool = Form(default=False),
    _: None = Depends(_require_token),
):
    """
    Upload a drawing file and start drawing.

    Drawing runs in the background. Check progress with GET /status.
    """
    temp_path, options, display_name = _prepare_draw(
        svg_file,
        sheet_file,
        frame_item_name,
        tool_item_name,
        use_visual_simulation,
        pixel_item_name,
        board_item_name,
        approach_dist,
        scale,
        resolution,
        join_mm,
        joint_moves,
    )
    background_tasks.add_task(_draw_task, temp_path, options, display_name)
    return DrawResponse(
        success=True,
        message=f"Drawing started for {display_name}. Check /status for progress.",
    )


@app.post("/draw/sync", response_model=DrawResponse)
def draw_svg_sync(
    svg_file: UploadFile = File(..., description="SVG, PNG, or JPG file to draw"),
    sheet_file: UploadFile | None = File(default=None, description="Optional sheet.json from setup"),
    frame_item_name: str = Form(default="Drawing Frame"),
    tool_item_name: str = Form(default="Drawing Tool"),
    use_visual_simulation: bool = Form(default=False),
    pixel_item_name: str = Form(default="Pixel"),
    board_item_name: str = Form(default="Drawing Board"),
    approach_dist: int = Form(default=10),
    scale: float | None = Form(default=None),
    resolution: float = Form(default=1.0),
    join_mm: float = Form(default=0.4),
    joint_moves: bool = Form(default=False),
    _: None = Depends(_require_token),
):
    """
    Upload a drawing file and draw synchronously (wait until it finishes).

    This request can take a long time, depending on the file.
    """
    global _status, _status_message, _current_file

    temp_path, options, display_name = _prepare_draw(
        svg_file,
        sheet_file,
        frame_item_name,
        tool_item_name,
        use_visual_simulation,
        pixel_item_name,
        board_item_name,
        approach_dist,
        scale,
        resolution,
        join_mm,
        joint_moves,
    )
    # The lock is released so /status and /stop stay responsive while the arm moves.
    try:
        _drawer.draw(options)
        with _lock:
            _status = RobotStatus.IDLE
            _status_message = f"Successfully drew {display_name}"
            _current_file = None
        return DrawResponse(success=True, message=f"Successfully completed drawing {display_name}")
    except DrawingCancelled:
        with _lock:
            _status = RobotStatus.IDLE
            _status_message = f"Stopped drawing {display_name}"
            _current_file = None
        return DrawResponse(success=False, message=f"Stopped drawing {display_name}")
    except HTTPException:
        raise
    except Exception as e:
        with _lock:
            _status = RobotStatus.ERROR
            _status_message = f"Drawing failed: {str(e)}"
            _current_file = None
        raise HTTPException(status_code=500, detail=f"Drawing failed: {str(e)}") from e
    finally:
        _unlink(temp_path)


@app.post("/stop")
def stop_robot(_: None = Depends(_require_token)):
    """Stop the current motion and lift the pen."""
    if _drawer is None:
        raise HTTPException(status_code=400, detail="Robot not connected")

    _drawer.request_stop()
    return {"success": True, "message": "Stop requested. The pen will lift."}


@app.post("/home")
def go_home(_: None = Depends(_require_token)):
    """Send the robot to the home position."""
    global _status, _status_message

    if _drawer is None:
        raise HTTPException(status_code=400, detail="Robot not connected")

    with _lock:
        if _status == RobotStatus.DRAWING:
            raise HTTPException(status_code=409, detail="Robot is currently drawing")

        try:
            _status = RobotStatus.DRAWING
            _status_message = "Moving to home position..."

            _drawer._go_home()

            _status = RobotStatus.IDLE
            _status_message = "Robot at home position"

            return {"success": True, "message": "Robot moved to home position"}

        except Exception as e:
            _status = RobotStatus.ERROR
            _status_message = f"Failed to move home: {str(e)}"
            raise HTTPException(status_code=500, detail=_status_message)


def run_server(host: str = "127.0.0.1", port: int = 8000):
    """Start the API server."""
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    run_server()
