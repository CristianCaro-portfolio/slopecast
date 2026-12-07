"""Figures for the README: hit rate against alert burden, the bulletin map and
the architecture diagram."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from .bulletin import COLORS  # noqa: E402
from .evaluate import capture_curve  # noqa: E402

INK = "#191919"
INK2 = "#666666"
GRID = "#e6e6e6"
SERIES = {"gam": "#257de0", "rain_only_2day": "#f47230", "place_only": "#00b894"}
LABELS = {
    "gam": "GAM: rain, 30 day rain, place, ONI",
    "rain_only_2day": "2 day rain only",
    "place_only": "Place only (history)",
}


def _style(ax):
    ax.spines[["top", "right"]].set_visible(False)
    ax.spines[["left", "bottom"]].set_color(INK2)
    ax.tick_params(colors=INK2, labelsize=9)
    ax.grid(color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def results_figure(test: pd.DataFrame, models: dict, out: Path, gam_levels: dict) -> Path:
    burdens = np.linspace(0.005, 0.5, 100)
    fig, ax = plt.subplots(figsize=(8, 5), dpi=150)
    for name in ("gam", "rain_only_2day", "place_only"):
        cap = capture_curve(test, models[name].score(test), burdens)
        ax.plot(burdens * 100, cap * 100, color=SERIES[name], linewidth=2, label=LABELS[name])
    ax.plot([0, 50], [0, 50], color=INK2, linewidth=1, linestyle="--", label="Random")
    hi = gam_levels["high"]
    ax.scatter([hi["burden"] * 100], [hi["hit_rate"] * 100], s=60, color=SERIES["gam"],
               edgecolor="white", linewidth=2, zorder=5)
    ax.annotate(
        f"High level: {hi['hit_rate'] * 100:.0f}% of reports\nwith {hi['burden'] * 100:.0f}% of days on alert",
        (hi["burden"] * 100, hi["hit_rate"] * 100), xytext=(30, -70), textcoords="offset points",
        arrowprops={"arrowstyle": "-", "color": INK2, "linewidth": 0.8},
        fontsize=9, color=INK,
    )
    ax.set_xlim(0, 50)
    ax.set_ylim(0, 100)
    ax.set_xlabel("Municipality-days on alert (%)", color=INK, fontsize=10)
    ax.set_ylabel("Landslide reports warned (%)", color=INK, fontsize=10)
    ax.set_title("2025 held out, UNGRD landslide reports vs IDEAM rain gauges",
                 color=INK, fontsize=11, loc="left")
    _style(ax)
    ax.legend(frameon=False, fontsize=9, loc="lower right", labelcolor=INK)
    fig.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, facecolor="white")
    plt.close(fig)
    return out


def bulletin_figure(bulletin: pd.DataFrame, day: str, out: Path) -> Path:
    fig, ax = plt.subplots(figsize=(6, 7.5), dpi=150)
    order = ["no_data", "low", "moderate", "high", "very_high"]
    for lvl in order:
        b = bulletin[bulletin.level == lvl]
        if b.empty:
            continue
        ax.scatter(b.lon, b.lat, s=10 if lvl in ("low", "no_data") else 22, color=COLORS[lvl],
                   edgecolor="white", linewidth=0.4, label=f"{lvl.replace('_', ' ')} ({len(b)})")
    ax.set_aspect("equal")
    ax.set_xlim(-79.5, -66.5)  # mainland; San Andres sits far to the north west
    ax.set_title(f"Alert levels for {day}", color=INK, fontsize=11, loc="left")
    ax.set_xlabel("Longitude", color=INK2, fontsize=9)
    ax.set_ylabel("Latitude", color=INK2, fontsize=9)
    _style(ax)
    ax.legend(frameon=False, fontsize=8, loc="lower left", labelcolor=INK)
    fig.tight_layout()
    fig.savefig(out, facecolor="white")
    plt.close(fig)
    return out


def architecture_figure(out: Path) -> Path:
    fig, ax = plt.subplots(figsize=(11, 3.6), dpi=150)
    ax.axis("off")
    boxes = [
        (0.00, "Open data", "IDEAM gauges (2-60 min)\nUNGRD reports\nDIVIPOLA, NOAA ONI"),
        (0.205, "Ingest (dlt)", "server side daily sums\nincremental + merge\nDuckDB warehouse"),
        (0.41, "Fix + QC", "UNGRD code repair\ninterval aware QC\ndry while neighbours wet"),
        (0.615, "Features + GAM", "IDW rain per municipality\n1 day + 30 day rain\nplace prior, ONI"),
        (0.82, "Alerts", "levels set by alert\nbudget, CSV + map\nno data is never low"),
    ]
    w, h, y = 0.18, 0.62, 0.2
    for i, (x, title, body) in enumerate(boxes):
        ax.add_patch(plt.Rectangle((x, y), w, h, facecolor="#f4f7fb", edgecolor=SERIES["gam"],
                                   linewidth=1.5, transform=ax.transAxes))
        ax.text(x + w / 2, y + h - 0.1, title, ha="center", va="center", fontsize=11,
                color=INK, weight="bold", transform=ax.transAxes)
        ax.text(x + w / 2, y + h / 2 - 0.04, body, ha="center", va="center", fontsize=8.5,
                color=INK2, transform=ax.transAxes)
        if i < len(boxes) - 1:
            ax.annotate("", xy=(x + 0.205, y + h / 2), xytext=(x + w + 0.002, y + h / 2),
                        xycoords="axes fraction",
                        arrowprops={"arrowstyle": "-|>", "color": INK2, "linewidth": 1.5})
    ax.text(0.02, 0.92, "slopecast", fontsize=13, color=INK, weight="bold", transform=ax.transAxes)
    ax.text(0.02, 0.06,
            "Train 2021-2022 (history prior from 2019), alert cut-offs on 2023-2024, results on 2025 held out",
            fontsize=9, color=INK2, transform=ax.transAxes)
    fig.savefig(out, facecolor="white", bbox_inches="tight")
    plt.close(fig)
    return out
