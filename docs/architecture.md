# Architecture

## Data flow

```
                ┌──────────────────────┐
                │  TireDegradationModel │  wear(age) + cliff(age) + fuel, vectorised
                └──────────┬───────────┘
                           │ predict_lap_time(compound, age[], fuel[])
          ┌────────────────┼──────────────────────────┐
          ▼                ▼                          ▼
 PitStrategyOptimizer   MonteCarloRaceSimulator   race_replay.simulate_field
 stint-cost table T[c]  (N races × L laps) array  20 cars, dirty air, SC
 exhaustive 1–3 stops   common random numbers     per-lap tidy DataFrame
          │                ▲      │                         │
          └── top plans ───┘      ▼                         ▼
                           Strategy lab              Race replay
```

## Key design decisions

**Stint-cost table.** A stint fitted after lap `a` and run to lap `b` costs
`T[c][a, b] = Σ lap_time(c, age = l − a, fuel(l))` for `l = a+1..b`. It's built with one
cumulative sum per compound. Any plan's race time is then the sum of its stints' table
entries plus pit losses, so scoring 270k plans is a handful of numpy fancy-index operations.

**Pit at the end of the lap.** A stop on lap `p` means lap `p` is driven on the old set
and lap `p+1` is the out-lap on age 1. The optimizer, the Monte Carlo simulator, the
field sim and the legacy `F1SimulationEngine` all use this convention. Tests check the
optimizer against an independent lap-by-lap loop.

**Common random numbers.** `MonteCarloRaceSimulator.compare_strategies` draws one
`Scenario` (noise, pace, pit noise, SC start and length, rain) and evaluates every plan on
it. P(fastest) is the share of scenarios where a plan has the lowest time.

**Safety-car reaction.** If an SC starts within `sc_pit_window` laps before a planned
stop, and at least 6 laps after the previous stop, that stop moves to the SC lap and costs
`SC_PIT_FACTOR` × the normal pit loss. `safety_car_benefit` reports the mean gain of
reacting vs not reacting, over races that had an SC.

**Recommendation.** The lab recommends the plan with the best head-to-head win rate
unless it is more than 1.5 s slower on average than the fastest-average plan. This stops
a plan that is quicker on average only thanks to rare, lucky safety cars from being
recommended over one that wins most races.

## Lap-time model

`engine/ml_lap_predictor.py` downloads race laps, stints, weather and race-control
messages from OpenF1 and caches them under `cache/openf1/`. It drops pit in/out laps,
neutralised laps and outliers (> 107% of the median), and predicts each lap's delta to the
session median. Car pace comes from each team's median delta over laps 1–10, and
evaluation uses laps after 10 only, so no future information leaks in. Scores are
leave-one-race-out against a compound × tyre-age-bucket baseline.

## UI

One Dash app (`app.py`) with `dcc.Location` routing. Styling lives in
`assets/styles.css` (design tokens, components, Dash control overrides).
`ui/theme.py` registers a matching Plotly template. Each page module exposes
`layout()` and registers its callbacks with `dash.callback`. Callbacks are pure
functions of their inputs, with no module-level mutable state, so the app is safe to run
with several gunicorn workers.
