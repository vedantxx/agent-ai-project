# QuantDesk

A paper-trading quant signal engine + backtester. Phase A: pure Python, no
database -- storage is deliberately deferred so the decision logic (the
part worth getting right first) isn't entangled with persistence.

## What Phase A is

- **`signals.py`** -- per-ticker technical features (multi-window momentum,
  RSI, MACD histogram, volume z-score), combined into a cross-sectional
  composite score: each feature is z-scored *across the universe* at every
  timestamp, then weighted (momentum 50%, MACD 20%, RSI mean-reversion 15%,
  volume 15%).
- **`classifier.py`** -- a Logistic Regression baseline that predicts
  next-5-minute-bar direction from the same features, walk-forward
  validated with `TimeSeriesSplit`. See "Honest classifier expectations"
  below -- this is not where the edge is supposed to come from.
- **`engine.py`** -- the parity core: one pure function, `decide()`, that
  takes a trailing bars window and portfolio state and returns orders. It
  runs a fixed priority order every cycle: circuit breaker -> stop-loss ->
  rotation -> initial fill. This same function is meant to be called by
  both the backtester and (later) a live trading loop, so backtest and
  live behavior can't drift apart.
- **`backtest.py`** -- replays `decide()` bar-by-bar over historical data,
  applies fills with slippage, and reports total return, CAGR, Sharpe,
  Sortino, max drawdown, and win rate against a SPY buy-and-hold benchmark
  over the same window.
- **`run_phase_a.py`** -- the proof command: fetches data, runs the
  walk-forward classifier validation, runs the backtest, prints both, and
  exits 0 with `PHASE A PROOF: PASS` if the whole pipeline completed.

Storage is swappable by construction: `PortfolioState` is a plain
dataclass with no I/O, and `docker-compose.yml` provisions a Postgres
instance that isn't wired to anything yet. Persisting `PortfolioState` and
the trade log is future work, not a Phase A concern.

## Setup

```bash
cd quantdesk/worker
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Proof command

```bash
python run_phase_a.py                 # fetch live data via yfinance (falls back to a 1-day parquet cache)
python run_phase_a.py --offline       # use only what's already cached in ./cache/
```

## Tests

```bash
pytest tests/ -q
```

All engine tests use synthetic bars -- no network access required.

## Honest classifier expectations

The classifier predicts next-5-minute-bar direction from momentum/RSI/MACD/
volume features. This is close to a coin flip: **50-55% walk-forward
accuracy is the expected, credible result**, reported against a
majority-class baseline computed the same walk-forward way. A number much
higher than that on this feature set would indicate a bug (most likely
leakage across the train/test boundary), not skill. The composite-score
engine in `engine.py`/`signals.py` is the primary decision-making signal
for Phase A; the classifier exists to demonstrate a proper walk-forward ML
evaluation, not to be the alpha source.

## Measured results (2026-07-09, 60 days of 5-min bars, 30-name universe)

Classifier walk-forward (TimeSeriesSplit, 5 folds, n=138,060): **50.16% mean
accuracy vs 49.73% baseline** — the honest near-coin-flip result expected at
this timescale; no leakage red flags.

Backtest, 4,552 cycles (2026-04-15 → 2026-07-09), $100k paper, 349 closed trades:

| Metric | Strategy | SPY buy-hold |
|---|---|---|
| Total return | **8.03%** | 7.77% |
| Sharpe (ann.) | 1.73 | **2.49** |
| Sortino (ann.) | 2.30 | **3.10** |
| Max drawdown | -7.43% | **-4.85%** |
| Win rate | 36.96% | — |

Honest read: the rotation engine beat SPY on raw return and **lost on every
risk-adjusted measure** — more volatility, deeper drawdown for +26bps. The
~37% win rate is normal for momentum systems (many small losses, fewer larger
wins). These numbers are the baseline Phase B+ iterates against, not a claim
of alpha.

![Equity curve — strategy vs SPY](worker/output/equity_curve.png)

The curve tells the honest story better than the table: the strategy led for
most of the window (peak ~$116k mid-June) and gave the lead back in the final
week — momentum systems bleed in choppy tape. Chart regenerates on every
`run_phase_a.py` run.
