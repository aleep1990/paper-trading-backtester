"""Tick data model, CSV loading, and synthetic series generation."""

from __future__ import annotations

import csv
import math
import random
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass(frozen=True)
class Tick:
    """One recorded price observation.

    Attributes:
        timestamp: Seconds since the Unix epoch.
        price: Observed price; must be positive.
        volume: Optional traded volume for the interval ending at this tick.
    """

    timestamp: float
    price: float
    volume: float = 0.0

    def __post_init__(self) -> None:
        if not math.isfinite(self.timestamp):
            raise ValueError("timestamp must be finite")
        if not math.isfinite(self.price) or self.price <= 0:
            raise ValueError("price must be a positive finite number")
        if not math.isfinite(self.volume) or self.volume < 0:
            raise ValueError("volume must be a non-negative finite number")


def _parse_timestamp(raw: str) -> float:
    """Parse epoch seconds or an ISO-8601 timestamp into epoch seconds."""
    raw = raw.strip()
    try:
        return float(raw)
    except ValueError:
        pass
    # Accept a trailing Z as UTC, which datetime.fromisoformat handles in
    # newer Python versions but not in every supported one.
    text = raw[:-1] + "+00:00" if raw.endswith(("Z", "z")) else raw
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.timestamp()


def load_ticks(path: str | Path) -> list[Tick]:
    """Load ticks from a CSV file.

    The file must have a header row with ``timestamp`` and ``price``
    columns; ``volume`` is optional.  Timestamps may be epoch seconds or
    ISO-8601 strings.  Rows must be in strictly increasing timestamp
    order so replay order is unambiguous.

    Raises:
        ValueError: If a required column is missing, a value cannot be
            parsed, a price is not positive, or timestamps do not increase.
    """
    ticks: list[Tick] = []
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fields = {name.strip().lower() for name in (reader.fieldnames or [])}
        if not {"timestamp", "price"} <= fields:
            raise ValueError("CSV must contain 'timestamp' and 'price' columns")
        for line_number, row in enumerate(reader, start=2):
            normalised = {
                (key or "").strip().lower(): (value or "").strip()
                for key, value in row.items()
            }
            if not normalised.get("timestamp") and not normalised.get("price"):
                continue  # tolerate blank lines
            try:
                tick = Tick(
                    timestamp=_parse_timestamp(normalised["timestamp"]),
                    price=float(normalised["price"]),
                    volume=float(normalised.get("volume") or 0.0),
                )
            except (KeyError, ValueError) as exc:
                raise ValueError(f"invalid tick on line {line_number}: {exc}") from exc
            if ticks and tick.timestamp <= ticks[-1].timestamp:
                raise ValueError(
                    f"timestamps must strictly increase (line {line_number})"
                )
            ticks.append(tick)
    return ticks


def generate_synthetic_ticks(
    *,
    seed: int = 42,
    count: int = 2000,
    start_price: float = 0.001,
    start_timestamp: float = 1_735_689_600.0,  # 2025-01-01T00:00:00Z
    interval_seconds: float = 60.0,
) -> list[Tick]:
    """Generate a deterministic memecoin-like price series.

    The series is a geometric random walk with fat-tailed shocks: most
    ticks move a little, a few percent jump sharply up (pumps) or down
    (dumps), and volatility clusters after large moves.  Volume rises
    with the size of the move.  The same seed always yields the same
    series, which keeps examples and tests reproducible.  This is
    synthetic data for exercising the simulator, not market data.
    """
    if count < 0:
        raise ValueError("count must be non-negative")
    if start_price <= 0:
        raise ValueError("start_price must be positive")
    if interval_seconds <= 0:
        raise ValueError("interval_seconds must be positive")

    rng = random.Random(seed)
    ticks: list[Tick] = []
    price = start_price
    baseline_volatility = 0.008  # per-tick log-return standard deviation
    volatility = baseline_volatility

    for index in range(count):
        if index == 0:
            log_return = 0.0
        else:
            log_return = rng.gauss(0.0, volatility)
            roll = rng.random()
            if roll < 0.008:  # pump: sudden vertical move up
                log_return += rng.uniform(0.05, 0.25)
            elif roll < 0.016:  # dump: sudden vertical move down
                log_return -= rng.uniform(0.05, 0.25)
            elif roll < 0.042:  # smaller burst in either direction
                log_return += rng.choice((-1.0, 1.0)) * rng.uniform(0.02, 0.06)
            price *= math.exp(log_return)
            # Volatility clustering: shocks keep the series jumpy for a
            # while, quiet stretches calm it back toward the baseline.
            volatility = (
                0.92 * volatility
                + 0.08 * baseline_volatility
                + 0.025 * abs(log_return)
            )
            volatility = min(max(volatility, 0.003), 0.05)

        volume = rng.uniform(800.0, 4_000.0) * (1.0 + 60.0 * abs(log_return))
        ticks.append(
            Tick(
                timestamp=start_timestamp + index * interval_seconds,
                price=price,
                volume=round(volume, 2),
            )
        )
    return ticks


def write_ticks_csv(ticks: list[Tick], path: str | Path) -> None:
    """Write ticks to ``path`` in the CSV format :func:`load_ticks` reads."""
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["timestamp", "price", "volume"])
        for tick in ticks:
            writer.writerow(
                [f"{tick.timestamp:.0f}", f"{tick.price:.10g}", f"{tick.volume:.2f}"]
            )
