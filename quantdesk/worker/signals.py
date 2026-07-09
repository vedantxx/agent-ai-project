"""Per-ticker technical features and the cross-sectional composite score.

Two layers:
  1. `compute_features` -- single-ticker indicators (momentum, RSI, MACD
     histogram, volume z-score) computed purely from that ticker's own bar
     history.
  2. `composite_score` -- cross-sectional ranking. Each feature is z-scored
     *across the universe* at every timestamp (so "momentum" means "momentum
     relative to peers right now", not an absolute number) and combined into
     a single weighted score per ticker per timestamp.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from config import Config

FEATURE_COLUMNS = ["momentum", "rsi", "rsi_signal", "macd_hist", "volume_zscore"]


def _rsi(close: pd.Series, period: int) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    rsi = 100 - (100 / (1 + rs))
    return rsi.fillna(50.0)  # neutral RSI when there's not enough history yet


def _macd_histogram(close: pd.Series, fast: int, slow: int, signal: int) -> pd.Series:
    ema_fast = close.ewm(span=fast, adjust=False).mean()
    ema_slow = close.ewm(span=slow, adjust=False).mean()
    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal, adjust=False).mean()
    return macd_line - signal_line


def _volume_zscore(volume: pd.Series, window: int) -> pd.Series:
    roll_mean = volume.rolling(window).mean()
    roll_std = volume.rolling(window).std()
    return (volume - roll_mean) / roll_std.replace(0, np.nan)


def compute_features(df: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    """Compute all signal features for one ticker's bar history."""
    feats = pd.DataFrame(index=df.index)

    mom_cols = []
    for w in cfg.momentum_windows:
        col = f"mom_{w}"
        feats[col] = df["close"].pct_change(w)
        mom_cols.append(col)
    # Combined momentum: simple average across windows. Individual mom_*
    # columns are kept too so the classifier can use them as raw features.
    feats["momentum"] = feats[mom_cols].mean(axis=1)

    feats["rsi"] = _rsi(df["close"], cfg.rsi_period)
    # Mean-reversion adjustment: high RSI (overbought) -> negative signal,
    # low RSI (oversold) -> positive signal. Centered at RSI=50.
    feats["rsi_signal"] = (50.0 - feats["rsi"]) / 50.0

    feats["macd_hist"] = _macd_histogram(df["close"], cfg.macd_fast, cfg.macd_slow, cfg.macd_signal)
    feats["volume_zscore"] = _volume_zscore(df["volume"], cfg.volume_zscore_window)

    return feats


def compute_all_features(bars: dict[str, pd.DataFrame], cfg: Config) -> dict[str, pd.DataFrame]:
    """Apply `compute_features` per ticker."""
    return {ticker: compute_features(df, cfg) for ticker, df in bars.items()}


def _cross_sectional_zscore(panel: pd.DataFrame) -> pd.DataFrame:
    """Z-score each row (timestamp) across columns (tickers). Tickers
    missing a value at a given timestamp are simply excluded from that
    row's mean/std (pandas skipna default) and stay NaN in the output."""
    mean = panel.mean(axis=1)
    std = panel.std(axis=1)
    return panel.sub(mean, axis=0).div(std.replace(0, np.nan), axis=0)


def composite_score(features: dict[str, pd.DataFrame], cfg: Config) -> pd.DataFrame:
    """Combine per-ticker features into one cross-sectional composite score
    per timestamp.

    Returns a DataFrame indexed by timestamp with one column per ticker
    (the actual score), not a single float, because rotation/ranking
    decisions in `engine.py` need the whole universe's scores at once.
    """
    tickers = list(features.keys())
    if not tickers:
        return pd.DataFrame()

    momentum_panel = pd.DataFrame({t: features[t]["momentum"] for t in tickers})
    macd_panel = pd.DataFrame({t: features[t]["macd_hist"] for t in tickers})
    rsi_panel = pd.DataFrame({t: features[t]["rsi_signal"] for t in tickers})
    volume_panel = pd.DataFrame({t: features[t]["volume_zscore"] for t in tickers})

    z_momentum = _cross_sectional_zscore(momentum_panel)
    z_macd = _cross_sectional_zscore(macd_panel)
    z_rsi = _cross_sectional_zscore(rsi_panel)
    z_volume = _cross_sectional_zscore(volume_panel)

    composite = (
        cfg.weight_momentum * z_momentum.fillna(0.0)
        + cfg.weight_macd * z_macd.fillna(0.0)
        + cfg.weight_rsi * z_rsi.fillna(0.0)
        + cfg.weight_volume * z_volume.fillna(0.0)
    )
    return composite
