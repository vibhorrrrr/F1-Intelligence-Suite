"""Landing page. Every number on it is measured from the engine at startup."""

import json
import os
import time
from functools import lru_cache

import numpy as np
import plotly.graph_objects as go
from dash import dcc, html

from engine.monte_carlo_simulator import MonteCarloRaceSimulator
from engine.pit_optimizer import PitStrategyOptimizer
from engine.tire_model import TireCompound as C, TireDegradationModel
from ui.components import graph
from ui.theme import ACCENT, TEXT_3, tyre_color

LAPS = 57
METRICS = os.path.join(os.path.dirname(__file__), "..", "..", "models", "lap_model_metrics.json")


def _ml_fact():
    try:
        with open(METRICS) as f:
            m = json.load(f)["summary"]
    except (OSError, KeyError, ValueError):
        return None
    return html.Li([html.Span("Lap model", className="fact-k"),
                    html.Span(f"Trained on real OpenF1 laps and scored on races it never saw: {m['model_mae_s']:.2f}s "
                              f"mean error vs {m['baseline_mae_s']:.2f}s for a tyre-age baseline, over "
                              f"{m['laps']:,} laps from {m['races']} races.", className="fact-v")])


@lru_cache(maxsize=1)
def benchmarks():
    """Measure the engine once per process so the hero stats are real."""
    tm = TireDegradationModel(track_temp=32, base_lap_time=94.0)
    opt = PitStrategyOptimizer(tm, LAPS)
    n_plans = sum(len(opt._stop_grids(k, 8)) * sum(1 for _ in opt._compound_sequences(k + 1, [C.SOFT, C.MEDIUM, C.HARD]))
                  for k in (1, 2, 3))
    t = time.perf_counter()
    plans = opt.optimize_strategy(max_stops=3, top_n=5)
    search_ms = (time.perf_counter() - t) * 1000
    mc = MonteCarloRaceSimulator(tm, LAPS, n_simulations=4000)
    t = time.perf_counter()
    res = mc.compare_strategies(plans)
    mc_s = time.perf_counter() - t
    sc_share = float(np.mean([r.safety_car_rate for r in res]))
    return dict(tm=tm, plans=plans, res=res, n_plans=n_plans, search_ms=search_ms, sc_share=sc_share,
                races_per_s=len(plans) * mc.n_simulations / mc_s, lab_ms=(search_ms + mc_s * 1000))


def _fig_tyres(tm):
    age = np.arange(1, 46)
    fig = go.Figure()
    for c in (C.SOFT, C.MEDIUM, C.HARD):
        fig.add_scatter(x=age, y=tm.tyre_time_loss(c, age), name=c.value.title(), mode="lines",
                        line=dict(color=tyre_color(c), width=2), hovertemplate="%{y:.2f}s<extra>" + c.value.title() + "</extra>")
    fig.update_layout(showlegend=False, yaxis=dict(range=[0, 6], title="time lost (s)"), xaxis_title="tyre age (laps)")
    return fig


def _fig_search(b):
    opt = PitStrategyOptimizer(b["tm"], LAPS)
    grid = np.arange(12, LAPS - 11)
    fig = go.Figure()
    for first, name in ((C.SOFT, "S → H"), (C.MEDIUM, "M → H"), (C.HARD, "H → M")):
        second = C.MEDIUM if first == C.HARD else C.HARD
        y = [opt.stint_cost_table(first)[0, p] + opt.stint_cost_table(second)[p, LAPS] + 22 for p in grid]
        fig.add_scatter(x=grid, y=np.array(y) - min(y), mode="lines", name=name,
                        line=dict(width=2, color=tyre_color(first)))
    fig.update_layout(showlegend=False, yaxis=dict(title="vs best stop lap (s)", range=[0, 12]), xaxis_title="stop lap")
    return fig


def _fig_mc(b):
    fig = go.Figure()
    for i, r in enumerate(b["res"][:3]):
        times = np.array(r.all_times) - b["res"][0].mean_race_time
        fig.add_histogram(x=times, nbinsx=70, name=r.strategy.label, opacity=0.9 if i == 0 else 0.45,
                          marker_color=ACCENT if i == 0 else TEXT_3, histnorm="probability")
    for x, text in ((-48, "green race"), (75, "safety car")):
        fig.add_annotation(x=x, y=1, yref="paper", text=text, showarrow=False, yanchor="top",
                           font=dict(size=11, color=TEXT_3, family="Geist Mono"))
    fig.update_layout(barmode="overlay", showlegend=False, bargap=0.05,
                      xaxis=dict(title="race time vs best plan mean (s)", range=[-80, 180]), yaxis=dict(showticklabels=False))
    return fig


