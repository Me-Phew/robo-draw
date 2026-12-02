import pytest
from robodk import robomath

from robo_draw.core.planner import Motion, Plan
from robo_draw.core.robo_drawer import RoboDrawer
from robo_draw.core.settings import RoboDrawerSettings


class FakeRobot:
    """Joint values are the pen tip divided by ten, so a jump is easy to provoke."""

    def __init__(self, flip_at_x: float | None = None):
        self.calls: list[str] = []
        self.flip_at_x = flip_at_x

    def setPoseFrame(self, frame):
        pass

    def setTool(self, tool):
        pass

    def PoseTool(self):
        return robomath.eye(4)

    def PoseFrame(self):
        return robomath.eye(4)

    def SolveIK(self, pose, joints_approx=None, tool=None, reference=None):
        x, y, z = pose[0, 3], pose[1, 3], pose[2, 3]
        wrist = 90.0 if self.flip_at_x is not None and x >= self.flip_at_x else 0.0
        return [x / 10, y / 10, z / 10, 0.0, wrist, 0.0, 0.0, 0.0]

    def MoveJ(self, joints, blocking=True):
        self.calls.append("MoveJ")

    def MoveL(self, *args, **kwargs):
        self.calls.append("MoveL")

    def MoveC(self, *args, **kwargs):
        self.calls.append("MoveC")

    def WaitMove(self):
        pass

    def setSpeed(self, *args):
        pass

    def setRounding(self, *args):
        pass

    def Stop(self):
        pass


class FakeOptions:
    approach_dist = 10
    use_visual_simulation = False


def _drawer(robot: FakeRobot) -> RoboDrawer:
    drawer = RoboDrawer(RoboDrawerSettings())
    drawer._robot = robot
    drawer._frame = None
    drawer._tool = None
    drawer._board = None
    drawer._pixel = None
    return drawer


def _plan() -> Plan:
    return Plan(
        motions=[
            Motion("travel", 0j),
            Motion("line", 30 + 0j, pen_down=True),
            Motion("retract", 30 + 0j),
        ]
    )


def test_joint_mode_sends_only_move_j():
    robot = FakeRobot()
    drawer = _drawer(robot)
    drawer._execute_plan_joints(_plan(), FakeOptions(), scale=1.0)

    assert robot.calls
    assert set(robot.calls) == {"MoveJ"}
    assert drawer.progress_done == drawer.progress_total > 0


def test_configuration_flip_is_rejected_before_any_move():
    robot = FakeRobot(flip_at_x=20)
    drawer = _drawer(robot)
    with pytest.raises(RuntimeError, match="Joint jump"):
        drawer._execute_plan_joints(_plan(), FakeOptions(), scale=1.0)
    assert robot.calls == []
