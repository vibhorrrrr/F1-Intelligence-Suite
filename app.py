"""
F1 Intelligence Suite — single Dash app.

    python app.py              # http://localhost:8050
    gunicorn app:server        # production
"""

import os

from dash import Dash, Input, Output, dcc, html

import ui.theme  # noqa: F401  (registers the Plotly template)
from ui.pages import home, race, strategy, tyres

REPO = "https://github.com/vibhorrrrr/F1-Intelligence-Suite"

app = Dash(
    __name__,
    title="F1 Intelligence Suite — race strategy lab",
    update_title=None,
    suppress_callback_exceptions=True,
    meta_tags=[
        {"name": "viewport", "content": "width=device-width, initial-scale=1"},
        {"name": "description", "content": "Formula 1 race strategy lab: tyre model, exhaustive pit-stop search and "
                                           "Monte Carlo race simulation."},
        {"name": "theme-color", "content": "#0c0c0d"},
        {"property": "og:title", "content": "F1 Intelligence Suite"},
        {"property": "og:description", "content": "Pit calls, worked out before the lights go out."},
    ],
)
app._favicon = "favicon.svg"
server = app.server

PAGES = {
    "/": ("Overview", home.layout),
    "/strategy": ("Strategy lab", strategy.layout),
    "/tyres": ("Tyre lab", tyres.layout),
    "/race": ("Race replay", race.layout),
}

BRAND_MARK = html.Img(src="/assets/favicon.svg", alt="", className="brand-mark")


def nav(path):
    return html.Nav(html.Div([
        dcc.Link([BRAND_MARK, "F1 Intelligence", html.Small("suite")], href="/", className="brand"),
        html.Div([dcc.Link(label, href=href, className=f"nav-link{' active' if href == path else ''}")
                  for href, (label, _) in PAGES.items()], className="nav-links"),
        html.A("GitHub ↗", href=REPO, target="_blank", rel="noopener", className="nav-gh"),
    ], className="wrap nav-inner"), className="nav", **{"aria-label": "Main"})


FOOTER = html.Footer(html.Div([
    html.Span("F1 Intelligence Suite · open source under MIT. Not affiliated with Formula 1."),
    html.Span([html.A("Source", href=REPO, target="_blank", rel="noopener"), "  ·  ",
               html.A("Architecture", href=f"{REPO}/blob/main/docs/architecture.md", target="_blank", rel="noopener")]),
], className="wrap footer-inner"), className="footer")


def not_found():
    return html.Div([html.H1("404"), html.P("That page isn't on the calendar.", style={"color": "var(--text-2)"}),
                     dcc.Link("Back to the overview", href="/", className="btn btn-quiet btn-sm",
                              style={"justifySelf": "center"})], className="notfound wrap")


app.layout = html.Div([
    html.A("Skip to content", href="#main", className="skip-link"),
    dcc.Location(id="url"),
    html.Div(id="nav"),
    html.Main(id="main"),
    FOOTER,
])


@app.callback(Output("nav", "children"), Output("main", "children"), Input("url", "pathname"))
def route(path):
    path = (path or "/").rstrip("/") or "/"
    page = PAGES.get(path)
    return nav(path), (page[1]() if page else not_found())


if __name__ == "__main__":
    app.run(debug=os.environ.get("DASH_DEBUG") == "1", host=os.environ.get("HOST", "127.0.0.1"),
            port=int(os.environ.get("PORT", 8050)))
