"""
Lap-time model trained on real race laps (OpenF1).

The previous version trained a random forest on synthetic laps generated
from a hand-written formula, so its reported accuracy only measured how well
it re-learned that formula. This version:

* trains on real green-flag race laps from the OpenF1 API;
* predicts each lap's delta to the session's median clean lap, so one model
  works across circuits;
* is evaluated **leave-one-race-out**: every score is on a race the model never
  saw, compared against a simple baseline (mean delta per compound and tyre-age
  bucket from the training races).

Usage: ``python scripts/train_lap_model.py`` (network access to api.openf1.org).
"""

from dataclasses import dataclass
from typing import Dict, Iterable, List, Tuple

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_absolute_error

FEATURES = ["tyre_life", "lap_frac", "track_temp", "is_soft", "is_medium", "is_hard", "team_pace", "stint"]
DRY = ("SOFT", "MEDIUM", "HARD")


@dataclass
class FoldScore:
    race: str
    n_laps: int
    model_mae: float
    baseline_mae: float


OPENF1 = "https://api.openf1.org/v1"


def _openf1(endpoint: str, cache_dir: str, **params) -> list:
    """GET an OpenF1 endpoint with a small on-disk JSON cache."""
    import json
    import os
    import time

    import requests

    key = endpoint + "_" + "_".join(f"{k}-{v}" for k, v in sorted(params.items()))
    path = os.path.join(cache_dir, "openf1", key.replace(" ", "") + ".json")
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    for attempt in range(4):
        r = requests.get(f"{OPENF1}/{endpoint}", params=params, timeout=60)
        if r.status_code == 429 or (r.ok and not isinstance(r.json(), list)):
            time.sleep(3 + 5 * attempt)  # rate limited
            continue
        r.raise_for_status()
        break
    data = r.json()
    if not isinstance(data, list):
        raise RuntimeError(f"OpenF1 {endpoint}: {str(data)[:200]}")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f)
    return data


def _neutralised_laps(race_control: list, laps: pd.DataFrame) -> set:
    """Lap numbers run under SC / VSC / red flag, from race-control messages."""
    out, start = set(), None
    for m in sorted(race_control, key=lambda m: m.get("date") or ""):
        msg, lap = (m.get("message") or "").upper(), m.get("lap_number")
        if lap is None:
            continue
        if ("SAFETY CAR DEPLOYED" in msg or "RED FLAG" in msg) and start is None:
            start = lap
        elif ("IN THIS LAP" in msg or "ENDING" in msg or "GREEN" in msg or "RESUME" in msg) and start is not None:
            out.update(range(start, lap + 2))
            start = None
    if start is not None:
        out.update(range(start, int(laps["lap"].max()) + 1))
    return out


