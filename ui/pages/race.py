"""Race replay: a simulated full-field race played back lap by lap, with a pit-wall view."""

import pandas as pd
import plotly.graph_objects as go
from dash import ALL, Input, Output, State, callback, ctx, dcc, html, no_update

from engine.pit_optimizer import PitStrategyOptimizer
from engine.race_replay import ReplayConfig, simulate_field
from engine.tire_model import TireCompound as C, TireDegradationModel
from track_configs import TRACK_DATABASE
from ui.components import callout, graph, page_head, panel, tyre
from ui.theme import TEXT_3, WARN, tyre_color

TRACKS = sorted(TRACK_DATABASE)
DEFAULT = "Bahrain" if "Bahrain" in TRACK_DATABASE else TRACKS[0]


def layout():
    right = html.Span("Simulated field · not live timing", className="badge-sim")
    controls = panel("Race setup", html.Div([
        dcc.Dropdown(id="r-track", options=[{"label": t, "value": t} for t in TRACKS], value=DEFAULT,
                     clearable=False, className="dash-dropdown"),
        html.Div([html.Div("Safety car", className="field-label"),
                  dcc.RadioItems(id="r-sc", options=[{"label": "None", "value": 0}, {"label": "Early", "value": 12},
                                                     {"label": "Mid", "value": 24}, {"label": "Late", "value": 40}],
                                 value=24, className="seg", inline=True)], className="field"),
        html.Button("New race", id="r-reseed", className="btn btn-quiet btn-sm", n_clicks=0),
    ], style={"display": "grid", "gap": "18px"}))

    return html.Div([
        page_head("Race replay", "Twenty cars running a mix of the optimizer's best plans, with dirty air, "
                                 "overtaking limits and a safety car. Click a driver for the pit-wall view.", right),
        dcc.Store(id="r-data"), dcc.Store(id="r-driver", data="VER"),
        dcc.Interval(id="r-tick", interval=650, disabled=True),
        html.Div([
            html.Aside([
                controls,
                panel("Timing", html.Div(id="r-tower", className="tower"), meta="gap to leader"),
            ], style={"display": "grid", "gap": "20px"}),
            html.Div([
                html.Section([
                    html.Div([
                        html.Button("Replay", id="r-play", className="btn btn-primary btn-sm", n_clicks=0),
                        html.Div(id="r-lapnum", className="lap-counter"),
                        html.Div(id="r-flag"),
                    ], className="replay-bar"),
                    html.Div(dcc.Slider(id="r-lap", min=1, max=57, step=1, value=1, marks=None, updatemode="drag"),
                             style={"marginTop": "18px"}),
                ], className="panel"),
                html.Div(id="r-call"),
                panel("Gaps to the leader", graph("r-gaps", 320), meta="top 10 at the current lap"),
                html.Div([
                    panel("Tyre strategies", graph("r-tyres", 420)),
                    panel("Selected driver", graph("r-laps", 420), meta="lap times · pit stops marked"),
                ], className="grid-2"),
            ], className="grid-main"),
        ], className="replay"),
    ], className="wrap")


@callback(Output("r-data", "data"), Output("r-lap", "max"), Output("r-lap", "value"),
          Input("r-track", "value"), Input("r-sc", "value"), Input("r-reseed", "n_clicks"))
