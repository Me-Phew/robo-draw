"""Shared interface for a stroke source."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path


class Drawing(ABC):
    """Turn a file into pen paths. Units are millimetres in the drawing frame."""

    @abstractmethod
    def load(self, path: Path) -> list:
        raise NotImplementedError
