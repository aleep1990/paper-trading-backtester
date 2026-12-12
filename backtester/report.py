"""Human-readable report formatting and CSV exports."""

from __future__ import annotations

import csv
from pathlib import Path

from .engine import BacktestResult


def format_report(result: BacktestResult, strategy_name: str, tick_count: int) -> str:
    """Render the headline metrics as a plain-text table."""
    config = result.config
    lines = [
        f"Strategy        : {strategy_name}",
        f"Ticks replayed  : {tick_count}",
        f"Starting cash   : {config.bankroll:,.2f}",
        f"Final equity    : {result.final_equity:,.2f}",
        f"Net PnL         : {result.net_pnl:+,.2f}",
        f"ROI             : {result.roi_pct:+.2f}%",
        f"Trades          : {len(result.trades)}",
        f"Win rate        : {result.win_rate_pct:.1f}%",
        f"Max drawdown    : {result.max_drawdown_pct:.2f}%",
        f"Sharpe-like     : {result.sharpe_like:.3f} (per-tick, not annualised)",
    ]
    return "\n".join(lines)


def write_trades_csv(result: BacktestResult, path: str | Path) -> None:
    """Export the completed trade log to CSV."""
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "entry_timestamp",
                "exit_timestamp",
                "entry_price",
                "exit_price",
                "quantity",
                "entry_cost",
                "exit_proceeds",
                "pnl",
                "return_pct",
                "exit_reason",
            ]
        )
        for trade in result.trades:
            writer.writerow(
                [
                    f"{trade.entry_timestamp:.0f}",
                    f"{trade.exit_timestamp:.0f}",
                    f"{trade.entry_price:.10g}",
                    f"{trade.exit_price:.10g}",
                    f"{trade.quantity:.10g}",
                    f"{trade.entry_cost:.6f}",
                    f"{trade.exit_proceeds:.6f}",
                    f"{trade.pnl:.6f}",
                    f"{trade.return_pct:.4f}",
                    trade.exit_reason,
                ]
            )


def write_equity_csv(result: BacktestResult, path: str | Path) -> None:
    """Export the mark-to-market equity curve to CSV."""
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["timestamp", "equity", "cash", "position_value"])
        for point in result.equity_curve:
            writer.writerow(
                [
                    f"{point.timestamp:.0f}",
                    f"{point.equity:.6f}",
                    f"{point.cash:.6f}",
                    f"{point.position_value:.6f}",
                ]
            )
