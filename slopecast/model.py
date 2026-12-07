"""Rainfall thresholds as a GAM, and the alert levels on top of it.

The idea follows Sanchez and Aristizabal (EGUsphere, Nov 2026): fit a
generalized additive model of landslide occurrence on trigger rain,
antecedent rain, place and ENSO phase, and turn its output into alert levels.
They did it per slope unit in one valley. Here the unit is the municipality
and the country is the study area, so "place" becomes a smoothed historical
landslide rate per municipality (core.muni_prior), built from UNGRD reports
up to the end of the training period.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from pygam import LogisticGAM, l, s
from sklearn.linear_model import LogisticRegression

from .config import ALERTS, LEVELS, AlertConfig


def design(df: pd.DataFrame, trigger: str = "rain_mm", antecedent: str = "a7",
           prev: str | None = "rain_prev_mm") -> pd.DataFrame:
    rate = df["prior_rate"].fillna(df["prior_rate"].median()).clip(1e-6, 1 - 1e-6)
    cols = {
        "trigger": np.log1p(df[trigger].clip(lower=0)),
        "antecedent": np.log1p(df[antecedent].clip(lower=0)),
        "place": np.log(rate / (1 - rate)),
        # ONI as a linear term, not a phase factor: the training years
        # (2021-2022) had no El Nino, and a factor cannot extrapolate to one.
        "oni": df["oni"].fillna(0).clip(-2.5, 2.5),
    }
    if prev:
        cols["prev"] = np.log1p(df[prev].fillna(0).clip(lower=0))
    return pd.DataFrame(cols, index=df.index)


def case_control(df: pd.DataFrame, neg_share: float, seed: int = 7) -> tuple[pd.DataFrame, np.ndarray]:
    """Keep every landslide day and a random share of the others, with weights.

    The weights undo the sampling, so the model still outputs a daily
    probability on the original scale.
    """
    rng = np.random.default_rng(seed)
    pos = df["landslide"].to_numpy()
    keep = pos | (rng.random(len(df)) < neg_share)
    w = np.where(pos[keep], 1.0, 1.0 / neg_share)
    return df[keep], w


@dataclass
class ThresholdModel:
    kind: str = "gam"  # gam | logistic | rain_only | place_only
    trigger: str = "rain_mm"
    antecedent: str = "a7"
    prev: str | None = "rain_prev_mm"
    n_splines: int = 12
    neg_share: float = 0.05
    model: object = field(default=None, repr=False)
    cutoffs: dict[str, float] = field(default_factory=dict)

    def _x(self, df: pd.DataFrame) -> pd.DataFrame:
        return design(df, self.trigger, self.antecedent, self.prev)

    def fit(self, train: pd.DataFrame) -> ThresholdModel:
        if self.kind in ("rain_only", "place_only"):
            return self
        sample, w = case_control(train, self.neg_share)
        x = self._x(sample)
        y = sample["landslide"].to_numpy().astype(int)
        if self.kind == "gam":
            terms = s(0, n_splines=self.n_splines) + s(1, n_splines=self.n_splines) \
                + s(2, n_splines=self.n_splines) + l(3)
            if self.prev:
                terms = terms + s(4, n_splines=self.n_splines)
            self.model = LogisticGAM(terms, max_iter=200).fit(x.to_numpy(), y, weights=w)
        elif self.kind == "logistic":
            self.model = LogisticRegression(max_iter=1000).fit(x, y, sample_weight=w)
        else:
            raise ValueError(f"unknown model kind {self.kind}")
        return self

    def score(self, df: pd.DataFrame) -> np.ndarray:
        if self.kind == "rain_only":
            return df[self.trigger].to_numpy() + df[self.prev].fillna(0).to_numpy()
        x = self._x(df)
        if self.kind == "place_only":
            return x["place"].to_numpy()
        if self.kind == "gam":
            return self.model.predict_proba(x.to_numpy())
        return self.model.predict_proba(x)[:, 1]

    def calibrate_levels(self, valid: pd.DataFrame, cfg: AlertConfig = ALERTS) -> dict[str, float]:
        """Cut-offs so each level is reached on its budgeted share of municipality-days."""
        sc = self.score(valid)
        self.cutoffs = {lvl: float(np.quantile(sc, 1 - b)) for lvl, b in cfg.budgets.items()}
        return self.cutoffs

    def levels(self, df: pd.DataFrame) -> np.ndarray:
        return assign_levels(self.score(df), self.cutoffs)


def assign_levels(scores: np.ndarray, cutoffs: dict[str, float]) -> np.ndarray:
    idx = np.zeros(len(scores), dtype=int)
    for i, lvl in enumerate(LEVELS[1:], start=1):
        idx[scores >= cutoffs[lvl]] = i
    return idx
