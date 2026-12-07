"""dlt sources for the open data this project needs.

All of them are public and need no key:
- IDEAM automatic rain gauges and station catalogue (datos.gov.co, Socrata)
- UNGRD emergency reports (datos.gov.co, Socrata)
- DIVIPOLA municipality centroids (datos.gov.co, Socrata)
- Oceanic Nino Index (NOAA CPC)

The rain gauge table has about 300 million 10 minute rows, so it is aggregated
to gauge-days on the server and pulled in date chunks. The resource is
incremental: a second run only asks for the days after the last one loaded,
minus a short overlap because stations upload late.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeout
from datetime import date, timedelta

import dlt
from dlt.sources.helpers import requests

from . import config

log = logging.getLogger(__name__)

PAGE = 50_000


def _headers() -> dict[str, str]:
    return {"X-App-Token": config.SOCRATA_APP_TOKEN} if config.SOCRATA_APP_TOKEN else {}


def socrata_pages(dataset: str, params: dict[str, str]) -> Iterator[list[dict]]:
    """Yield pages from a Socrata endpoint until a short page comes back."""
    offset = 0
    while True:
        query = {**params, "$limit": str(PAGE), "$offset": str(offset)}
        resp = requests.get(
            f"{config.SOCRATA_BASE}/{dataset}.json", params=query, headers=_headers(), timeout=(15, 150)
        )
        resp.raise_for_status()
        rows = resp.json()
        if rows:
            yield rows
        if len(rows) < PAGE:
            return
        offset += PAGE


def date_chunks(start: date, end: date, days: int) -> list[tuple[date, date]]:
    """Split [start, end) into half open chunks of at most `days` days."""
    if end <= start:
        return []
    out, cur = [], start
    while cur < end:
        nxt = min(cur + timedelta(days=days), end)
        out.append((cur, nxt))
        cur = nxt
    return out


# The public endpoint sometimes holds a connection open without sending data,
# which a socket read timeout does not catch. Each chunk therefore gets a hard
# wall clock deadline; a chunk that misses it is retried, then split in two.
CHUNK_DEADLINE_S = 240
CHUNK_ATTEMPTS = 2
_fetch_pool = ThreadPoolExecutor(max_workers=32)


def _rain_chunk(bounds: tuple[date, date], depth: int = 0) -> list[dict]:
    lo, hi = bounds
    for attempt in range(CHUNK_ATTEMPTS):
        fut = _fetch_pool.submit(_rain_chunk_once, lo, hi)
        try:
            return fut.result(timeout=CHUNK_DEADLINE_S)
        except FuturesTimeout:
            log.warning("rain %s..%s missed the deadline (attempt %d)", lo, hi, attempt + 1)
    if depth < 3 and (hi - lo).days > 1:
        mid = lo + (hi - lo) / 2
        return _rain_chunk((lo, mid), depth + 1) + _rain_chunk((mid, hi), depth + 1)
    raise TimeoutError(f"rain chunk {lo}..{hi} could not be fetched")


def _rain_chunk_once(lo: date, hi: date) -> list[dict]:
    params = {
        "$select": (
            "codigoestacion, date_trunc_ymd(fechaobservacion) as day, "
            "sum(valorobservado) as rain_mm, count(*) as n_obs, max(valorobservado) as max_10min_mm"
        ),
        "$where": f"fechaobservacion >= '{lo.isoformat()}T00:00:00' "
        f"and fechaobservacion < '{hi.isoformat()}T00:00:00'",
        "$group": "codigoestacion, day",
    }
    rows: list[dict] = []
    for page in socrata_pages(config.IDEAM_RAIN_DATASET, params):
        rows.extend(page)
    for r in rows:
        r["day"] = r["day"][:10]
        r["rain_mm"] = float(r.get("rain_mm") or 0.0)
        r["n_obs"] = int(r["n_obs"])
        r["max_10min_mm"] = float(r.get("max_10min_mm") or 0.0)
    log.info("rain %s..%s: %d gauge-days", lo, hi, len(rows))
    return rows


@dlt.resource(
    name="rain_gauge_day",
    write_disposition="merge",
    primary_key=("codigoestacion", "day"),
    columns={"day": {"data_type": "date"}},
)
def rain_gauge_day(
    end: str | None = None,
    start: str | None = None,
    chunk_days: int = 31,
    workers: int = 3,
    overlap_days: int = 3,
) -> Iterator[list[dict]]:
    # Explicit state instead of dlt.sources.incremental: we want to re-read a few
    # days on purpose (late uploads) and let the merge key deduplicate them.
    # `start` forces a backfill of older days; the state only ever moves forward.
    state = dlt.current.resource_state()
    last = state.get("last_day")
    if start:
        begin = date.fromisoformat(start)
    elif last:
        begin = date.fromisoformat(last) - timedelta(days=overlap_days)
    else:
        begin = date.fromisoformat(config.START_DATE)
    stop = date.fromisoformat(end) if end else date.today() + timedelta(days=1)
    chunks = date_chunks(begin, stop, chunk_days)
    log.info("rain gauges: %d chunks from %s to %s", len(chunks), begin, stop)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for rows in pool.map(_rain_chunk, chunks):
            if rows:
                newest = max(r["day"] for r in rows)
                state["last_day"] = max(state.get("last_day") or "", newest)
                yield rows


@dlt.resource(name="rain_station", write_disposition="replace", primary_key="codigoestacion")
def rain_station() -> Iterator[list[dict]]:
    """IDEAM's national station catalogue.

    Its codes have 8 digits where the observation table uses 10 with leading
    zeros, so they are padded to join.
    """
    params = {
        "$select": "codigo, nombre, departamento, municipio, latitud, longitud, altitud, "
        "tecnologia, estado",
    }
    for page in socrata_pages(config.IDEAM_STATIONS_DATASET, params):
        out = []
        for r in page:
            try:
                lat, lon = float(r["latitud"]), float(r["longitud"])
            except (KeyError, TypeError, ValueError):
                continue
            out.append({
                "codigoestacion": str(r["codigo"]).strip().zfill(10),
                "nombreestacion": r.get("nombre"),
                "departamento": r.get("departamento"),
                "municipio": r.get("municipio"),
                "latitud": lat,
                "longitud": lon,
                "altitud": _float(r.get("altitud")),
                "tecnologia": r.get("tecnologia"),
                "estado": r.get("estado"),
            })
        yield out


def _float(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _int(v) -> int:
    try:
        return int(float(str(v).replace(",", "").strip()))
    except (TypeError, ValueError):
        return 0


def normalize_emergency(row: dict, source: str) -> dict:
    """The three UNGRD datasets name the same fields differently."""
    divipola = row.get("divipola") or row.get("codificaci_n_segun_divipola") or ""
    return {
        "source_dataset": source,
        "day": row["fecha"][:10],
        "departamento": row.get("departamento", "").strip().upper(),
        "municipio": row.get("municipio", "").strip().upper(),
        "divipola": str(_int(divipola)).zfill(5) if _int(divipola) else None,
        "event": row.get("evento", "").strip().upper(),
        "deaths": _int(row.get("fallecidos", row.get("muertos"))),
        "injured": _int(row.get("heridos")),
        "missing": _int(row.get("desaparecidos", row.get("desapa"))),
        "people_affected": _int(row.get("personas")),
        "homes_destroyed": _int(row.get("viviendas_destruidas", row.get("viv_destru"))),
        "homes_damaged": _int(row.get("viviendas_averiadas", row.get("viv_aver"))),
    }


@dlt.resource(name="emergency", write_disposition="replace")
def emergency() -> Iterator[list[dict]]:
    events = ", ".join(f"'{e}'" for e in config.LANDSLIDE_EVENTS)
    for dataset in config.UNGRD_DATASETS:
        for page in socrata_pages(dataset, {"$where": f"evento in ({events})"}):
            yield [normalize_emergency(r, dataset) for r in page]


@dlt.resource(name="municipality", write_disposition="replace", primary_key="divipola")
def municipality() -> Iterator[list[dict]]:
    for page in socrata_pages(config.DIVIPOLA_DATASET, {}):
        yield [
            {
                "divipola": str(r["idmupio"]).zfill(5),
                "dept_code": str(r["iddepto"]).zfill(2),
                "name": r["nommpio"],
                "lat": float(r["mpiolatitud"]),
                "lon": float(r["mpiolongitud"]),
            }
            for r in page
            if r.get("mpiolatitud") and r.get("mpiolongitud")
        ]


def parse_oni(text: str) -> list[dict]:
    """Parse NOAA's ONI table (SEAS YR TOTAL ANOM) into one row per month.

    Each 3 month season is assigned to its centre month, DJF -> January.
    """
    seasons = ["DJF", "JFM", "FMA", "MAM", "AMJ", "MJJ", "JJA", "JAS", "ASO", "SON", "OND", "NDJ"]
    out = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) != 4 or parts[0] not in seasons:
            continue
        month = seasons.index(parts[0]) + 1
        out.append({"year": int(parts[1]), "month": month, "oni": float(parts[3])})
    return out


@dlt.resource(name="oni", write_disposition="replace", primary_key=("year", "month"))
def oni() -> Iterator[list[dict]]:
    resp = requests.get(config.ONI_URL, timeout=60)
    resp.raise_for_status()
    yield parse_oni(resp.text)


@dlt.source(name="slopecast_open_data")
def open_data(
    rain_end: str | None = None,
    rain_start: str | None = None,
    chunk_days: int = 31,
    workers: int = 3,
):
    return [
        rain_gauge_day(end=rain_end, start=rain_start, chunk_days=chunk_days, workers=workers),
        rain_station(),
        emergency(),
        municipality(),
        oni(),
    ]
