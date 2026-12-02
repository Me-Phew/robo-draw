import math
import threading
import time

from robodk import robolink, robomath
from tqdm import tqdm

from .draw_options import DrawOptions
from .drawings import drawing_for
from .joint_path import Waypoint, joint_waypoints
from .log import get_logger
from .planner import plan_drawing
from .settings import RoboDrawerSettings
from .sheet_setup import fit_paths, frame_matrix, pose_to_xyzrpw, rows_to_pose, save_sheet, sheet_extents


class DrawingCancelled(Exception):
    """The operator stopped the drawing before it finished."""


def _distance_mm(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


class RoboDrawer:
    _RDK: robolink.Robolink

    _robot: robolink.Item
    _frame: robolink.Item
    _tool: robolink.Item

    _pixel: robolink.Item | None
    _board: robolink.Item | None

    def __init__(self, robo_drawer_settings: RoboDrawerSettings):
        self._settings: RoboDrawerSettings = robo_drawer_settings

        self._logger = get_logger(self.__class__.__name__, self._settings.LOG_LEVEL)
        self._cancel = threading.Event()
        self.progress_done = 0
        self.progress_total = 0

        self._logger.debug(f"RoboDrawer initialized with settings: {self._settings}")

    def connect_robot(self, run_on_robot: bool, robot_name: str, force_robot: bool) -> None:
        self._logger.info(
            f"Connecting to robot '{robot_name}', with run_on_robot={run_on_robot}, force_robot={force_robot}..."
        )
        self._RDK = robolink.Robolink()

        self._robot = self._RDK.Item(robot_name, robolink.ITEM_TYPE_ROBOT)
        self._logger.info(f"Robot item obtained: {self._robot.Name()}")

        if not self._robot.Valid():
            self._logger.error(f"Robot '{robot_name}' not found in RoboDK station.")
            raise ValueError(f"Robot '{robot_name}' not found in RoboDK station.")

        if not run_on_robot:
            self._RDK.setRunMode(robolink.RUNMODE_SIMULATE)
            self._logger.info("Set RoboDK to simulation mode.")

            return

        if self._RDK.RunMode() != robolink.RUNMODE_SIMULATE:
            if run_on_robot and not force_robot:
                self._logger.error(
                    "RoboDK is not in simulation mode, refusing to run on robot. Use --force-robot to override."
                )
                raise ValueError(
                    "RoboDK is not in simulation mode, refusing to run on robot. Use --force-robot to override."
                )

        self._logger.info("Connecting to robot...")

        success = self._robot.Connect()

        if not success:
            self._logger.error("Robot connection attempt failed.")

        status, status_msg = self._wait_for_robot_ready()

        if status != robolink.ROBOTCOM_READY:
            # Some drivers (e.g. Hanwha HCR) do not implement optional commands such as SETTOOL
            # and answer "Unknown SETTOOL ...". The link itself is up, so this is not a failure.
            link_down = status in (robolink.ROBOTCOM_DISCONNECTED, robolink.ROBOTCOM_NOT_CONNECTED)
            if link_down or not status_msg.strip().lower().startswith("unknown "):
                self._logger.error(f"Robot connection failed (status {status}): {status_msg}")
                raise ConnectionError(f"Failed to connect to robot (status {status}): {status_msg}")
            self._logger.warning(
                f"Driver does not support a command sent on connect (status {status}): {status_msg}. "
                "Continuing. Linear moves use the TCP set on the controller; see drivers/HanwhaDriver_robodraw.py."
            )

        self._logger.info("Robot connected successfully.")

        self._RDK.setRunMode(robolink.RUNMODE_RUN_ROBOT)
        self._logger.info("Set RoboDK to run on robot mode.")

    def _wait_for_robot_ready(self, timeout_s: float = 5.0) -> tuple[int, str]:
        """Poll the driver state; right after connecting it may still report a transient message."""
        deadline = time.monotonic() + timeout_s
        while True:
            status, status_msg = self._robot.ConnectedState()
            if status == robolink.ROBOTCOM_READY or time.monotonic() >= deadline:
                return status, status_msg
            time.sleep(0.25)

    def teach_sheet(self, output, frame_name: str, tool_name: str, approach_dist: int) -> None:
        """Three pen touches: sheet corner, plus X, plus Y. Writes JSON and the RoboDK frames."""
        tool = self._ensure_tool(tool_name)
        self._robot.setTool(tool)
        print("The active tip is the pen point. Jog with that tip.")
        origin = self._teach_point("1/3  Sheet corner, XY origin. Move the robot and press Enter.")
        x_point = self._teach_point(
            "2/3  End of the bottom edge. This is the sheet width. Move the robot and press Enter.",
            (origin,),
        )
        y_point = self._teach_point(
            "3/3  End of the left edge. This is the sheet height. Move the robot and press Enter.",
            (origin, x_point),
        )

        rows = [[round(value, 4) for value in row] for row in frame_matrix(origin, x_point, y_point)]
        width, height, y_sign = sheet_extents(origin, x_point, y_point)
        frame = self._ensure_frame(frame_name)
        frame.setPoseAbs(rows_to_pose(rows))
        tool_pose = self._robot.PoseTool()
        tool.setPoseTool(tool_pose)

        sheet = {
            "version": 1,
            "robot_name": self._robot.Name(),
            "frame_item_name": frame_name,
            "tool_item_name": tool_name,
            "approach_dist": approach_dist,
            "frame_pose": rows,
            "frame_xyzrpw": pose_to_xyzrpw(rows_to_pose(rows)),
            "tool_pose_xyzrpw": pose_to_xyzrpw(tool_pose),
            "points_mm": {
                "origin": [round(value, 3) for value in origin],
                "x": [round(value, 3) for value in x_point],
                "y": [round(value, 3) for value in y_point],
            },
            "sheet_mm": {"width": round(width, 3), "height": round(height, 3)},
            "y_sign": y_sign,
        }
        save_sheet(output, sheet)
        print(f"Sheet {width:.1f} x {height:.1f} mm. Frame {frame_name} and pen {tool_name} saved to {output}")

    def apply_sheet(self, sheet: dict) -> None:
        """Put the saved sheet frame and pen tip into the open station."""
        frame = self._ensure_frame(sheet["frame_item_name"])
        frame.setPoseAbs(rows_to_pose(sheet["frame_pose"]))
        tool = self._ensure_tool(sheet["tool_item_name"])
        tool.setPoseTool(robomath.xyzrpw_2_pose(sheet["tool_pose_xyzrpw"]))
        self._robot.setTool(tool)
        self._robot.setPoseFrame(frame)
        self._logger.info(
            f"Loaded setup: frame {sheet['frame_item_name']}, pen {sheet['tool_item_name']}."
        )

    def _teach_point(
        self,
        prompt: str,
        blocked: tuple[tuple[float, float, float], ...] = (),
    ) -> tuple[float, float, float]:
        while True:
            input(prompt + " ")
            point = self._tcp_in_station()
            if any(_distance_mm(point, earlier) < 1.0 for earlier in blocked):
                print("   That is the same point. Move the robot in the simulator and press Enter again.")
                continue
            print(f"   {point[0]:.1f}, {point[1]:.1f}, {point[2]:.1f} mm")
            return point

    def _tcp_in_station(self) -> tuple[float, float, float]:
        """Active tool tip in the station frame. PoseAbs of a robot is only its base."""
        pose = self._robot.PoseAbs() * self._robot.PoseFrame() * self._robot.Pose()
        return (float(pose[0, 3]), float(pose[1, 3]), float(pose[2, 3]))

    def _ensure_frame(self, name: str):
        item = self._RDK.Item(name, robolink.ITEM_TYPE_FRAME)
        if item.Valid():
            return item
        return self._RDK.AddFrame(name)

    def _ensure_tool(self, name: str):
        item = self._RDK.Item(name, robolink.ITEM_TYPE_TOOL)
        if item.Valid():
            return item
        return self._robot.AddTool(robomath.eye(4), name)

    def request_stop(self) -> None:
        """Ask the motion loop to stop and tell RoboDK to halt the current move."""
        self._cancel.set()
        robot = getattr(self, "_robot", None)
        if robot is None:
            return
        try:
            robot.Stop()
        except Exception:
            self._logger.exception("Robot stop failed")

    def draw(self, draw_options: DrawOptions) -> None:
        self._cancel.clear()
        self.progress_done = 0
        self.progress_total = 0
        if not draw_options.svg_path.exists():
            self._logger.error(f"SVG file not found: {draw_options.svg_path}")
            raise FileNotFoundError(f"SVG file not found: {draw_options.svg_path}")

        self._init_drawing_items(draw_options)

        drawing = drawing_for(draw_options.svg_path)
        self._logger.info(f"Starting drawing process for: {draw_options.svg_path} ({type(drawing).__name__})")
        paths = drawing.load(draw_options.svg_path)
        self._logger.info(f"Loaded {len(paths)} strokes.")
        scale = draw_options.scale
        margin = 0.0
        y_sign = 1.0
        if draw_options.sheet_width_mm is not None and draw_options.sheet_height_mm is not None:
            paths, scale, margin, svg_w, svg_h = fit_paths(
                paths,
                draw_options.sheet_width_mm,
                draw_options.sheet_height_mm,
                draw_options.requested_scale,
            )
            y_sign = draw_options.sheet_y_sign
            self._logger.info(
                f"Sheet {draw_options.sheet_width_mm:.1f} x {draw_options.sheet_height_mm:.1f} mm, "
                f"drawing {svg_w:.1f} x {svg_h:.1f}, scale {scale:.4f}."
            )

        self._logger.info("Planning motions...")
        plan = plan_drawing(
            paths,
            scale=scale,
            resolution=draw_options.resolution,
            join_mm=draw_options.join_mm,
        )
        counts = ", ".join(f"{kind}={count}" for kind, count in sorted(plan.counts().items()))
        self._logger.info(
            f"Plan: {len(plan.strokes)} strokes ({counts}), {len(plan.motions)} motions."
        )

        if draw_options.joint_moves:
            self._execute_plan_joints(plan, draw_options, scale, margin, y_sign)
        else:
            self._execute_plan(plan, draw_options, scale, margin, y_sign)

        self._logger.info("Drawing process completed.")

    def _init_drawing_items(self, draw_options: DrawOptions) -> None:
        self._logger.info("Initializing drawing items...")

        self._frame = self._RDK.Item(draw_options.frame_item_name, robolink.ITEM_TYPE_FRAME)
        if not self._frame.Valid():
            self._logger.error(f"Frame item '{draw_options.frame_item_name}' not found.")
            raise ValueError(f"Frame item '{draw_options.frame_item_name}' not found.")

        self._logger.info(f"Frame item '{draw_options.frame_item_name}' obtained.")

        self._tool = self._RDK.Item(draw_options.tool_item_name, robolink.ITEM_TYPE_TOOL)
        if not self._tool.Valid():
            self._logger.error(f"Tool item '{draw_options.tool_item_name}' not found.")
            raise ValueError(f"Tool item '{draw_options.tool_item_name}' not found.")

        self._logger.info(f"Tool item '{draw_options.tool_item_name}' obtained.")
        self._robot.setTool(self._tool)

        if not draw_options.use_visual_simulation:
            self._pixel = None
            self._board = None

            self._logger.info("Visual simulation disabled; skipping pixel and board item initialization.")
            self._logger.info("Drawing items initialized successfully.")
            return

        if draw_options.pixel_item_name is None:
            self._logger.error("Pixel item name must be provided for visual simulation.")
            raise ValueError("Pixel item name must be provided for visual simulation.")

        self._pixel = self._RDK.Item(draw_options.pixel_item_name)
        if not self._pixel.Valid():
            self._logger.error(f"Pixel item '{draw_options.pixel_item_name}' not found.")
            raise ValueError(f"Pixel item '{draw_options.pixel_item_name}' not found.")

        self._logger.info(f"Pixel item '{draw_options.pixel_item_name}' obtained.")

        if draw_options.board_item_name is None:
            self._logger.error("Board item name must be provided for visual simulation.")
            raise ValueError("Board item name must be provided for visual simulation.")

        self._board = self._RDK.Item(draw_options.board_item_name)
        if not self._board.Valid():
            self._logger.error(f"Board item '{draw_options.board_item_name}' not found.")
            raise ValueError(f"Board item '{draw_options.board_item_name}' not found.")

        self._logger.info(f"Board item '{draw_options.board_item_name}' obtained.")

        self._logger.info("Drawing items initialized successfully.")

    def _execute_plan(
        self,
        plan,
        draw_options: DrawOptions,
        scale: float | None = None,
        margin: float = 0.0,
        y_sign: float = 1.0,
    ) -> None:
        """Run the plan: MoveL at a constant height above the sheet, MoveL or MoveC on the paper."""
        self._robot.setPoseFrame(self._frame)
        self._robot.setTool(self._tool)
        orient_tool = robomath.rotx(180 * robomath.pi / 180)
        if scale is None:
            scale = draw_options.scale

        # Positive Z of the sheet frame is above the paper. The old -10 drove the pen into the sheet.
        clearance = abs(float(draw_options.approach_dist))
        self.progress_total = len(plan.motions)
        self.progress_done = 0
        if self._settings.CHECK_REACHABILITY:
            self._assert_reachable(plan, scale, margin, y_sign, orient_tool, clearance)

        self._logger.info("Moving robot to home position.")
        self._go_home()

        pen_down = False
        last_xy = None
        pace = self._pacer()

        try:
            for motion in tqdm(plan.motions, desc="Drawing"):
                if self._cancel.is_set():
                    raise DrawingCancelled()
                if motion.kind == "travel":
                    self._robot.WaitMove()
                    pace(True)
                    if pen_down and last_xy is not None:
                        self._move_linear(self._pen_pose(last_xy, clearance, scale, orient_tool, margin, y_sign))
                    self._move_linear(self._pen_pose(motion.target, clearance, scale, orient_tool, margin, y_sign))
                    self._move_linear(self._pen_pose(motion.target, 0, scale, orient_tool, margin, y_sign))
                    pen_down = True
                    last_xy = motion.target
                elif motion.kind == "line":
                    pace(False)
                    pose = self._pen_pose(motion.target, 0, scale, orient_tool, margin, y_sign)
                    self._move_linear(pose, blocking=False)
                    self._paint(pose, draw_options)
                    last_xy = motion.target
                elif motion.kind == "arc":
                    pace(False)
                    via = self._pen_pose(motion.via, 0, scale, orient_tool, margin, y_sign)
                    end = self._pen_pose(motion.target, 0, scale, orient_tool, margin, y_sign)
                    try:
                        self._robot.MoveC(via, end, blocking=False)
                    except Exception as exc:
                        self._logger.warning(f"MoveC failed ({exc}); drawing the arc as two lines.")
                        self._move_linear(via, blocking=False)
                        self._move_linear(end, blocking=False)
                    self._paint(end, draw_options)
                    last_xy = motion.target
                elif motion.kind == "retract":
                    self._robot.WaitMove()
                    pace(True)
                    if pen_down and last_xy is not None:
                        self._move_linear(self._pen_pose(last_xy, clearance, scale, orient_tool, margin, y_sign))
                    pen_down = False
                self.progress_done += 1
        except (KeyboardInterrupt, DrawingCancelled):
            self._logger.warning("Drawing stopped.")
            self._stop_and_lift(pen_down, last_xy, clearance, scale, orient_tool, margin, y_sign)
            raise

        self._robot.WaitMove()

        self._logger.info("Returning robot to home position.")
        self._go_home()
        self._logger.info("SVG drawing routine completed.")

    def _pacer(self):
        """Switch speed and rounding only when the pen goes between paper and air."""
        fast = None

        def pace(travel: bool) -> None:
            nonlocal fast
            if fast == travel:
                return
            fast = travel
            settings = self._settings
            if travel:
                self._robot.setRounding(0)
                self._robot.setSpeed(
                    settings.TRAVEL_LINEAR_SPEED,
                    settings.TRAVEL_JOINT_SPEED,
                    settings.TRAVEL_LINEAR_ACCEL,
                    settings.TRAVEL_JOINT_ACCEL,
                )
            else:
                self._robot.setRounding(settings.DRAW_ROUNDING_MM)
                self._robot.setSpeed(
                    settings.DRAW_LINEAR_SPEED,
                    settings.DRAW_JOINT_SPEED,
                    settings.DRAW_LINEAR_ACCEL,
                    settings.DRAW_JOINT_ACCEL,
                )

        return pace

    def _execute_plan_joints(
        self,
        plan,
        draw_options: DrawOptions,
        scale: float,
        margin: float = 0.0,
        y_sign: float = 1.0,
    ) -> None:
        """Run the plan with MoveJ only. Every joint target is solved before the arm moves."""
        self._robot.setPoseFrame(self._frame)
        self._robot.setTool(self._tool)
        orient_tool = robomath.rotx(math.pi)
        clearance = abs(float(draw_options.approach_dist))
        settings = self._settings

        def to_mm(point: complex) -> complex:
            return complex(margin + point.real * scale, y_sign * (margin + point.imag * scale))

        waypoints = joint_waypoints(
            plan.motions,
            to_mm,
            clearance,
            settings.JOINT_ENTRY_MM,
            settings.JOINT_DRAW_STEP_MM,
            settings.JOINT_TRAVEL_STEP_MM,
        )
        targets = self._solve_waypoints(waypoints, orient_tool, list(settings.HOME_JOINTS))
        self._logger.info(f"Joint moves: {len(targets)} MoveJ targets solved.")

        self.progress_total = len(targets)
        self.progress_done = 0

        self._logger.info("Moving robot to home position.")
        self._go_home()

        pace = self._pacer()
        last: Waypoint | None = None
        try:
            for waypoint, joints in tqdm(list(zip(waypoints, targets)), desc="Drawing"):
                if self._cancel.is_set():
                    raise DrawingCancelled()
                if waypoint.pen_down:
                    pace(False)
                    self._robot.MoveJ(joints, blocking=False)
                    self._paint(self._waypoint_pose(waypoint, orient_tool), draw_options)
                else:
                    self._robot.WaitMove()
                    pace(True)
                    self._robot.MoveJ(joints, blocking=True)
                last = waypoint
                self.progress_done += 1
        except (KeyboardInterrupt, DrawingCancelled):
            self._logger.warning("Drawing stopped.")
            self.request_stop()
            if last is not None and last.pen_down:
                try:
                    lifted = Waypoint(last.x, last.y, clearance)
                    current = self._robot.Joints().list()
                    self._robot.MoveJ(self._solve_waypoints([lifted], orient_tool, current)[0])
                except Exception:
                    self._logger.exception("Failed to lift the pen after stop")
            raise

        self._robot.WaitMove()

        self._logger.info("Returning robot to home position.")
        self._go_home()
        self._logger.info("Joint-move drawing routine completed.")

    def _solve_waypoints(self, waypoints: list[Waypoint], orient_tool, seed: list[float]) -> list[list[float]]:
        """IK for every waypoint, each seeded with the previous solution. Rejects flips before any move."""
        tool = self._robot.PoseTool()
        reference = self._robot.PoseFrame()
        previous = [float(value) for value in seed]
        dof = len(previous)
        limit = self._settings.JOINT_MAX_STEP_DEG
        targets: list[list[float]] = []
        for waypoint in waypoints:
            pose = self._waypoint_pose(waypoint, orient_tool)
            solution = self._robot.SolveIK(pose, joints_approx=previous, tool=tool, reference=reference)
            joints = solution.list() if hasattr(solution, "list") else list(solution)
            joints = [float(value) for value in joints[:dof]]
            where = f"({waypoint.x:.1f}, {waypoint.y:.1f}) at z={waypoint.z:.1f} mm"
            if len(joints) < dof:
                raise RuntimeError(f"No IK solution for {where}. The pen was not lowered.")
            if targets:
                jump = max(abs(a - b) for a, b in zip(joints, previous))
                if jump > limit:
                    raise RuntimeError(
                        f"Joint jump of {jump:.1f} deg before {where}, above JOINT_MAX_STEP_DEG={limit}. "
                        "The arm would change configuration. The pen was not lowered."
                    )
            targets.append(joints)
            previous = joints
        return targets

    @staticmethod
    def _waypoint_pose(waypoint: Waypoint, orient_tool):
        return robomath.transl(waypoint.x, waypoint.y, waypoint.z) * orient_tool

    def _assert_reachable(self, plan, scale: float, margin: float, y_sign: float, orient_tool, clearance: float) -> None:
        """Reject the plan before the pen touches the paper when a pose has no IK solution.

        MoveL_Test is not used here: RoboDK drives the robot to the tested pose.
        """
        tool = self._robot.PoseTool()
        reference = self._robot.PoseFrame()
        checked = 0
        for motion in plan.motions:
            points = [motion.target]
            if motion.via is not None:
                points.append(motion.via)
            if motion.kind == "travel":
                heights = (clearance, 0.0)
            elif motion.kind == "retract":
                heights = (clearance,)
            elif motion.pen_down:
                heights = (0.0,)
            else:
                continue
            for point in points:
                for height in heights:
                    pose = self._pen_pose(point, height, scale, orient_tool, margin, y_sign)
                    solution = self._robot.SolveIK(pose, tool=tool, reference=reference)
                    joints = solution.list() if hasattr(solution, "list") else list(solution)
                    checked += 1
                    if len(joints) < 4:
                        raise RuntimeError(
                            f"No IK solution for ({point.real:.1f}, {point.imag:.1f}) at z={height:.1f} mm. "
                            "The pen was not lowered."
                        )
        self._logger.info(f"Reachability check passed for {checked} poses.")

    def _stop_and_lift(self, pen_down: bool, last_xy, clearance: float, scale: float, orient_tool, margin: float, y_sign: float) -> None:
        self.request_stop()
        if not pen_down or last_xy is None:
            return
        try:
            self._move_linear(self._pen_pose(last_xy, clearance, scale, orient_tool, margin, y_sign))
        except Exception:
            self._logger.exception("Failed to lift the pen after stop")

    def _pen_pose(self, point: complex, z_mm: float, scale: float, orient_tool, margin: float = 0.0, y_sign: float = 1.0):
        x_mm = margin + point.real * scale
        y_mm = y_sign * (margin + point.imag * scale)
        return robomath.transl(x_mm, y_mm, z_mm) * orient_tool

    def _move_linear(self, pose, blocking: bool = True) -> None:
        self._robot.MoveL(pose, blocking=blocking)

    def _paint(self, pose, draw_options: DrawOptions) -> None:
        if draw_options.use_visual_simulation and self._board and self._pixel:
            self._board.AddGeometry(self._pixel, pose)

    def _go_home(self) -> None:
        """Move to the home pose. A failed move is not ignored."""
        home = list(self._settings.HOME_JOINTS)
        self._logger.debug(f"Moving to home position: {home}")
        try:
            self._robot.MoveJ(home, blocking=True)
        except Exception:
            self._logger.exception("Failed to MoveJ to home")
            raise

