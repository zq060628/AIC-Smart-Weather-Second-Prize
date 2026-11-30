from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import pandas as pd


@dataclass(frozen=True)
class WeatherRequest:
    points: Sequence[tuple[str, float, float]]
    start_date: str
    end_date: str
    cache_dir: Path
    lead_time_hours: int = 24


class ForecastProvider(ABC):
    @abstractmethod
    def fetch(self, request: WeatherRequest) -> pd.DataFrame:
        """Return source-level weather with valid time and provenance."""


class ReferenceProvider(ABC):
    @abstractmethod
    def fetch(self, request: WeatherRequest) -> pd.DataFrame:
        """Return source-level reference weather with provenance."""
