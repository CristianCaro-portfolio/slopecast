# ADR 001: dlt for ingestion, aggregated on the server

Status: accepted

## Context

IDEAM's precipitation table on datos.gov.co has about 300 million rows of
10 minute readings and grows every day. Landslide thresholds only need one
value per gauge and day, plus a few numbers to judge if that value can be
trusted (how many readings arrived, the largest 10 minute value).

## Decision

Ask Socrata to aggregate (sum, count, max) per gauge and day, pulled in date
chunks, and load the result with dlt into a local DuckDB file. The rain
resource keeps its own state (last day loaded) and re-reads a three day
overlap on each run because stations upload late; a merge on
(gauge, day) removes the duplicates. UNGRD, DIVIPOLA and ONI are small and are
replaced on every run.

## Why dlt

- Schema inference and evolution for three UNGRD datasets whose column names
  differ, without a hand written DDL per year.
- Incremental state stored with the pipeline, so a daily job is one command.
- Retries with backoff on the HTTP client, which matters because the public
  Socrata endpoint is slow and sometimes times out on large aggregates.
- The destination is a setting. The same source loads to DuckDB on a laptop
  or to Postgres, BigQuery or Snowflake in an agency.

## Alternatives

- Raw requests plus pandas: less code at first, but state, retries and schema
  drift would all be hand written.
- Downloading the full CSV export: tens of gigabytes for data we immediately
  collapse to daily sums.

## Consequences

The first load is slow (about an hour on the public endpoint for 2021 to
2026). Daily refreshes take seconds.
