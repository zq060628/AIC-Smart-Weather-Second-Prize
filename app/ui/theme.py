COLORS = {
    "bg": "#06101d",
    "bg_alt": "#091827",
    "surface": "#0d2031",
    "surface_alt": "#10283b",
    "border": "#1d3a50",
    "primary": "#22d3ee",
    "secondary": "#60a5fa",
    "success": "#2dd4bf",
    "warning": "#fbbf24",
    "high": "#fb923c",
    "critical": "#f43f5e",
    "text": "#edf7ff",
    "muted": "#8ca7bb",
    "grid": "rgba(111, 148, 171, .16)",
}

ROUTE_COLORS = {
    "direct": "#a78bfa",
    "shortest": "#94a3b8",
    "weather": "#2dd4bf",
    "robust": "#38bdf8",
    "budget": "#f0c57d",
}

MODE_STYLE = {
    "DEMO_SYNTHETIC": ("模拟演示", "synthetic"),
    "REAL_HISTORICAL": ("历史回放", "real"),
    "LIVE_FORECAST": ("实时预报", "live"),
    "LOCALIZED_EXPERIMENTAL": ("局地气象实验", "experimental"),
}


def plotly_layout(title=None, height=400, **kwargs):
    layout = dict(
        title=dict(text=title or "", x=.01, xanchor="left", font=dict(size=16, color=COLORS["text"])),
        height=height,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, Segoe UI, sans-serif", color=COLORS["muted"], size=12),
        margin=dict(l=42, r=22, t=48 if title else 20, b=40),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1,
                    bgcolor="rgba(0,0,0,0)"),
        hoverlabel=dict(bgcolor=COLORS["surface_alt"], bordercolor=COLORS["border"],
                        font=dict(color=COLORS["text"])),
        xaxis=dict(gridcolor=COLORS["grid"], zerolinecolor=COLORS["grid"]),
        yaxis=dict(gridcolor=COLORS["grid"], zerolinecolor=COLORS["grid"]),
    )
    layout.update(kwargs)
    return layout

