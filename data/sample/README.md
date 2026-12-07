# Sample data

Real data for four Andean departments (Antioquia, Caldas, Risaralda and
Quindio), produced with `slopecast sample` from the full warehouse on
7 Dec 2026. It lets the tests and `slopecast demo` run offline in a few
seconds.

- `rain_gauge_day.parquet`: daily sums per IDEAM gauge (2021 to Dec 2026)
- `rain_station.parquet`: location of those gauges (IDEAM catalogue)
- `emergency.parquet`: UNGRD landslide reports for those departments, with the
  original (sometimes wrong) municipality codes
- `municipality.parquet`: DIVIPOLA centroids (MinSalud)
- `oni.parquet`: Oceanic Nino Index (NOAA CPC)

Derived from datasets published on datos.gov.co by IDEAM, UNGRD and MinSalud
under CC BY-SA 4.0, and from NOAA CPC (public domain). This sample is shared
under CC BY-SA 4.0 with the same attribution.
