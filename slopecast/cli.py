"""Command line: slopecast ingest | build | evaluate | bulletin | sample | demo."""

from __future__ import annotations

import json
import logging
import pickle
from pathlib import Path

import duckdb
import pandas as pd
import typer

from . import build as build_mod
from . import config, plots
from . import evaluate as eval_mod
from .bulletin import build as build_bulletin
from .bulletin import latest_day
from .bulletin import write as write_bulletin

app = typer.Typer(add_completion=False, help="Municipal landslide alert levels from open rain gauges.")
RAW_TABLES = ("rain_gauge_day", "rain_station", "emergency", "municipality", "oni")
SAMPLE_DIR = config.ROOT / "data" / "sample"


@app.callback()
def _setup(verbose: bool = typer.Option(False, "--verbose", "-v")):
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


@app.command()
def ingest(
    rain_end: str = typer.Option(None, help="Last day (exclusive) of rain to pull, YYYY-MM-DD"),
    backfill_start: str = typer.Option(None, help="Re-read rain from this day (backfill)"),
    chunk_days: int = 31,
    workers: int = 3,
):
    """Pull open data into the DuckDB warehouse (incremental for rain)."""
    from .ingest import run

    run(rain_end=rain_end, rain_start=backfill_start, chunk_days=chunk_days, workers=workers)


@app.command()
def build():
    """QC gauge-days and build municipality-day features."""
    out = build_mod.run()
    typer.echo(json.dumps(out, indent=2, default=str))


def _evaluate(con: duckdb.DuckDBPyConnection, out_dir: Path, docs_dir: Path | None) -> dict:
    res = eval_mod.run(con)
    summary = res["summary"]
    total = con.sql(
        "select year(cast(day as date)) as y, count(*) as reports, sum(deaths) as deaths "
        "from raw.emergency group by 1 order by 1"
    ).df()
    summary["ungrd_reports_by_year"] = total.to_dict(orient="records")
    eval_mod.dump(summary, out_dir / "metrics.json")
    with open(out_dir / "gam.pkl", "wb") as fh:
        pickle.dump(res["models"]["gam"], fh)
    fig_dir = docs_dir or out_dir
    plots.results_figure(res["test"], res["models"], fig_dir / "results.png",
                         summary["models"]["gam"]["levels"])
    return summary


@app.command()
def evaluate(docs: bool = typer.Option(True, help="Also write figures to docs/")):
    """Train, set alert cut-offs, and score the held out year."""
    con = build_mod.connect()
    summary = _evaluate(con, config.OUTPUT_DIR, config.ROOT / "docs" if docs else None)
    typer.echo(json.dumps(summary["models"]["gam"], indent=2))


@app.command()
def bulletin(day: str = typer.Option(None, help="YYYY-MM-DD, default: latest day with data")):
    """Alert level per municipality for one day (CSV + HTML map + PNG)."""
    con = build_mod.connect(read_only=True)
    with open(config.OUTPUT_DIR / "gam.pkl", "rb") as fh:
        model = pickle.load(fh)
    day = day or latest_day(con)
    df = build_bulletin(con, model, day)
    paths = write_bulletin(df, day, config.OUTPUT_DIR)
    plots.bulletin_figure(df, day, config.OUTPUT_DIR / f"bulletin_{day}.png")
    counts = df["level"].value_counts().to_dict()
    typer.echo(json.dumps({"day": day, "levels": counts, **{k: str(v) for k, v in paths.items()}}))


@app.command()
def sample(departments: str = "05,17,66,63", out: Path = SAMPLE_DIR):
    """Write a small parquet sample (a few departments) for tests and the demo."""
    con = build_mod.connect(read_only=True)
    codes = ",".join(f"'{c.strip()}'" for c in departments.split(","))
    out.mkdir(parents=True, exist_ok=True)
    munis = f"select divipola from raw.municipality where dept_code in ({codes})"
    queries = {
        "municipality": f"select divipola, dept_code, name, lat, lon from raw.municipality "
                        f"where dept_code in ({codes})",
        "rain_station": "select distinct s.codigoestacion, s.nombreestacion, s.departamento, "
                        "s.municipio, s.latitud, s.longitud from raw.rain_station s "
                        f"join core.muni_gauge g using (codigoestacion) where g.divipola in ({munis})",
        "emergency": "select source_dataset, day, departamento, municipio, divipola, event, deaths, "
                     "injured, missing, people_affected, homes_destroyed, homes_damaged "
                     f"from raw.emergency where divipola in ({munis}) or departamento in "
                     f"(select distinct departamento from raw.emergency where divipola in ({munis}))",
        "oni": "select year, month, oni from raw.oni",
    }
    for name, q in queries.items():
        con.sql(q).df().to_parquet(out / f"{name}.parquet", index=False, compression="zstd")
    st = pd.read_parquet(out / "rain_station.parquet")
    con.register("st", st)
    con.sql(
        "select g.codigoestacion, g.day, round(g.rain_mm, 2) as rain_mm, g.n_obs, "
        "round(g.max_10min_mm, 2) as max_10min_mm from raw.rain_gauge_day g "
        "where g.codigoestacion in (select codigoestacion from st)"
    ).df().to_parquet(out / "rain_gauge_day.parquet", index=False, compression="zstd")
    typer.echo(f"sample written to {out}")


def load_sample(con: duckdb.DuckDBPyConnection, sample_dir: Path = SAMPLE_DIR) -> None:
    con.sql("create schema if not exists raw")
    for t in RAW_TABLES:
        df = pd.read_parquet(sample_dir / f"{t}.parquet")
        con.register("tmp_df", df)
        con.sql(f"create or replace table raw.{t} as select * from tmp_df")
        con.unregister("tmp_df")


@app.command()
def demo(out: Path = typer.Option(Path("output/demo"))):
    """Run the whole pipeline offline on the bundled sample (used in CI)."""
    out.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(out / "demo.duckdb"))
    load_sample(con)
    build_mod.run(con)
    summary = _evaluate(con, out, None)
    with open(out / "gam.pkl", "rb") as fh:
        model = pickle.load(fh)
    day = latest_day(con)
    df = build_bulletin(con, model, day)
    write_bulletin(df, day, out)
    typer.echo(json.dumps({"gam": summary["models"]["gam"], "bulletin_day": day}, indent=2))


if __name__ == "__main__":
    app()
