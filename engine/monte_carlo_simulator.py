"""
Monte Carlo Race Simulator (vectorised)

Every simulated race is one row of an (N, laps) numpy array, so thousands of
races run in a few milliseconds - fast enough to call from a dashboard
callback.

Modelled uncertainty
--------------------
* lap-to-lap noise and a per-race pace offset (car/driver form);
* pit-stop time variance;
* safety cars: random start lap and length; laps under SC are slow for
  everyone and **a stop under SC costs ~45% of a green-flag stop**. Teams
  react: a planned stop that falls within ``sc_pit_window`` laps after the SC
  comes out is brought forward to the SC lap;
* rain showers: an extra slow window plus an extra stop pair.

Strategies are compared with **common random numbers**: each strategy sees the
exact same safety cars, rain and noise, so differences between them are due
to the strategy and not to luck. That also makes ``P(fastest)`` meaningful.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np

from engine.pit_optimizer import RaceStrategy
from engine.tire_model import (
    FUEL_EFFECT_S_PER_KG,
    FUEL_PER_LAP_KG,
    START_FUEL_KG,
    TireCompound,
    TireDegradationModel,
)


@dataclass
class MonteCarloResult:
    """Distribution of race times for one strategy."""
    strategy: RaceStrategy
    mean_race_time: float
    std_race_time: float
    min_race_time: float
    max_race_time: float
    percentile_5: float
    percentile_95: float
    confidence_interval_95: Tuple[float, float]
    win_probability: float = float("nan")  # P(fastest of the compared strategies)
    safety_car_rate: float = 0.0           # share of races with a safety car
    safety_car_benefit: float = 0.0        # mean s gained by reacting to an SC (SC races only)
    all_times: List[float] = field(default_factory=list)


@dataclass
class Scenario:
    """The random draws shared by every strategy in a comparison."""
    noise: np.ndarray          # (N, L) lap noise
    pace: np.ndarray           # (N, 1) per-race pace offset
    pit_noise: np.ndarray      # (N, max_stops) pit-loss noise
    sc_start: np.ndarray       # (N,) lap SC is deployed, -1 if none
    sc_len: np.ndarray         # (N,)
    rain_start: np.ndarray     # (N,) -1 if none
    rain_len: np.ndarray       # (N,)


class MonteCarloRaceSimulator:
    """Vectorised Monte Carlo strategy evaluator."""

    MAX_STOPS = 4
    SC_LAP_FACTOR = 1.40      # lap time multiplier under safety car
    SC_PIT_FACTOR = 0.45      # pit loss multiplier under safety car
    RAIN_PENALTY = 6.0        # s/lap while it rains
    RAIN_EXTRA_STOPS = 2      # on to inters, back to slicks

    def __init__(
        self,
        tire_model: TireDegradationModel,
        race_laps: int,
        base_lap_time: Optional[float] = None,
        pit_loss_time: float = 22.0,
        n_simulations: int = 2000,
        seed: int = 42,
    ):
        self.tire_model = tire_model
        self.race_laps = race_laps
        self.base_lap_time = base_lap_time or tire_model.base_lap_time
        self.pit_loss_time = pit_loss_time
        self.n_simulations = n_simulations
        self.seed = seed

        self.safety_car_prob = 0.35
        self.rain_prob = 0.05
        self.pit_variance = 1.2
        self.lap_time_variance = 0.25
        self.pace_variance = 0.15
        self.sc_pit_window = 8
        self.start_fuel = START_FUEL_KG
        self.fuel_per_lap = FUEL_PER_LAP_KG

    # ---------------------------------------------------------------- scenario
    def draw_scenario(self) -> Scenario:
        rng = np.random.default_rng(self.seed)
        N, L = self.n_simulations, self.race_laps
        has_sc = rng.random(N) < self.safety_car_prob
        has_rain = rng.random(N) < self.rain_prob
        return Scenario(
            noise=rng.normal(0, self.lap_time_variance, (N, L)),
            pace=rng.normal(0, self.pace_variance, (N, 1)),
            pit_noise=rng.normal(0, self.pit_variance, (N, self.MAX_STOPS)),
            sc_start=np.where(has_sc, rng.integers(2, max(3, L - 3), N), -1),
            sc_len=rng.integers(3, 6, N),
            rain_start=np.where(has_rain, rng.integers(5, max(6, L - 5), N), -1),
            rain_len=rng.integers(4, 12, N),
        )

    # -------------------------------------------------------------- simulation
    def _race_times(self, strategy: RaceStrategy, sc: Scenario, react_to_sc: bool = True) -> np.ndarray:
        N, L = self.n_simulations, self.race_laps
        laps = np.arange(1, L + 1)
        compounds = strategy.stint_compounds
        planned = np.array(strategy.stop_laps, dtype=float)
        S = len(planned)
        stops = np.tile(planned, (N, 1))  # (N, S)

        sc_active = sc.sc_start >= 0
        if react_to_sc and S:
            # Bring the first stop that falls inside the window forward to the SC lap.
            s0 = sc.sc_start[:, None]
            prev = np.concatenate([np.zeros((N, 1)), stops[:, :-1]], axis=1)
            in_window = sc_active[:, None] & (stops >= s0) & (stops - s0 <= self.sc_pit_window) & (s0 - prev >= 6)
            first = in_window & (np.cumsum(in_window, axis=1) == 1)
            stops = np.where(first, s0, stops)

        # Tyre age / stint index per lap. A stop at the end of lap p -> lap p+1 is age 1.
        passed = stops[:, :, None] < laps[None, None, :]                # (N, S, L)
        stint_idx = passed.sum(axis=1)                                  # (N, L)
        last_stop = np.where(passed, stops[:, :, None], 0).max(axis=1)  # (N, L)
        age = laps[None, :] - last_stop

        fuel = np.maximum(0.0, self.start_fuel - (laps - 1) * self.fuel_per_lap)[None, :]
        lap_t = np.empty((N, L))
        for i, c in enumerate(compounds):
            m = stint_idx == i
            if m.any():
                lap_t[m] = self.tire_model.predict_lap_time(c, age[m], np.broadcast_to(fuel, (N, L))[m])
        lap_t += sc.noise + sc.pace

        # Safety car: everyone slow, wear negligible.
        sc_mask = sc_active[:, None] & (laps >= sc.sc_start[:, None]) & (laps < (sc.sc_start + sc.sc_len)[:, None])
        lap_t = np.where(sc_mask, self.base_lap_time * self.SC_LAP_FACTOR, lap_t)

        # Rain: slow laps and an extra pair of stops.
        rain_active = sc.rain_start >= 0
        rain_mask = rain_active[:, None] & (laps >= sc.rain_start[:, None]) & (laps < (sc.rain_start + sc.rain_len)[:, None])
        lap_t = lap_t + rain_mask * self.RAIN_PENALTY
        total = lap_t.sum(axis=1) + rain_active * self.RAIN_EXTRA_STOPS * self.pit_loss_time

        # Pit losses (discounted when the stop happens under SC).
        if S:
            loss = np.maximum(self.pit_loss_time - 3, self.pit_loss_time + sc.pit_noise[:, :S])
            stop_under_sc = sc_active[:, None] & (stops >= sc.sc_start[:, None]) & (stops < (sc.sc_start + sc.sc_len)[:, None])
            loss = np.where(stop_under_sc, loss * self.SC_PIT_FACTOR, loss)
            total += loss.sum(axis=1)
        return total

    # ------------------------------------------------------------------- stats
    def _summarise(self, strategy: RaceStrategy, times: np.ndarray, sc: Scenario,
                   no_react: Optional[np.ndarray] = None) -> MonteCarloResult:
        mean, std = float(times.mean()), float(times.std())
        half = 1.96 * std / np.sqrt(len(times))
        sc_rate = float((sc.sc_start >= 0).mean())
        has_sc = sc.sc_start >= 0
        benefit = float((no_react - times)[has_sc].mean()) if no_react is not None and has_sc.any() else 0.0
        return MonteCarloResult(
            strategy=strategy, mean_race_time=mean, std_race_time=std,
            min_race_time=float(times.min()), max_race_time=float(times.max()),
            percentile_5=float(np.percentile(times, 5)), percentile_95=float(np.percentile(times, 95)),
            confidence_interval_95=(mean - half, mean + half),
            safety_car_rate=sc_rate, safety_car_benefit=benefit, all_times=times.tolist(),
        )

    def simulate_strategy(self, strategy: RaceStrategy, *_, **__) -> MonteCarloResult:
        sc = self.draw_scenario()
        times = self._race_times(strategy, sc)
        return self._summarise(strategy, times, sc, self._race_times(strategy, sc, react_to_sc=False))

    def compare_strategies(self, strategies: List[RaceStrategy], *_, **__) -> List[MonteCarloResult]:
        """Evaluate strategies on identical scenarios; sets P(fastest). Sorted by mean time."""
        sc = self.draw_scenario()
        matrix = np.stack([self._race_times(s, sc) for s in strategies])  # (K, N)
        winner = matrix.argmin(axis=0)
        results = []
        for k, s in enumerate(strategies):
            r = self._summarise(s, matrix[k], sc, self._race_times(s, sc, react_to_sc=False))
            r.win_probability = float((winner == k).mean())
            results.append(r)
        results.sort(key=lambda r: r.mean_race_time)
        return results

    def print_results(self, result: MonteCarloResult) -> None:
        print(f"{result.strategy}  mean {result.mean_race_time:.1f}s  ±{result.std_race_time:.1f}  "
              f"P5 {result.percentile_5:.1f}  P95 {result.percentile_95:.1f}  "
              f"P(fastest) {result.win_probability:.0%}  SC gain {result.safety_car_benefit:+.1f}s")


if __name__ == "__main__":
    import time
    from engine.pit_optimizer import PitStrategyOptimizer

    tm = TireDegradationModel(track_temp=30.0, base_lap_time=94.0)
    opt = PitStrategyOptimizer(tm, 57)
    cands = opt.optimize_strategy(max_stops=2, top_n=5)
    mc = MonteCarloRaceSimulator(tm, 57, n_simulations=3000)
    t = time.perf_counter()
    for r in mc.compare_strategies(cands):
        mc.print_results(r)
    print(f"{len(cands) * mc.n_simulations} races in {time.perf_counter() - t:.2f}s")
