"""Unit tests for the paper-trading backtester (stdlib unittest only)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backtester.data import Tick, generate_synthetic_ticks, load_ticks, write_ticks_csv
from backtester.engine import BacktestConfig, run_backtest
from backtester.strategies import MeanReversionDip, MomentumBreakout, Signal


def make_ticks(prices: list[float]) -> list[Tick]:
    return [Tick(timestamp=float(index * 60), price=price) for index, price in enumerate(prices)]


def no_cost_config(**overrides) -> BacktestConfig:
    """Config with every cost and risk rule off unless overridden."""
    values = dict(
        bankroll=1_000.0,
        position_pct=100.0,
        slippage_bps=0.0,
        fee_bps=0.0,
        take_profit_pct=None,
        stop_loss_pct=None,
        trailing_stop_pct=None,
    )
    values.update(overrides)
    return BacktestConfig(**values)


class ScriptedStrategy:
    """Plays back a fixed {tick index: signal} script and records views."""

    name = "scripted"

    def __init__(self, script: dict[int, Signal]) -> None:
        self.script = script
        self.seen: list[tuple[int, float]] = []  # (history length, last timestamp)

    def on_tick(self, history, position):
        self.seen.append((len(history), history[-1].timestamp))
        return self.script.get(len(history) - 1, Signal.HOLD)


class PnlMathTests(unittest.TestCase):
    def test_known_outcome_no_costs(self) -> None:
        # Buy decided at tick 0 -> fills tick 1 @ 100.  Sell decided at
        # tick 3 -> fills tick 4 @ 120.  Half the bankroll is allocated:
        # 500 / 100 = 5 units, sold for 600, so PnL is exactly +100.
        ticks = make_ticks([100.0, 100.0, 110.0, 120.0, 120.0])
        strategy = ScriptedStrategy({0: Signal.BUY, 3: Signal.SELL})
        result = run_backtest(ticks, strategy, no_cost_config(position_pct=50.0))

        self.assertEqual(len(result.trades), 1)
        trade = result.trades[0]
        self.assertEqual(trade.entry_price, 100.0)
        self.assertEqual(trade.exit_price, 120.0)
        self.assertEqual(trade.quantity, 5.0)
        self.assertAlmostEqual(trade.pnl, 100.0)
        self.assertAlmostEqual(result.net_pnl, 100.0)
        self.assertAlmostEqual(result.roi_pct, 10.0)
        self.assertAlmostEqual(result.win_rate_pct, 100.0)
        self.assertAlmostEqual(result.final_equity, 1_100.0)

    def test_slippage_and_fees_applied_adversely_on_both_sides(self) -> None:
        # 1% slippage and 1% fee per side, full bankroll.
        # Buy fills at 100 * 1.01 = 101; notional is sized so that
        # notional + fee = 1000 exactly.  Sell fills at 110 * 0.99.
        ticks = make_ticks([100.0, 100.0, 110.0, 110.0])
        strategy = ScriptedStrategy({0: Signal.BUY, 2: Signal.SELL})
        config = no_cost_config(slippage_bps=100.0, fee_bps=100.0)
        result = run_backtest(ticks, strategy, config)

        trade = result.trades[0]
        self.assertAlmostEqual(trade.entry_price, 101.0)
        self.assertAlmostEqual(trade.exit_price, 108.9)
        self.assertAlmostEqual(trade.entry_cost, 1_000.0)
        expected_quantity = (1_000.0 / 1.01) / 101.0
        expected_proceeds = expected_quantity * 108.9 * 0.99
        self.assertAlmostEqual(trade.quantity, expected_quantity)
        self.assertAlmostEqual(trade.exit_proceeds, expected_proceeds)
        self.assertAlmostEqual(trade.pnl, expected_proceeds - 1_000.0)
        # Costs must hurt: frictionless PnL would have been +100.
        self.assertLess(trade.pnl, 100.0)

    def test_open_position_closed_at_final_tick(self) -> None:
        ticks = make_ticks([100.0, 100.0, 130.0])
        strategy = ScriptedStrategy({0: Signal.BUY})
        result = run_backtest(ticks, strategy, no_cost_config())
        self.assertEqual(len(result.trades), 1)
        self.assertEqual(result.trades[0].exit_reason, "end-of-data")
        self.assertAlmostEqual(result.net_pnl, 300.0)


class NoLookaheadTests(unittest.TestCase):
    def test_strategy_only_sees_past_and_fills_next_tick(self) -> None:
        prices = [100.0, 90.0, 95.0, 200.0, 210.0]
        ticks = make_ticks(prices)
        strategy = ScriptedStrategy({0: Signal.BUY, 3: Signal.SELL})
        result = run_backtest(ticks, strategy, no_cost_config())

        # On every call the visible history ends exactly at the current
        # tick: lengths 1..5, last timestamps 0, 60, 120, 180, 240.
        self.assertEqual(
            strategy.seen,
            [(1, 0.0), (2, 60.0), (3, 120.0), (4, 180.0), (5, 240.0)],
        )
        # The buy decided at tick 0 (price 100) filled at tick 1 (90),
        # and the sell decided at tick 3 (200) filled at tick 4 (210) —
        # execution always uses the following tick, never the decision
        # tick and never a price the strategy had already seen as "now".
        trade = result.trades[0]
        self.assertEqual(trade.entry_timestamp, 60.0)
        self.assertEqual(trade.entry_price, 90.0)
        self.assertEqual(trade.exit_timestamp, 240.0)
        self.assertEqual(trade.exit_price, 210.0)

    def test_signal_on_final_tick_never_executes(self) -> None:
        ticks = make_ticks([100.0, 100.0, 500.0])
        strategy = ScriptedStrategy({2: Signal.BUY})
        result = run_backtest(ticks, strategy, no_cost_config())
        self.assertEqual(result.trades, [])
        self.assertAlmostEqual(result.net_pnl, 0.0)


class RiskExitTests(unittest.TestCase):
    def test_take_profit_triggers_and_fills_next_tick(self) -> None:
        ticks = make_ticks([100.0, 100.0, 125.0, 130.0, 130.0])
        strategy = ScriptedStrategy({0: Signal.BUY})
        result = run_backtest(ticks, strategy, no_cost_config(take_profit_pct=20.0))
        trade = result.trades[0]
        self.assertEqual(trade.exit_reason, "take-profit")
        self.assertEqual(trade.exit_timestamp, 180.0)  # tick after the trigger
        self.assertEqual(trade.exit_price, 130.0)
        self.assertAlmostEqual(trade.pnl, 300.0)

    def test_stop_loss_triggers_and_fills_next_tick(self) -> None:
        ticks = make_ticks([100.0, 100.0, 85.0, 80.0, 80.0])
        strategy = ScriptedStrategy({0: Signal.BUY})
        result = run_backtest(ticks, strategy, no_cost_config(stop_loss_pct=10.0))
        trade = result.trades[0]
        self.assertEqual(trade.exit_reason, "stop-loss")
        self.assertEqual(trade.exit_price, 80.0)
        self.assertAlmostEqual(trade.pnl, -200.0)

    def test_trailing_stop_follows_the_peak(self) -> None:
        # Peak 150; 140 is within 10% of the peak, 135 is exactly 10%
        # below it and triggers; the fill is the next tick at 130.
        ticks = make_ticks([100.0, 100.0, 150.0, 140.0, 135.0, 130.0])
        strategy = ScriptedStrategy({0: Signal.BUY})
        result = run_backtest(ticks, strategy, no_cost_config(trailing_stop_pct=10.0))
        trade = result.trades[0]
        self.assertEqual(trade.exit_reason, "trailing-stop")
        self.assertEqual(trade.exit_price, 130.0)
        self.assertAlmostEqual(trade.pnl, 300.0)


class StrategyTests(unittest.TestCase):
    def test_momentum_breakout_entry(self) -> None:
        ticks = make_ticks([100.0, 100.0, 100.0, 106.0, 107.0, 120.0])
        strategy = MomentumBreakout(lookback=3, breakout_pct=5.0)
        result = run_backtest(ticks, strategy, no_cost_config())
        self.assertEqual(len(result.trades), 1)
        # Decided at tick 3 (106 vs 100 three ticks earlier), filled 107.
        self.assertEqual(result.trades[0].entry_price, 107.0)

    def test_mean_reversion_dip_entry_and_reversion_exit(self) -> None:
        ticks = make_ticks([100.0, 100.0, 100.0, 90.0, 92.0, 100.0, 101.0])
        strategy = MeanReversionDip(lookback=3, dip_pct=5.0)
        result = run_backtest(ticks, strategy, no_cost_config())
        self.assertEqual(len(result.trades), 1)
        trade = result.trades[0]
        self.assertEqual(trade.entry_price, 92.0)  # filled tick after the dip
        self.assertEqual(trade.exit_price, 101.0)  # filled tick after reversion
        self.assertEqual(trade.exit_reason, "signal")
        self.assertGreater(trade.pnl, 0.0)

    def test_flat_series_makes_no_trades(self) -> None:
        ticks = make_ticks([10.0] * 50)
        for strategy in (MomentumBreakout(), MeanReversionDip()):
            result = run_backtest(ticks, strategy, BacktestConfig())
            self.assertEqual(result.trades, [])
            self.assertAlmostEqual(result.net_pnl, 0.0)
            self.assertAlmostEqual(result.max_drawdown_pct, 0.0)
            self.assertAlmostEqual(result.sharpe_like, 0.0)

    def test_empty_series(self) -> None:
        result = run_backtest([], MomentumBreakout(), BacktestConfig(bankroll=500.0))
        self.assertEqual(result.trades, [])
        self.assertEqual(result.equity_curve, [])
        self.assertAlmostEqual(result.final_equity, 500.0)
        self.assertAlmostEqual(result.net_pnl, 0.0)


class DataTests(unittest.TestCase):
    def test_generator_is_deterministic(self) -> None:
        first = generate_synthetic_ticks(seed=7, count=200)
        second = generate_synthetic_ticks(seed=7, count=200)
        different = generate_synthetic_ticks(seed=8, count=200)
        self.assertEqual(first, second)
        self.assertNotEqual(first, different)
        self.assertTrue(all(tick.price > 0 for tick in first))

    def test_csv_round_trip_and_iso_timestamps(self) -> None:
        ticks = generate_synthetic_ticks(seed=3, count=25)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ticks.csv"
            write_ticks_csv(ticks, path)
            loaded = load_ticks(path)
        self.assertEqual(len(loaded), 25)
        for original, restored in zip(ticks, loaded):
            self.assertAlmostEqual(original.price, restored.price, places=9)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "iso.csv"
            path.write_text(
                "timestamp,price\n2025-01-01T00:00:00Z,1.5\n2025-01-01T00:01:00Z,1.6\n",
                encoding="utf-8",
            )
            loaded = load_ticks(path)
        self.assertEqual(loaded[1].timestamp - loaded[0].timestamp, 60.0)
        self.assertEqual(loaded[0].volume, 0.0)

    def test_invalid_inputs_raise(self) -> None:
        with self.assertRaises(ValueError):
            Tick(timestamp=0.0, price=0.0)
        with self.assertRaises(ValueError):
            BacktestConfig(position_pct=0.0)
        with self.assertRaises(ValueError):
            MomentumBreakout(lookback=0)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.csv"
            path.write_text("timestamp,price\n60,1.0\n60,1.1\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_ticks(path)


if __name__ == "__main__":
    unittest.main()
