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

    # Empty means the API does not require a token. The server still defaults to localhost.
    API_TOKEN: str = ""
