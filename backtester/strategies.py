"""Pluggable trading strategies.

A strategy sees only the ticks up to and including the current one plus
the currently open position (if any), and returns a :class:`Signal`.
The engine executes that signal at the *next* tick's price, so a
strategy can never trade on information from the future.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol, Sequence

from .data import Tick


class Signal(Enum):
    """What a strategy wants the engine to do at the next tick."""

    HOLD = "hold"
    BUY = "buy"
    SELL = "sell"


@dataclass(frozen=True)
class Position:
    """An open long position, as exposed to strategies."""

    quantity: float
    entry_price: float  # execution price, slippage already applied
    entry_timestamp: float
    peak_price: float  # highest tick price seen since entry


class Strategy(Protocol):
    """Interface every strategy implements."""

    name: str

    def on_tick(self, history: Sequence[Tick], position: Position | None) -> Signal:
        """Decide using ``history`` (past ticks, current tick last)."""
        ...


class MomentumBreakout:
    """Buy after a sharp rise over a lookback window.

    Entry: the current price is at least ``breakout_pct`` percent above
    the price ``lookback`` ticks ago.  Exits are handled by the engine's
    take-profit / stop-loss / trailing-stop rules, which is the natural
    pairing for a momentum entry: ride the move, cut it when it fails.
    """

    name = "momentum"

    def __init__(self, lookback: int = 20, breakout_pct: float = 5.0) -> None:
        if lookback < 1:
            raise ValueError("lookback must be at least 1")
        if breakout_pct <= 0:
            raise ValueError("breakout_pct must be positive")
        self.lookback = lookback
        self.breakout_pct = breakout_pct

    def on_tick(self, history: Sequence[Tick], position: Position | None) -> Signal:
        if position is not None or len(history) <= self.lookback:
            return Signal.HOLD
        reference = history[-1 - self.lookback].price
        current = history[-1].price
        if current >= reference * (1.0 + self.breakout_pct / 100.0):
            return Signal.BUY
        return Signal.HOLD


class MeanReversionDip:
    """Buy a sharp dip below the recent average; sell on reversion.

    Entry: the current price is at least ``dip_pct`` percent below the
    simple moving average of the last ``lookback`` ticks.  Exit: the
    price recovers to that average (the engine's stop-loss still applies
    if the dip keeps deepening instead).
    """

    name = "mean-reversion"

    def __init__(self, lookback: int = 20, dip_pct: float = 5.0) -> None:
        if lookback < 2:
            raise ValueError("lookback must be at least 2")
        if not 0 < dip_pct < 100:
            raise ValueError("dip_pct must be between 0 and 100")
        self.lookback = lookback
        self.dip_pct = dip_pct

    def _average(self, history: Sequence[Tick]) -> float:
        window = history[-self.lookback :]
        return sum(tick.price for tick in window) / len(window)

    def on_tick(self, history: Sequence[Tick], position: Position | None) -> Signal:
        if len(history) < self.lookback:
            return Signal.HOLD
        average = self._average(history)
        current = history[-1].price
        if position is not None:
            return Signal.SELL if current >= average else Signal.HOLD
        if current <= average * (1.0 - self.dip_pct / 100.0):
            return Signal.BUY
        return Signal.HOLD
