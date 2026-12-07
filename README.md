# slopecast

Daily landslide alert levels for every Colombian municipality that has an IDEAM
automatic rain gauge nearby, built only from open data and checked against the
landslide emergencies that municipalities reported to UNGRD.

![Architecture](docs/architecture.png)

## Why this exists

Rain triggered landslides are the deadliest recurring hazard in the Colombian
Andes. In UNGRD's open emergency records (datos.gov.co, downloaded 7 Dec 2026)
there are 8,721 landslide ("movimiento en masa") reports from 2019 to 2025 with
866 deaths. 2025 alone had 1,273 reports and 95 deaths. Most of them happen in
small mountain municipalities in Antioquia, Cundinamarca, Huila, Cauca, Narino,
Tolima, Caldas and Norte de Santander.

Who this is for:

- Municipal and departmental risk offices (CMGRD and CDGRD) that have to decide
  each day where to send a crew, close a road or ask families on a slope to
  leave, and today mostly rely on a department wide weather warning.
- UNGRD and IDEAM, as a transparent baseline they can run, audit and improve.
- Researchers and NGOs who want a reproducible national benchmark.

It is not an official warning system and it does not replace one. It is an
open tool that shows, with numbers, how much the open data already published
by the Colombian state can say about where and when slopes become critical.

## What was released recently, and what this project adds

