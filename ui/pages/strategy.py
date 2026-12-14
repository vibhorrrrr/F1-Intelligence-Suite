"""Strategy Lab: exhaustive plan search + Monte Carlo head-to-head."""

import numpy as np
import plotly.graph_objects as go
from dash import Input, Output, callback, dcc, html

from engine.monte_carlo_simulator import MonteCarloRaceSimulator
from engine.pit_optimizer import PitStrategyOptimizer
from engine.tire_model import FUEL_PER_LAP_KG, START_FUEL_KG, TireDegradationModel
from track_configs import TRACK_DATABASE
from ui.components import callout, graph, kpi, loading, page_head, panel, slider, stint_bar
from ui.theme import ACCENT, RANK, TEXT_3, fmt_race_time

TRACKS = sorted(TRACK_DATABASE)
DEFAULT = "Bahrain" if "Bahrain" in TRACK_DATABASE else TRACKS[0]


def layout():
    cfg = TRACK_DATABASE[DEFAULT]
    controls = html.Aside([
        panel("Circuit", [
            dcc.Dropdown(id="s-track", options=[{"label": t, "value": t} for t in TRACKS], value=DEFAULT,
                         clearable=False, className="dash-dropdown"),
            html.Div(id="s-track-meta", className="hint"),
        ]),
        panel("Conditions", [
            html.Div([
                slider("s-temp", "Track temperature", 15, 55, 1, int(cfg.track_temp), "°C"),
                slider("s-pit", "Pit lane loss", 16, 30, 0.5, cfg.pit_loss_time, "s"),
                slider("s-sc", "Safety car chance", 0, 100, 5, 35, "%"),
                slider("s-rain", "Rain chance", 0, 50, 5, 5, "%"),
            ], style={"display": "grid", "gap": "22px"}),
        ]),
        panel("Search", [
            html.Div([
                html.Div([html.Div("Max stops", className="field-label"),
                          dcc.RadioItems(id="s-stops", options=[{"label": str(i), "value": i} for i in (1, 2, 3)],
                                         value=3, className="seg", inline=True)], className="field"),
                slider("s-minstint", "Minimum stint", 5, 20, 1, 8, " laps", marks={5: "5", 20: "20"}),
            ], style={"display": "grid", "gap": "22px"}),
        ]),
    ], className="controls")

    main = html.Div([
        loading(html.Div(id="s-kpis", className="kpis")),
        panel("Ranked plans", loading(html.Div(id="s-table")),
              meta="best stop laps per compound order · 3,000 races each"),
        html.Div([
            panel("Race-time distribution", graph("s-dist", 300), meta="right hump = safety car"),
            panel("Race trace", graph("s-trace", 300), meta="gap to recommended plan"),
        ], className="grid-2"),
        html.Div(id="s-verdict"),
    ], className="grid-main")

    return html.Div([
        page_head("Strategy lab",
                  "Choose a circuit and conditions. The engine scores every legal pit plan, then races the best "
                  "ones against each other on the same simulated afternoons."),
        html.Div([controls, main], className="lab"),
    ], className="wrap")


for sid, unit in (("s-temp", "°C"), ("s-pit", "s"), ("s-sc", "%"), ("s-rain", "%"), ("s-minstint", " laps")):
    callback(Output(f"{sid}-out", "children"), Input(sid, "value"))(lambda v, u=unit: f"{v}{u}")


@callback(Output("s-temp", "value"), Output("s-pit", "value"), Output("s-track-meta", "children"),
          Input("s-track", "value"))
def _track_defaults(track):
    c = TRACK_DATABASE[track]
    meta = f"{c.track_name} · {c.race_laps} laps · base {c.base_lap_time:.1f}s · abrasiveness {c.track_abrasiveness:.1f}"
    return int(c.track_temp), c.pit_loss_time, meta


