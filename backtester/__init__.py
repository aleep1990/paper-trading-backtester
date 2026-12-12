"""Paper-trading backtester for recorded price-tick series.

The package replays ticks in order, lets a pluggable strategy decide on
past data only, executes every decision at the following tick, and reports
net profit/loss after slippage and fees.  It uses only the Python standard
library and never touches a network, an account, or real funds.
"""

from .data import Tick, load_ticks
from .engine import BacktestConfig, BacktestResult, Trade, run_backtest
from .strategies import MeanReversionDip, MomentumBreakout, Signal, Strategy

__all__ = [
    "BacktestConfig",
    "BacktestResult",
    "MeanReversionDip",
    "MomentumBreakout",
    "Signal",
    "Strategy",
    "Tick",
    "Trade",
    "load_ticks",
    "run_backtest",
]

__version__ = "1.0.0"
