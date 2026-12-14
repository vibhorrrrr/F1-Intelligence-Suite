"""
F1 Pit Stop Strategy Optimizer

Deterministic strategy search. Every stint's cost depends only on
(compound, first lap, last lap), so we precompute a stint-cost table once and
then score every legal 1/2/3-stop plan with array lookups instead of
re-simulating each race lap by lap. This makes an exhaustive search over
~100k candidate plans take well under a second.

Regulations enforced:
* dry races must use at least two different dry compounds;
* every stint must be at least ``min_stint`` laps.
"""

import itertools
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

import numpy as np

from engine.tire_model import (
    FUEL_PER_LAP_KG,
    START_FUEL_KG,
    TireCompound,
    TireDegradationModel,
)

DRY = [TireCompound.SOFT, TireCompound.MEDIUM, TireCompound.HARD]


@dataclass
class PitStopEvent:
    """A pit stop at the end of ``lap``."""
    lap: int
    in_compound: TireCompound
    out_compound: TireCompound
    pit_loss_time: float = 22.0
    tire_age_in: int = 0


@dataclass
class RaceStrategy:
    """Complete race plan: compounds for each stint and the laps we stop on."""
    pit_stops: List[PitStopEvent]
    total_race_time: float
    stint_compounds: List[TireCompound]
    risk_score: float = 0.0  # 0-100, higher = more exposed to variance
    stint_lengths: List[int] = field(default_factory=list)

    @property
    def start_compound(self) -> TireCompound:
        return self.stint_compounds[0]

    @property
    def stop_laps(self) -> List[int]:
        return [s.lap for s in self.pit_stops]

    @property
    def label(self) -> str:
        return "-".join(c.short for c in self.stint_compounds)

    def __str__(self) -> str:
        stints = " → ".join(c.short for c in self.stint_compounds)
        return f"{len(self.pit_stops)}-stop ({stints}): {self.total_race_time:.1f}s"


def build_strategy(
    compounds: Sequence[TireCompound],
    stop_laps: Sequence[int],
    race_laps: int,
    pit_loss_time: float = 22.0,
    total_time: float = 0.0,
) -> RaceStrategy:
    """Convenience constructor from a compound sequence and stop laps."""
    if len(compounds) != len(stop_laps) + 1:
        raise ValueError("need exactly one more compound than pit stops")
    stops = [
        PitStopEvent(lap=int(lap), in_compound=compounds[i], out_compound=compounds[i + 1],
                     pit_loss_time=pit_loss_time)
        for i, lap in enumerate(stop_laps)
    ]
    bounds = [0, *stop_laps, race_laps]
    lengths = [int(b - a) for a, b in zip(bounds, bounds[1:])]
    return RaceStrategy(stops, total_time, list(compounds), _risk_score(compounds, lengths), lengths)


def _risk_score(compounds: Sequence[TireCompound], lengths: Sequence[int]) -> float:
    """
    Deterministic exposure score (0-100).

    More stops = more pit-lane variance and traffic; long soft stints run close
    to the cliff. No randomness - the same plan always gets the same score.
    """
    stops = len(compounds) - 1
    cliff_pressure = 0.0
    for c, n in zip(compounds, lengths):
        cliff = TireDegradationModel.CLIFF_LAP[c]
        cliff_pressure += max(0.0, n / cliff - 0.75) * 40
    return float(min(100.0, stops * 18 + cliff_pressure))


