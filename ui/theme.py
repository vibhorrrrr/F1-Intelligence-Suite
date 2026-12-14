"""Shared Plotly styling so every chart matches the design system."""

import plotly.graph_objects as go
import plotly.io as pio

from engine.tire_model import COMPOUND_COLORS, TireCompound

TEXT, TEXT_2, TEXT_3 = "#ecebe8", "#a3a29d", "#6d6c68"
LINE, LINE_SOFT, SURFACE_2 = "#26262a", "#1d1d20", "#1c1c1f"
ACCENT, GOOD, WARN = "#e8402f", "#4fbf85", "#e9b949"
MONO = "Geist Mono, ui-monospace, monospace"
SANS = "Geist, ui-sans-serif, system-ui, sans-serif"

TYRE = {c.value: col for c, col in COMPOUND_COLORS.items()}
# Neutral series ramp for "rank" encodings (best plan gets the accent)
RANK = [ACCENT, "#ecebe8", "#9a9994", "#6d6c68", "#4a4a47", "#3a3a38"]

pio.templates["suite"] = go.layout.Template(
    layout=dict(
        font=dict(family=SANS, color=TEXT_2, size=12),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        colorway=RANK,
        margin=dict(l=8, r=8, t=8, b=8),
        hovermode="x unified",
        hoverlabel=dict(bgcolor=SURFACE_2, bordercolor=LINE, font=dict(family=MONO, color=TEXT, size=12)),
        legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0, font=dict(size=12, color=TEXT_2),
                    bgcolor="rgba(0,0,0,0)"),
        xaxis=dict(gridcolor=LINE_SOFT, zeroline=False, linecolor=LINE, ticks="", automargin=True,
                   tickfont=dict(family=MONO, size=11, color=TEXT_3), title=dict(font=dict(size=12, color=TEXT_3))),
        yaxis=dict(gridcolor=LINE_SOFT, zeroline=False, linecolor=LINE, ticks="", automargin=True,
                   tickfont=dict(family=MONO, size=11, color=TEXT_3), title=dict(font=dict(size=12, color=TEXT_3))),
    )
)
pio.templates.default = "suite"

GRAPH_CONFIG = {"displayModeBar": False, "responsive": True}


def tyre_color(compound) -> str:
    if isinstance(compound, TireCompound):
        compound = compound.value
    return TYRE.get(compound, TEXT_2)


def fmt_race_time(seconds: float) -> str:
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:06.3f}" if h else f"{int(m)}:{s:06.3f}"
