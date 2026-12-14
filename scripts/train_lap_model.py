"""
Train and honestly evaluate the lap-time model on real races.

    python scripts/train_lap_model.py

Writes models/lap_model_metrics.json (committed) and models/lap_model.pkl (ignored).
"""

import json
import os
import pickle
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine.ml_lap_predictor import collect, leave_one_race_out, summarise, train_full  # noqa: E402

EVENTS = [(2024, "Bahrain"), (2024, "Saudi Arabia"), (2024, "Japan"), (2024, "Spain"),
          (2024, "Hungary"), (2024, "Italy"), (2024, "United Arab Emirates")]


def main():
    os.makedirs("cache", exist_ok=True)
    data = collect(EVENTS)
    scores = leave_one_race_out(data)
    summary = summarise(scores)
    print(f"\n{'race':22s} {'laps':>5s} {'model MAE':>10s} {'baseline':>9s}")
    for s in scores:
        print(f"{s.race:22s} {s.n_laps:5d} {s.model_mae:9.3f}s {s.baseline_mae:8.3f}s")
    print(f"\nweighted MAE: model {summary['model_mae_s']:.3f}s vs baseline {summary['baseline_mae_s']:.3f}s "
          f"over {summary['laps']} held-out laps")
    os.makedirs("models", exist_ok=True)
    with open("models/lap_model_metrics.json", "w") as f:
        json.dump({"evaluation": "leave-one-race-out", "events": [f"{y} {e}" for y, e in EVENTS],
                   "summary": summary, "folds": [s.__dict__ for s in scores]}, f, indent=2)
    with open("models/lap_model.pkl", "wb") as f:
        pickle.dump(train_full(data), f)


if __name__ == "__main__":
    main()
