"""Daily bulletin: one alert level per municipality for a given day.

Outputs a CSV that a risk office can load in a spreadsheet and an HTML map.
Municipalities whose gauges did not pass QC are listed as "no_data", never as
"low", so a silent gauge cannot hide a storm.
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import folium
import numpy as np
import pandas as pd

from .config import LEVELS
from .evaluate import NEEDED
from .model import ThresholdModel

COLORS = {
    "low": "#2e7d32",
    "moderate": "#f9a825",
    "high": "#ef6c00",
    "very_high": "#c62828",
    "no_data": "#9e9e9e",
}


def latest_day(con: duckdb.DuckDBPyConnection) -> str:
    """Last day where at least half of the usual municipalities have clean rain."""
    row = con.sql(
        """
        with c as (
            select day, count(rain_mm) as n from core.muni_day group by day
        )
        select max(day) from c where n >= 0.5 * (select median(n) from c)
        """
    ).fetchall()[0]
    return str(row[0])


def build(con: duckdb.DuckDBPyConnection, model: ThresholdModel, day: str) -> pd.DataFrame:
    df = con.sql(
        f"""
        select d.*, m.name, m.lat, m.lon
        from core.muni_day d join raw.municipality m using (divipola)
        where d.day = date '{day}'
        """
    ).df()
    ok = df[NEEDED].notna().all(axis=1)
    df["score"] = np.nan
    df["level"] = "no_data"
    if ok.any():
        scored = df[ok]
        df.loc[ok, "score"] = model.score(scored)
        df.loc[ok, "level"] = [LEVELS[i] for i in model.levels(scored)]
    order = {lvl: i for i, lvl in enumerate(("very_high", "high", "moderate", "low", "no_data"))}
    df["_o"] = df["level"].map(order)
    df = df.sort_values(["_o", "score"], ascending=[True, False]).drop(columns="_o")
    return df


def write(df: pd.DataFrame, day: str, out_dir: Path) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    cols = ["divipola", "name", "level", "score", "rain_mm", "rain_prev_mm", "a30",
            "n_gauges", "nearest_km", "oni"]
    csv = out_dir / f"bulletin_{day}.csv"
    df[[c for c in cols if c in df.columns]].round(3).to_csv(csv, index=False)

    fmap = folium.Map(location=[5.5, -74.5], zoom_start=6, tiles="CartoDB positron")
    for r in df.itertuples():
        rain = "n/a" if pd.isna(r.rain_mm) else f"{r.rain_mm:.1f} mm"
        a30 = "n/a" if pd.isna(r.a30) else f"{r.a30:.0f} mm"
        folium.CircleMarker(
            location=[r.lat, r.lon],
            radius=6 if r.level in ("high", "very_high") else 4,
            color=COLORS[r.level],
            fill=True,
            fill_opacity=0.85,
            popup=f"{r.name} ({r.divipola})<br>level: {r.level}<br>rain: {rain}<br>30 days: {a30}",
        ).add_to(fmap)
    html = out_dir / f"bulletin_{day}.html"
    fmap.save(str(html))
    return {"csv": csv, "html": html}
