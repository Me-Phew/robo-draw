from pathlib import Path

from pydantic import BaseModel, Field


class DrawOptions(BaseModel):
    svg_path: Path

    frame_item_name: str
    tool_item_name: str

    use_visual_simulation: bool

    # Optional items for visual simulation
    pixel_item_name: str | None
    board_item_name: str | None

    approach_dist: int
    scale: float = Field(gt=0)
    resolution: float = Field(gt=0)
    join_mm: float = Field(default=0.4, ge=0)
    # Drive only with MoveJ from IK solved on the PC. For drivers that ignore the TCP.
    joint_moves: bool = False

    # Sheet rectangle from the setup file. Empty fields mean: draw at `scale`, without fitting.
    sheet_width_mm: float | None = None
    sheet_height_mm: float | None = None
    sheet_y_sign: float = 1.0
    requested_scale: float | None = None
