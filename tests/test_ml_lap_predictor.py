"""Offline test of the evaluation harness (no network)."""

import numpy as np
import pandas as pd

from engine.ml_lap_predictor import FEATURES, leave_one_race_out, summarise


def fake_race(name, rng, n=400):
    comp = rng.choice(["SOFT", "MEDIUM", "HARD"], n)
    life = rng.integers(1, 35, n).astype(float)
    team_pace = rng.normal(0, 0.4, n)
    wear = np.select([comp == "SOFT", comp == "MEDIUM"], [0.09, 0.06], 0.04) * life
    df = pd.DataFrame({"race": name, "compound": comp, "tyre_life": life, "lap_frac": rng.random(n),
                       "track_temp": 35.0, "team_pace": team_pace, "stint": 1,
                       "is_soft": (comp == "SOFT").astype(int), "is_medium": (comp == "MEDIUM").astype(int),
                       "is_hard": (comp == "HARD").astype(int)})
    df["delta"] = wear + team_pace - 1.5 * df["lap_frac"] + rng.normal(0, 0.1, n)
    return df


def test_leave_one_race_out_beats_baseline_on_learnable_data():
    rng = np.random.default_rng(0)
    data = pd.concat([fake_race(f"R{i}", rng) for i in range(4)], ignore_index=True)
    assert set(FEATURES) <= set(data.columns)
    scores = leave_one_race_out(data)
    assert len(scores) == 4
    s = summarise(scores)
    assert s["model_mae_s"] < s["baseline_mae_s"]
