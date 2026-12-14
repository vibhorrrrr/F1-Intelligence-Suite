"""Small, reusable layout pieces."""

from dash import dcc, html

from ui.theme import GRAPH_CONFIG, tyre_color


def panel(title, children, meta=None, className=""):
    head = html.Div([html.H3(title), html.Span(meta) if meta else None], className="panel-title")
    return html.Section([head, *children] if isinstance(children, list) else [head, children],
                        className=f"panel {className}".strip())


def graph(id_=None, height=320, figure=None):
    kw = {"id": id_} if id_ else {}
    return dcc.Graph(**kw, figure=figure or {}, config=GRAPH_CONFIG, style={"height": f"{height}px"})


def loading(child):
    return dcc.Loading(child, type="dot", color="#6d6c68", delay_show=250)


def kpi(label, value, sub=None, accent=False):
    return html.Div([
        html.Div(label, className="kpi-label"),
        html.Div(value, className=f"kpi-value{' accent' if accent else ''}"),
        html.Div(sub, className="kpi-sub") if sub else None,
    ], className="kpi")


def tyre(compound: str):
    return html.Span(compound[0], className=f"tyre {compound}", title=compound.title())


def stint_bar(compounds, lengths):
    total = sum(lengths)
    return html.Div([
        html.Span(style={"width": f"{100 * n / total:.2f}%", "background": tyre_color(c)},
                  title=f"{c.value.title()} · {n} laps")
        for c, n in zip(compounds, lengths)
    ], className="stint-bar")


def slider(id_, label, lo, hi, step, value, unit="", marks=None):
    return html.Div([
        html.Div([html.Span(label), html.Span(id=f"{id_}-out", className="num", children=f"{value}{unit}")],
                 className="field-label"),
        dcc.Slider(id=id_, min=lo, max=hi, step=step, value=value,
                   marks=marks or {lo: f"{lo}{unit}", hi: f"{hi}{unit}"}, updatemode="drag",
                   tooltip=None),
    ], className="field")


def callout(title, body, tone=""):
    return html.Div([html.Div(className="callout-bar"), html.Div([html.H4(title), html.P(body)])],
                    className=f"callout {tone}".strip())


def page_head(title, sub, right=None):
    return html.Header([html.Div([html.H1(title), html.P(sub)]), right], className="page-head reveal")
