"""Tyre lab: degradation curves, pit windows and an undercut calculator."""

import numpy as np
import plotly.graph_objects as go
from dash import Input, Output, callback, dcc, html

from engine.pit_optimizer import PitStrategyOptimizer
from engine.tire_model import FUEL_PER_LAP_KG, START_FUEL_KG, TireCompound as C, TireDegradationModel
from ui.components import callout, graph, page_head, panel, slider, tyre
from ui.theme import TEXT_3, tyre_color

DRY = (C.SOFT, C.MEDIUM, C.HARD)


def layout():
    controls = html.Aside([
        panel("Track", [html.Div([
            slider("t-temp", "Track temperature", 15, 55, 1, 32, "°C"),
            slider("t-abr", "Surface abrasiveness", 0.7, 1.4, 0.05, 1.0, "×", marks={0.7: "smooth", 1.4: "rough"}),
            slider("t-base", "Base lap time", 65, 110, 0.5, 94.0, "s"),
        ], style={"display": "grid", "gap": "22px"})]),
        panel("Undercut", [html.Div([
            slider("u-gap", "Gap to car ahead", 0, 5, 0.1, 1.2, "s"),
            slider("u-age", "Their tyre age", 1, 45, 1, 22, " laps", marks={1: "1", 45: "45"}),
            html.Div([html.Div("Their compound", className="field-label"),
                      dcc.RadioItems(id="u-theirs", options=[{"label": c.value.title(), "value": c.value} for c in DRY],
                                     value="MEDIUM", className="seg", inline=True)], className="field"),
            html.Div([html.Div("We fit", className="field-label"),
                      dcc.RadioItems(id="u-ours", options=[{"label": c.value.title(), "value": c.value} for c in DRY],
                                     value="HARD", className="seg", inline=True)], className="field"),
        ], style={"display": "grid", "gap": "22px"})]),
    ], className="controls")

    main = html.Div([
        panel("Time lost to wear", graph("t-loss", 320), meta="seconds vs a new set · dots mark the cliff"),
        html.Div([
            panel("Stint lap times", graph("t-stint", 280), meta="from lap 1, fuel burning off"),
            panel("Pit windows", html.Div(id="t-windows")),
        ], className="grid-2"),
        panel("Undercut check", html.Div(id="u-out")),
    ], className="grid-main")

    return html.Div([
        page_head("Tyre lab", "How each compound wears at this track, when the cliff arrives, and whether an "
                              "undercut on the car ahead would work right now."),
        html.Div([controls, main], className="lab"),
    ], className="wrap")


for sid, unit in (("t-temp", "°C"), ("t-abr", "×"), ("t-base", "s"), ("u-gap", "s"), ("u-age", " laps")):
    callback(Output(f"{sid}-out", "children"), Input(sid, "value"))(lambda v, u=unit: f"{v}{u}")


@callback(Output("t-loss", "figure"), Output("t-stint", "figure"), Output("t-windows", "children"),
          Input("t-temp", "value"), Input("t-abr", "value"), Input("t-base", "value"))
