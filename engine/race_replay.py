"""
Full-field race simulation for the Race Replay view.

Twenty cars, each with its own pace offset and a pit plan drawn from the
optimizer's top plans (so the field runs a realistic mix of strategies).
The race is simulated lap by lap with:

* tyre wear + fuel from :class:`TireDegradationModel`;
* dirty air - a car within 1.0 s of the car ahead loses time, and needs a
  clear pace advantage to complete a pass;
* one optional safety car that bunches the field and discounts stops
  (cars due to stop within ``sc_pit_window`` laps pit under it).

The output is a tidy per-lap table the UI replays one lap at a time.
"""

from dataclasses import dataclass
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from engine.pit_optimizer import PitStrategyOptimizer, RaceStrategy
from engine.tire_model import FUEL_PER_LAP_KG, START_FUEL_KG, TireDegradationModel

GRID = [
    ("VER", "Max Verstappen", "Red Bull", "#3671C6", 0.00),
    ("NOR", "Lando Norris", "McLaren", "#FF8000", 0.02),
    ("PIA", "Oscar Piastri", "McLaren", "#FF8000", 0.06),
    ("LEC", "Charles Leclerc", "Ferrari", "#E8002D", 0.10),
    ("RUS", "George Russell", "Mercedes", "#27F4D2", 0.14),
    ("HAM", "Lewis Hamilton", "Ferrari", "#E8002D", 0.17),
    ("ANT", "Kimi Antonelli", "Mercedes", "#27F4D2", 0.25),
    ("TSU", "Yuki Tsunoda", "Red Bull", "#3671C6", 0.38),
    ("ALO", "Fernando Alonso", "Aston Martin", "#229971", 0.45),
    ("SAI", "Carlos Sainz", "Williams", "#64C4FF", 0.47),
    ("ALB", "Alexander Albon", "Williams", "#64C4FF", 0.50),
    ("GAS", "Pierre Gasly", "Alpine", "#FF87BC", 0.55),
    ("HUL", "Nico Hülkenberg", "Sauber", "#52E252", 0.58),
    ("OCO", "Esteban Ocon", "Haas", "#B6BABD", 0.60),
    ("STR", "Lance Stroll", "Aston Martin", "#229971", 0.66),
    ("HAD", "Isack Hadjar", "Racing Bulls", "#6692FF", 0.68),
    ("LAW", "Liam Lawson", "Racing Bulls", "#6692FF", 0.72),
    ("BEA", "Oliver Bearman", "Haas", "#B6BABD", 0.75),
    ("BOR", "Gabriel Bortoleto", "Sauber", "#52E252", 0.82),
    ("COL", "Franco Colapinto", "Alpine", "#FF87BC", 0.90),
]

DIRTY_AIR_GAP = 1.0      # s - inside this you are in the wake of the car ahead
DIRTY_AIR_LOSS = 0.25    # s/lap lost in the wake
PASS_THRESHOLD = 0.35    # s/lap pace advantage needed to complete a pass
SC_LAP_FACTOR = 1.40
SC_PIT_FACTOR = 0.45


@dataclass
class ReplayConfig:
    race_laps: int = 57
    base_lap_time: float = 94.0
    track_temp: float = 32.0
    track_abrasiveness: float = 1.0
    pit_loss_time: float = 22.0
    safety_car_lap: Optional[int] = 24  # None = green race
    safety_car_len: int = 4
    sc_pit_window: int = 8
    seed: int = 11


