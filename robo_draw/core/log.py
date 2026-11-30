"""Log files live in logs/, not in the project root."""

from __future__ import annotations

from pathlib import Path

from mephew_python_commons import LoggerFactory

LOG_DIR = Path("logs")


def get_logger(name: str, level: int):
    LOG_DIR.mkdir(exist_ok=True)
    return LoggerFactory(log_files_prefix="RoboDraw").get_logger(
        name,
        level=level,
        log_file_name=str(LOG_DIR / "RoboDraw.log"),
        error_log_file_name=str(LOG_DIR / "RoboDraw.error.log"),
    )
