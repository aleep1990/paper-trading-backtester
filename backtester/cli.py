"""Command-line interface: ``python -m backtester --help``."""

from __future__ import annotations

import argparse
import sys

from .data import load_ticks
from .engine import BacktestConfig, run_backtest
from .report import format_report, write_equity_csv, write_trades_csv
from .strategies import MeanReversionDip, MomentumBreakout


def _optional_pct(raw: str) -> float | None:
    """Parse a percentage flag where ``none`` disables the rule."""
    if raw.strip().lower() in {"none", "off", ""}:
        return None
    return float(raw)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="backtester",
        description=(
            "Replay a CSV of price ticks through a paper-trading strategy "
            "and report net PnL after slippage and fees."
        ),
    )
    parser.add_argument("--data", required=True, help="CSV file with timestamp,price[,volume]")
    parser.add_argument(
        "--strategy",
        choices=["momentum", "mean-reversion"],
        default="momentum",
        help="strategy to run (default: momentum)",
    )
    parser.add_argument("--bankroll", type=float, default=1_000.0, help="starting cash")
    parser.add_argument(
        "--position-pct", type=float, default=25.0,
        help="percent of available cash allocated per trade",
    )
    parser.add_argument("--slippage-bps", type=float, default=50.0, help="slippage per side (bps)")
    parser.add_argument("--fee-bps", type=float, default=25.0, help="fee per side (bps)")
    parser.add_argument(
        "--take-profit-pct", type=_optional_pct, default=20.0,
        help="take-profit percent above entry, or 'none'",
    )
    parser.add_argument(
        "--stop-loss-pct", type=_optional_pct, default=10.0,
        help="stop-loss percent below entry, or 'none'",
    )
    parser.add_argument(
        "--trailing-stop-pct", type=_optional_pct, default=8.0,
        help="trailing-stop percent below the peak since entry, or 'none'",
    )
    parser.add_argument("--lookback", type=int, default=20, help="strategy lookback window (ticks)")
    parser.add_argument(
        "--breakout-pct", type=float, default=5.0,
        help="momentum: required rise over the lookback window (percent)",
    )
    parser.add_argument(
        "--dip-pct", type=float, default=5.0,
        help="mean-reversion: required dip below the moving average (percent)",
    )
    parser.add_argument("--trades-out", help="optional path to write the trade log CSV")
    parser.add_argument("--equity-out", help="optional path to write the equity curve CSV")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        ticks = load_ticks(args.data)
        if args.strategy == "momentum":
            strategy = MomentumBreakout(lookback=args.lookback, breakout_pct=args.breakout_pct)
        else:
            strategy = MeanReversionDip(lookback=args.lookback, dip_pct=args.dip_pct)
        config = BacktestConfig(
            bankroll=args.bankroll,
            position_pct=args.position_pct,
            slippage_bps=args.slippage_bps,
            fee_bps=args.fee_bps,
            take_profit_pct=args.take_profit_pct,
            stop_loss_pct=args.stop_loss_pct,
            trailing_stop_pct=args.trailing_stop_pct,
        )
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    result = run_backtest(ticks, strategy, config)
    print(format_report(result, strategy.name, len(ticks)))
    if args.trades_out:
        write_trades_csv(result, args.trades_out)
        print(f"Trade log written to {args.trades_out}")
    if args.equity_out:
        write_equity_csv(result, args.equity_out)
        print(f"Equity curve written to {args.equity_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
