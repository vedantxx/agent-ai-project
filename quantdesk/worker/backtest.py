"""Replay loop: steps through historical bars calling the same `decide()`
used for live trading, applies the resulting orders, and records an equity
curve + trade log. This is deliberately *not* a vectorized backtester --
it calls the real decision function bar-by-bar so backtest results are a
genuine rehearsal of live behavior, not an approximation of it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np
import pandas as pd

from config import Config
from engine import Order, PortfolioState, Side, decide, new_portfolio_state, update_state

TRADING_MINUTES_PER_DAY = 390  # 6.5h regular US session
TRADING_DAYS_PER_YEAR = 252


def _bars_per_year(cfg: Config) -> float:
    match = re.match(r"(\d+)m", cfg.bar_interval)
    bar_minutes = int(match.group(1)) if match else 5
    bars_per_day = TRADING_MINUTES_PER_DAY / bar_minutes
    return bars_per_day * TRADING_DAYS_PER_YEAR


def _align(bars: dict[str, pd.DataFrame]) -> tuple[list[pd.Timestamp], dict[str, pd.DataFrame]]:
    union_index = sorted(set().union(*(df.index for df in bars.values())))
    aligned = {t: df.reindex(union_index).ffill() for t, df in bars.items()}
    return union_index, aligned


def run_backtest(
    bars: dict[str, pd.DataFrame],
    cfg: Config,
    initial_cash: float | None = None,
    window_size: int | None = None,
) -> dict:
    """Replay `decide()` across the full history.

    `window_size` bounds how many trailing bars are handed to `decide()`
    each cycle -- large enough for indicators (momentum/RSI/MACD/volume
    z-score) to stabilize, small enough to keep the bar-by-bar replay fast.
    This mirrors what a live system would actually have available (a
    trailing window, not the full future-inclusive history).
    """
    cfg = cfg or Config()
    initial_cash = initial_cash if initial_cash is not None else cfg.initial_cash
    window_size = window_size or (max(cfg.momentum_windows) + 50)

    if not bars:
        raise ValueError("run_backtest: no bars provided")

    timestamps, aligned = _align(bars)
    required_cols = ["open", "high", "low", "close", "volume"]

    state = new_portfolio_state(initial_cash)
    equity_records: list[tuple[pd.Timestamp, float]] = []
    trade_log: list[dict] = []
    current_day = None

    for i in range(window_size, len(timestamps)):
        ts = timestamps[i]
        start = i - window_size + 1
        bars_window: dict[str, pd.DataFrame] = {}
        for ticker, df in aligned.items():
            window = df.iloc[start : i + 1]
            if window[required_cols].isna().any().any():
                continue  # ticker doesn't have a clean window yet (e.g. late start)
            bars_window[ticker] = window

        if len(bars_window) < 2:
            continue

        day = ts.date()
        new_day = current_day is not None and day != current_day
        current_day = day

        orders = decide(bars_window, state, cfg)

        for order in orders:
            df = bars_window.get(order.ticker)
            price = float(df["close"].iloc[-1]) if df is not None else None
            pnl = None
            if order.side == Side.SELL and order.ticker in state.positions and price is not None:
                slip = cfg.slippage_bps / 10_000
                fill = price * (1 - slip)
                entry = state.positions[order.ticker]["entry_price"]
                pnl = (fill - entry) * order.shares
            trade_log.append({
                "timestamp": ts,
                "side": order.side.value,
                "ticker": order.ticker,
                "shares": order.shares,
                "price": price,
                "reason": order.reason,
                "pnl": pnl,
            })

        state = update_state(state, orders, bars_window, cfg, new_day=new_day)

        prices = {t: float(df["close"].iloc[-1]) for t, df in bars_window.items()}
        value = state.cash + sum(
            pos["shares"] * prices.get(t, pos["entry_price"]) for t, pos in state.positions.items()
        )
        equity_records.append((ts, value))

    equity = pd.Series(dict(equity_records)).sort_index()
    trade_log_df = pd.DataFrame(trade_log)
    metrics = compute_metrics(equity, trade_log_df, _bars_per_year(cfg))

    benchmark_metrics = None
    benchmark_equity = None
    if cfg.benchmark in bars and len(equity) > 0:
        benchmark_equity = buy_and_hold(aligned[cfg.benchmark], initial_cash, equity.index[0], equity.index[-1])
        benchmark_metrics = compute_metrics(benchmark_equity, pd.DataFrame(), _bars_per_year(cfg))

    return {
        "equity_curve": equity,
        "trade_log": trade_log_df,
        "metrics": metrics,
        "benchmark_equity": benchmark_equity,
        "benchmark_metrics": benchmark_metrics,
        "final_state": state,
    }


def buy_and_hold(df: pd.DataFrame, initial_cash: float, start_ts: pd.Timestamp, end_ts: pd.Timestamp) -> pd.Series:
    window = df.loc[start_ts:end_ts]
    window = window.dropna(subset=["close"])
    if window.empty:
        return pd.Series(dtype=float)
    shares = initial_cash / float(window["close"].iloc[0])
    return shares * window["close"]


def compute_metrics(equity: pd.Series, trade_log: pd.DataFrame, bars_per_year: float) -> dict:
    if equity.empty or len(equity) < 2:
        return {
            "total_return": np.nan, "cagr": np.nan, "sharpe": np.nan, "sortino": np.nan,
            "max_drawdown": np.nan, "win_rate": np.nan, "num_trades": 0,
        }

    returns = equity.pct_change().dropna()
    total_return = float(equity.iloc[-1] / equity.iloc[0] - 1)

    elapsed_days = (equity.index[-1] - equity.index[0]).total_seconds() / 86400
    years = elapsed_days / 365.25
    if years > 0 and equity.iloc[0] > 0:
        cagr = float((equity.iloc[-1] / equity.iloc[0]) ** (1 / years) - 1)
    else:
        cagr = np.nan

    ret_std = returns.std()
    sharpe = float(returns.mean() / ret_std * np.sqrt(bars_per_year)) if ret_std > 0 else np.nan

    downside = returns[returns < 0]
    downside_std = downside.std()
    sortino = float(returns.mean() / downside_std * np.sqrt(bars_per_year)) if len(downside) > 1 and downside_std > 0 else np.nan

    running_max = equity.cummax()
    drawdown = equity / running_max - 1
    max_drawdown = float(drawdown.min())

    if trade_log is not None and not trade_log.empty and "side" in trade_log.columns:
        sells = trade_log[trade_log["side"] == "SELL"].dropna(subset=["pnl"])
        num_trades = int(len(sells))
        win_rate = float((sells["pnl"] > 0).mean()) if num_trades > 0 else np.nan
    else:
        num_trades = 0
        win_rate = np.nan

    return {
        "total_return": total_return,
        "cagr": cagr,
        "sharpe": sharpe,
        "sortino": sortino,
        "max_drawdown": max_drawdown,
        "win_rate": win_rate,
        "num_trades": num_trades,
    }


def format_comparison_table(strategy: dict, benchmark: dict | None) -> str:
    rows = [
        ("Total Return", "total_return", "{:.2%}"),
        ("CAGR", "cagr", "{:.2%}"),
        ("Sharpe (ann.)", "sharpe", "{:.2f}"),
        ("Sortino (ann.)", "sortino", "{:.2f}"),
        ("Max Drawdown", "max_drawdown", "{:.2%}"),
        ("Win Rate", "win_rate", "{:.2%}"),
        ("Num Trades", "num_trades", "{:d}"),
    ]
    lines = [f"{'Metric':<16}{'Strategy':>14}{'Benchmark (' + 'SPY' + ')':>18}"]
    lines.append("-" * 48)
    for label, key, fmt in rows:
        s_val = strategy.get(key, np.nan)
        b_val = benchmark.get(key, np.nan) if benchmark else np.nan
        try:
            s_str = fmt.format(s_val) if s_val is not None and not (isinstance(s_val, float) and np.isnan(s_val)) else "N/A"
        except (ValueError, TypeError):
            s_str = "N/A"
        try:
            b_str = fmt.format(b_val) if b_val is not None and not (isinstance(b_val, float) and np.isnan(b_val)) else "N/A"
        except (ValueError, TypeError):
            b_str = "N/A"
        lines.append(f"{label:<16}{s_str:>14}{b_str:>18}")
    return "\n".join(lines)
