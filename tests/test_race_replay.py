from engine.race_replay import ReplayConfig, simulate_field


def test_field_simulation_is_consistent():
    out = simulate_field(ReplayConfig(race_laps=40, seed=3))
    laps, drivers = out["laps"], out["drivers"]
    assert laps.lap.max() == 40
    for _, frame in laps.groupby("lap"):
        assert sorted(frame.position) == list(range(1, 21))
        assert frame.gap.min() == 0.0
    # every driver changes compound at least once (two-compound rule plans)
    for code, frame in laps.groupby("code"):
        assert frame.compound.nunique() >= 2, code
    assert len(drivers) == 20


def test_safety_car_bunches_field():
    out = simulate_field(ReplayConfig(race_laps=40, safety_car_lap=15, safety_car_len=4, seed=3))
    laps = out["laps"]
    spread_before = laps[laps.lap == 14].gap.max()
    spread_after = laps[laps.lap == 18].gap.max()
    assert spread_after < spread_before
