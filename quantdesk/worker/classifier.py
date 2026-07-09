"""ML layer: predicts next-bar direction from the same signal features used
by the rule-based composite score.

HONESTY REQUIREMENT (per project spec): report walk-forward accuracy as-is.
Next-5-minute-bar direction is close to a coin flip; 50-55% accuracy is the
expected, credible result. A number much higher than that on this feature
set would indicate a leakage bug, not skill -- don't be tempted to "fix" it
upward.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import Pipeline, make_pipeline
from sklearn.preprocessing import StandardScaler

from config import Config
from signals import compute_all_features


def feature_columns(cfg: Config) -> list[str]:
    """Raw per-ticker feature columns fed to the classifier -- the same
    signal features `signals.py` computes, not the cross-sectional
    composite score."""
    mom_cols = [f"mom_{w}" for w in cfg.momentum_windows]
    return mom_cols + ["rsi", "macd_hist", "volume_zscore"]


def build_dataset(bars: dict[str, pd.DataFrame], cfg: Config) -> tuple[pd.DataFrame, pd.Series, pd.Series]:
    """Pool per-ticker (features, label) rows into one dataset.

    Label: 1 if next bar's close > current bar's close, else 0. Rows are
    tagged with their timestamp so callers can sort chronologically before
    a time-series split (tickers share near-identical timestamps since they
    all trade on the same market clock).
    """
    cols = feature_columns(cfg)
    features_by_ticker = compute_all_features(bars, cfg)

    frames = []
    for ticker, df in bars.items():
        feats = features_by_ticker[ticker]
        label = (df["close"].shift(-1) > df["close"]).astype(int)
        combined = feats[cols].copy()
        combined["label"] = label
        combined["timestamp"] = combined.index
        combined = combined.dropna()
        if not combined.empty:
            frames.append(combined)

    if not frames:
        empty = pd.DataFrame(columns=cols)
        return empty, pd.Series(dtype=int), pd.Series(dtype="datetime64[ns]")

    pooled = pd.concat(frames, ignore_index=True)
    X = pooled[cols]
    y = pooled["label"]
    timestamps = pooled["timestamp"]
    return X, y, timestamps


def _new_pipeline() -> Pipeline:
    return make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))


def walk_forward_validate(bars: dict[str, pd.DataFrame], cfg: Config | None = None, n_splits: int = 5) -> dict:
    """TimeSeriesSplit walk-forward validation.

    Returns per-split accuracy, the mean, and a majority-class baseline
    computed the same walk-forward way (fit majority class on the train
    fold, "predict" it for the whole test fold) so the comparison is fair.
    """
    cfg = cfg or Config()
    X, y, timestamps = build_dataset(bars, cfg)

    if len(X) < n_splits + 1:
        return {
            "split_accuracies": [],
            "mean_accuracy": None,
            "baseline_accuracies": [],
            "mean_baseline": None,
            "n_samples": len(X),
            "note": "insufficient data for walk-forward validation",
        }

    order = np.argsort(timestamps.values)
    X = X.iloc[order].reset_index(drop=True)
    y = y.iloc[order].reset_index(drop=True)

    tscv = TimeSeriesSplit(n_splits=n_splits)
    split_accuracies = []
    baseline_accuracies = []

    for train_idx, test_idx in tscv.split(X):
        X_train, X_test = X.iloc[train_idx], X.iloc[test_idx]
        y_train, y_test = y.iloc[train_idx], y.iloc[test_idx]

        pipe = _new_pipeline()
        pipe.fit(X_train, y_train)
        preds = pipe.predict(X_test)
        split_accuracies.append(float((preds == y_test.values).mean()))

        majority_class = y_train.mode().iloc[0]
        baseline_preds = np.full(len(y_test), majority_class)
        baseline_accuracies.append(float((baseline_preds == y_test.values).mean()))

    return {
        "split_accuracies": split_accuracies,
        "mean_accuracy": float(np.mean(split_accuracies)),
        "baseline_accuracies": baseline_accuracies,
        "mean_baseline": float(np.mean(baseline_accuracies)),
        "n_samples": len(X),
    }


def train_final(bars: dict[str, pd.DataFrame], cfg: Config | None = None) -> Pipeline:
    """Fit on the full available dataset -- used to produce a model for
    live predict_proba_up calls, not for reporting accuracy."""
    cfg = cfg or Config()
    X, y, _ = build_dataset(bars, cfg)
    pipe = _new_pipeline()
    pipe.fit(X, y)
    return pipe


def predict_proba_up(pipeline: Pipeline, features: pd.Series, cfg: Config | None = None) -> float:
    """P(next bar closes up) for a single ticker's current feature row."""
    cfg = cfg or Config()
    cols = feature_columns(cfg)
    row = features[cols].to_frame().T
    proba = pipeline.predict_proba(row)[0]
    classes = list(pipeline.classes_)
    return float(proba[classes.index(1)])