- **Spatial dynamic rainfall thresholds for the Aburra Valley** (Sanchez and
  Aristizabal, EGUsphere preprint, discussion started 18 Nov 2026,
  https://doi.org/10.5194/egusphere-2026-6736). They fit generalized additive
  models of landslide occurrence on 1 day trigger rain, 30 day antecedent rain,
  terrain and ENSO phase, per slope unit, from 492 dated landslides around
  Medellin, and turn the output into four alert levels.
- **ALERT** (Yunus et al., EGUsphere, 21 Aug 2026,
  https://doi.org/10.5194/egusphere-2026-4588) argues for satellite rain in
  data scarce regions because dense gauge networks are rare.
- **dlt 1.33** (released 2 Dec 2026 on PyPI), the open source Python loading
  library used here for incremental ingestion.

What slopecast adds on top:

1. **From one valley to a country.** The same GAM threshold idea, applied to
   772 municipalities with daily data from 899 IDEAM automatic gauges, using a
   municipal landslide history prior where the paper had slope units.
2. **An operational pipeline, not a study.** Incremental daily ingestion from
   the public API, a bulletin for the latest day (CSV and map), and alert levels
   defined by an alert budget the risk office chooses.
3. **Data quality as part of the alert.** Interval aware gauge QC (the open
   table mixes 2, 5, 10 and 60 minute gauges and some duplicate rows), a check
   for gauges that read zero while their neighbours are flooded, and a hard
   rule that a municipality without clean rain is "no_data", never "low".
4. **A fix for the 2025 UNGRD file.** 754 of its 1,273 landslide rows carry a
   DIVIPOLA code that belongs to another municipality (Jamundi, Valle, coded
   with a Cesar code, for example). slopecast checks every code against the
   name and repairs it, so reports land in the right place.
5. **An honest evaluation.** Train 2021-2022, set alert cut-offs on 2023-2024,
   report on 2025 without touching it, against simpler baselines at the same
   alert burden.

## Results (2025 held out)

All numbers come from `slopecast evaluate` on data downloaded on 7 Dec 2026
(`output/metrics.json`). Unit: one municipality on one day. A report counts as
warned if the municipality was at the level on the report day or the day
before, because reports are often filed a day late.

Share of 2025 landslide reports warned when every model may put the same share
of municipality-days on alert:

| Days on alert | GAM (slopecast) | Logistic, same inputs | 2 day rain only | Place history only |
|---|---|---|---|---|
| 2% | 23.4% | 18.6% | 10.8% | 8.3% |
| 5% | 39.2% | 32.3% | 25.2% | 22.9% |
| 10% | 54.0% | 48.1% | 41.5% | 34.4% |
| 20% | 71.5% | 67.9% | 57.8% | 55.2% |

![Results](docs/results.png)

GAM alert levels with cut-offs fixed on 2023-2024 and applied to 2025:

| Level | Days at or above level | Reports warned | Fatal reports warned (n=18) |
|---|---|---|---|
| Moderate | 25.0% | 78.3% | 77.8% |
| High | 10.7% | 54.7% | 50.0% |
| Very high | 2.5% | 28.3% | 16.7% |

ROC AUC 0.826 on 2025 (rain only 0.720). A next day version that uses only rain
up to the day before still reaches 47.9% at a 10% burden.

Read these with their limits:

- The budget was 8% for High and it came out at 10.7% in 2025, a wetter year
  with many more gauges online. Levels are relative, so they drift with the
  network and the climate; they should be re-cut each year.
- Coverage is the main gap. Of the 1,273 reports in 2025, 895 were in a
  municipality with an IDEAM automatic gauge within 15 km, and 424 had clean
  rain for the day and the month before. The other reports could not be judged.
- Only 18 fatal reports in 2025 had clean rain, so the fatal column is noisy.
- UNGRD reports are emergencies that needed a response, not a full landslide
  inventory, and some are not rain triggered.

Data facts found while building it (all in the code and tests):

- 80.3% of gauge-days pass QC. 10.0% come from gauges whose reporting interval
  cannot be trusted (for example 864 readings a day: 720 two minute readings
  plus 144 duplicated ten minute rows), 8.1% are incomplete.
- The open precipitation table has full gaps (for example 5 to 25 Feb 2025 and
  10 to 17 Mar 2022 have no rows at all).
- The number of gauges reporting per day fell from about 330 in 2022 to about
  130 in 2023-2024 and rose to about 600 in 2026.

## Live bulletin

`slopecast bulletin` scores the latest day with enough clean data. For 5 Dec
2026 it put 7 municipalities at very high and 21 at high, mostly in the Eje
Cafetero, Antioquia, Cauca and Narino, with 74 municipalities at no_data.

![Bulletin](docs/bulletin_map.png)

## How it works

1. **Ingest (dlt).** Socrata aggregates IDEAM's 10 minute table (about 300
   million rows) into one row per gauge and day (sum, count, largest reading).
   The dlt resource keeps the last loaded day in its state and re-reads three
   days on each run for late uploads; a merge on (gauge, day) removes
   duplicates. Each request has a hard deadline and slow chunks are split.
   UNGRD (3 datasets with different schemas), the IDEAM station catalogue,
   DIVIPOLA centroids and NOAA's ONI are loaded alongside.
2. **Repair UNGRD codes** (`reconcile.py`). Code and name must agree; if not,
   the code is resolved from department and municipality names.
3. **Gauge QC** (`qc.py`). Expected readings per day come from each gauge's
   modal count per month, snapped to a known interval. Flags: unknown interval,
   incomplete, duplicated rows, negative, over 350 mm in a day, over 60 mm in
   one reading, zero while two or more neighbours within 25 km median 20 mm.
4. **Features** (`features.py`). Inverse distance weighted rain per
   municipality from clean gauges within 15 km of its centroid; rain today,
   yesterday and over the previous 3, 7, 15 and 30 days (a window needs 80% of
   its days); the latest published ONI (as-of join); and a landslide history
   prior per municipality from UNGRD reports 2019-2022, shrunk toward the
   national rate.
5. **Model** (`model.py`). pyGAM logistic GAM with smooth terms for today's
   rain, yesterday's rain, antecedent rain and place, and a linear ONI term.
   Case-control sampling with weights keeps it fast on a laptop. The antecedent
   window is chosen on validation years (30 days won on ROC AUC, as in the
   paper).
6. **Alert levels.** Cut-offs so that moderate, high and very high are reached
   on 20%, 8% and 2% of municipality-days in the validation years.
7. **Bulletin.** CSV and an HTML map per day.

Design decisions are in `docs/adr/`.

## Run it

Requires Python 3.11 or newer. No account or key is needed.

```bash
pip install -e ".[dev]"

# Offline, on the bundled sample (Antioquia, Caldas, Risaralda, Quindio)
slopecast demo

# Full run on the open data
slopecast ingest            # first run pulls 2021 to today, about an hour
slopecast build             # repair codes, QC, features
slopecast evaluate          # metrics in output/metrics.json, figure in docs/
slopecast bulletin          # latest day, or --day 2026-12-05
```

Daily use: run `slopecast ingest && slopecast build && slopecast bulletin` from
cron or any scheduler. Only new days are downloaded.

Tests and lint:

```bash
pytest -q
ruff check .
```

A Socrata app token is optional (`SOCRATA_APP_TOKEN` in `.env`, see
`.env.example`); it only raises the rate limit.

## Adapt it to another place

- **Another country.** Write dlt resources that return the same raw tables:
  `rain_gauge_day` (gauge, day, rain_mm, n_obs, max reading),
  `rain_station` (gauge, lat, lon), `emergency` (day, municipality code, event,
  deaths), `municipality` (code, lat, lon). Everything after `build` stays.
- **One city or department.** Filter `raw.municipality` and re-run `build`;
  set the alert budgets in `config.py` to what the local office can act on.
- **Better rain.** Add a satellite or radar resource and use it where no clean
  gauge exists (a natural next step, see limitations).
- **Another destination.** Change the dlt destination in `ingest.py`
  (Postgres, BigQuery, Snowflake) and point `build` at it.

## Repository layout

```
slopecast/        package: sources (dlt), ingest, reconcile, qc, features,
                  model, evaluate, bulletin, plots, cli
tests/            unit tests and an end to end test on the sample
data/sample/      real data for four departments (parquet, CC BY-SA 4.0)
docs/             figures and ADRs
.github/workflows CI: lint, tests, smoke run of the demo
```

## Limitations and next steps

- Only municipalities with an IDEAM automatic gauge within 15 km are scored.
  Satellite rain (GPM IMERG) or departmental networks such as SIATA could fill
  the gaps, after checking how much they underestimate short Andean storms.
- The place prior is a municipal history, not terrain. Slope, soil and land
  cover from open rasters would sharpen it, as in the Aburra Valley paper.
- Labels are emergency reports, which miss slides that hurt no one and lag by
  a day or more.
- The ONI term is fitted on two La Nina years; its effect on El Nino years is
  an extrapolation. The live bulletin for December 2026 runs under a strong El
  Nino (ONI 2.73 for Sep-Nov 2026).
- Alert levels are relative to a budget; a production system would review the
  cut-offs every season with the risk offices that act on them.

## Data sources and licences

| Data | Publisher | Licence | Accessed |
|---|---|---|---|
| Precipitacion, dataset s54a-sgyg | IDEAM via datos.gov.co | CC BY-SA 4.0 | 7 Dec 2026 |
| Catalogo Nacional de Estaciones, hp9r-jxuu | IDEAM via datos.gov.co | CC BY-SA 4.0 | 7 Dec 2026 |
| Emergencias UNGRD, wwkg-r6te, rgre-6ak4, 2343-nuqp | UNGRD via datos.gov.co | CC BY-SA 4.0 / CC BY 4.0 | 7 Dec 2026 |
| Divipola municipios, pqwj-3fi4 | MinSalud via datos.gov.co | CC BY-SA 4.0 | 7 Dec 2026 |
| Oceanic Nino Index | NOAA CPC | Public domain | 7 Dec 2026 |

The parquet files in `data/sample/` are derived from these datasets and are
shared under CC BY-SA 4.0 with attribution to IDEAM, UNGRD and MinSalud.

## Licence

The code is open and free to use, change and share under the MIT licence
(see `LICENSE`). If you work in a risk office or a university and want to run
it for your municipality or region, go ahead, and issues and pull requests are
welcome.

Author: Cristian Caro
