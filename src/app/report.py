"""Browser-based HTML reports (plotly) for backtests and optimizations.

Reports are single HTML files written to ``settings.reports_dir`` and opened in
the default browser — no windowed UI. By default plotly.js loads from its CDN
(small files); set ``APP_REPORT_PLOTLYJS=inline`` for fully offline reports.
"""

from __future__ import annotations

import html
import logging
import webbrowser
from datetime import UTC, datetime
from pathlib import Path

import plotly.graph_objects as go  # type: ignore[import-not-found]  # Third-party package lacks type hints.
import polars as pl
from plotly.subplots import make_subplots  # type: ignore[import-not-found]

from .backtest import BacktestResult
from .strategies import Strategy

logger = logging.getLogger(__name__)

_PAGE_STYLE = """
<style>
  body { font-family: system-ui, sans-serif; margin: 2rem auto; max-width: 1200px; color: #1a1a2e; }
  h1 { font-size: 1.5rem; } h2 { font-size: 1.15rem; margin-top: 2rem; }
  table.metrics { border-collapse: collapse; margin: 1rem 0; font-size: 0.9rem; }
  table.metrics th, table.metrics td { border: 1px solid #d0d0e0; padding: 0.35rem 0.7rem; text-align: right; }
  table.metrics th { background: #f0f0f8; text-align: left; }
  .meta { color: #555; font-size: 0.85rem; }
  @media (prefers-color-scheme: dark) {
    body { background: #12121a; color: #e6e6f0; }
    table.metrics th { background: #1e1e2e; }
    table.metrics th, table.metrics td { border-color: #33334a; }
    .meta { color: #aaa; }
  }
</style>
"""

_METRIC_LABELS = {
    "total_return_pct": "Total return %",
    "cagr_pct": "CAGR %",
    "sharpe": "Sharpe",
    "sortino": "Sortino",
    "max_drawdown_pct": "Max drawdown %",
    "exposure_pct": "Exposure %",
    "n_trades": "Trades",
    "win_rate_pct": "Win rate %",
    "profit_factor": "Profit factor",
    "buy_hold_return_pct": "Buy & hold %",
    "final_equity": "Final equity",
}


def _write_page(title: str, body_parts: list[str], out_path: Path, *, open_browser: bool) -> Path:
    """Assemble and write a full HTML page, optionally opening it."""

    out_path.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(tz=UTC).strftime("%Y-%m-%d %H:%M UTC")
    doc = (
        f"<!doctype html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title>{_PAGE_STYLE}</head>"
        f"<body><h1>{html.escape(title)}</h1><p class='meta'>Generated {stamp}</p>"
        + "".join(body_parts)
        + "</body></html>"
    )
    out_path.write_text(doc, encoding="utf-8")
    logger.info("Report written to %s", out_path)
    if open_browser:
        webbrowser.open(out_path.resolve().as_uri())
    return out_path


def _fig_html(fig: go.Figure, *, first: bool, plotlyjs: str) -> str:
    """Render a figure fragment; only the first figure carries plotly.js."""

    include = (True if plotlyjs == "inline" else "cdn") if first else False
    return fig.to_html(full_html=False, include_plotlyjs=include, default_height="450px")


def _metrics_table(metrics: dict[str, float]) -> str:
    rows = "".join(
        f"<tr><th>{html.escape(label)}</th><td>{metrics[key]:,.2f}</td></tr>"
        for key, label in _METRIC_LABELS.items()
        if key in metrics
    )
    return f"<table class='metrics'>{rows}</table>"


def _df_table(df: pl.DataFrame, *, max_rows: int = 25) -> str:
    """Render a polars frame as a compact HTML table."""

    head = "".join(f"<th>{html.escape(c)}</th>" for c in df.columns)
    body = []
    for row in df.head(max_rows).iter_rows():
        cells = "".join(f"<td>{_fmt_cell(v)}</td>" for v in row)
        body.append(f"<tr>{cells}</tr>")
    return f"<table class='metrics'><tr>{head}</tr>{''.join(body)}</table>"


def _fmt_cell(value: object) -> str:
    if isinstance(value, float):
        return f"{value:,.2f}"
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    return html.escape(str(value))


