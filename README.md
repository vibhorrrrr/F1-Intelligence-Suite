# F1 Intelligence Suite

**A Formula 1 race strategy lab.** It has a tyre model with a real cliff, an exhaustive search over every legal pit plan, and a vectorised Monte Carlo engine that races the best plans against each other through safety cars, rain and slow stops. A Dash app shows all of it.

[![CI](https://github.com/vibhorrrrr/F1-Intelligence-Suite/actions/workflows/ci.yml/badge.svg)](https://github.com/vibhorrrrr/F1-Intelligence-Suite/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.10%2B-3776AB)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/vibhorrrrr/F1-Intelligence-Suite)

![Landing page](docs/images/home.webp)

## What it does

| Page | What you get |
|---|---|
| **Strategy lab** | Pick a circuit and conditions. Every legal 1–3 stop plan is scored, then the top six race each other 3,000 times on identical simulated afternoons. You get ranked plans, P(fastest), race-time distributions, a race trace and a plain-language call. |
| **Tyre lab** | Wear curves per compound with the cliff marked, stint lap times, pit windows, and an undercut calculator for the car ahead. |
| **Race replay** | A simulated 20-car race (dirty air, overtaking limits, safety car) played back lap by lap, with a timing tower and a pit-wall call for any driver. |

![Strategy lab](docs/images/strategy.webp)

## Numbers that are measured, not claimed

| | |
|---|---|
| Legal pit plans for a 57-lap race (2 compounds, stints ≥ 8 laps, ≤ 3 stops) | **270,060** |
| Time to score all of them | **~20 ms** (precomputed stint-cost table) |
| Monte Carlo throughput | **~45k races/s** on a laptop (numpy, one row per race) |
| Lap-time model, leave-one-race-out on 7 real 2024 races | **0.73 s MAE** vs 0.99 s baseline over 5,991 held-out laps |

The landing page re-measures the first three on the server at startup. The model score comes from [`models/lap_model_metrics.json`](models/lap_model_metrics.json), produced by `scripts/train_lap_model.py`.

## How the engine works

```
tire_model ──► pit_optimizer ──► monte_carlo_simulator ──► Strategy lab
    │               │                                       Tyre lab
    └───────────────┴──────────► race_replay ─────────────► Race replay
```

- **Tyres** (`engine/tire_model.py`): wear is linear per lap, scaled by track temperature and abrasiveness, plus a quadratic loss once a set passes its compound's cliff lap. Fuel weight uses one shared constant (0.03 s/kg) across the engine. Every function is vectorised.
- **Search** (`engine/pit_optimizer.py`): the cost of a stint depends only on (compound, first lap, last lap), so it's computed once into a table. Every plan is then a few array lookups. The search enforces the two-compound rule and a minimum stint length, and returns the best stop laps for each compound order, so you see genuinely different plans.
- **Monte Carlo** (`engine/monte_carlo_simulator.py`): each simulated race is one row of an `(N, laps)` array and includes lap noise, race-to-race pace, pit-time variance, safety cars and rain. A stop under the safety car costs ~45% of a normal stop, and simulated teams bring a planned stop forward to take it. All plans see the **same random draws** (common random numbers), so P(fastest) measures the strategy, not luck.
- **Field sim** (`engine/race_replay.py`): 20 cars with their own pace, each running one of the optimizer's top plans. Cars within 1 s of the car ahead lose time in dirty air and need a clear pace advantage to pass.
- **Lap model** (`engine/ml_lap_predictor.py`): gradient boosting on real green-flag laps from the [OpenF1 API](https://openf1.org). It predicts each lap's delta to the session median, and every score is on a race the model never trained on.

## Run it

```bash
git clone https://github.com/vibhorrrrr/F1-Intelligence-Suite.git
cd F1-Intelligence-Suite
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py                                        # http://localhost:8050
```

On Windows you can also double-click `start.bat`. Set `DASH_DEBUG=1` for hot reload.

```bash
pip install -r requirements-dev.txt
pytest                                 # engine, optimizer, Monte Carlo, replay and app smoke tests
python scripts/train_lap_model.py      # re-train + re-score the lap model (needs network)
```

### Use the engine directly

```python
from engine.tire_model import TireDegradationModel
from engine.pit_optimizer import PitStrategyOptimizer
from engine.monte_carlo_simulator import MonteCarloRaceSimulator

tyres = TireDegradationModel(track_temp=34, track_abrasiveness=1.2, base_lap_time=93.0)
plans = PitStrategyOptimizer(tyres, race_laps=57, pit_loss_time=22).optimize_strategy(max_stops=3, top_n=6)

mc = MonteCarloRaceSimulator(tyres, race_laps=57, n_simulations=5000)
for r in mc.compare_strategies(plans):
    mc.print_results(r)
```

### Deploy

`Procfile` runs `gunicorn app:server` and works as-is on Render, Railway or Heroku-style hosts. A `render.yaml` blueprint is included.

## Project layout

```
app.py                  Dash entry point (routing, nav, 404)
assets/                 Design system CSS, favicon, animated circuit SVG
ui/pages/               home · strategy · tyres · race
ui/theme.py             Plotly template matching the CSS tokens
engine/                 tyre model, optimizer, Monte Carlo, field sim, lap model,
                        fuel / weather / opponent models, sim orchestrator
data/, live/            FastF1 loaders and OpenF1 streaming client
scripts/                lap-model training
tests/                  pytest suite (runs in CI on 3.10 and 3.12)
```

![Race replay](docs/images/race.webp)

## Limits, honestly

- The race replay is a **simulated** field, not live timing.
- Tyre parameters are hand-tuned to plausible values. They aren't fitted per circuit yet; fitting them from the OpenF1 data the lap model already downloads is the obvious next step.
- Safety cars and rain are modelled per race, not per lap of risk. Red flags and VSCs aren't modelled separately.

---

## 👤 Author

**Vibhor Joshi**
- Email: jvibhor74@gmail.com
- LinkedIn: [linkedin.com/in/vibhorjoshi](https://linkedin.com/in/vibhorjoshi)
- GitHub: [@vibhorrrrr](https://github.com/vibhorrrrr)

## Acknowledgments

[OpenF1](https://openf1.org) for open timing data, [FastF1](https://github.com/theOehrly/Fast-F1), and [Plotly Dash](https://dash.plotly.com). Not affiliated with Formula 1. F1 and related marks belong to Formula One Licensing B.V.

MIT licensed. See [LICENSE](LICENSE).
