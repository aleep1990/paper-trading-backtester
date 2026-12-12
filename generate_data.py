#!/usr/bin/env python3
"""Generate a synthetic memecoin-like tick series as CSV.

The output is deterministic for a given seed, so the sample data in
``data/sample_ticks.csv`` can be regenerated exactly:

    python3 generate_data.py --output data/sample_ticks.csv --seed 42 --ticks 2000
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from backtester.data import generate_synthetic_ticks, write_ticks_csv


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="data/sample_ticks.csv", help="CSV path to write")
    parser.add_argument("--seed", type=int, default=42, help="random seed (deterministic)")
    parser.add_argument("--ticks", type=int, default=2000, help="number of ticks to generate")
    parser.add_argument("--start-price", type=float, default=0.001, help="first tick price")
    parser.add_argument(
        "--interval-seconds", type=float, default=60.0, help="seconds between ticks"
    )
    args = parser.parse_args(argv)

    try:
        ticks = generate_synthetic_ticks(
            seed=args.seed,
            count=args.ticks,
            start_price=args.start_price,
            interval_seconds=args.interval_seconds,
        )
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        write_ticks_csv(ticks, output)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print(f"Wrote {len(ticks)} synthetic ticks to {output} (seed={args.seed})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
