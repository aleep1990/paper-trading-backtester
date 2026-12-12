"""Replay engine: next-tick execution, slippage, fees, risk exits.

Simulation rules (also documented in the README):

* One open position at a time per series (long only).
* A decision made after seeing tick *i* executes at tick *i+1*'s price.
  Strategies receive ``history[:i+1]`` and nothing later, so lookahead
  is impossible by construction.
* Slippage is applied adversely: buys fill above the tick price, sells
  below it.  Fees are charged on both sides.
* Position size is a fixed percentage of available cash at entry.
* Take-profit, stop-loss, and trailing-stop levels are checked against
  each tick while a position is open; a triggered exit also executes at
  the next tick.  A position still open after the final tick is closed
  at that tick's price (reason ``end-of-data``).
* Equity is marked to market at every tick without slippage or fees;
  those costs land only when a trade actually executes.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from typing import Sequence

from .data import Tick
from .strategies import Position, Signal, Strategy


@dataclass(frozen=True)
class BacktestConfig:
    """Simulation parameters.

    Attributes:
        bankroll: Starting cash.
        position_pct: Percent of available cash allocated per trade.
        slippage_bps: Adverse slippage per side, in basis points.
        fee_bps: Fee per side, in basis points of traded notional.
        take_profit_pct: Exit when price rises this percent above the
            entry execution price; ``None`` disables.
        stop_loss_pct: Exit when price falls this percent below the
            entry execution price; ``None`` disables.
        trailing_stop_pct: Exit when price falls this percent below the
            highest tick price seen since entry; ``None`` disables.
    """

    bankroll: float = 1_000.0
    position_pct: float = 25.0
    slippage_bps: float = 50.0
    fee_bps: float = 25.0
    take_profit_pct: float | None = 20.0
    stop_loss_pct: float | None = 10.0
    trailing_stop_pct: float | None = 8.0

    def __post_init__(self) -> None:
        if self.bankroll <= 0:
            raise ValueError("bankroll must be positive")
        if not 0 < self.position_pct <= 100:
            raise ValueError("position_pct must be in (0, 100]")
        if not 0 <= self.slippage_bps < 10_000:
            raise ValueError("slippage_bps must be in [0, 10000)")
        if not 0 <= self.fee_bps < 10_000:
            raise ValueError("fee_bps must be in [0, 10000)")
        for name in ("take_profit_pct", "stop_loss_pct", "trailing_stop_pct"):
            value = getattr(self, name)
            if value is not None and value <= 0:
                raise ValueError(f"{name} must be positive or None")


@dataclass(frozen=True)
class Trade:
    """One completed round trip."""

    entry_timestamp: float
    exit_timestamp: float
    entry_price: float  # execution price, slippage applied
    exit_price: float  # execution price, slippage applied
    quantity: float
    entry_cost: float  # notional + buy-side fee actually paid
    exit_proceeds: float  # gross proceeds minus exit fee
    pnl: float
    exit_reason: str  # signal | take-profit | stop-loss | trailing-stop | end-of-data

    @property
    def return_pct(self) -> float:
        """Net return on the cash committed to this trade, in percent."""
        return 100.0 * self.pnl / self.entry_cost if self.entry_cost else 0.0


@dataclass(frozen=True)
class EquityPoint:
    """Mark-to-market equity after processing one tick."""

    timestamp: float
    equity: float
    cash: float
    position_value: float


@dataclass
class BacktestResult:
    """Everything a run produced, plus derived headline metrics."""

    config: BacktestConfig
    trades: list[Trade] = field(default_factory=list)
    equity_curve: list[EquityPoint] = field(default_factory=list)
    final_cash: float = 0.0

    @property
    def final_equity(self) -> float:
        return self.equity_curve[-1].equity if self.equity_curve else self.config.bankroll

    @property
    def net_pnl(self) -> float:
        return self.final_equity - self.config.bankroll

    @property
    def roi_pct(self) -> float:
        return 100.0 * self.net_pnl / self.config.bankroll

    @property
    def win_rate_pct(self) -> float:
        if not self.trades:
            return 0.0
        wins = sum(1 for trade in self.trades if trade.pnl > 0)
        return 100.0 * wins / len(self.trades)

    @property
    def max_drawdown_pct(self) -> float:
        peak = -math.inf
        worst = 0.0
        for point in self.equity_curve:
            peak = max(peak, point.equity)
            if peak > 0:
                worst = max(worst, 100.0 * (peak - point.equity) / peak)
        return worst

    @property
    def sharpe_like(self) -> float:
        """Mean per-tick equity return over its stdev, scaled by sqrt(n).

        Tick spacing is data-dependent, so this is deliberately *not*
        annualised; it only compares runs on the same series.
        """
        returns = [
            current.equity / previous.equity - 1.0
            for previous, current in zip(self.equity_curve, self.equity_curve[1:])
            if previous.equity > 0
        ]
        if len(returns) < 2:
            return 0.0
        deviation = statistics.pstdev(returns)
        if deviation == 0:
            return 0.0
        return statistics.fmean(returns) / deviation * math.sqrt(len(returns))


@dataclass
class _OpenPosition:
    quantity: float
    entry_price: float
    entry_timestamp: float
    entry_cost: float
    peak_price: float

    def view(self) -> Position:
        return Position(
            quantity=self.quantity,
            entry_price=self.entry_price,
            entry_timestamp=self.entry_timestamp,
            peak_price=self.peak_price,
        )


def _risk_exit_reason(position: _OpenPosition, price: float, config: BacktestConfig) -> str | None:
    """Return the triggered risk-exit reason for this tick, if any."""
    if config.take_profit_pct is not None and price >= position.entry_price * (
        1.0 + config.take_profit_pct / 100.0
    ):
        return "take-profit"
    if config.stop_loss_pct is not None and price <= position.entry_price * (
        1.0 - config.stop_loss_pct / 100.0
    ):
        return "stop-loss"
    if config.trailing_stop_pct is not None and price <= position.peak_price * (
        1.0 - config.trailing_stop_pct / 100.0
    ):
        return "trailing-stop"
    return None


def run_backtest(
    ticks: Sequence[Tick], strategy: Strategy, config: BacktestConfig | None = None
) -> BacktestResult:
    """Replay ``ticks`` through ``strategy`` and return the full result."""
    config = config or BacktestConfig()
    result = BacktestResult(config=config, final_cash=config.bankroll)
    cash = config.bankroll
    position: _OpenPosition | None = None
    pending: tuple[Signal, str] | None = None  # (signal, exit reason if SELL)
    slippage = config.slippage_bps / 10_000.0
    fee_rate = config.fee_bps / 10_000.0

    def close_position(tick: Tick, reason: str) -> None:
        nonlocal cash, position
        assert position is not None
        exit_price = tick.price * (1.0 - slippage)
        gross = position.quantity * exit_price
        proceeds = gross * (1.0 - fee_rate)
        cash += proceeds
        result.trades.append(
            Trade(
                entry_timestamp=position.entry_timestamp,
                exit_timestamp=tick.timestamp,
                entry_price=position.entry_price,
                exit_price=exit_price,
                quantity=position.quantity,
                entry_cost=position.entry_cost,
                exit_proceeds=proceeds,
                pnl=proceeds - position.entry_cost,
                exit_reason=reason,
            )
        )
        position = None

    for index, tick in enumerate(ticks):
        # 1. Execute the decision made on the previous tick, at this
        #    tick's price.  Nothing about this tick was known then.
        if pending is not None:
            signal, reason = pending
            pending = None
            if signal is Signal.BUY and position is None and cash > 0:
                entry_price = tick.price * (1.0 + slippage)
                allocation = cash * config.position_pct / 100.0
                # Keep notional + fee within the allocation (and cash).
                notional = min(allocation, cash) / (1.0 + fee_rate)
                fee = notional * fee_rate
                cash -= notional + fee
                position = _OpenPosition(
                    quantity=notional / entry_price,
                    entry_price=entry_price,
                    entry_timestamp=tick.timestamp,
                    entry_cost=notional + fee,
                    peak_price=tick.price,
                )
            elif signal is Signal.SELL and position is not None:
                close_position(tick, reason)

        # 2. Track the peak, then let risk rules or the strategy decide
        #    using history up to and including this tick only.
        if position is not None:
            position.peak_price = max(position.peak_price, tick.price)
            reason = _risk_exit_reason(position, tick.price, config)
            if reason is not None:
                pending = (Signal.SELL, reason)
            else:
                signal = strategy.on_tick(ticks[: index + 1], position.view())
                if signal is Signal.SELL:
                    pending = (Signal.SELL, "signal")
        else:
            signal = strategy.on_tick(ticks[: index + 1], None)
            if signal is Signal.BUY:
                pending = (Signal.BUY, "")

        # 3. Mark to market.
        position_value = position.quantity * tick.price if position else 0.0
        result.equity_curve.append(
            EquityPoint(
                timestamp=tick.timestamp,
                equity=cash + position_value,
                cash=cash,
                position_value=position_value,
            )
        )

    # A signal queued on the final tick never executes (no next tick).
    # An open position is liquidated at the final tick so every trade in
    # the log is a completed round trip and final equity is all cash.
    if position is not None and ticks:
        close_position(ticks[-1], "end-of-data")
        last = result.equity_curve[-1]
        result.equity_curve[-1] = EquityPoint(
            timestamp=last.timestamp, equity=cash, cash=cash, position_value=0.0
        )

    result.final_cash = cash
    return result
