"""Smoke tests: every page renders and its main callbacks return without error."""

import app
from ui.pages import home, race, strategy, tyres


def test_routes_render():
    for path in ("/", "/strategy", "/tyres", "/race", "/nope"):
        nav, main = app.route(path)
        assert main is not None


def test_strategy_lab_callback():
    kpis, table, dist, trace, verdict = strategy.run_lab("Bahrain", 32, 22, 35, 5, 2, 8)
    assert len(kpis) == 4 and verdict is not None
    assert len(dist.data) >= 2 and len(trace.data) >= 2


def test_tyre_lab_callbacks():
    loss, stint, windows = tyres.tyre_curves(32, 1.0, 94)
    assert len(loss.data) >= 3
    assert tyres.undercut(32, 1.0, 94, 1.2, 22, "MEDIUM", "HARD") is not None


def test_race_replay_callbacks():
    data, max_lap, lap = race.run_race("Bahrain", 24, 0)
    out = race.render(30, data, "LEC")
    assert len(out) == 7
    assert home.layout() is not None