def backtest_report(
    result: BacktestResult,
    *,
    title: str,
    out_path: Path,
    plotlyjs: str = "cdn",
    open_browser: bool = True,
) -> Path:
    """Write the standard single-run report: price+trades, equity, drawdown."""

    frame = result.frame
    fig = make_subplots(
        rows=3,
        cols=1,
        shared_xaxes=True,
        row_heights=[0.5, 0.3, 0.2],
        vertical_spacing=0.04,
        subplot_titles=("Price & trades", "Equity vs buy & hold", "Drawdown"),
    )

    times = frame["time"].to_list()
    fig.add_trace(go.Scatter(x=times, y=frame["close"].to_list(), name="Close", line={"width": 1}), row=1, col=1)
    if not result.trades.is_empty():
        fig.add_trace(
            go.Scatter(
                x=result.trades["entry_time"].to_list(),
                y=result.trades["entry_price"].to_list(),
                mode="markers",
                name="Buy",
                marker={"symbol": "triangle-up", "size": 9, "color": "#2ca02c"},
            ),
            row=1,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=result.trades["exit_time"].to_list(),
                y=result.trades["exit_price"].to_list(),
                mode="markers",
                name="Sell",
                marker={"symbol": "triangle-down", "size": 9, "color": "#d62728"},
            ),
            row=1,
            col=1,
        )

    initial = float(result.metrics.get("final_equity", 0)) / (1 + result.metrics.get("total_return_pct", 0) / 100)
    first_close = float(frame["close"][0])
    buy_hold = [initial * c / first_close for c in frame["close"].to_list()]
    fig.add_trace(go.Scatter(x=times, y=frame["equity"].to_list(), name="Strategy equity"), row=2, col=1)
    fig.add_trace(go.Scatter(x=times, y=buy_hold, name="Buy & hold", line={"dash": "dot"}), row=2, col=1)
    fig.add_trace(
        go.Scatter(
            x=times,
            y=(frame["drawdown"] * 100).to_list(),
            name="Drawdown %",
            fill="tozeroy",
            line={"color": "#d62728", "width": 1},
        ),
        row=3,
        col=1,
    )
    fig.update_layout(height=900, template="plotly_white", legend={"orientation": "h"})

    params = ", ".join(f"{k}={v}" for k, v in result.params.items()) or "defaults"
    body = [
        f"<p class='meta'>Strategy <b>{html.escape(result.strategy)}</b> ({html.escape(params)})</p>",
        _metrics_table(result.metrics),
        _fig_html(fig, first=True, plotlyjs=plotlyjs),
    ]
    if not result.trades.is_empty():
        body.append("<h2>Trades</h2>")
        body.append(_df_table(result.trades, max_rows=50))
    return _write_page(title, body, out_path, open_browser=open_browser)


def optimization_report(
    results: pl.DataFrame,
    strategy: Strategy,
    *,
    metric: str,
    title: str,
    out_path: Path,
    evaluations: pl.DataFrame | None = None,
    plotlyjs: str = "cdn",
    open_browser: bool = True,
) -> Path:
    """Write the optimization report: top table, parameter landscape, cross-set check."""

    body: list[str] = [f"<h2>Top results by {html.escape(metric)}</h2>", _df_table(results)]
    param_keys = [k for k in strategy.space if k in results.columns]
    first = True

    numeric = [k for k in param_keys if results[k].dtype.is_numeric()]
    if len(numeric) >= 2:
        x_key, y_key = numeric[0], numeric[1]
        pivot = (
            results.group_by(x_key, y_key)
            .agg(pl.col(metric).mean())
            .pivot(on=x_key, index=y_key, values=metric)
            .sort(y_key)
        )
        x_vals = sorted(results[x_key].unique().to_list())
        heat = go.Figure(
            go.Heatmap(
                x=[str(v) for v in x_vals],
                y=[str(v) for v in pivot[y_key].to_list()],
                z=[[pivot.row(i, named=True).get(str(x)) for x in x_vals] for i in range(pivot.height)],
                colorscale="RdYlGn",
                colorbar={"title": metric},
            )
        )
        heat.update_layout(
            title=f"{metric} landscape (mean over other params)",
            xaxis_title=x_key,
            yaxis_title=y_key,
            template="plotly_white",
        )
        body.append(f"<h2>Parameter landscape: {html.escape(x_key)} &times; {html.escape(y_key)}</h2>")
        body.append(_fig_html(heat, first=first, plotlyjs=plotlyjs))
        first = False

    for key in numeric:
        scat = go.Figure(
            go.Scatter(x=results[key].to_list(), y=results[metric].to_list(), mode="markers", marker={"size": 6})
        )
        scat.update_layout(
            title=f"{metric} vs {key}", xaxis_title=key, yaxis_title=metric, template="plotly_white", height=350
        )
        body.append(_fig_html(scat, first=first, plotlyjs=plotlyjs))
        first = False

    if evaluations is not None and not evaluations.is_empty():
        body.append("<h2>Robustness: top parameters across datasets</h2>")
        body.append(_df_table(evaluations.select([c for c in evaluations.columns if c != "kind"]), max_rows=60))
        bars = go.Figure()
        for dataset_name in evaluations["dataset"].unique(maintain_order=True).to_list():
            subset = evaluations.filter(pl.col("dataset") == dataset_name)
            labels = [f"#{r}" for r in subset["rank"].to_list()]
            bars.add_trace(go.Bar(x=labels, y=subset[metric].to_list(), name=dataset_name))
        bars.update_layout(
            title=f"{metric} per dataset for top parameter sets",
            xaxis_title="in-sample rank",
            yaxis_title=metric,
            barmode="group",
            template="plotly_white",
        )
        body.append(_fig_html(bars, first=first, plotlyjs=plotlyjs))

    return _write_page(title, body, out_path, open_browser=open_browser)
