"""Market data fetching.

Wraps yfinance batch downloads and normalizes the result into a
`dict[ticker, DataFrame]` shape that the rest of the pipeline consumes.
Storage is not a concern here -- callers decide whether to cache to parquet
(see `run_phase_a.py --offline`) or hit the network every time.
"""

from __future__ import annotations

import logging

import pandas as pd
import yfinance as yf

logger = logging.getLogger(__name__)

# yfinance intraday intervals only allow small max-missing tolerance before
# a ticker's data is unusable for feature computation (rolling windows need
# contiguous bars). 10% missing is the cutoff called out in the spec.
MAX_MISSING_FRACTION = 0.10
# Only forward-fill gaps up to this many consecutive bars; longer gaps mean
# the ticker was likely halted or delisted mid-window and shouldn't be
# papered over.
MAX_FFILL_RUN = 3


def _split_multi_ticker_frame(raw: pd.DataFrame, tickers: list[str]) -> dict[str, pd.DataFrame]:
    """yfinance returns a single MultiIndex-columned frame for multi-ticker
    downloads; split it into one flat frame per ticker."""
    out: dict[str, pd.DataFrame] = {}
    if isinstance(raw.columns, pd.MultiIndex):
        # yfinance>=0.2 layout: level 0 = field (Open/High/...), level 1 = ticker
        top_level_is_ticker = tickers[0] in raw.columns.get_level_values(0)
        for ticker in tickers:
            try:
                if top_level_is_ticker:
                    df = raw[ticker].copy()
                else:
                    df = raw.xs(ticker, axis=1, level=1).copy()
            except KeyError:
                continue
            out[ticker] = df
    else:
        # Single ticker: yfinance returns flat columns already.
        out[tickers[0]] = raw.copy()
    return out


def _clean_bars(df: pd.DataFrame) -> pd.DataFrame | None:
    """Drop empty rows, forward-fill short gaps, and reject frames with too
    much missing data. Returns None if the frame should be dropped."""
    if df is None or df.empty:
        return None

    df = df.sort_index()
    df.columns = [str(c).lower() for c in df.columns]
    required = {"open", "high", "low", "close", "volume"}
    if not required.issubset(set(df.columns)):
        return None
    df = df[[c for c in ["open", "high", "low", "close", "volume"] if c in df.columns]]

    total_bars = len(df)
    if total_bars == 0:
        return None

    missing_fraction = df["close"].isna().mean()
    if missing_fraction > MAX_MISSING_FRACTION:
        return None

    # Forward-fill only short runs of missing bars; leave long gaps as NaN
    # so they get dropped below instead of silently interpolated.
    df = df.ffill(limit=MAX_FFILL_RUN)
    df = df.dropna(subset=["open", "high", "low", "close", "volume"])

    if len(df) == 0:
        return None
    return df


def fetch_bars(
    tickers: list[str],
    period: str = "60d",
    interval: str = "5m",
) -> dict[str, pd.DataFrame]:
    """Batch-download OHLCV bars for `tickers`.

    Returns only tickers that downloaded successfully and passed the
    missing-data quality bar; failures are logged and skipped rather than
    raised, so one bad ticker doesn't kill the whole universe fetch.
    """
    if not tickers:
        return {}

    try:
        raw = yf.download(
            tickers=tickers,
            period=period,
            interval=interval,
            group_by="ticker",
            auto_adjust=True,
            progress=False,
            threads=True,
        )
    except Exception:
        logger.exception("yfinance batch download failed for %d tickers", len(tickers))
        return {}

    if raw is None or raw.empty:
        logger.warning("yfinance returned no data for period=%s interval=%s", period, interval)
        return {}

    per_ticker = _split_multi_ticker_frame(raw, tickers)

    result: dict[str, pd.DataFrame] = {}
    for ticker in tickers:
        cleaned = _clean_bars(per_ticker.get(ticker))
        if cleaned is None:
            logger.warning("Dropping %s: insufficient/missing bar data", ticker)
            continue
        result[ticker] = cleaned

    return result


def fetch_latest_bars(
    tickers: list[str],
    period: str = "5d",
    interval: str = "5m",
) -> dict[str, pd.DataFrame]:
    """Same shape as `fetch_bars`, tuned for a short lookback window suitable
    for live/near-real-time polling instead of backtesting."""
    return fetch_bars(tickers, period=period, interval=interval)
