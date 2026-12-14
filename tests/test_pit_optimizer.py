import pytest

from engine.pit_optimizer import PitStrategyOptimizer, build_strategy
from engine.tire_model import TireCompound as C, TireDegradationModel


@pytest.fixture
def opt():
    return PitStrategyOptimizer(TireDegradationModel(base_lap_time=94.0), race_laps=57, pit_loss_time=22.0)


def brute_force(opt, compounds, stops):
    """Reference lap-by-lap simulation, independent from the cost table."""
    total, comp_i, age = 0.0, 0, 0
    for lap in range(1, opt.race_laps + 1):
        age += 1
        fuel = max(0.0, opt.start_fuel - (lap - 1) * opt.fuel_per_lap)
        total += opt.tire_model.predict_lap_time(compounds[comp_i], age, fuel)
        if lap in stops:
            total += opt.pit_loss_time
            comp_i += 1
            age = 0
    return total


def test_first_stint_uses_starting_compound(opt):
    """Regression: the first stint used to run on the *out* compound of stop 1."""
    s = build_strategy([C.SOFT, C.HARD], [20], 57)
    t = opt.simulate_strategy(s.pit_stops, s.start_compound)
    assert t == pytest.approx(brute_force(opt, [C.SOFT, C.HARD], [20]))
    s_flip = build_strategy([C.HARD, C.SOFT], [20], 57)
    assert opt.simulate_strategy(s_flip.pit_stops, s_flip.start_compound) != pytest.approx(t)


def test_start_compound_inferred_from_first_stop(opt):
    s = build_strategy([C.MEDIUM, C.HARD], [25], 57)
    assert opt.simulate_strategy(s.pit_stops) == pytest.approx(brute_force(opt, [C.MEDIUM, C.HARD], [25]))


def test_each_stop_uses_its_own_pit_loss(opt):
    s = build_strategy([C.MEDIUM, C.HARD], [25], 57)
    base = opt.simulate_strategy(s.pit_stops, s.start_compound)
    s.pit_stops[0].pit_loss_time += 5.0
    assert opt.simulate_strategy(s.pit_stops, s.start_compound) == pytest.approx(base + 5.0)


def test_optimizer_results_are_legal_and_sorted(opt):
    res = opt.optimize_strategy(max_stops=3, top_n=10, min_stint=8)
    assert res
    times = [r.total_race_time for r in res]
    assert times == sorted(times)
    for r in res:
        assert len(set(r.stint_compounds)) >= 2, "two-compound rule"
        assert all(n >= 8 for n in r.stint_lengths)
        assert sum(r.stint_lengths) == 57
        assert r.total_race_time == pytest.approx(brute_force(opt, r.stint_compounds, r.stop_laps))


def test_optimizer_is_deterministic(opt):
    a = opt.optimize_strategy(max_stops=2, top_n=5)
    b = opt.optimize_strategy(max_stops=2, top_n=5)
    assert [(s.label, s.stop_laps, s.risk_score) for s in a] == [(s.label, s.stop_laps, s.risk_score) for s in b]


def test_best_per_sequence_gives_distinct_plans(opt):
    res = opt.optimize_strategy(max_stops=2, top_n=8)
    labels = [r.label for r in res]
    assert len(labels) == len(set(labels))


def test_undercut_works_against_worn_tyres(opt):
    fresh = opt.calculate_undercut_advantage(20, 15, C.MEDIUM, 2, C.MEDIUM, gap_seconds=1.0)
    worn = opt.calculate_undercut_advantage(20, 15, C.MEDIUM, 34, C.MEDIUM, gap_seconds=1.0)
    assert worn["time_gained"] > fresh["time_gained"]
    assert worn["undercut_success"] and not fresh["undercut_success"]
