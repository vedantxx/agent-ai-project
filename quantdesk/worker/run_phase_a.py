#!/usr/bin/env python3
"""THE PROOF COMMAND for QuantDesk Phase A.

Fetches (or loads cached) bar data, walk-forward validates the classifier,
runs the backtest against the composite-score/rotation engine, and prints a
comparison against SPY buy-and-hold. Exits 0 and prints
"PHASE A PROOF: PASS" if the whole pipeline runs end-to-end -- this is a
plumbing/integration proof, not a claim that the strategy is profitable.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import pandas as pd

from backtest import format_comparison_table, run_backtest
from classifier import walk_forward_validate
from config import Config
from data import fetch_bars

CACHE_DIR = Path(__file__).parent / "cache"
CACHE_MAX_AGE_SECONDS = 24 * 60 * 60  # 1 day


def _cache_path(ticker: str) -> Path:
    return CACHE_DIR / f"{ticker}.parquet"


def load_bars(cfg: Config, offline: bool, period: str = "60d") -> dict[str, pd.DataFrame]:
    CACHE_DIR.mkdir(exist_ok=True)

    if offline:
        bars = {}
        for ticker in cfg.universe:
            path = _cache_path(ticker)
            if path.exists():
                bars[ticker] = pd.read_parquet(path)
        if not bars:
            print("No cached data found in ./cache/ -- run once without --offline first.", file=sys.stderr)
            sys.exit(1)
        print(f"[offline] Loaded {len(bars)}/{len(cfg.universe)} tickers from cache.")
        return bars

    # Reuse cache if fresh (<1 day old) even in online mode, to avoid
    # hammering yfinance on repeated runs during development.
    fresh_cached: dict[str, pd.DataFrame] = {}
    stale_or_missing: list[str] = []
    now = time.time()
    for ticker in cfg.universe:
        path = _cache_path(ticker)
        if path.exists() and (now - path.stat().st_mtime) < CACHE_MAX_AGE_SECONDS:
            fresh_cached[ticker] = pd.read_parquet(path)
        else:
            stale_or_missing.append(ticker)

    fetched: dict[str, pd.DataFrame] = {}
    if stale_or_missing:
        print(f"Fetching {len(stale_or_missing)} tickers from yfinance (period={period}, interval={cfg.bar_interval})...")
        fetched = fetch_bars(stale_or_missing, period=period, interval=cfg.bar_interval)
        for ticker, df in fetched.items():
            df.to_parquet(_cache_path(ticker))
        missing = set(stale_or_missing) - set(fetched.keys())
        if missing:
            print(f"WARNING: yfinance returned no usable data for: {sorted(missing)}", file=sys.stderr)

    bars = {**fresh_cached, **fetched}
    print(f"Loaded {len(bars)}/{len(cfg.universe)} tickers ({len(fresh_cached)} cached, {len(fetched)} fetched).")
    return bars


def print_walk_forward_table(results: dict) -> None:
    print("\n=== Walk-Forward Classifier Validation (TimeSeriesSplit, 5 folds) ===")
    if not results.get("split_accuracies"):
        print(f"  {results.get('note', 'no results')} (n_samples={results.get('n_samples', 0)})")
        return
    print(f"  {'Split':<8}{'Accuracy':>12}{'Baseline':>12}")
    for i, (acc, base) in enumerate(zip(results["split_accuracies"], results["baseline_accuracies"]), 1):
        print(f"  {i:<8}{acc:>11.2%} {base:>11.2%}")
    print(f"  {'Mean':<8}{results['mean_accuracy']:>11.2%} {results['mean_baseline']:>11.2%}")
    print(f"  (n_samples={results['n_samples']})")
    print("  Honest expectation: next-5m-bar direction is close to a coin flip;")
    print("  50-55% accuracy is a credible result, not a bug.")


def main() -> int:
    parser = argparse.ArgumentParser(description="QuantDesk Phase A proof command")
    parser.add_argument("--offline", action="store_true", help="Use cached parquet data instead of hitting yfinance")
    parser.add_argument("--period", default="60d", help="yfinance lookback period (default 60d)")
    args = parser.parse_args()

    cfg = Config()

    print(f"Universe: {len(cfg.universe)} tickers")
    bars = load_bars(cfg, offline=args.offline, period=args.period)

    if len(bars) < 3:
        print(f"ERROR: only {len(bars)} tickers loaded, need at least a handful to run.", file=sys.stderr)
        return 1

    print("\n=== Classifier: walk-forward validation ===")
    wf_results = walk_forward_validate(bars, cfg)
    print_walk_forward_table(wf_results)

    print("\n=== Backtest: rotation/composite-score engine vs SPY buy-hold ===")
    result = run_backtest(bars, cfg)
    equity = result["equity_curve"]
    if equity.empty:
        print("ERROR: backtest produced no equity curve (insufficient bars after warmup).", file=sys.stderr)
        return 1

    print(f"  Cycles simulated: {len(equity)}")
    print(f"  Window: {equity.index[0]} -> {equity.index[-1]}")
    print(f"  Trades: {len(result['trade_log'])}")
    print()
    print(format_comparison_table(result["metrics"], result["benchmark_metrics"]))

    from chart import save_equity_chart
    chart_path = save_equity_chart(
        equity, result.get("benchmark_equity"), Path(__file__).parent / "output" / "equity_curve.png"
    )
    print(f"\n  Equity chart: {chart_path}")

    print("\nPHASE A PROOF: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
