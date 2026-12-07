from datetime import date

import numpy as np
import pandas as pd
import pytest

from slopecast.features import enso_phase
from slopecast.geo import haversine_km, pairs_within
from slopecast.model import assign_levels, case_control
from slopecast.sources import date_chunks, normalize_emergency, parse_oni


def test_haversine_bogota_medellin():
    # Bogota to Medellin is about 240 km in a straight line.
    d = haversine_km(4.711, -74.072, 6.244, -75.581)
    assert 230 < d < 250


def test_pairs_within_radius():
    a = pd.DataFrame({"id": ["a"], "lat": [6.0], "lon": [-75.0]})
    b = pd.DataFrame({"g": ["near", "far"], "lat": [6.05, 7.0], "lon": [-75.0, -75.0]})
    p = pairs_within(a, b, 15, "id", "g")
    assert p["g"].tolist() == ["near"]
    assert p["dist_km"].iloc[0] == pytest.approx(5.56, abs=0.1)


def test_date_chunks_cover_range_without_overlap():
    chunks = date_chunks(date(2025, 1, 1), date(2025, 3, 1), 31)
    assert chunks[0][0] == date(2025, 1, 1)
    assert chunks[-1][1] == date(2025, 3, 1)
    for (_, hi), (lo, _) in zip(chunks, chunks[1:], strict=False):
        assert hi == lo
    assert date_chunks(date(2025, 1, 2), date(2025, 1, 1), 7) == []


def test_parse_oni_maps_season_to_centre_month():
    text = "SEAS  YR   TOTAL   ANOM\n DJF 2025  26.0  -0.60\n SON 2026  29.44   2.73\n"
    rows = parse_oni(text)
    assert rows == [
        {"year": 2025, "month": 1, "oni": -0.6},
        {"year": 2026, "month": 10, "oni": 2.73},
    ]


def test_normalize_emergency_handles_both_schemas():
    old = {"fecha": "2021-05-01T00:00:00.000", "municipio": "Salgar ", "departamento": "antioquia",
           "evento": "MOVIMIENTO EN MASA", "divipola": "5642", "fallecidos": "2", "personas": "10"}
    new = {"fecha": "2025-05-01T00:00:00.000", "municipio": "SALGAR", "departamento": "ANTIOQUIA",
           "evento": "MOVIMIENTO EN MASA", "codificaci_n_segun_divipola": "5642", "muertos": "3",
           "viv_destru": "1"}
    a, b = normalize_emergency(old, "x"), normalize_emergency(new, "y")
    assert a["divipola"] == b["divipola"] == "05642"
    assert a["deaths"] == 2 and b["deaths"] == 3
    assert a["municipio"] == "SALGAR" and b["homes_destroyed"] == 1
    assert normalize_emergency({"fecha": "2025-01-01", "divipola": "0"}, "z")["divipola"] is None


def test_enso_phase_thresholds():
    out = enso_phase(pd.Series([-1.0, -0.5, 0.0, 0.5, 2.7]))
    assert out.tolist() == ["nina", "nina", "neutral", "neutral", "nino"]


def test_prior_rate_shrinks_toward_national_rate():
    import duckdb

    from slopecast.config import FeatureConfig
    from slopecast.features import build_prior

    con = duckdb.connect()
    con.sql("create schema raw; create schema core")
    con.sql("create table raw.municipality as select * from (values ('a'), ('b'), ('c')) t(divipola)")
    con.sql(
        "create table core.emergency_clean as select * from (values "
        "('a', date '2020-01-01'), ('a', date '2020-01-01'), ('a', date '2020-02-01'), "
        "('b', date '2023-05-01')) t(divipola, day)"
    )
    cfg = FeatureConfig(prior_start="2020-01-01", prior_end="2020-12-31", prior_strength_days=100)
    build_prior(con, cfg)
    p = dict(con.sql("select divipola, prior_rate from core.muni_prior").fetchall())
    p0 = 2 / (3 * 366)  # two distinct report days in a, b is outside the window
    assert p["a"] == pytest.approx((2 + 100 * p0) / (366 + 100))
    assert p["b"] == p["c"] == pytest.approx(100 * p0 / 466)
    assert p["a"] > p["b"]


def test_case_control_weights_restore_counts():
    rng = np.random.default_rng(0)
    df = pd.DataFrame({"landslide": rng.random(200_000) < 0.01})
    sample, w = case_control(df, 0.05)
    assert sample["landslide"].sum() == df["landslide"].sum()
    assert w.sum() == pytest.approx(len(df), rel=0.02)


def test_assign_levels_is_monotonic():
    cut = {"moderate": 0.1, "high": 0.5, "very_high": 0.9}
    lv = assign_levels(np.array([0.0, 0.2, 0.6, 0.95]), cut)
    assert lv.tolist() == [0, 1, 2, 3]


def test_reconcile_fixes_codes_that_do_not_match_the_name():
    from slopecast.reconcile import reconcile

    muni = pd.DataFrame({
        "divipola": ["76364", "20045", "54670", "52210"],
        "dept_code": ["76", "20", "54", "52"],
        "name": ["Jamundí", "Becerril", "San Cali1to", "Contadero"],
    })
    em = pd.DataFrame({
        "departamento": ["VALLE DEL CAUCA", "VALLE DEL CAUCA", "CESAR", "NORTE DE SANTANDER", "NARIÑO", "X"],
        "municipio": ["JAMUNDI", "JAMUNDI", "BECERRIL", "SAN CALIXTO", "EL CONTADERO", "NOWHERE"],
        "divipola": ["76364", "20065", "20045", "54670", "52210", "99999"],
    })
    out = reconcile(em, muni)
    assert out["divipola"].tolist()[:5] == ["76364", "76364", "20045", "54670", "52210"]
    assert out["code_status"].tolist() == ["ok", "resolved", "ok", "ok", "ok", "unresolved"]
    assert pd.isna(out["divipola"].iloc[5])