def load_race_laps(year: int, country: str, cache_dir: str = "cache") -> pd.DataFrame:
    """Clean, green-flag dry race laps for one event (from OpenF1), with engineered features."""
    sess = _openf1("sessions", cache_dir, year=year, country_name=country, session_name="Race")
    if not sess:
        raise ValueError(f"no race session for {year} {country}")
    sk = sess[0]["session_key"]
    laps = pd.DataFrame(_openf1("laps", cache_dir, session_key=sk))
    stints = pd.DataFrame(_openf1("stints", cache_dir, session_key=sk))
    drivers = pd.DataFrame(_openf1("drivers", cache_dir, session_key=sk))
    weather = pd.DataFrame(_openf1("weather", cache_dir, session_key=sk))
    rc = _openf1("race_control", cache_dir, session_key=sk)

    laps = laps.rename(columns={"lap_number": "lap", "lap_duration": "lap_time"})
    laps = laps[laps["lap_time"].notna() & ~laps["is_pit_out_lap"].fillna(False).astype(bool)]
    team = drivers.drop_duplicates("driver_number").set_index("driver_number")["team_name"]

    rows = []
    for st in stints.itertuples():
        if st.compound not in DRY or pd.isna(st.lap_start) or pd.isna(st.lap_end):
            continue
        d = laps[(laps.driver_number == st.driver_number) & laps.lap.between(st.lap_start, st.lap_end)]
        for lap in d.itertuples():
            rows.append({"driver": st.driver_number, "team": team.get(st.driver_number, "?"), "lap": int(lap.lap),
                         "stint": int(st.stint_number), "compound": st.compound,
                         "tyre_life": float((st.tyre_age_at_start or 0) + lap.lap - st.lap_start + 1),
                         "lap_time": float(lap.lap_time), "in_lap": lap.lap == st.lap_end})
    df = pd.DataFrame(rows)
    df = df[~df["in_lap"] & ~df["lap"].isin(_neutralised_laps(rc, df)) & (df["lap"] > 1)].drop(columns="in_lap")
    med = df["lap_time"].median()
    df = df[df["lap_time"] < med * 1.07]  # drop traffic/incident laps
    df["race"] = f"{year} {country}"
    df["delta"] = df["lap_time"] - df["lap_time"].median()
    df["lap_frac"] = df["lap"] / int(laps["lap"].max())  # fuel-burn proxy
    df["track_temp"] = float(weather["track_temperature"].mean()) if len(weather) else 35.0
    for c in DRY:
        df[f"is_{c.lower()}"] = (df["compound"] == c).astype(int)
    # Car pace: team median delta over the first 10 laps (no look-ahead past lap 10)
    early = df[df["lap"] <= 10].groupby("team")["delta"].median()
    df["team_pace"] = df["team"].map(early).fillna(early.median() if len(early) else 0.0)
    df = df[df["lap"] > 10]  # evaluate only on laps after the pace reference window
    return df.reset_index(drop=True)


def _baseline(train: pd.DataFrame, test: pd.DataFrame) -> np.ndarray:
    """Mean delta per (compound, 5-lap tyre-age bucket), plus team pace."""
    key = lambda d: d["compound"] + "_" + (d["tyre_life"] // 5).astype(int).astype(str)  # noqa: E731
    resid = train["delta"] - train["team_pace"]
    table = resid.groupby(key(train)).mean()
    return key(test).map(table).fillna(resid.mean()).values + test["team_pace"].values


def make_model() -> HistGradientBoostingRegressor:
    return HistGradientBoostingRegressor(max_iter=300, learning_rate=0.05, max_leaf_nodes=31,
                                         l2_regularization=1.0, random_state=0)


def leave_one_race_out(data: pd.DataFrame) -> List[FoldScore]:
    scores = []
    for race in data["race"].unique():
        train, test = data[data.race != race], data[data.race == race]
        model = make_model().fit(train[FEATURES], train["delta"])
        scores.append(FoldScore(race, len(test),
                                float(mean_absolute_error(test["delta"], model.predict(test[FEATURES]))),
                                float(mean_absolute_error(test["delta"], _baseline(train, test)))))
    return scores


def train_full(data: pd.DataFrame) -> HistGradientBoostingRegressor:
    return make_model().fit(data[FEATURES], data["delta"])


def collect(events: Iterable[Tuple[int, str]], cache_dir: str = "cache") -> pd.DataFrame:
    frames = []
    for year, event in events:
        print(f"loading {year} {event} ...", flush=True)
        frames.append(load_race_laps(year, event, cache_dir))
    return pd.concat(frames, ignore_index=True)


def summarise(scores: List[FoldScore]) -> Dict[str, float]:
    n = np.array([s.n_laps for s in scores])
    m = np.array([s.model_mae for s in scores])
    b = np.array([s.baseline_mae for s in scores])
    return {"races": len(scores), "laps": int(n.sum()),
            "model_mae_s": float((m * n).sum() / n.sum()), "baseline_mae_s": float((b * n).sum() / n.sum())}