def tyre_curves(temp, abr, base):
    tm = TireDegradationModel(temp, abr, base)
    age = np.arange(1, 51)
    loss, stint = go.Figure(), go.Figure()
    fuel = np.maximum(0, START_FUEL_KG - (age - 1) * FUEL_PER_LAP_KG)
    rows = []
    for c in DRY:
        col = tyre_color(c)
        loss.add_scatter(x=age, y=tm.tyre_time_loss(c, age), name=c.value.title(), mode="lines",
                         line=dict(color=col, width=2), hovertemplate="%{y:.2f}s<extra>" + c.value.title() + "</extra>")
        cl = tm.cliff_lap(c)
        if cl <= 50:
            loss.add_scatter(x=[cl], y=[tm.tyre_time_loss(c, cl)], mode="markers", showlegend=False, hoverinfo="skip",
                             marker=dict(color=col, size=9, line=dict(color="#0c0c0d", width=2)))
        stint.add_scatter(x=age[:40], y=tm.predict_lap_time(c, age[:40], fuel[:40]), name=c.value.title(),
                          mode="lines", line=dict(color=col, width=2),
                          hovertemplate="%{y:.2f}s<extra>" + c.value.title() + "</extra>")
        e, l = tm.optimal_pit_window(c)
        rows.append(html.Li([
            html.Span([tyre(c.value), html.Span(c.value.title(), style={"marginLeft": "10px"})],
                      style={"display": "flex", "alignItems": "center"}),
            html.Span([html.Span(f"laps {e}–{l}", className="num", style={"color": "var(--text)"}),
                       html.Span(f"  ·  {tm.wear_rate(c):.3f}s/lap  ·  cliff ~{cl:.0f}", className="num",
                                 style={"color": "var(--text-3)", "fontSize": "12px"})]),
        ], style={"display": "flex", "justifyContent": "space-between", "gap": "12px", "padding": "14px 0",
                  "borderBottom": "1px solid var(--line-soft)", "flexWrap": "wrap"}))
    loss.update_layout(yaxis=dict(title="seconds lost", range=[0, 8]), xaxis_title="tyre age (laps)", margin=dict(t=28))
    stint.update_layout(xaxis_title="lap of stint", yaxis=dict(title="lap time (s)", range=[base + 1.5, base + 9]),
                        margin=dict(t=28))
    note = html.P(f"Stress factor {tm.stress_factor:.2f}× vs reference (30°C, average surface). Hotter or rougher "
                  "tracks wear faster and bring the cliff earlier.", className="hint", style={"marginTop": "14px"})
    return loss, stint, [html.Ul(rows, style={"listStyle": "none", "padding": 0, "margin": 0}), note]


@callback(Output("u-out", "children"),
          Input("t-temp", "value"), Input("t-abr", "value"), Input("t-base", "value"),
          Input("u-gap", "value"), Input("u-age", "value"), Input("u-theirs", "value"), Input("u-ours", "value"))
def undercut(temp, abr, base, gap, their_age, theirs, ours):
    tm = TireDegradationModel(temp, abr, base)
    opt = PitStrategyOptimizer(tm, 57)
    r = opt.calculate_undercut_advantage(20, their_age, C[ours], their_age, C[theirs], gap, new_compound=C[ours])
    # how old would their tyres need to be for this to work?
    need = next((a for a in range(1, 60)
                 if opt.calculate_undercut_advantage(20, a, C[ours], a, C[theirs], gap, C[ours])["undercut_success"]), None)
    if r["undercut_success"]:
        box = callout("Box now — the undercut works",
                      f"Our out-lap on new {ours.lower()}s is {r['time_gained']:.2f}s quicker than their lap on "
                      f"{their_age}-lap-old {theirs.lower()}s. We come out {abs(r['new_gap']):.2f}s ahead.", "good")
    elif need:
        box = callout("Stay out — not enough yet",
                      f"We'd gain {r['time_gained']:.2f}s but need {gap + 0.3:.1f}s. It starts to work when their "
                      f"tyres reach about {need} laps old.", "warn")
    else:
        box = callout("No undercut available", f"A {gap:.1f}s gap is too big to close with one out-lap here. "
                      "Try an overcut or wait for a safety car.", "warn")
    ages = np.arange(1, 46)
    gains = [opt.calculate_undercut_advantage(20, a, C[ours], a, C[theirs], gap, C[ours])["time_gained"] for a in ages]
    fig = go.Figure()
    fig.add_scatter(x=ages, y=gains, mode="lines", line=dict(color=tyre_color(ours), width=2), name="gain",
                    hovertemplate="%{y:.2f}s<extra>their tyres %{x} laps</extra>")
    fig.add_hline(y=gap + 0.3, line=dict(color=TEXT_3, dash="dot", width=1),
                  annotation_text="needed", annotation_font=dict(color=TEXT_3, size=11))
    fig.add_vline(x=their_age, line=dict(color="#ecebe8", width=1))
    fig.update_layout(xaxis_title="their tyre age (laps)", yaxis_title="out-lap gain (s)", showlegend=False,
                      hovermode="x")
    return html.Div([box, graph(figure=fig, height=220)], style={"display": "grid", "gap": "14px"})
