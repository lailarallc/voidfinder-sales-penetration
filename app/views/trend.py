"""Void count over time — is the problem growing, stable, or fixed?"""

from dash import Input, Output, callback, dcc, html

from app import charts, data
from app.filters import parse_state


def takeaway(trend_df) -> str:
    """One-line reading of the trend, with the numbers filled in.
    Rising, falling, and flat lines mean different things to an exec —
    say which one this is."""
    if trend_df is None or trend_df.empty:
        return ""
    first = int(trend_df["void_count"].iloc[0])
    last = int(trend_df["void_count"].iloc[-1])
    weeks = len(trend_df)
    if last > first:
        return (
            f"Open voids climbed from {first} to {last} over {weeks} weeks "
            f"as went-dark stores accumulated. A rising line means store "
            f"execution is decaying faster than it's being fixed."
        )
    if last < first:
        return (
            f"Open voids fell from {first} to {last} over {weeks} weeks: "
            f"fixes are outpacing new failures."
        )
    return (
        f"Open voids held at {last} across {weeks} weeks: the gap is "
        f"structural, not seasonal, and it will not close on its own."
    )


def insight_line(label) -> str:
    """Lead-in copy for the trend, naming the selected window so the
    chart and the Period selector always agree."""
    window = label or "the selected window"
    return (
        f"Open voids over {window}, at the current threshold. The shape "
        "is the story: a step up that never comes back down marks the "
        "start of a structural gap."
    )


def reconciliation_note(state) -> str:
    """Whether the latest trend point can be read against the Exception
    Report count. void_trend is computed from the whole void universe —
    the retailer, region, and void-type dropdowns slice the exception
    list for display and never reach it — so the two only line up when
    no display filter is on. Saying otherwise sent a rep hunting for a
    discrepancy that is the tool's own doing."""
    if state["retailers"] or state["regions"] or state["void_types"]:
        return (
            "This chart is brand-wide: the retailer, region, and void-type "
            "filters slice the Exception Report, not the trend, so the "
            "latest point sits above the filtered count."
        )
    return "The latest point matches the Exception Report count."


def layout():
    return html.Div(
        [
            html.P(id="trend-insight", className="insight-line"),
            dcc.Graph(id="trend-chart", config={"displayModeBar": False}),
            html.P(id="trend-takeaway", className="chart-footnote"),
        ]
    )


def register_callbacks():
    @callback(
        Output("trend-chart", "figure"),
        Output("trend-takeaway", "children"),
        Output("trend-insight", "children"),
        Input("filter-state", "data"),
    )
    def _populate(filter_json):
        state = parse_state(filter_json)
        window = data.period_window(
            state["period"], state.get("custom_start"), state.get("custom_end"),
        )
        trend_weeks = window["period_weeks"] if window else 26
        label = window["label"] if window else ""
        trend = data.get_trend(
            state["void_weeks_n"], state["slow_mover_min"],
            trend_weeks=trend_weeks,
        )
        caption = takeaway(trend)
        if caption:
            caption += " " + reconciliation_note(state)
        return (
            charts.trend_line(trend, "Open voids by week"),
            caption,
            insight_line(label),
        )