def run_race(track, sc_lap, reseed):
    c = TRACK_DATABASE[track]
    sc = sc_lap if sc_lap and sc_lap < c.race_laps - 5 else (None if not sc_lap else c.race_laps // 2)
    out = simulate_field(ReplayConfig(c.race_laps, c.base_lap_time, c.track_temp, c.track_abrasiveness,
                                      c.pit_loss_time, safety_car_lap=sc, seed=11 + (reseed or 0)))
    data = {"laps": out["laps"].to_dict("records"), "drivers": out["drivers"].to_dict("records"),
            "track": track, "race_laps": c.race_laps}
    return data, c.race_laps, c.race_laps  # open on the full race; Play replays from lap 1


@callback(Output("r-tick", "disabled"), Output("r-play", "children"),
          Output("r-lap", "value", allow_duplicate=True),
          Input("r-play", "n_clicks"), State("r-tick", "disabled"), State("r-lap", "value"), State("r-lap", "max"),
          prevent_initial_call=True)
def toggle(_, disabled, lap, max_lap):
    starting = bool(disabled)
    restart = starting and lap >= max_lap
    return (not disabled), ("Pause" if starting else "Play"), (1 if restart else no_update)


@callback(Output("r-lap", "value", allow_duplicate=True), Output("r-tick", "disabled", allow_duplicate=True),
          Output("r-play", "children", allow_duplicate=True),
          Input("r-tick", "n_intervals"), State("r-lap", "value"), State("r-lap", "max"), prevent_initial_call=True)
def advance(_, lap, max_lap):
    if lap >= max_lap:
        return max_lap, True, "Play"
    return lap + 1, no_update, no_update


@callback(Output("r-driver", "data"), Input({"type": "tower", "code": ALL}, "n_clicks"), prevent_initial_call=True)
def pick(clicks):
    if not ctx.triggered_id or not any(clicks):
        return no_update
    return ctx.triggered_id["code"]


def _fmt_gap(row):
    if row["position"] == 1:
        return "Leader"
    return f"+{row['gap']:.1f}"


@callback(Output("r-tower", "children"), Output("r-lapnum", "children"), Output("r-flag", "children"),
          Output("r-gaps", "figure"), Output("r-tyres", "figure"), Output("r-laps", "figure"), Output("r-call", "children"),
          Input("r-lap", "value"), Input("r-data", "data"), Input("r-driver", "data"))
def render(lap, data, driver):
    if not data:
        return [html.Div(className="skeleton", style={"height": "520px"})], "", "", go.Figure(), go.Figure(), go.Figure(), None
    laps = pd.DataFrame(data["laps"])
    drv = pd.DataFrame(data["drivers"]).set_index("code")
    total = data["race_laps"]
    lap = min(lap or 1, total)
    now = laps[laps.lap == lap].sort_values("position")
    sc = bool(now.sc.iloc[0])

    tower = [html.Div([
        html.Span(str(r.position), className="tower-pos"),
        html.Span(className="tower-team", style={"background": drv.loc[r.code, "color"]}),
        html.Span([r.code, html.Small(drv.loc[r.code, "team"]),
                   html.Span("PIT", className="pit-flag") if r.pitted else None], className="tower-code"),
        html.Span(_fmt_gap(r._asdict()), className="tower-gap"),
        tyre(r.compound),
    ], id={"type": "tower", "code": r.code}, n_clicks=0,
        className=f"tower-row{' sel' if r.code == driver else ''}") for r in now.itertuples()]

    counter = [f"Lap {lap}", html.Small(f" / {total}")]
    flag = html.Span([html.Span(className="dot"), "SAFETY CAR" if sc else ("CHEQUERED" if lap == total else "GREEN")],
                     className=f"flag{' sc' if sc else ''}")

    # gaps chart: top 10 at current lap, history up to now
    hist = laps[laps.lap <= lap]
    top10 = now.code.head(10).tolist()
    seen_team = set()
    gaps = go.Figure()
    for code in top10:
        d = hist[hist.code == code]
        team = drv.loc[code, "team"]
        dash = "dot" if team in seen_team else "solid"
        seen_team.add(team)
        gaps.add_scatter(x=d.lap, y=d.gap, name=code, mode="lines",
                         line=dict(color=drv.loc[code, "color"], width=2.6 if code == driver else 1.5, dash=dash),
                         hovertemplate="%{y:.1f}s<extra>" + code + "</extra>")
    sc_laps = laps[laps.sc].lap.unique()
    if len(sc_laps) and sc_laps.min() <= lap:
        gaps.add_vrect(x0=sc_laps.min() - 0.5, x1=min(sc_laps.max(), lap) + 0.5, fillcolor=WARN, opacity=0.08, line_width=0)
    gaps.update_layout(yaxis=dict(autorange="reversed", title="gap (s)"), xaxis=dict(range=[1, total], title="lap"),
                       legend=dict(font=dict(size=11)), margin=dict(t=36))

    # tyre strategies (full plan, greyed beyond current lap)
    tyres = go.Figure()
    order = now.code.tolist()[::-1]
    for code in order:
        d = laps[laps.code == code].sort_values("lap")
        stint_id = (d.compound != d.compound.shift()).cumsum()
        for _, s in d.groupby(stint_id):
            start, end, comp = s.lap.min(), s.lap.max(), s.compound.iloc[0]
            future = start > lap
            tyres.add_bar(y=[code], x=[end - start + 1], base=[start - 1], orientation="h", showlegend=False,
                          marker=dict(color=tyre_color(comp), opacity=0.22 if future else 0.95, line=dict(width=0)),
                          hovertemplate=f"{code} · {comp.title()} · laps {start}–{end}<extra></extra>")
    tyres.add_vline(x=lap, line=dict(color="#ecebe8", width=1))
    tyres.update_layout(barmode="overlay", bargap=0.35, hovermode="closest", xaxis=dict(range=[0, total], title="lap"),
                        yaxis=dict(tickfont=dict(size=10)))

    # selected driver lap times
    d = laps[(laps.code == driver) & (laps.lap <= lap)]
    lt = go.Figure()
    lt.add_scatter(x=d.lap, y=d.clean_lap, mode="lines", line=dict(color=drv.loc[driver, "color"], width=2),
                   name="clean pace", hovertemplate="%{y:.2f}s<extra>lap %{x}</extra>")
    pits = d[d.pitted]
    if len(pits):
        lt.add_scatter(x=pits.lap, y=pits.clean_lap, mode="markers", name="pit",
                       marker=dict(color=WARN, size=9, symbol="diamond"), hoverinfo="skip")
    lt.update_layout(xaxis=dict(range=[1, total], title="lap"), yaxis_title="lap time (s)", showlegend=False)

    return tower, counter, flag, gaps, tyres, lt, _pit_call(now, drv, driver, data["track"], lap, total)


def _pit_call(now, drv, driver, track, lap, total):
    me = now[now.code == driver].iloc[0]
    name = drv.loc[driver, "name"]
    plan = drv.loc[driver, "actual_stops"]
    next_stop = next((s for s in plan if s >= lap), None)
    if me.position == 1:
        msg = (f"{name} leads by {now.iloc[1].gap:.1f}s on {me.tyre_age}-lap {me.compound.lower()}s. "
               + (f"Planned stop on lap {next_stop}: cover anyone who pits first." if next_stop else "No stops left. Bring it home."))
        return callout(f"P1 · {driver}", msg, "good")
    ahead = now[now.position == me.position - 1].iloc[0]
    c = TRACK_DATABASE[track]
    tm = TireDegradationModel(c.track_temp, c.track_abrasiveness, c.base_lap_time)
    opt = PitStrategyOptimizer(tm, total, pit_loss_time=c.pit_loss_time)
    fit = C.HARD if me.compound != "HARD" else C.MEDIUM
    u = opt.calculate_undercut_advantage(lap, me.tyre_age, C[me.compound], int(ahead.tyre_age), C[ahead.compound],
                                         float(me.interval), new_compound=fit)
    head = f"P{me.position} · {driver} · {me.interval:.1f}s behind {ahead.code}"
    if next_stop is None:
        return callout(head, f"Final stint on {me.tyre_age}-lap {me.compound.lower()}s. Attack on track.", "")
    if u["undercut_success"] and lap < total - 5:
        return callout(head, f"Undercut is on: {ahead.code}'s {ahead.tyre_age}-lap {ahead.compound.lower()}s are "
                             f"{u['time_gained']:.2f}s slower than our out-lap on {fit.value.lower()}s. Box this lap.", "good")
    return callout(head, f"Undercut on {ahead.code} worth {u['time_gained']:.2f}s; we need {me.interval + 0.3:.1f}s. "
                         f"Hold to the planned stop on lap {next_stop}.", "warn")
