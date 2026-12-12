# Paper-Trading Backtester

A small, dependency-free Python backtester for memecoin-style price series.
It replays recorded ticks one at a time, lets a pluggable strategy trade on
past data only, fills every decision at the **next** tick, and reports net
PnL after slippage and fees.

No real money, no accounts, no network calls, no API keys — Python 3
standard library only.

> Simulated results on synthetic data are not financial advice and say
> nothing about future performance.

## Features

- **No lookahead, by construction** — a strategy receives only the ticks up
  to and including the current one, and its decision executes at the
  following tick's price. A unit test records exactly what the strategy was
  shown and where each fill landed.
- **Realistic costs** — adverse slippage (buys fill above the tick price,
  sells below it) and per-side fees, both in basis points.
- **Risk exits** — take-profit, stop-loss, and trailing-stop rules checked
  every tick while a position is open.
- **Position sizing** — each trade allocates a fixed percentage of
  available cash; one open long position at a time per series.
- **Two built-in strategies** — momentum breakout and mean-reversion dip
  buying, both parameterised from the CLI; new strategies implement one
  small interface.
- **Full reporting** — net PnL, ROI, win rate, trade count, max drawdown,
  a Sharpe-like ratio on the equity curve, plus CSV exports of the trade
  log and the equity curve.
- **Self-contained sample data** — a seeded generator produces a synthetic
  memecoin-like series (random walk with pumps, dumps, and volatility
  clustering), so the repo runs end to end with no downloads.

## Quick start

Requires Python 3.10+. From the repository root:

```bash
# Run the momentum strategy on the bundled synthetic sample
python3 -m backtester --data data/sample_ticks.csv --strategy momentum

# Run the mean-reversion strategy, exporting the trade log and equity curve
python3 -m backtester --data data/sample_ticks.csv --strategy mean-reversion \
    --trades-out trades.csv --equity-out equity.csv

# Regenerate the sample data (deterministic for a given seed)
python3 generate_data.py --output data/sample_ticks.csv --seed 42 --ticks 2000

# Run the test suite
python3 -m unittest discover -s tests -v
```

## Data format

Input is a CSV file with a header row:

```csv
timestamp,price,volume
1735689600,0.001,2846.17
1735689660,0.00100955106,4957.12
```

| Column      | Required | Notes                                             |
| ----------- | -------- | ------------------------------------------------- |
| `timestamp` | yes      | Epoch seconds, or an ISO-8601 string (`...Z` ok)  |
| `price`     | yes      | Must be positive                                  |
| `volume`    | no       | Defaults to 0; carried through, not yet traded on |

Rows must be in strictly increasing timestamp order. Any recorded series in
this format works — the bundled `data/sample_ticks.csv` (2,000 one-minute
ticks, seed 42) is synthetic and exists so the examples run offline.

## Strategies

Both strategies are long-only and hold at most one position.

**Momentum breakout** (`--strategy momentum`)
Buys when the current price is at least `--breakout-pct` percent above the
price `--lookback` ticks ago. Exits come from the engine's take-profit /
stop-loss / trailing-stop rules: ride the move, cut it when it fails.

**Mean-reversion dip** (`--strategy mean-reversion`)
Buys when the current price is at least `--dip-pct` percent below the
simple moving average of the last `--lookback` ticks, and sells when the
price recovers to that average. The stop-loss still applies if the dip
keeps deepening.

Writing your own strategy means implementing one method:

```python
class MyStrategy:
    name = "mine"

    def on_tick(self, history, position):
        # history: ticks up to and including the current one (never future)
        # position: the open Position, or None
        # return Signal.BUY, Signal.SELL, or Signal.HOLD
        ...
```

## Simulation assumptions

These choices are deliberate and documented so results can be interpreted:

1. **Next-tick execution.** A decision made after seeing tick *i* fills at
   tick *i+1*'s price. A signal on the final tick never executes.
2. **Slippage is adverse and fixed** (`--slippage-bps`, default 50 bps per
   side): buys fill at `price × (1 + slippage)`, sells at
   `price × (1 − slippage)`. It does not scale with size or volatility.
3. **Fees are charged on both sides** (`--fee-bps`, default 25 bps of
   traded notional). Position sizing keeps notional + fee inside the
   allocated cash.
4. **Sizing** is `--position-pct` percent of available cash at entry
   (default 25%). One position at a time; no leverage, no shorting.
5. **Risk exits** (`--take-profit-pct`, `--stop-loss-pct`,
   `--trailing-stop-pct`; pass `none` to disable any of them) are checked
   against each tick's price relative to the entry fill price (or the
   highest tick price since entry, for the trailing stop) and fill at the
   next tick like any other decision.
6. **End of data:** a position still open after the final tick is closed
   at that tick's price (with slippage and fee), so every logged trade is
   a completed round trip.
7. **Equity** is marked to market every tick at the tick price, without
   slippage or fees; costs land only when a trade executes.
8. **Sharpe-like ratio** is the mean per-tick equity return divided by its
   standard deviation, scaled by √n. Tick spacing is data-dependent, so it
   is intentionally not annualised — use it to compare runs on the same
   series, not across series.

## Example run

Bundled synthetic sample (2,000 ticks, seed 42; price 0.001 → 0.00132),
default parameters (bankroll 1,000, 25% per trade, 50 bps slippage,
25 bps fee, take-profit 20%, stop-loss 10%, trailing stop 8%, lookback 20):

| Strategy       | Final equity | Net PnL | ROI    | Trades | Win rate | Max drawdown | Sharpe-like |
| -------------- | -----------: | ------: | -----: | -----: | -------: | -----------: | ----------: |
| Momentum       |     1,081.64 |  +81.64 | +8.16% |     33 |    33.3% |       17.73% |       0.461 |
| Mean-reversion |       951.80 |  −48.20 | −4.82% |     30 |    43.3% |       18.45% |      −0.230 |

One strategy made money on this synthetic path and the other lost money
after costs, both with double-digit drawdowns — which is the point of
including fees and slippage: a strategy that looks fine on raw prices can
still bleed once trading costs are charged. These numbers describe one
seeded synthetic series only.

Full CLI options: `python3 -m backtester --help`.

## Project layout

```
backtester/
  data.py        Tick model, CSV loading, synthetic series generator
  strategies.py  Strategy interface, momentum breakout, mean-reversion dip
  engine.py      Replay loop: next-tick fills, costs, risk exits, metrics
  report.py      Text report, trade-log and equity-curve CSV exports
  cli.py         Command-line interface
generate_data.py Synthetic sample-data generator CLI
data/            Bundled synthetic sample ticks
tests/           unittest suite (PnL math, costs, no-lookahead, risk exits)
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

The suite covers hand-computed PnL on crafted series, slippage/fee
arithmetic on both sides, the no-lookahead guarantee (history contents and
fill timestamps), take-profit / stop-loss / trailing-stop triggers, both
built-in strategies, empty and flat series, generator determinism, and CSV
round-tripping.

## Limitations

- Single series, single position, long only — no portfolio-level
  allocation, shorting, or leverage.
- Fixed slippage; no order-book depth, partial fills, or latency model
  beyond next-tick execution.
- Volume is loaded but not used by the built-in strategies or the fill
  model.
- No plotting; the equity curve is exported as CSV for your own tools.
- Parameters are not optimised and no walk-forward validation is built in —
  treat any single-series result as a sanity check, not evidence.

## License

MIT — see [LICENSE](LICENSE).