def simulate_field(cfg: ReplayConfig) -> Dict[str, object]:
    """Simulate the full field. Returns {'laps': DataFrame, 'drivers': DataFrame, 'plans': dict}."""
    rng = np.random.default_rng(cfg.seed)
    tm = TireDegradationModel(cfg.track_temp, cfg.track_abrasiveness, cfg.base_lap_time)
    opt = PitStrategyOptimizer(tm, cfg.race_laps, pit_loss_time=cfg.pit_loss_time)
    plans: List[RaceStrategy] = opt.optimize_strategy(max_stops=2, top_n=6)

    n = len(GRID)
    codes = [g[0] for g in GRID]
    pace = np.array([g[4] for g in GRID]) + rng.normal(0, 0.05, n)
    # Front-runners favour the best plan; others spread across alternatives.
    weights = np.linspace(2.0, 1.0, len(plans))
    assigned = [plans[int(rng.choice(len(plans), p=weights / weights.sum()))] for _ in range(n)]
    stops = [list(p.stop_laps) for p in assigned]

    cum = np.arange(n) * 0.25          # grid spacing at the start
    comp_idx = np.zeros(n, dtype=int)
    age = np.zeros(n, dtype=int)
    order = np.arange(n)
    rows = []
    sc_start = cfg.safety_car_lap
    sc_end = (sc_start + cfg.safety_car_len) if sc_start else -1

    for lap in range(1, cfg.race_laps + 1):
        under_sc = bool(sc_start and sc_start <= lap < sc_end)
        # Teams react to the SC: pull a stop within the window forward.
        if sc_start and lap == sc_start:
            for d in range(n):
                for j, s in enumerate(stops[d]):
                    prev = stops[d][j - 1] if j else 0
                    if lap <= s <= lap + cfg.sc_pit_window and lap - prev >= 6:
                        stops[d][j] = lap
                        break

        fuel = max(0.0, START_FUEL_KG - (lap - 1) * FUEL_PER_LAP_KG)
        age += 1
        clean = np.array([
            tm.predict_lap_time(assigned[d].stint_compounds[comp_idx[d]], age[d], fuel) for d in range(n)
        ]) + pace + rng.normal(0, 0.18, n)

        lap_time = clean.copy()
        if under_sc:
            lap_time[:] = cfg.base_lap_time * SC_LAP_FACTOR
        else:
            # Dirty air and overtaking, processed front to back.
            projected = cum + lap_time
            for pos in range(1, n):
                d, ahead = order[pos], order[pos - 1]
                gap = cum[d] - cum[ahead]
                if gap < DIRTY_AIR_GAP:
                    lap_time[d] += DIRTY_AIR_LOSS
                    projected[d] = cum[d] + lap_time[d]
                    faster_by = lap_time[ahead] - lap_time[d]
                    if projected[d] < projected[ahead] and faster_by < PASS_THRESHOLD:
                        lap_time[d] = projected[ahead] - cum[d] + 0.2  # stuck behind
                        projected[d] = cum[d] + lap_time[d]

        pitted = np.zeros(n, dtype=bool)
        for d in range(n):
            if lap in stops[d] and lap < cfg.race_laps:
                loss = cfg.pit_loss_time * (SC_PIT_FACTOR if under_sc else 1.0) + rng.normal(0, 0.6)
                lap_time[d] += loss
                pitted[d] = True

        cum = cum + lap_time
        if under_sc:  # field bunches up behind the safety car
            lead = cum.min()
            ranks = np.argsort(np.argsort(cum))
            cum = lead + ranks * 0.6
        order = np.argsort(cum)
        leader_t = cum[order[0]]

        for pos, d in enumerate(order, start=1):
            ahead = order[pos - 2] if pos > 1 else None
            rows.append({
                "lap": lap, "code": codes[d], "position": pos,
                "lap_time": float(lap_time[d]), "clean_lap": float(clean[d]),
                "gap": float(cum[d] - leader_t),
                "interval": float(cum[d] - cum[ahead]) if ahead is not None else 0.0,
                "compound": assigned[d].stint_compounds[comp_idx[d]].value,
                "tyre_age": int(age[d]), "pitted": bool(pitted[d]), "sc": under_sc,
            })
        for d in np.where(pitted)[0]:
            comp_idx[d] += 1
            age[d] = 0

    laps = pd.DataFrame(rows)
    drivers = pd.DataFrame([
        {"code": g[0], "name": g[1], "team": g[2], "color": g[3], "grid": i + 1,
         "plan": assigned[i].label, "planned_stops": assigned[i].stop_laps, "actual_stops": stops[i]}
        for i, g in enumerate(GRID)
    ])
    return {"laps": laps, "drivers": drivers, "plans": plans}


if __name__ == "__main__":
    out = simulate_field(ReplayConfig())
    final = out["laps"][out["laps"].lap == out["laps"].lap.max()]
    print(final[["position", "code", "gap", "compound"]].head(10).to_string(index=False))
