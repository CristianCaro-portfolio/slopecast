"""Transform step: fix UNGRD codes, QC gauge-days, build municipality-days."""

from __future__ import annotations

import logging

import duckdb

from . import config
from .features import build_muni_day
from .qc import flag_gauge_days, qc_summary
from .reconcile import build_emergency_clean

log = logging.getLogger(__name__)


def connect(read_only: bool = False) -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(config.WAREHOUSE), read_only=read_only)


def run(con: duckdb.DuckDBPyConnection | None = None) -> dict:
    con = con or connect()
    codes = build_emergency_clean(con)
    flag_gauge_days(con)
    qc = qc_summary(con).iloc[0].to_dict()
    log.info("qc %s", qc)
    build_muni_day(con)
    stats = con.sql(
        """
        select count(*) as muni_days, count(distinct divipola) as municipalities,
               avg((rain_mm is not null)::int) as share_with_clean_rain,
               sum(landslide::int) as landslide_days
        from core.muni_day
        """
    ).df().iloc[0].to_dict()
    log.info("muni_day %s", stats)
    return {"ungrd_codes": codes.to_dict(), "qc": qc, "muni_day": stats}
