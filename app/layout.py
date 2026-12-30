"""Layout assembly — brand frame, tab navigation, filter bar, content."""

import json
import logging

from dash import Input, Output, callback, dcc, html

from app import calculations, data, lailara_frame, retailer_labels
from app.app import app
from app.filters import (
    DEFAULT_FILTER_STATE,
    build_filter_bar,
    parse_state,
    register_filter_callbacks,
)
from app.views import exceptions, rollup, trend

logger = logging.getLogger(__name__)

TAB_LABELS = ["Exception Report", "Summary Rollup", "Trend"]
TAB_IDS = ["exceptions", "rollup", "trend"]


def _build_tabs():
    return dcc.Tabs(
        id="main-tabs",
        value="exceptions",
        children=[
            dcc.Tab(
                label=label,
                value=value,
                className="custom-tab",
                selected_className="custom-tab--selected",
            )
            for label, value in zip(TAB_LABELS, TAB_IDS)
        ],
        className="custom-tabs",
    )


def _build_content_area(latest_week=None):
    """Pre-rendered tab panels; a callback toggles display so data
    callbacks always find their targets. latest_week anchors the
    exception-view tooltip copy to the real data date."""
    return html.Div(
        [
            html.Div(exceptions.layout(latest_week), id="tab-panel-exceptions", style={"display": "block"}),
            html.Div(rollup.layout(), id="tab-panel-rollup", style={"display": "none"}),
            html.Div(trend.layout(), id="tab-panel-trend", style={"display": "none"}),
        ]
    )


# Calendar-year 2025 retail scan revenue (canon revenue.retail_scan.cy2025 =
# 32,323,139.62; the canon's trailing_12m is the same window). Not the 52-week
# ttm_through_2025_12_27 ($33.2M). Used for the run-rate share in the
# why-this-makes-money panel.
ANNUAL_SALES_BASIS = 32_323_140

# Rendered above the hero rather than passed to lailara_frame.wrap's
# `disclosure` slot, which puts it in the footer. Every number on this
# page is synthetic; a reader should learn that before reading them, not
# after scrolling past the whole tool.
SYNTHETIC_DATA_DISCLOSURE = (
    "Built on Cinderhaven Provisions, a synthetic specialty food brand "
    "doing ~$32.3M/yr at retail ($99M scanned over three years; 50 SKUs, "
    "6 retailers, 640 doors). The company is invented; the void-detection "
    "logic, the comparable-store dollarization, and the math are real. "
    "Void counts are counted from the scan data. The dollar opportunity is "
    "estimated from comparable stores."
)


# Caveats shown in the hero, beside the headline dollars and the cluster.
RETAIL_BASIS_NOTE = (
    "These dollars are retail scan sales: what shoppers would have paid at "
    "the register. The brand's own revenue on those units is the smaller "
    "wholesale amount."
)
# Shown beside the hero cluster, the Cluster detected callout and the
# Excel cluster hint; defined with the cluster constants in calculations.
SEEDED_CLUSTER_NOTE = calculations.SEEDED_CLUSTER_NOTE


def _build_disclosure_eyebrow():
    return html.P(
        [
            html.Span("Synthetic data", className="hero-eyebrow-flag"),
            SYNTHETIC_DATA_DISCLOSURE,
        ],
        className="hero-eyebrow",
    )


def _fmt_date(d):
    return f"{d:%B} {d.day}, {d.year}"


def build_hero(voids, as_of=None, period_label=None, pairs_checked=None):
    """Executive hero: as-of-aware, two numbers (lost so far + run
    rate), one action. Built from the unfiltered void list so it always
    describes the whole brand. Returns None when there is no data.

    period_label names the reporting window the dollar total covers. The
    counts beside it are a snapshot at the as-of week, so the subhead has
    to say which number is scoped to what — without it the sentence reads
    as though all three share one window.
    """
    if voids is None or voids.empty:
        return None
    total = voids["void_dollars"].sum()
    count = len(voids)
    stores = voids["store_id"].nunique()
    run_rate = calculations.annualized_run_rate(voids)
    as_of_str = _fmt_date(as_of) if as_of is not None else "the latest week"
    scope = f"lost in {period_label}" if period_label else "lost so far"

    children = [
        html.H1(
            [
                html.Span(f"${total:,.0f}", className="hero-number"),
                " in lost retail scan sales, from stores that already "
                "approved your product.",
            ],
            className="hero-headline",
        ),
        html.P(
            f"As of {as_of_str}, {count:,} item-store voids across "
            f"{stores:,} stores: ${total:,.0f} {scope}, "
            f"${run_rate:,.0f}/yr if nothing changes.",
            className="hero-subhead",
        ),
        html.P(RETAIL_BASIS_NOTE, className="hero-subhead"),
        html.P(
            base_line(count, pairs_checked, run_rate), className="hero-subhead",
        ),
    ]

    clustered = voids[voids["cluster_id"].notna()]
    if not clustered.empty:
        top_id = (
            clustered.groupby("cluster_id", observed=True)["void_dollars"]
            .sum()
            .idxmax()
        )
        top = clustered[clustered["cluster_id"] == top_id]
        chain = retailer_labels.label_lower(top["chain_name"].iloc[0])
        region = top["region"].iloc[0]
        children.append(
            html.P(
                [
                    "The largest single pattern is ",
                    html.Strong(
                        f"{len(top)} never-scanned voids in "
                        f"the {chain}'s {region} region "
                        f"(${top['void_dollars'].sum():,.0f})"
                    ),
                    ". The data shows where these voids sit, not why. "
                    "Ask the broker for that region to check whether the "
                    "item was set to planogram and set up at all "
                    f"{top['store_id'].nunique()} stores. One call covers "
                    f"the pattern. {SEEDED_CLUSTER_NOTE}",
                ],
                className="hero-action",
            )
        )
    return children