def layout():
    b = benchmarks()
    return html.Div([
        html.Section(html.Div([
            html.Div([
                html.Div([
                    html.Div([html.Span(className="dot"), "Strategy engine · v2"], className="eyebrow reveal"),
                    html.H1(["Pit calls, ", html.Span("worked out", className="serif"), " before the lights go out."],
                            className="reveal d1"),
                    html.P("A race strategy lab for Formula 1. A tyre model with a real cliff, an exhaustive search "
                           "over every legal pit plan, and a Monte Carlo engine that replays the race thousands "
                           "of times with safety cars, rain and pit-lane errors.", className="hero-sub reveal d2"),
                    html.Div([
                        dcc.Link(["Open the strategy lab", html.Span("→", className="arrow")], href="/strategy",
                                 className="btn btn-primary"),
                        dcc.Link("Watch a race replay", href="/race", className="btn btn-ghost"),
                    ], className="hero-cta reveal d3"),
                ]),
                html.Div(html.Img(src="/assets/track.svg", alt="Animated circuit map"), className="hero-track reveal d2"),
            ], className="hero-grid"),
            html.Div([
                html.Div([html.Div([f"{b['n_plans']:,}"], className="stat-value"),
                          html.Div("legal pit plans scored for a 57-lap race", className="stat-label")], className="stat"),
                html.Div([html.Div([f"{b['search_ms']:.0f}", html.Small("ms")], className="stat-value"),
                          html.Div("to search all of them on this server", className="stat-label")], className="stat"),
                html.Div([html.Div([f"{b['races_per_s'] / 1000:.0f}k", html.Small("races/s")], className="stat-value"),
                          html.Div("vectorised Monte Carlo throughput", className="stat-label")], className="stat"),
                html.Div([html.Div([f"{b['lab_ms']:.0f}", html.Small("ms")], className="stat-value"),
                          html.Div("from a changed setting to a ranked, risk-tested answer", className="stat-label")],
                         className="stat"),
            ], className="stats reveal d4"),
        ], className="wrap"), className="hero"),

        html.Section(html.Div([
            html.Div([
                html.Div("01 — Method", className="section-kicker"),
                html.Div([html.H2("Three models, one decision."),
                          html.P("Each stage feeds the next. Nothing on these pages is random filler: the charts below "
                                 "are rendered live from the same engine the lab uses.")]),
            ], className="section-head"),
            html.Div([
                html.Article([
                    html.Div("01", className="step-num"),
                    html.Div([html.H3("Tyres wear, then fall off a cliff"),
                              html.P("Linear wear per lap, scaled by track temperature and surface, then a quadratic "
                                     "cliff. Softs are quick and short-lived; hards are slow and patient.")]),
                    html.Div(graph(figure=_fig_tyres(b["tm"]), height=180), className="step-viz"),
                ], className="step"),
                html.Article([
                    html.Div("02", className="step-num"),
                    html.Div([html.H3("Every plan, not a shortlist"),
                              html.P("Stint costs are precomputed once, so every 1, 2 and 3-stop plan that uses two "
                                     "compounds is scored exactly. The curves show how much each stop lap costs.")]),
                    html.Div(graph(figure=_fig_search(b), height=180), className="step-viz"),
                ], className="step"),
                html.Article([
                    html.Div("03", className="step-num"),
                    html.Div([html.H3("Then the race fights back"),
                              html.P("The top plans race each other on identical simulated afternoons: same safety "
                                     "cars, same showers, same slow stops. The spread is the risk.")]),
                    html.Div(graph(figure=_fig_mc(b), height=180), className="step-viz"),
                ], className="step"),
            ], className="steps"),
        ], className="wrap"), className="section"),

        html.Section(html.Div([
            html.Div([
                html.Div([html.Div("02 — Under the hood", className="section-kicker"),
                          html.H2("Built like a pit wall tool, tested like one.", className="split-title"),
                          html.P("The engine is plain numpy with a test suite that checks the optimizer against an "
                                 "independent lap-by-lap simulation.", style={"color": "var(--text-2)", "marginTop": "18px", "maxWidth": "46ch"})]),
                html.Ul([
                    html.Li([html.Span("Regulations", className="fact-k"),
                             html.Span("Two dry compounds per race and a minimum stint length are enforced in the search.", className="fact-v")]),
                    html.Li([html.Span("Safety cars", className="fact-k"),
                             html.Span("A stop under SC costs about 45% of a green-flag stop, and simulated teams pull "
                                       "their planned stop forward to take it.", className="fact-v")]),
                    html.Li([html.Span("Fair duels", className="fact-k"),
                             html.Span("Plans are compared on common random numbers, so P(fastest) measures strategy, not luck.", className="fact-v")]),
                    html.Li([html.Span("Undercut", className="fact-k"),
                             html.Span("Old-tyre lap vs out-lap, with a cold-tyre penalty and an explicit gap convention.", className="fact-v")]),
                    html.Li([html.Span("Field sim", className="fact-k"),
                             html.Span("Twenty cars, dirty air and pass thresholds drive the race replay.", className="fact-v")]),
                    _ml_fact(),
                ], className="fact-list"),
            ], className="split"),
        ], className="wrap"), className="section"),

        html.Section(html.Div(html.Div([
            html.H2("Pick a circuit. Break the strategy."),
            dcc.Link(["Open the strategy lab", html.Span("→", className="arrow")], href="/strategy", className="btn btn-primary"),
        ], className="cta-band"), className="wrap"), className="section"),
    ])