class PitStrategyOptimizer:
    """Exhaustive, regulation-aware pit strategy search."""

    MANDATORY_COMPOUNDS = 2
    PIT_LOSS_BASE = 22.0
    PIT_LOSS_VARIANCE = 1.2

    def __init__(
        self,
        tire_model: TireDegradationModel,
        race_laps: int,
        track_name: str = "Generic Circuit",
        pit_loss_time: float = 22.0,
        start_fuel: float = START_FUEL_KG,
        fuel_per_lap: float = FUEL_PER_LAP_KG,
    ):
        self.tire_model = tire_model
        self.race_laps = race_laps
        self.track_name = track_name
        self.pit_loss_time = pit_loss_time
        self.start_fuel = start_fuel
        self.fuel_per_lap = fuel_per_lap
        self._table: Dict[TireCompound, np.ndarray] = {}

    # --------------------------------------------------------------- core table
    def fuel_at(self, lap: np.ndarray) -> np.ndarray:
        return np.maximum(0.0, self.start_fuel - (np.asarray(lap) - 1) * self.fuel_per_lap)

    def stint_cost_table(self, compound: TireCompound) -> np.ndarray:
        """
        T[a, b] = total time of laps a+1..b on a fresh set fitted after lap a.
        Shape (L+1, L+1); only a < b is meaningful.
        """
        if compound not in self._table:
            L = self.race_laps
            a = np.arange(L + 1)[:, None]          # stint starts after lap a
            lap = np.arange(1, L + 1)[None, :]     # absolute lap number
            age = lap - a
            valid = age >= 1
            lt = self.tire_model.predict_lap_time(compound, np.where(valid, age, 1), self.fuel_at(lap))
            lt = np.where(valid, lt, 0.0)
            cum = np.concatenate([np.zeros((L + 1, 1)), np.cumsum(lt, axis=1)], axis=1)
            self._table[compound] = cum  # cum[a, b] = sum of laps a+1..b
        return self._table[compound]

    def simulate_strategy(self, pit_stops: List[PitStopEvent], start_compound: Optional[TireCompound] = None,
                          **_ignored) -> float:
        """Total race time of a plan (each stop uses its own pit_loss_time)."""
        stops = sorted(pit_stops, key=lambda s: s.lap)
        if start_compound is None:
            start_compound = stops[0].in_compound if stops else TireCompound.MEDIUM
        compounds = [start_compound] + [s.out_compound for s in stops]
        bounds = [0] + [s.lap for s in stops] + [self.race_laps]
        total = sum(s.pit_loss_time for s in stops)
        for c, a, b in zip(compounds, bounds, bounds[1:]):
            total += self.stint_cost_table(c)[a, b]
        return float(total)

    def evaluate(self, strategy: RaceStrategy) -> float:
        return self.simulate_strategy(strategy.pit_stops, strategy.start_compound)

    # ------------------------------------------------------------------ search
    def _compound_sequences(self, n_stints: int, compounds: Sequence[TireCompound]):
        for seq in itertools.product(compounds, repeat=n_stints):
            if len(set(seq)) >= self.MANDATORY_COMPOUNDS:
                yield seq

    def _stop_grids(self, n_stops: int, min_stint: int) -> np.ndarray:
        """All increasing stop-lap tuples with every stint >= min_stint. Shape (K, n_stops)."""
        L = self.race_laps
        laps = range(min_stint, L - min_stint + 1)
        combos = [c for c in itertools.combinations(laps, n_stops)
                  if all(b - a >= min_stint for a, b in zip(c, c[1:]))]
        return np.array(combos, dtype=int).reshape(-1, n_stops)

    def optimize_strategy(
        self,
        max_stops: int = 3,
        top_n: int = 10,
        available_compounds: Optional[List[TireCompound]] = None,
        min_stint: int = 8,
        best_per_sequence: bool = True,
    ) -> List[RaceStrategy]:
        """
        Search every legal plan with 1..max_stops stops.

        With ``best_per_sequence`` (default) only the best stop laps for each
        compound sequence are kept, so the results show genuinely different
        plans instead of the same plan shifted by one lap.
        """
        compounds = available_compounds or DRY
        L = self.race_laps
        results: List[RaceStrategy] = []
        for n_stops in range(1, max_stops + 1):
            grid = self._stop_grids(n_stops, min_stint)
            if not len(grid):
                continue
            bounds = np.concatenate([np.zeros((len(grid), 1), int), grid, np.full((len(grid), 1), L)], axis=1)
            for seq in self._compound_sequences(n_stops + 1, compounds):
                total = np.full(len(grid), n_stops * float(self.pit_loss_time))
                for i, c in enumerate(seq):
                    total += self.stint_cost_table(c)[bounds[:, i], bounds[:, i + 1]]
                order = [int(np.argmin(total))] if best_per_sequence else np.argsort(total)[:top_n]
                for k in order:
                    results.append(build_strategy(seq, grid[k].tolist(), L, self.pit_loss_time, float(total[k])))
        results.sort(key=lambda s: s.total_race_time)
        return results[:top_n]

    # ---------------------------------------------------------------- undercut
    def calculate_undercut_advantage(
        self,
        current_lap: int,
        my_tire_age: int,
        my_compound: TireCompound,
        opponent_tire_age: int,
        opponent_compound: TireCompound,
        gap_seconds: float,
        new_compound: Optional[TireCompound] = None,
    ) -> Dict[str, float]:
        """
        We pit at the end of this lap; the car ahead pits one lap later.

        ``gap_seconds`` is how far we are *behind* the car in front. Over the
        two-lap sequence we gain (their old-tyre lap - our new-tyre out lap),
        and both cars pay one pit loss, so it cancels.
        """
        new_compound = new_compound or my_compound
        fuel = float(self.fuel_at(current_lap + 1))
        my_out_lap = self.tire_model.predict_lap_time(new_compound, 1, fuel) + 1.0  # cold-tyre out-lap penalty
        their_old_lap = self.tire_model.predict_lap_time(opponent_compound, opponent_tire_age + 1, fuel)
        time_gained = float(their_old_lap - my_out_lap)
        new_gap = gap_seconds - time_gained
        return {
            "time_gained": time_gained,
            "new_gap": new_gap,
            "undercut_success": new_gap < -0.3,
            "advantage_per_lap": time_gained,
        }

    # ------------------------------------------------------------- monte carlo
    def monte_carlo_simulation(self, strategy: RaceStrategy, num_simulations: int = 1000,
                               safety_car_probability: float = 0.3, seed: int = 0) -> Dict[str, float]:
        """Thin wrapper around the vectorised :class:`MonteCarloRaceSimulator`."""
        from engine.monte_carlo_simulator import MonteCarloRaceSimulator

        mc = MonteCarloRaceSimulator(self.tire_model, self.race_laps, self.tire_model.base_lap_time,
                                     self.pit_loss_time, num_simulations, seed=seed)
        mc.safety_car_prob = safety_car_probability
        r = mc.simulate_strategy(strategy)
        return {
            "mean_time": r.mean_race_time, "std_dev": r.std_race_time,
            "best_case": r.min_race_time, "worst_case": r.max_race_time,
            "p10": float(np.percentile(r.all_times, 10)), "p90": float(np.percentile(r.all_times, 90)),
        }


if __name__ == "__main__":
    import time
    tm = TireDegradationModel(track_temp=30.0, base_lap_time=94.0)
    opt = PitStrategyOptimizer(tm, race_laps=57, pit_loss_time=22.0)
    t = time.perf_counter()
    best = opt.optimize_strategy(max_stops=3, top_n=8)
    print(f"searched in {time.perf_counter() - t:.2f}s")
    for s in best:
        print(f"{s.label:8s} stops {s.stop_laps}  {s.total_race_time:8.1f}s  risk {s.risk_score:.0f}")