@callback(Output("s-kpis", "children"), Output("s-table", "children"), Output("s-dist", "figure"),
          Output("s-trace", "figure"), Output("s-verdict", "children"),
          Input("s-track", "value"), Input("s-temp", "value"), Input("s-pit", "value"), Input("s-sc", "value"),
          Input("s-rain", "value"), Input("s-stops", "value"), Input("s-minstint", "value"))
def run_lab(track, temp, pit, sc, rain, stops, min_stint):
    c = TRACK_DATABASE[track]
    tm = TireDegradationModel(temp, c.track_abrasiveness, c.base_lap_time)
    opt = PitStrategyOptimizer(tm, c.race_laps, c.track_name, pit)
    plans = opt.optimize_strategy(max_stops=stops, top_n=6, min_stint=min_stint)
    if not plans:
        empty = callout("No legal plan", "The minimum stint is too long for this race distance. Lower it.", "warn")
        return [], empty, go.Figure(), go.Figure(), None

    mc = MonteCarloRaceSimulator(tm, c.race_laps, pit_loss_time=pit, n_simulations=3000, seed=7)
    mc.safety_car_prob, mc.rain_prob = sc / 100, rain / 100
    results = mc.compare_strategies(plans)  # sorted by mean race time
    fastest_avg = results[0]
    duel_king = max(results, key=lambda r: r.win_probability)
    # Recommend the head-to-head winner unless it gives away real time on average.
    best = duel_king if duel_king.mean_race_time - fastest_avg.mean_race_time < 1.5 else fastest_avg
    det_best = plans[0]

    # ---- KPIs
    spread = best.percentile_95 - best.percentile_5
    kpis = [
        kpi("Recommended", best.strategy.label, f"stop{'s' if len(best.strategy.stop_laps) > 1 else ''} on lap "
            + ", ".join(map(str, best.strategy.stop_laps)), accent=True),
        kpi("Expected race time", fmt_race_time(best.mean_race_time), f"±{best.std_race_time:.1f}s σ"),
        kpi("Wins head-to-head", f"{best.win_probability:.0%}", f"of races vs {len(results) - 1} rival plans"),
        kpi("5–95% spread", f"{spread:.0f}s",
            f"SC reaction worth {best.safety_car_benefit:+.1f}s" if sc else "no safety cars modelled"),
    ]

    # ---- table
    rows = []
    for i, r in enumerate(results):
        s = r.strategy
        rec = r is best
        rows.append(html.Tr([
            html.Td(f"P{i + 1}", className=f"rank{' first' if rec else ''}"),
            html.Td(html.Span(s.label, className="mono", style={"fontWeight": 600})),
            html.Td(stint_bar(s.stint_compounds, s.stint_lengths)),
            html.Td(", ".join(map(str, s.stop_laps)), className="stops"),
            html.Td(f"{r.mean_race_time - fastest_avg.mean_race_time:+.1f}s" if i else "—", className="r num"),
            html.Td(f"{r.std_race_time:.1f}s", className="r num"),
            html.Td(f"{s.risk_score:.0f}", className="r num"),
            html.Td(html.Div([html.Div(html.Div(className="prob-fill", style={"width": f"{r.win_probability * 100:.1f}%"}),
                                       className="prob-track"),
                              html.Span(f"{r.win_probability:.0%}", className="num")], className="prob"),
                    className=f"r{' first' if rec else ''}"),
        ], className="rec" if rec else None))
    table = html.Div(html.Table([
        html.Thead(html.Tr([html.Th(""), html.Th("Plan"), html.Th("Stints"), html.Th("Stops"),
                            html.Th("Δ mean", className="r"), html.Th("σ", className="r"),
                            html.Th("Risk", className="r"), html.Th("P(fastest)", className="r")])),
        html.Tbody(rows),
    ], className="strat-table"), style={"overflowX": "auto"})

    # ---- distribution (KDE-like smoothed histogram lines)
    dist = go.Figure()
    ref = best.mean_race_time
    lo = min(np.percentile(r.all_times, 1) for r in results) - ref
    hi = max(np.percentile(r.all_times, 97) for r in results) - ref
    bins = np.linspace(lo, hi, 90)
    ordered = [best] + [r for r in results if r is not best]
    for i, r in enumerate(ordered[:4]):
        h, e = np.histogram(np.array(r.all_times) - ref, bins=bins, density=True)
        h = np.convolve(h, np.ones(5) / 5, mode="same")
        dist.add_scatter(x=(e[:-1] + e[1:]) / 2, y=h, mode="lines", name=r.strategy.label,
                         line=dict(color=RANK[i], width=2.2 if i == 0 else 1.4, shape="spline"),
                         fill="tozeroy" if i == 0 else None, fillcolor="rgba(232,64,47,0.10)",
                         hovertemplate="%{x:+.0f}s<extra>" + r.strategy.label + "</extra>")
    dist.update_layout(yaxis=dict(showticklabels=False, showgrid=False), xaxis_title="race time vs best mean (s)",
                       hovermode="closest", margin=dict(t=28))

    # ---- race trace: deterministic cumulative time minus best plan, per lap
    laps = np.arange(1, c.race_laps + 1)
    fuel = np.maximum(0, START_FUEL_KG - (laps - 1) * FUEL_PER_LAP_KG)

    def cum_times(s):
        out = np.zeros(c.race_laps)
        bounds = [0, *s.stop_laps, c.race_laps]
        for comp, a, b in zip(s.stint_compounds, bounds, bounds[1:]):
            out[a:b] = tm.predict_lap_time(comp, laps[a:b] - a, fuel[a:b])
        for p in s.stop_laps:
            out[p - 1] += pit
        return np.cumsum(out)

    base = cum_times(best.strategy)
    trace = go.Figure()
    for i, r in enumerate(ordered[:4]):
        d = base - cum_times(r.strategy)  # positive = ahead of the recommended plan
        trace.add_scatter(x=laps, y=d, mode="lines", name=r.strategy.label,
                          line=dict(color=RANK[i], width=2.2 if i == 0 else 1.4),
                          hovertemplate="%{y:+.1f}s<extra>" + r.strategy.label + "</extra>")
        for p in r.strategy.stop_laps:
            trace.add_scatter(x=[p], y=[d[p - 1]], mode="markers", showlegend=False, hoverinfo="skip",
                              marker=dict(color=RANK[i], size=6, line=dict(color="#0c0c0d", width=1.5)))
    trace.add_hline(y=0, line=dict(color=TEXT_3, width=1, dash="dot"))
    trace.update_layout(xaxis_title="lap", yaxis_title="ahead (+) / behind (−) s", margin=dict(t=28))

    # ---- verdict
    gap = best.mean_race_time - fastest_avg.mean_race_time
    runner = next((r for r in ordered[1:]), None)
    if best is not fastest_avg:
        verdict = callout(f"{best.strategy.label}: wins the duel, ties on average",
                          f"{fastest_avg.strategy.label} has a {gap:.1f}s better average only because a well-timed "
                          f"safety car sometimes rescues it. Head-to-head, {best.strategy.label} is quicker in "
                          f"{best.win_probability:.0%} of races. Take the plan that wins more often.", "warn")
    elif det_best.label != best.strategy.label:
        verdict = callout(f"Variance changes the call: {best.strategy.label}",
                          f"On a clean afternoon {det_best.label} is quickest by a hair, but with safety cars and pit "
                          f"errors in play {best.strategy.label} is faster on average and wins more often.", "warn")
    elif runner and runner.win_probability > 0.25:
        verdict = callout(f"{best.strategy.label}, but keep {runner.strategy.label} warm",
                          f"{runner.strategy.label} still wins {runner.win_probability:.0%} of races. If a safety car "
                          f"lands near lap {best.strategy.stop_laps[0]}, the cheaper stop decides it.")
    else:
        verdict = callout(f"Clear call: {best.strategy.label}",
                          f"It wins {best.win_probability:.0%} of simulated races head-to-head and is the fastest "
                          "plan on average.", "good")
    return kpis, table, dist, trace, verdict
