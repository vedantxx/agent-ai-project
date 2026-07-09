"""Unit tests for engine.decide() using synthetic bars -- no network calls.

Covers the five behaviors called out in the Phase A spec:
  - stop-loss triggers at the configured threshold
  - circuit breaker liquidates everything and skips other logic
  - rotation respects cooldown and max-rotations-per-day
  - decide() is a pure function (same inputs -> same orders, no mutation)
  - equal-weight initial fill never overspends available cash
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import Config  # noqa: E402
from engine import Order, PortfolioState, Side, decide  # noqa: E402


def make_bars_df(n: int, drift: float, start_price: float = 100.0, seed: int = 0) -> pd.DataFrame:
    """Synthetic OHLCV bars with a controlled drift, so tickers can be made
    to clearly outrank / underrank each other for rotation tests."""
    idx = pd.date_range("2024-01-02 09:30", periods=n, freq="5min")
    rng = np.random.default_rng(seed)
    noise = rng.normal(0, 0.0005, n)
    returns = drift + noise
    close = pd.Series(start_price * np.cumprod(1 + returns), index=idx)
    open_ = close.shift(1).fillna(start_price)
    high = pd.concat([open_, close], axis=1).max(axis=1) * 1.001
    low = pd.concat([open_, close], axis=1).min(axis=1) * 0.999
    volume = pd.Series(1_000_000.0, index=idx)
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": volume})


def base_universe(n: int = 150) -> dict[str, pd.DataFrame]:
    """5 tickers with clearly separated trends: UP1 > UP2 > FLAT > DOWN1 > DOWN2."""
    return {
        "UP1": make_bars_df(n, drift=0.0020, seed=1),
        "UP2": make_bars_df(n, drift=0.0008, seed=2),
        "FLAT": make_bars_df(n, drift=0.0000, seed=3),
        "DOWN1": make_bars_df(n, drift=-0.0008, seed=4),
        "DOWN2": make_bars_df(n, drift=-0.0020, seed=5),
    }


def test_stop_loss_triggers_at_threshold():
    cfg = Config(stop_loss_pct=0.03)
    bars = base_universe()
    entry_price = float(bars["FLAT"]["close"].iloc[-1]) / (1 - 0.031)  # current price is 3.1% below entry
    state = PortfolioState(
        cash=10_000.0,
        positions={"FLAT": {"shares": 10.0, "entry_price": entry_price}},
        day_start_value=0.0,  # disable circuit breaker so it doesn't mask this test
    )
    orders = decide(bars, state, cfg)
    stop_orders = [o for o in orders if o.ticker == "FLAT" and "stop-loss" in o.reason]
    assert len(stop_orders) == 1
    assert stop_orders[0].side == Side.SELL
    assert stop_orders[0].shares == 10.0


def test_stop_loss_does_not_trigger_below_threshold():
    cfg = Config(stop_loss_pct=0.03)
    bars = base_universe()
    entry_price = float(bars["FLAT"]["close"].iloc[-1]) / (1 - 0.02)  # only 2% down, under threshold
    state = PortfolioState(
        cash=10_000.0,
        positions={"FLAT": {"shares": 10.0, "entry_price": entry_price}},
        day_start_value=0.0,  # disable circuit breaker so it doesn't mask this test
    )
    orders = decide(bars, state, cfg)
    stop_orders = [o for o in orders if "stop-loss" in o.reason]
    assert stop_orders == []


def test_circuit_breaker_liquidates_all_positions():
    cfg = Config(circuit_breaker_pct=0.05)
    bars = base_universe()
    positions = {
        "UP1": {"shares": 50.0, "entry_price": float(bars["UP1"]["close"].iloc[-1])},
        "DOWN2": {"shares": 50.0, "entry_price": float(bars["DOWN2"]["close"].iloc[-1])},
    }
    # Portfolio value well below day_start * 0.95 to force the breaker.
    state = PortfolioState(cash=1_000.0, positions=positions, day_start_value=1_000_000.0)
    orders = decide(bars, state, cfg)

    assert len(orders) == 2
    tickers_sold = {o.ticker for o in orders}
    assert tickers_sold == {"UP1", "DOWN2"}
    assert all(o.side == Side.SELL for o in orders)
    assert all("circuit-breaker" in o.reason for o in orders)


def test_rotation_respects_cooldown_and_picks_next_best():
    cfg = Config(rotation_underperform_cycles=3, max_rotations_per_day=5)
    bars = base_universe()
    # DOWN2 is the clear worst performer; its streak is already one short of
    # the threshold, so this cycle's below-median reading rotates it out.
    entry_price = float(bars["DOWN2"]["close"].iloc[-1]) * 1.01  # recent entry, avoids tripping stop-loss
    state = PortfolioState(
        cash=20_000.0,
        positions={"DOWN2": {"shares": 20.0, "entry_price": entry_price}},
        underperform_streaks={"DOWN2": cfg.rotation_underperform_cycles - 1},
        cooldowns={"UP1": 5},  # best candidate is on cooldown -> should be skipped
        rotations_today=0,
        day_start_value=0.0,  # disable circuit breaker so it doesn't mask this test
    )
    orders = decide(bars, state, cfg)

    sell_orders = [o for o in orders if "rotation" in o.reason and o.side == Side.SELL]
    buy_orders = [o for o in orders if "rotation" in o.reason and o.side == Side.BUY]

    assert len(sell_orders) == 1
    assert sell_orders[0].ticker == "DOWN2"
    assert len(buy_orders) == 1
    assert buy_orders[0].ticker != "UP1"  # cooldown respected
    assert buy_orders[0].ticker == "UP2"  # next-best available candidate


def test_rotation_respects_max_rotations_per_day():
    cfg = Config(rotation_underperform_cycles=3, max_rotations_per_day=2)
    bars = base_universe()
    entry_price = float(bars["DOWN2"]["close"].iloc[-1]) * 1.01
    state = PortfolioState(
        cash=20_000.0,
        positions={"DOWN2": {"shares": 20.0, "entry_price": entry_price}},
        underperform_streaks={"DOWN2": cfg.rotation_underperform_cycles - 1},
        rotations_today=2,  # already at the daily cap
        day_start_value=0.0,  # disable circuit breaker so it doesn't mask this test
    )
    orders = decide(bars, state, cfg)
    rotation_orders = [o for o in orders if "rotation" in o.reason]
    assert rotation_orders == []


def test_decide_is_pure():
    cfg = Config()
    bars = base_universe()
    state = PortfolioState(
        cash=50_000.0,
        positions={"FLAT": {"shares": 10.0, "entry_price": float(bars["FLAT"]["close"].iloc[-1])}},
        underperform_streaks={"DOWN1": 1},
        cooldowns={"DOWN2": 3},
        rotations_today=1,
        day_start_value=0.0,  # disable circuit breaker so it doesn't mask this test
    )
    bars_before = copy.deepcopy(bars)
    state_before = copy.deepcopy(state)

    orders_1 = decide(bars, state, cfg)
    orders_2 = decide(bars, state, cfg)

    assert orders_1 == orders_2
    # No mutation of inputs.
    assert state == state_before
    for ticker in bars:
        pd.testing.assert_frame_equal(bars[ticker], bars_before[ticker])


def test_initial_fill_respects_available_cash():
    cfg = Config(max_positions=3)
    bars = base_universe()
    cash = 1_000.0
    state = PortfolioState(cash=cash, positions={}, day_start_value=cash)

    orders = decide(bars, state, cfg)
    buy_orders = [o for o in orders if o.side == Side.BUY]
    assert len(buy_orders) > 0

    slip = cfg.slippage_bps / 10_000
    total_spent = 0.0
    for order in buy_orders:
        price = float(bars[order.ticker]["close"].iloc[-1])
        fill_price = price * (1 + slip)
        total_spent += order.shares * fill_price

    assert total_spent <= cash + 1e-6

    # Equal-weight: each buy should target roughly cash / max_positions,
    # except where capped by remaining cash near the end.
    target = cash / cfg.max_positions
    for order in buy_orders[:-1]:
        price = float(bars[order.ticker]["close"].iloc[-1])
        fill_price = price * (1 + slip)
        spent = order.shares * fill_price
        assert spent == pytest.approx(target, rel=0.05)
