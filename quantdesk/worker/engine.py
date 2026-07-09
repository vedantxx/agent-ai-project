"""The parity core: one pure decision function used by both the backtester
and (eventually) live trading, so backtest behavior and live behavior can
never drift apart.

`decide()` takes a snapshot of recent bars and the current portfolio state
and returns the list of orders for this cycle. It does not mutate `state`
or anything else -- same inputs always produce the same orders. State
advancement (applying fills, updating streaks/cooldowns) is a separate pure
function, `update_state()`, so the decision logic and the bookkeeping logic
stay independently testable.

Priority order per cycle, matching the risk hierarchy (capital preservation
first, opportunity last):
  1. circuit breaker -- portfolio-wide drawdown protection, liquidate all
  2. stop-loss -- per-position drawdown protection
  3. rotation -- replace persistent underperformers with better-ranked names
  4. initial fill -- deploy remaining cash/slots into the top-ranked names
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

import pandas as pd

from config import Config
from signals import compute_all_features, composite_score


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


@dataclass(frozen=True)
class Order:
    side: Side
    ticker: str
    shares: float
    reason: str


@dataclass
class PortfolioState:
    cash: float
    positions: dict[str, dict] = field(default_factory=dict)  # ticker -> {"shares": float, "entry_price": float}
    underperform_streaks: dict[str, int] = field(default_factory=dict)
    cooldowns: dict[str, int] = field(default_factory=dict)  # ticker -> cycles remaining
    rotations_today: int = 0
    day_start_value: float = 0.0


def new_portfolio_state(cash: float) -> PortfolioState:
    return PortfolioState(cash=cash, day_start_value=cash)


def _latest_prices(bars_window: dict[str, pd.DataFrame]) -> dict[str, float]:
    prices: dict[str, float] = {}
    for ticker, df in bars_window.items():
        if df is None or df.empty:
            continue
        prices[ticker] = float(df["close"].iloc[-1])
    return prices


def _portfolio_value(state: PortfolioState, prices: dict[str, float]) -> float:
    value = state.cash
    for ticker, pos in state.positions.items():
        price = prices.get(ticker, pos.get("entry_price", 0.0))
        value += pos["shares"] * price
    return value


def _fill_price(price: float, side: Side, cfg: Config) -> float:
    slip = cfg.slippage_bps / 10_000
    return price * (1 + slip) if side == Side.BUY else price * (1 - slip)


def _latest_scores(bars_window: dict[str, pd.DataFrame], cfg: Config) -> pd.Series:
    features = compute_all_features(bars_window, cfg)
    scores_df = composite_score(features, cfg)
    if scores_df.empty:
        return pd.Series(dtype=float)
    return scores_df.iloc[-1].dropna()


def decide(bars_window: dict[str, pd.DataFrame], state: PortfolioState, cfg: Config) -> list[Order]:
    """Pure: compute this cycle's orders from a bars snapshot + current
    state. Never mutates `state`."""
    prices = _latest_prices(bars_window)
    if not prices:
        return []

    portfolio_value = _portfolio_value(state, prices)
    orders: list[Order] = []

    # 1. Circuit breaker: liquidate everything, skip all other logic.
    if state.day_start_value > 0:
        floor = state.day_start_value * (1 - cfg.circuit_breaker_pct)
        if portfolio_value < floor:
            for ticker, pos in state.positions.items():
                if pos["shares"] <= 0:
                    continue
                orders.append(Order(
                    Side.SELL, ticker, pos["shares"],
                    reason=f"circuit-breaker: portfolio ${portfolio_value:,.0f} below floor ${floor:,.0f}",
                ))
            return orders

    # Running simulation of cash/holdings so later steps (rotation, initial
    # fill) see the effect of earlier steps (stop-loss) without touching
    # the real `state`.
    sim_cash = state.cash
    sim_holdings: dict[str, float] = {t: p["shares"] for t, p in state.positions.items()}

    # 2. Stop-loss.
    stopped_out: set[str] = set()
    for ticker, pos in state.positions.items():
        price = prices.get(ticker)
        if price is None:
            continue
        entry = pos.get("entry_price", 0.0)
        if entry > 0 and price <= entry * (1 - cfg.stop_loss_pct):
            pct_move = (price / entry - 1) * 100
            shares = pos["shares"]
            orders.append(Order(Side.SELL, ticker, shares, reason=f"stop-loss {pct_move:.1f}%"))
            sim_cash += shares * _fill_price(price, Side.SELL, cfg)
            sim_holdings.pop(ticker, None)
            stopped_out.add(ticker)

    scores = _latest_scores(bars_window, cfg)
    median_score = scores.median() if len(scores) else None

    # 3. Rotation.
    rotations_left = max(cfg.max_rotations_per_day - state.rotations_today, 0)
    if median_score is not None and rotations_left > 0:
        rotation_candidates = []
        for ticker in sim_holdings:
            if ticker in stopped_out:
                continue
            score = scores.get(ticker)
            if score is None:
                continue
            prev_streak = state.underperform_streaks.get(ticker, 0)
            new_streak = prev_streak + 1 if score < median_score else 0
            if new_streak >= cfg.rotation_underperform_cycles:
                rotation_candidates.append((ticker, score))
        # Worst offenders rotated out first.
        rotation_candidates.sort(key=lambda pair: pair[1])

        for ticker, score in rotation_candidates:
            if rotations_left <= 0:
                break
            available = [
                (t, s) for t, s in scores.items()
                if t not in sim_holdings and state.cooldowns.get(t, 0) <= 0
            ]
            if not available:
                break
            available.sort(key=lambda pair: -pair[1])
            best_ticker, best_score = available[0]

            sell_price = prices.get(ticker)
            if sell_price is None:
                continue
            shares_held = sim_holdings[ticker]
            orders.append(Order(
                Side.SELL, ticker, shares_held,
                reason=f"rotation: {ticker} underperformed {cfg.rotation_underperform_cycles} cycles "
                       f"(score {score:.2f} < median {median_score:.2f})",
            ))
            proceeds = shares_held * _fill_price(sell_price, Side.SELL, cfg)
            sim_cash += proceeds
            sim_holdings.pop(ticker, None)

            buy_price = prices.get(best_ticker)
            if buy_price and buy_price > 0:
                target_value = min(proceeds, portfolio_value / cfg.max_positions, sim_cash)
                fill = _fill_price(buy_price, Side.BUY, cfg)
                buy_shares = target_value / fill if fill > 0 else 0.0
                if buy_shares > 0:
                    orders.append(Order(
                        Side.BUY, best_ticker, buy_shares,
                        reason=f"rotation: replacing {ticker} (score {score:.2f}) "
                               f"with {best_ticker} (score {best_score:.2f})",
                    ))
                    sim_cash -= buy_shares * fill
                    sim_holdings[best_ticker] = sim_holdings.get(best_ticker, 0.0) + buy_shares

            rotations_left -= 1

    # 4. Initial fill: deploy remaining slots/cash into top-ranked names.
    slots_available = cfg.max_positions - len(sim_holdings)
    if slots_available > 0 and sim_cash > 0 and len(scores) > 0:
        target_value = portfolio_value / cfg.max_positions
        candidates = [
            (t, s) for t, s in scores.sort_values(ascending=False).items()
            if t not in sim_holdings
        ][:slots_available]

        for ticker, score in candidates:
            if sim_cash <= 0:
                break
            price = prices.get(ticker)
            if price is None:
                continue
            fill = _fill_price(price, Side.BUY, cfg)
            value = min(target_value, sim_cash)
            shares = value / fill if fill > 0 else 0.0
            if shares <= 0:
                continue
            orders.append(Order(
                Side.BUY, ticker, shares,
                reason=f"initial fill: top-ranked (score {score:.2f})",
            ))
            sim_cash -= shares * fill
            sim_holdings[ticker] = sim_holdings.get(ticker, 0.0) + shares

    return orders


def update_state(
    state: PortfolioState,
    orders: list[Order],
    bars_window: dict[str, pd.DataFrame],
    cfg: Config,
    new_day: bool = False,
) -> PortfolioState:
    """Apply a cycle's orders to produce the next PortfolioState. Pure:
    returns a new state, does not mutate the input."""
    prices = _latest_prices(bars_window)
    positions = {t: dict(p) for t, p in state.positions.items()}
    cash = state.cash
    cooldowns = {t: max(c - 1, 0) for t, c in state.cooldowns.items()}
    rotations_today = 0 if new_day else state.rotations_today

    sold_via_rotation: set[str] = set()
    reasons_by_ticker: dict[str, list[str]] = {}
    for order in orders:
        reasons_by_ticker.setdefault(order.ticker, []).append(order.reason)
        price = prices.get(order.ticker)
        if price is None:
            continue
        fill = _fill_price(price, order.side, cfg)
        if order.side == Side.BUY:
            cost = order.shares * fill
            cash -= cost
            existing = positions.get(order.ticker)
            if existing:
                total_shares = existing["shares"] + order.shares
                existing["entry_price"] = (
                    existing["entry_price"] * existing["shares"] + fill * order.shares
                ) / total_shares
                existing["shares"] = total_shares
            else:
                positions[order.ticker] = {"shares": order.shares, "entry_price": fill}
        else:  # SELL
            proceeds = order.shares * fill
            cash += proceeds
            existing = positions.get(order.ticker)
            if existing:
                remaining = existing["shares"] - order.shares
                if remaining <= 1e-9:
                    positions.pop(order.ticker, None)
                    if "rotation:" in order.reason:
                        sold_via_rotation.add(order.ticker)
                        cooldowns[order.ticker] = cfg.cooldown_cycles
                        rotations_today += 1
                else:
                    existing["shares"] = remaining

    scores = _latest_scores(bars_window, cfg)
    median_score = scores.median() if len(scores) else None

    underperform_streaks: dict[str, int] = {}
    for ticker in positions:
        if ticker in reasons_by_ticker and any("initial fill" in r or "rotation: replacing" in r for r in reasons_by_ticker[ticker]):
            underperform_streaks[ticker] = 0  # freshly (re)bought this cycle
            continue
        score = scores.get(ticker)
        prev = state.underperform_streaks.get(ticker, 0)
        if median_score is not None and score is not None and score < median_score:
            underperform_streaks[ticker] = prev + 1
        else:
            underperform_streaks[ticker] = 0

    day_start_value = state.day_start_value
    if new_day:
        day_start_value = cash + sum(p["shares"] * prices.get(t, p["entry_price"]) for t, p in positions.items())

    return PortfolioState(
        cash=cash,
        positions=positions,
        underperform_streaks=underperform_streaks,
        cooldowns=cooldowns,
        rotations_today=rotations_today,
        day_start_value=day_start_value,
    )
