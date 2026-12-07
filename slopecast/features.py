"""From clean gauge-days to one row per municipality and day.

Each row holds the rain that fell on the day, the rain of the days before
(antecedent windows), the ENSO phase and whether UNGRD received a landslide
report for that municipality on that day. The ONI of the current month is
often not published yet, so the latest available month is used (as-of join).
"""

from __future__ import annotations

import duckdb
import pandas as pd

from .config import FEATURES, FeatureConfig
from .geo import pairs_within


def muni_gauges(con: duckdb.DuckDBPyConnection, cfg: FeatureConfig = FEATURES) -> pd.DataFrame:
    munis = con.sql("select divipola, lat, lon from raw.municipality").df()
    st = con.sql(
        "select distinct codigoestacion, latitud as lat, longitud as lon from raw.rain_station "
        "where codigoestacion in (select codigoestacion from core.gauge_day_qc)"
    ).df().drop_duplicates("codigoestacion")
    return pairs_within(munis, st, cfg.gauge_radius_km, "divipola", "codigoestacion")


def build_prior(con: duckdb.DuckDBPyConnection, cfg: FeatureConfig = FEATURES) -> None:
    """Landslide history per municipality, from UNGRD reports only.

    Reports do not need rain gauges, so the prior covers every municipality and
    the years before the gauge series starts. Only years up to the end of the
    training period are used. The daily rate is shrunk toward the national
    rate with a prior worth `prior_strength_days` days, so a municipality with
    one bad week does not look like the most dangerous place in the country.
    """
    m = cfg.prior_strength_days
    con.sql(
        f"""
        create or replace table core.muni_prior as
        with k as (
            select divipola, count(distinct day) as report_days
            from core.emergency_clean
            where divipola is not null
              and day >= date '{cfg.prior_start}' and day <= date '{cfg.prior_end}'
            group by 1
        ),
        n as (
            select date_diff('day', date '{cfg.prior_start}', date '{cfg.prior_end}') + 1 as days
        ),
        p as (
            select sum(coalesce(k.report_days, 0)) / (count(*) * (select days from n)) as p0
            from raw.municipality mu left join k using (divipola)
        )
        select mu.divipola, coalesce(k.report_days, 0) as report_days,
               (coalesce(k.report_days, 0) + {m} * p.p0) / ((select days from n) + {m}) as prior_rate
        from raw.municipality mu left join k using (divipola), p
        """
    )


def build_muni_day(con: duckdb.DuckDBPyConnection, cfg: FeatureConfig = FEATURES) -> None:
    """Create core.muni_day. Needs core.gauge_day_qc, core.emergency_clean and raw tables."""
    build_prior(con, cfg)
    mg = muni_gauges(con, cfg)
    con.register("mg_df", mg)
    con.sql("create schema if not exists core")
    con.sql("create or replace table core.muni_gauge as select * from mg_df")
    con.unregister("mg_df")

    # Inverse distance weights, floored at 1 km so a gauge in the town square
    # does not take all the weight.
    con.sql(
        """
        create or replace table core.muni_rain as
        select m.divipola, q.day,
               sum(q.rain_mm / pow(greatest(m.dist_km, 1), 2))
                 / sum(1 / pow(greatest(m.dist_km, 1), 2)) as rain_mm,
               count(*) as n_gauges,
               min(m.dist_km) as nearest_km
        from core.muni_gauge m
        join core.gauge_day_qc q using (codigoestacion)
        where q.valid
        group by 1, 2
        """
    )

    windows = []
    for k in cfg.antecedent_days:
        windows.append(
            f"""case when count(rain_mm) over w{k} >= 0.8 * {k}
                     then sum(rain_mm) over w{k} end as a{k}"""
        )
    window_defs = ", ".join(
        f"w{k} as (partition by divipola order by day "
        f"range between interval {k} day preceding and interval 1 day preceding)"
        for k in cfg.antecedent_days
    )
    con.sql(
        f"""
        create or replace table core.muni_day as
        with span as (
            select divipola, min(day) as d0, max(day) as d1 from core.muni_rain group by 1
        ),
        cal as (
            select divipola, cast(unnest(generate_series(d0, d1, interval 1 day)) as date) as day
            from span
        ),
        base as (
            select c.divipola, c.day, r.rain_mm, coalesce(r.n_gauges, 0) as n_gauges, r.nearest_km
            from cal c left join core.muni_rain r using (divipola, day)
        ),
        feats as (
            select *,
                   lag(rain_mm, 1) over (partition by divipola order by day) as rain_prev_mm,
                   {", ".join(windows)}
            from base
            window {window_defs}
        ),
        reports as (
            select divipola, cast(day as date) as day, count(*) as n_reports,
                   sum(deaths) as deaths, sum(people_affected) as people_affected
            from core.emergency_clean where divipola is not null group by 1, 2
        ),
        oni_m as (
            select make_date(year, month, 1) as m, oni from raw.oni
        )
        select f.*,
               f.rain_mm + coalesce(f.rain_prev_mm, 0) as rain_2d_mm,
               coalesce(rp.n_reports, 0) > 0 as landslide,
               coalesce(rp.deaths, 0) as deaths,
               coalesce(rp.people_affected, 0) as people_affected,
               pr.prior_rate,
               o.oni
        from feats f
        left join reports rp on rp.divipola = f.divipola and rp.day = f.day
        left join core.muni_prior pr on pr.divipola = f.divipola
        asof left join oni_m o on date_trunc('month', f.day) >= o.m
        """
    )


def enso_phase(oni: pd.Series) -> pd.Series:
    """NOAA convention: +-0.5 C on the 3 month mean."""
    return pd.cut(oni, [-99, -0.5, 0.5, 99], labels=["nina", "neutral", "nino"]).astype(str)
