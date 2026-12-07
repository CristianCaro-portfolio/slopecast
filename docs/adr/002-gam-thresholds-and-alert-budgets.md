# ADR 002: GAM thresholds with levels set by an alert budget

Status: accepted

## Context

Colombia's municipal risk offices need to know where and when slopes are
critical. A single national threshold in millimetres ignores that the same
storm is harmless in one place and deadly in another, and that a wet month
lowers the rain needed to trigger a slide.

Sanchez and Aristizabal (EGUsphere, 18 Nov 2026) showed for the Aburra
Valley that a generalized additive model of trigger rain, antecedent rain,
terrain and ENSO phase separates landslide days well, and turned its output
into four alert levels.

## Decision

- Model: pyGAM LogisticGAM with smooth terms for today's rain, yesterday's
  rain, the antecedent window chosen on validation years, and a municipal
  prior, plus a factor for ENSO phase. Smooth terms let the threshold bend
  (rain matters little below some amount and a lot above it) without
  hand picking break points, and each term can be plotted and explained to a
  risk office.
- Place: instead of slope units and terrain rasters (not available nationally
  with dates), a municipal landslide rate from the training years, shrunk
  toward the national rate with a one year prior.
- Imbalance: case-control sampling (all landslide days, 5 percent of the rest)
  with weights, so a laptop can fit it and outputs stay on the daily scale.
- Levels: cut-offs chosen on the validation years so that moderate, high and
  very high are reached on 20, 8 and 2 percent of municipality-days. The budget
  is what a risk office can afford to act on, so it is configuration, not a
  modelling choice.

## Alternatives

- Gradient boosting: similar ranking in quick tests, harder to explain, and
  the curves are what an agency signs off on.
- Plain logistic regression: kept as a baseline in the evaluation.
- Fixed millimetre thresholds: kept as the rain-only baseline, compared at the
  same alert burden.

## Consequences

Comparisons are fair because every model gets the same burden. The price is
that a level means "top x percent of conditions", not a physical amount of
rain, which the README states plainly.
