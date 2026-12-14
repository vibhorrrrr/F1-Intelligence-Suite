import numpy as np
import pytest

from engine.tire_model import TireCompound as C, TireDegradationModel


@pytest.fixture
def model():
    return TireDegradationModel(track_temp=30.0, base_lap_time=90.0)


def test_softer_is_faster_when_new(model):
    s, m, h = (model.predict_lap_time(c, 1, 50) for c in (C.SOFT, C.MEDIUM, C.HARD))
    assert s < m < h


def test_softer_wears_faster(model):
    assert model.wear_rate(C.SOFT) > model.wear_rate(C.MEDIUM) > model.wear_rate(C.HARD)
    assert model.cliff_lap(C.SOFT) < model.cliff_lap(C.MEDIUM) < model.cliff_lap(C.HARD)


def test_cliff_accelerates_losses(model):
    cliff = int(model.cliff_lap(C.SOFT))
    before = model.tyre_time_loss(C.SOFT, cliff) - model.tyre_time_loss(C.SOFT, cliff - 1)
    after = model.tyre_time_loss(C.SOFT, cliff + 6) - model.tyre_time_loss(C.SOFT, cliff + 5)
    assert after > 3 * before


def test_heat_increases_wear():
    cool = TireDegradationModel(track_temp=28.0)
    hot = TireDegradationModel(track_temp=45.0)
    assert hot.wear_rate(C.MEDIUM) > cool.wear_rate(C.MEDIUM)
    assert hot.cliff_lap(C.MEDIUM) < cool.cliff_lap(C.MEDIUM)


def test_vectorised_matches_scalar(model):
    ages = np.arange(1, 30)
    vec = model.predict_lap_time(C.MEDIUM, ages, 80.0)
    scalar = [model.predict_lap_time(C.MEDIUM, int(a), 80.0) for a in ages]
    assert np.allclose(vec, scalar)


def test_degradation_bounds(model):
    assert model.calculate_degradation(C.SOFT, 0) == 0.0
    assert model.calculate_degradation(C.SOFT, 200) == 1.0
    with pytest.raises(ValueError):
        model.calculate_degradation(C.SOFT, -1)


def test_pit_window_ordered(model):
    for c in (C.SOFT, C.MEDIUM, C.HARD):
        early, late = model.optimal_pit_window(c)
        assert 1 <= early <= late
