"""Wspólny interfejs źródła kresek."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path


class Drawing(ABC):
    """Zamienia plik na ścieżki pisaka. Jednostką są milimetry układu rysunku."""

    @abstractmethod
    def load(self, path: Path) -> list:
        raise NotImplementedError