def base_line(count, pairs_checked, run_rate):
    """The denominators: voids over authorized pairs checked, and the
    run-rate over annual retail scan sales."""
    lead = ""
    if pairs_checked:
        lead = (
            f"The scan checked {pairs_checked:,} authorized item-store pairs; "
            f"the {count:,} voids are {count / pairs_checked:.1%} of them. "
        )
    return (
        f"{lead}The annual run-rate is {run_rate / ANNUAL_SALES_BASIS:.1%} of "
        f"the brand's ${ANNUAL_SALES_BASIS / 1e6:.1f}M in annual retail scan sales."
    )


def _build_why_panel():
    return html.Details(
        [
            html.Summary(
                "Why this list makes money",
                className="narrative-toggle",
            ),
            html.Div(
                [
                    html.P(
                        "A void is the cleanest line on your P&L, because "
                        "the hard part is already done.",
                        className="narrative-body",
                    ),
                    html.P(id="why-opportunity-line", className="narrative-body"),
                    html.P(id="why-run-rate-line", className="narrative-body"),
                ],
                className="narrative-content",
            ),
        ],
        className="narrative-details",
    )


_GLOSSARY = [
    (
        "Void",
        "A store authorized to carry an item where it isn't scanning: "
        "zero sales for a set number of consecutive weeks. Not the same "
        "as a slow mover: a store selling one unit a month isn't a "
        "void; a store selling nothing while authorized is.",
    ),
    (
        "Never-scanned void",
        "Authorized, but never scanned even once. The data does not say "
        "why. Check first whether the item was set on the shelf and set "
        "up in the store's system. Ten or more in one retailer and region "
        "are flagged as a cluster, because one call can check them all.",
    ),
    (
        "Went-dark void",
        "Was scanning, then stopped. The data does not say why. Check "
        "stock on hand, shelf facings, the shelf tag and whether the "
        "item is still active at the store.",
    ),
    (
        "Dollarized opportunity",
        "What each void is costing you: the median weekly sales of "
        "comparable scanning stores (same size tier and region) "
        "multiplied by the number of weeks the store has been void. In "
        "plain terms: \"stores like this one that are selling move "
        "this much, so this void is costing you that much.\"",
    ),
    (
        "Why median, not average",
        "A few unusually high-volume stores would inflate the average "
        "and overstate the opportunity. The median keeps the figure "
        "conservative and defensible, so it holds up when your broker "
        "checks it.",
    ),
    (
        "Void threshold",
        "The number of consecutive zero-scan weeks that separates a "
        "real void from a temporary blip. Adjustable: stricter finds "
        "only long-dead stores, looser catches problems earlier.",
    ),
    (
        "Priority rank",
        "Voids are ordered by dollar opportunity times fixability, so "
        "the top of the list is where the most money is likely to come "
        "back soonest. Fixability is a judgment weight, so this order "
        "is partly judgment too.",
    ),
    (
        "Fixability",
        "A weight for how likely a single broker visit resolves the void. "
        "Never-scanned is 90%, raised to 95% inside a cluster. "
        "Went-dark is 70% up to 12 weeks and 50% after that. These "
        "weights are judgment, not measured rates.",
    ),
]


def _build_glossary_panel():
    entries = []
    for term, definition in _GLOSSARY:
        entries.append(html.Dt(term, className="glossary-term"))
        entries.append(html.Dd(definition, className="glossary-def"))
    return html.Details(
        [
            html.Summary(
                "What a void is",
                className="narrative-toggle",
            ),
            html.Div(html.Dl(entries), className="narrative-content"),
        ],
        className="narrative-details",
    )


