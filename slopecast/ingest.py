"""Load the open data into a local DuckDB file with dlt."""

from __future__ import annotations

import logging

import dlt

from . import config
from .sources import open_data

log = logging.getLogger(__name__)
DATASET = "raw"


def pipeline() -> dlt.Pipeline:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    return dlt.pipeline(
        pipeline_name="slopecast",
        destination=dlt.destinations.duckdb(str(config.WAREHOUSE)),
        dataset_name=DATASET,
        pipelines_dir=str(config.DATA_DIR / ".dlt"),
    )


def run(
    rain_end: str | None = None,
    rain_start: str | None = None,
    chunk_days: int = 31,
    workers: int = 3,
    only=None,
):
    source = open_data(rain_end=rain_end, rain_start=rain_start, chunk_days=chunk_days, workers=workers)
    if only:
        source = source.with_resources(*only)
    info = pipeline().run(source)
    log.info("%s", info)
    return info
