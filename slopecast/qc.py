"""Quality control for gauge-days.

A landslide alert is only as good as the rain behind it. A gauge that went
offline at noon reports a small number that looks like a dry day, and a dry day
lowers the alert. So every gauge-day gets flags, and only clean ones are used.
When no clean gauge covers a municipality the alert says "no data", never "low".
"""

from __future__ import annotations

import duckdb
import pandas as pd

from .config import QC, QCConfig
from .geo import pairs_within

FLAGS = (
    "unknown_interval",
    "incomplete",
    "duplicated_rows",
    "negative",
    "implausible_day",
    "implausible_reading",
    "dry_while_neighbours_wet",
)


def station_neighbours(stations: pd.DataFrame, cfg: QCConfig = QC) -> pd.DataFrame:
    s = stations.rename(columns={"latitud": "lat", "longitud": "lon"})
    pairs = pairs_within(s, s.rename(columns={"codigoestacion": "neighbour"}),
                         cfg.neighbour_radius_km, "codigoestacion", "neighbour")
    return pairs[pairs.codigoestacion != pairs.neighbour].reset_index(drop=True)


def flag_gauge_days(
    con: duckdb.DuckDBPyConnection,
    gauge_day: str = "raw.rain_gauge_day",
    stations: str = "raw.rain_station",
    cfg: QCConfig = QC,
) -> None:
    """Create table core.gauge_day_qc with one boolean column per flag."""
    st = con.sql(
        f"select distinct codigoestacion, latitud, longitud from {stations} "
        f"where codigoestacion in (select distinct codigoestacion from {gauge_day})"
    ).df()
    st = st.drop_duplicates("codigoestacion")
    nb = station_neighbours(st, cfg)
    con.register("nb_df", nb)
    con.sql("create schema if not exists core")
    intervals = ", ".join(str(i) for i in cfg.readings_per_day)
    # Gauges in the open table report every 2, 5, 10 or 60 minutes, and some
    # change interval over time. The expected count for a gauge-day is the
    # most common count for that gauge in that month, snapped to a known
    # interval. A modal count that matches no interval (for example 864 = 720 two minute readings plus
    # 144 duplicated ten minute rows) means the daily sum cannot be trusted.
    con.sql(
        f"""
        create or replace table core.gauge_day_qc as
        with g as (
            select codigoestacion, cast(day as date) as day, rain_mm, n_obs,
                   max_10min_mm as max_reading_mm
            from {gauge_day}
        ),
        modal as (
            select codigoestacion, date_trunc('month', day) as m, mode(n_obs) as modal_n
            from g group by 1, 2
        ),
        intervals as (select unnest([{intervals}]) as i),
        modal_snapped as (
            -- A gauge that usually reports 139 of 144 readings is a ten minute
            -- gauge with small losses, so snap to the closest known interval.
            select md.codigoestacion, md.m,
                   (select min(i) from intervals
                    where md.modal_n between {cfg.min_completeness} * i and 1.05 * i) as expected_n
            from modal md
        ),
        g2 as (
            select g.*, ms.expected_n
            from g join modal_snapped ms
              on ms.codigoestacion = g.codigoestacion and ms.m = date_trunc('month', g.day)
        ),
        usable as (
            select * from g2
            where expected_n is not null
              and n_obs between {cfg.min_completeness} * expected_n and 1.05 * expected_n
        ),
        neighbour_rain as (
            select g2.codigoestacion, g2.day,
                   median(o.rain_mm) as nb_median_mm, count(*) as nb_count
            from g2
            join nb_df n on n.codigoestacion = g2.codigoestacion
            join usable o on o.codigoestacion = n.neighbour and o.day = g2.day
            group by 1, 2
        )
        select g2.*,
               least(g2.n_obs / g2.expected_n, 1.0) as completeness,
               nr.nb_median_mm,
               coalesce(nr.nb_count, 0) as nb_count,
               g2.expected_n is null as unknown_interval,
               coalesce(g2.n_obs < {cfg.min_completeness} * g2.expected_n, false) as incomplete,
               coalesce(g2.n_obs > 1.05 * g2.expected_n, false) as duplicated_rows,
               g2.rain_mm < 0 as negative,
               g2.rain_mm > {cfg.max_daily_mm} as implausible_day,
               g2.max_reading_mm > {cfg.max_reading_mm} as implausible_reading,
               (g2.rain_mm = 0 and coalesce(nr.nb_count, 0) >= {cfg.min_neighbours}
                and nr.nb_median_mm >= {cfg.dry_neighbour_mm}) as dry_while_neighbours_wet
        from g2 left join neighbour_rain nr using (codigoestacion, day)
        """
    )
    flag_any = " or ".join(FLAGS)
    con.sql("alter table core.gauge_day_qc add column valid boolean")
    con.sql(f"update core.gauge_day_qc set valid = not ({flag_any})")
    con.unregister("nb_df")


def qc_summary(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    cols = ", ".join(f"avg({f}::int) as {f}" for f in FLAGS)
    return con.sql(
        f"select count(*) as gauge_days, avg(valid::int) as valid_share, {cols} "
        "from core.gauge_day_qc"
    ).df()
