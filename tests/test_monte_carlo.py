import numpy as np
import pytest

from engine.monte_carlo_simulator import MonteCarloRaceSimulator
from engine.pit_optimizer import PitStrategyOptimizer, build_strategy
from engine.tire_model import TireCompound as C, TireDegradationModel


@pytest.fixture
def tm():
    return TireDegradationModel(base_lap_time=94.0)


def make_mc(tm, **kw):
    mc = MonteCarloRaceSimulator(tm, 57, n_simulations=kw.pop("n", 1500), seed=kw.pop("seed", 7))
    for k, v in kw.items():
        setattr(mc, k, v)
    return mc


def test_no_randomness_matches_deterministic(tm):
    mc = make_mc(tm, n=10, safety_car_prob=0, rain_prob=0, pit_variance=0, lap_time_variance=0, pace_variance=0)
    s = build_strategy([C.MEDIUM, C.HARD], [25], 57)
    det = PitStrategyOptimizer(tm, 57).simulate_strategy(s.pit_stops, s.start_compound)
    r = mc.simulate_strategy(s)
    assert r.std_race_time == pytest.approx(0, abs=1e-6)
    assert r.mean_race_time == pytest.approx(det)


def test_seeded_runs_are_reproducible(tm):
    s = build_strategy([C.SOFT, C.HARD], [20], 57)
    assert make_mc(tm).simulate_strategy(s).all_times == make_mc(tm).simulate_strategy(s).all_times


def test_pitting_under_safety_car_pays_off(tm):
    mc = make_mc(tm, safety_car_prob=1.0)
    r = mc.simulate_strategy(build_strategy([C.MEDIUM, C.HARD], [28], 57))
    assert r.safety_car_benefit > 0


def test_compare_strategies_probabilities(tm):
    cands = PitStrategyOptimizer(tm, 57).optimize_strategy(max_stops=2, top_n=4)
    res = make_mc(tm).compare_strategies(cands)
    assert sum(r.win_probability for r in res) == pytest.approx(1.0)
    means = [r.mean_race_time for r in res]
    assert means == sorted(means)


def test_obviously_bad_strategy_rarely_wins(tm):
    good = build_strategy([C.MEDIUM, C.HARD], [25], 57)
    bad = build_strategy([C.SOFT, C.SOFT, C.HARD, C.SOFT], [10, 20, 30], 57)
    res = {r.strategy.label: r for r in make_mc(tm).compare_strategies([good, bad])}
    assert res["M-H"].win_probability > 0.9
    assert np.mean(res["S-S-H-S"].all_times) > np.mean(res["M-H"].all_times)
