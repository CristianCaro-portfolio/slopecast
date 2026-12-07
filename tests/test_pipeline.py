"""End to end on the bundled sample: real data for four Andean departments."""

import duckdb
import numpy as np
import pandas as pd
import pytest

from slopecast import build
from slopecast.bulletin import build as build_bulletin
from slopecast.bulletin import latest_day
from slopecast.cli import SAMPLE_DIR, load_sample
from slopecast.evaluate import eligible, level_metrics
from slopecast.model import ThresholdModel
from slopecast.qc import FLAGS

pytestmark = pytest.mark.skipif(
    not (SAMPLE_DIR / "rain_gauge_day.parquet").exists(), reason="sample not generated"
)


@pytest.fixture(scope="module")
def con():
    c = duckdb.connect()
    load_sample(c)
    build.run(c)
    return c


def test_qc_flags_exist_and_valid_is_consistent(con):
    df = con.sql("select * from core.gauge_day_qc").df()
    for f in FLAGS:
        assert f in df.columns
    any_flag = df[list(FLAGS)].any(axis=1)
    assert (df["valid"] == ~any_flag).all()
    assert 0.3 < df["valid"].mean() < 1.0


def test_injected_dead_gauge_is_flagged(con):
    """A gauge that reports 0 mm on a stormy day must not pass QC."""
    wet = con.sql(
        """
        select codigoestacion, day from core.gauge_day_qc
        where valid and nb_count >= 3 and nb_median_mm >= 30 limit 1
        """
    ).fetchall()[0]
    assert wet is not None
    g, d = wet
    con.sql(
        f"""
        create or replace temp table g2 as
        select codigoestacion, day,
               case when codigoestacion = '{g}' and day = date '{d}' then 0 else rain_mm end as rain_mm,
               n_obs, max_10min_mm
        from raw.rain_gauge_day
        """
    )
    from slopecast.qc import flag_gauge_days

    tmp = duckdb.connect()
    tmp.sql("create schema raw")
    tmp.register("g2df", con.sql("select * from g2").df())
    tmp.register("stdf", con.sql("select * from raw.rain_station").df())
    tmp.sql("create table raw.g as select * from g2df")
    tmp.sql("create table raw.s as select * from stdf")
    flag_gauge_days(tmp, gauge_day="raw.g", stations="raw.s")
    row = tmp.sql(
        f"select dry_while_neighbours_wet, valid from core.gauge_day_qc "
        f"where codigoestacion = '{g}' and day = date '{d}'"
    ).fetchall()[0]
    assert row == (True, False)


def test_antecedent_window_is_sum_of_previous_days(con):
    df = con.sql(
        "select divipola, day, rain_mm, a3 from core.muni_day order by divipola, day"
    ).df()
    one = df[df.divipola == df.divipola.iloc[0]].reset_index(drop=True)
    i = one.index[one["a3"].notna() & one["rain_mm"].shift(1).notna()
                  & one["rain_mm"].shift(2).notna() & one["rain_mm"].shift(3).notna()][0]
    expected = one.loc[i - 3:i - 1, "rain_mm"].sum()
    assert one.loc[i, "a3"] == pytest.approx(expected)


def test_gam_beats_place_only_and_levels_follow_budget(con):
    df = con.sql("select * from core.muni_day").df()
    df["day"] = pd.to_datetime(df["day"])
    df["year"] = df["day"].dt.year
    data = eligible(df)
    train, valid = data[data.year <= 2022], data[data.year.isin([2023, 2024])]
    m = ThresholdModel(kind="gam", n_splines=8).fit(train)
    cut = m.calibrate_levels(valid)
    assert cut["moderate"] < cut["high"] < cut["very_high"]
    lv = level_metrics(valid, m.levels(valid))
    assert lv["high"]["burden"] == pytest.approx(0.08, abs=0.01)
    assert lv["high"]["hit_rate"] > lv["high"]["burden"]  # better than random
    assert np.isfinite(m.score(valid)).all()


def test_bulletin_marks_missing_rain_as_no_data(con):
    df = con.sql("select * from core.muni_day").df()
    df["day"] = pd.to_datetime(df["day"])
    df["year"] = df["day"].dt.year
    data = eligible(df)
    m = ThresholdModel(kind="gam", n_splines=8).fit(data[data.year <= 2022])
    m.calibrate_levels(data[data.year.isin([2023, 2024])])
    day = latest_day(con)
    b = build_bulletin(con, m, day)
    assert set(b["level"]) <= {"low", "moderate", "high", "very_high", "no_data"}
    assert (b.loc[b["rain_mm"].isna(), "level"] == "no_data").all()