def register_layout():
    """Set app.layout and register all callbacks."""
    stores = data.get_stores() if data.data_available() else None
    if stores is not None and not stores.empty:
        # Shown as display labels, sorted by label so the real names'
        # order does not leak; the value stays chain_name for filtering.
        retailer_options = sorted(
            (
                {"label": retailer_labels.label(name), "value": name}
                for name in stores["chain_name"].dropna().unique()
            ),
            key=lambda opt: opt["label"],
        )
        region_options = sorted(stores["region"].dropna().unique())
    else:
        retailer_options = []
        region_options = []

    week_bounds = data.week_range()
    latest_week = week_bounds[1] if week_bounds else None

    inner_layout = html.Div(
        [
            dcc.Store(
                id="filter-state", storage_type="session",
                data=json.dumps(DEFAULT_FILTER_STATE),
            ),
            html.Div(
                [
                    _build_disclosure_eyebrow(),
                    html.Div(id="hero-summary", className="hero"),
                    _build_tabs(),
                    build_filter_bar(
                        retailer_options, region_options, week_bounds
                    ),
                    _build_content_area(latest_week),
                ],
                className="lailara-container",
            ),
            _build_why_panel(),
            _build_glossary_panel(),
        ]
    )

    app.layout = lailara_frame.wrap(
        inner_layout,
        tool_name="Void Finder",
        footer_note="Void detection and dollarization for CPG brands: where are we authorized but not selling?",
        no_container=True,
    )

    register_filter_callbacks()
    exceptions.register_callbacks()
    rollup.register_callbacks()
    trend.register_callbacks()

    from app.export import register_export_callback

    register_export_callback()

    @callback(
        Output("hero-summary", "children"),
        Output("why-opportunity-line", "children"),
        Output("why-run-rate-line", "children"),
        Input("filter-state", "data"),
    )
    def _populate_hero(filter_json):
        # Whole-brand statement: honors the analytical dials (void
        # window, slow-mover floor) and the reporting period, but ignores
        # retailer/region/type display filters — the hero always
        # describes the full picture.
        state = parse_state(filter_json)
        # The hero's "lost so far" dollars follow the selected period so
        # they always agree with the Exception Report KPI. Counts and the
        # run-rate are snapshots at the period end (the latest week for
        # every preset; a Custom range can end earlier). Run-rate is a
        # forward projection off weekly velocity, untouched by the window.
        window = data.period_window(
            state["period"], state.get("custom_start"), state.get("custom_end"),
        )
        as_of = data.window_as_of(window)
        voids = data.get_voids(state["void_weeks_n"], state["slow_mover_min"], as_of)
        if window:
            voids = calculations.apply_period(voids, window["period_weeks"])
        # The why-panel's recoverable figure is the same period-scoped
        # total the hero headline and the "Lost so far" KPI show.
        total = float(voids["void_dollars"].sum()) if not voids.empty else 0.0
        return (
            build_hero(
                voids, as_of or data.as_of_week(), window["label"] if window else None,
                data.pairs_checked(as_of),
            ),
            why_opportunity_line(total),
            why_run_rate_line(voids),
        )

    @callback(
        Output("tab-panel-exceptions", "style"),
        Output("tab-panel-rollup", "style"),
        Output("tab-panel-trend", "style"),
        Input("main-tabs", "value"),
    )
    def _toggle_tab_visibility(tab_value):
        return tab_visibility(tab_value)


def tab_visibility(tab_value):
    """Which tab panel is visible. Module-level so the regression test
    can pin the wiring — this callback silently fell out of
    register_layout once before (dead code after a return)."""
    show = {"display": "block"}
    hide = {"display": "none"}
    return (
        show if tab_value == "exceptions" else hide,
        show if tab_value == "rollup" else hide,
        show if tab_value == "trend" else hide,
    )


def why_opportunity_line(total):
    """Opening paragraph of the why panel. The recoverable figure tracks
    the period-scoped "Lost so far" total, so the narrative can't drift
    from the KPI when the period changes.

    The only dollar figure here is that total. An earlier version claimed
    the total was "worth" 20–33x itself in new top-line revenue, which
    came from dividing revenue by a net-margin ratio. Cinderhaven has no
    canonical contribution-margin figure to derive a defensible multiple
    from, so the line states what is measured and stops.
    """
    lead = (
        "A deduction you have to dispute. A slow seller you have to fix "
        "with price, placement, or promotion. A void you just have to put "
        "back on the shelf: you already won the authorization and paid "
        "the slotting."
    )
    if not total or total <= 0:
        return lead
    figure = f"${total / 1000:,.0f}K"
    return (
        f"{lead} That makes recovering {figure} of fully-authorized, "
        "unsold distribution the cheapest line on the list: no new "
        "listing, no new slotting, no new trade spend, just getting the "
        "item back on a shelf that is already yours."
    )


def why_run_rate_line(voids):
    """Closing paragraph of the why panel, with the run-rate and its
    share of the annual-sales basis filled in."""
    base = (
        "And voids compound silently. Every week an authorized item "
        "isn't scanning is revenue that never comes back: there's no "
        "dispute window, no make-good. The only variable is how long "
        "before someone notices."
    )
    if voids is None or voids.empty:
        return base
    run_rate = calculations.annualized_run_rate(voids)
    share = run_rate / ANNUAL_SALES_BASIS
    return (
        f"{base} At the current pace these voids bleed about "
        f"${run_rate:,.0f} a year, {share:.1%} of the brand's annual "
        "retail scan sales, from distribution it already owns, and the first time "
        "most brands measure this, the number is bigger than they expect."
    )
