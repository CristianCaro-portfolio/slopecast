# ADR 003: Gauge quality control and "no data is not low"

Status: accepted

## Context

An automatic gauge that loses power at noon reports a small daily total that
looks like a dry day. In a threshold system a dry day lowers the alert, so a
broken sensor quietly hides a storm. IDEAM's open table also has days with
more rows than ten minute slots (duplicates) and occasional impossible values.

## Decision

Every gauge-day gets explicit flags: incomplete (under 80 percent of the 144
expected readings), duplicated rows, negative values, a daily total above
350 mm, a 10 minute value above 60 mm, and zero rain while at least two
neighbours within 25 km report a median of 20 mm or more. Only clean
gauge-days feed a municipality, combined with inverse distance weights over
gauges within 15 km of the municipal centroid (distances floored at 1 km).

If no clean gauge covers a municipality on a day, the bulletin says
"no_data". It never falls back to "low".

## Alternatives

- Filling gaps with satellite rain (IMERG, CHIRPS): a good next step, but it
  needs an Earthdata login or large downloads, and satellite rain is known to
  underestimate short intense storms in the Andes.
- Using all gauge-days as they come: simpler, and wrong in the dangerous
  direction.

## Consequences

Coverage is lower than the raw gauge count suggests, and the README reports
how many 2025 landslide reports could be judged at all.
