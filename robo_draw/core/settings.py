import logging

from pydantic_settings import BaseSettings, SettingsConfigDict


class RoboDrawerSettings(BaseSettings):
    def __init__(self, **data):
        super().__init__(**data)

    model_config = SettingsConfigDict(validate_default=True, env_nested_delimiter="__")

    # DEBUG OPTIONS
    LOG_LEVEL: int = logging.INFO

    # GENERAL SETTINGS
    ENCODING: str = "utf-8"

    # Motion. Speeds are mm/s and deg/s; accelerations are mm/s^2 and deg/s^2.
    HOME_JOINTS: list[float] = [0, -70, -95, -104, 90, -20]
    TRAVEL_LINEAR_SPEED: float = 500
    TRAVEL_JOINT_SPEED: float = 180
    TRAVEL_LINEAR_ACCEL: float = 2500
    TRAVEL_JOINT_ACCEL: float = 800
    DRAW_LINEAR_SPEED: float = 150
    DRAW_JOINT_SPEED: float = 90
    DRAW_LINEAR_ACCEL: float = 1000
    DRAW_JOINT_ACCEL: float = 400
    DRAW_ROUNDING_MM: float = 1.0

    # Refuse to lower the pen when SolveIK has no solution. Set to false to skip the check.
    CHECK_REACHABILITY: bool = True

    # Joint-move mode (--joint-moves). Each MoveJ ends with the arm at rest on the Hanwha driver,
    # so shorter steps draw straighter but slower.
    JOINT_DRAW_STEP_MM: float = 2.0
    JOINT_TRAVEL_STEP_MM: float = 20.0
    # Extra height above approach_dist for the first and last waypoint, reached from and to home.
    JOINT_ENTRY_MM: float = 50.0
    # A larger change of any joint between two waypoints means an IK configuration flip.
    JOINT_MAX_STEP_DEG: float = 15.0

    # Empty means the API does not require a token. The server still defaults to localhost.
    API_TOKEN: str = ""
