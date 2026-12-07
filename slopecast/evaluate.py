"""Train on 2019-2022, set alert cut-offs on 2023-2024, report on 2025.

Every model is scored on the same rows, so differences come from the model and
not from which municipalities happened to have data. Alert levels are compared
at the same alert burden (share of municipality-days on alert), which is the
cost the risk agency pays.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict

import duckdb
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, roc_auc_score

from .config import ALERTS, LEVELS, AlertConfig
from .model import ThresholdModel

log = logging.getLogger(__name__)

NEEDED = ["rain_mm", "rain_prev_mm", "a3", "a7", "a15", "a30", "oni"]


def load_muni_day(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    df = con.sql("select * from core.muni_day").df()
    df["day"] = pd.to_datetime(df["day"])
    df["year"] = df["day"].dt.year
    return df


def eligible(df: pd.DataFrame) -> pd.DataFrame:
    """Rows with clean rain today, yesterday and enough antecedent days."""
    return df.dropna(subset=NEEDED)


def split(df: pd.DataFrame, cfg: AlertConfig = ALERTS):
    return (
        df[df.year.isin(cfg.train_years)],
        df[df.year.isin(cfg.valid_years)],
        df[df.year.isin(cfg.test_years)],
    )


def level_metrics(df: pd.DataFrame, levels: np.ndarray) -> dict[str, dict[str, float]]:
    """Burden and hit rate per level.

    An event counts as warned if the municipality was at the level on the
    report day or the day before, because reports are often filed a day late.
    """
    d = df[["divipola", "day", "landslide", "deaths"]].copy()
    d["lvl"] = levels
    d = d.sort_values(["divipola", "day"])
    prev = d.groupby("divipola")["lvl"].shift(1)
    prev_gap = (d["day"] - d.groupby("divipola")["day"].shift(1)).dt.days
    prev = prev.where(prev_gap == 1, 0).fillna(0)
    d["lvl_window"] = np.maximum(d["lvl"].to_numpy(), prev.to_numpy().astype(int))
    pos = d[d.landslide]
    fatal = pos[pos.deaths > 0]
    out = {}
    for i, lvl in enumerate(LEVELS[1:], start=1):
        burden = float((d["lvl"] >= i).mean())
        hit = float((pos["lvl_window"] >= i).mean()) if len(pos) else float("nan")
        hit_fatal = float((fatal["lvl_window"] >= i).mean()) if len(fatal) else float("nan")
        out[lvl] = {
            "burden": round(burden, 4),
            "hit_rate": round(hit, 4),
            "hit_rate_fatal": round(hit_fatal, 4),
            "lift": round(hit / burden, 2) if burden else float("nan"),
        }
    return out


def capture_curve(test: pd.DataFrame, scores: np.ndarray, burdens: np.ndarray) -> np.ndarray:
    """Share of landslide days caught (same day or day before) at each burden."""
    d = test[["divipola", "day", "landslide"]].copy()
    d["s"] = scores
    d = d.sort_values(["divipola", "day"])
    prev = d.groupby("divipola")["s"].shift(1)
    gap = (d["day"] - d.groupby("divipola")["day"].shift(1)).dt.days
    d["sw"] = np.fmax(d["s"], prev.where(gap == 1))
    pos = d.loc[d.landslide, "sw"].to_numpy()
    cuts = np.quantile(d["s"].to_numpy(), 1 - burdens)
    return np.array([(pos >= c).mean() for c in cuts])


def score_metrics(y: np.ndarray, s: np.ndarray) -> dict[str, float]:
    return {
        "roc_auc": round(float(roc_auc_score(y, s)), 4),
        "pr_auc": round(float(average_precision_score(y, s)), 4),
        "base_rate": round(float(y.mean()), 5),
    }


def compare_windows(train, valid, windows=("a3", "a7", "a15", "a30")) -> pd.DataFrame:
    """Which antecedent window carries the signal, judged on validation years."""
    rows = []
    for w in windows:
        m = ThresholdModel(kind="gam", antecedent=w).fit(train)
        rows.append({"antecedent": w, **score_metrics(valid["landslide"].to_numpy(), m.score(valid))})
    return pd.DataFrame(rows)


def run(con: duckdb.DuckDBPyConnection, cfg: AlertConfig = ALERTS) -> dict:
    full = load_muni_day(con)
    data = eligible(full)
    train, valid, test = split(data, cfg)
    log.info("rows train=%d valid=%d test=%d", len(train), len(valid), len(test))

    windows = compare_windows(train, valid)
    best = windows.sort_values("roc_auc", ascending=False).iloc[0]["antecedent"]

    specs = {
        "rain_only_2day": ThresholdModel(kind="rain_only"),
        "place_only": ThresholdModel(kind="place_only"),
        "logistic": ThresholdModel(kind="logistic", antecedent=best),
        "gam": ThresholdModel(kind="gam", antecedent=best),
        "gam_next_day": ThresholdModel(kind="gam", trigger="rain_prev_mm", prev=None, antecedent=best),
    }
    results, fitted = {}, {}
    y = test["landslide"].to_numpy()
    burdens = np.array([0.02, 0.05, 0.10, 0.20])
    for name, m in specs.items():
        m.fit(train)
        m.calibrate_levels(valid, cfg)
        s_test = m.score(test)
        lv = m.levels(test)
        cap = capture_curve(test, s_test, burdens)
        results[name] = {
            "scores": score_metrics(y, s_test),
            "levels": level_metrics(test, lv),
            # Same burden for every model, set on the test year itself: a fair
            # comparison of ranking, separate from how the cut-offs travel.
            "warned_at_equal_burden": {
                f"{b:.0%}": round(float(c), 4) for b, c in zip(burdens, cap, strict=True)
            },
        }
        fitted[name] = m
        log.info("%s %s", name, results[name]["scores"])

    # Coverage: how many 2025 reports could be judged at all.
    reports_test = full[full.year.isin(cfg.test_years) & full.landslide]
    coverage = {
        "test_reports_in_covered_munis": int(len(reports_test)),
        "test_reports_with_clean_rain": int(test["landslide"].sum()),
        "test_fatal_reports_with_clean_rain": int((test.landslide & (test.deaths > 0)).sum()),
        "munis_with_clean_rain_in_test": int(test["divipola"].nunique()),
    }
    summary = {
        "config": asdict(cfg),
        "rows": {"train": len(train), "valid": len(valid), "test": len(test)},
        "window_selection_valid": windows.to_dict(orient="records"),
        "antecedent_window": best,
        "coverage": coverage,
        "models": results,
    }
    return {"summary": summary, "models": fitted, "test": test, "full": full}


def dump(summary: dict, path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(summary, indent=2, default=str))
