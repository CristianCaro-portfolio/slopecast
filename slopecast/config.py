"""Project settings. Everything that changes between countries or agencies lives here."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("SLOPECAST_DATA_DIR", ROOT / "data"))
WAREHOUSE = DATA_DIR / "warehouse.duckdb"
OUTPUT_DIR = Path(os.getenv("SLOPECAST_OUTPUT_DIR", ROOT / "output"))

SOCRATA_BASE = "https://www.datos.gov.co/resource"
# Optional. Socrata works without it, a token only raises the rate limit.
SOCRATA_APP_TOKEN = os.getenv("SOCRATA_APP_TOKEN", "")

# IDEAM automatic stations, 10 minute precipitation (sensor 0240).
IDEAM_RAIN_DATASET = "s54a-sgyg"
# IDEAM national station catalogue (codes, coordinates, altitude).
IDEAM_STATIONS_DATASET = "hp9r-jxuu"
# UNGRD consolidated emergencies, one dataset per period. Column names differ.
UNGRD_DATASETS = {
    "wwkg-r6te": "2019-2022",
    "rgre-6ak4": "2023-2024",
    "2343-nuqp": "2025",
}
DIVIPOLA_DATASET = "pqwj-3fi4"
ONI_URL = "https://www.cpc.ncep.noaa.gov/data/indices/oni.ascii.txt"

LANDSLIDE_EVENTS = ("MOVIMIENTO EN MASA",)
START_DATE = "2021-01-01"


@dataclass(frozen=True)
class QCConfig:
    """Rules applied to every gauge-day before it can feed an alert."""

    # Known reporting intervals: 60, 30, 10, 5, 2 and 1 minutes.
    readings_per_day: tuple[int, ...] = (24, 48, 144, 288, 720, 1440)
    min_completeness: float = 0.80
    max_daily_mm: float = 350.0  # above any daily record in the Colombian Andes
    max_reading_mm: float = 60.0  # in a single reading, whatever the interval
    # A gauge that reports 0 mm while its neighbours report a lot is suspicious.
    dry_neighbour_mm: float = 20.0
    neighbour_radius_km: float = 25.0
    min_neighbours: int = 2


@dataclass(frozen=True)
class FeatureConfig:
    gauge_radius_km: float = 15.0  # gauges that can represent a municipality
    antecedent_days: tuple[int, ...] = (3, 7, 15, 30)
    # Landslide history per municipality ("place" in the model). UNGRD reports
    # start in 2019; only years up to the end of training are used.
    prior_start: str = "2019-01-01"
    prior_end: str = "2022-12-31"
    prior_strength_days: float = 365.0


@dataclass(frozen=True)
class AlertConfig:
    """Alert levels are set by how often a municipality may be on alert.

    The budget is the share of municipality-days allowed at or above each level,
    measured on the validation years. It is a decision for the risk agency, not
    a modelling detail, so it is a setting.
    """

    budgets: dict[str, float] = field(
        default_factory=lambda: {"moderate": 0.20, "high": 0.08, "very_high": 0.02}
    )
    train_years: tuple[int, ...] = (2021, 2022)
    valid_years: tuple[int, ...] = (2023, 2024)
    test_years: tuple[int, ...] = (2025,)


QC = QCConfig()
FEATURES = FeatureConfig()
ALERTS = AlertConfig()
LEVELS = ("low", "moderate", "high", "very_high")
