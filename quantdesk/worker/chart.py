"""Equity-curve chart output for the Phase A proof command."""
from __future__ import annotations

from pathlib import Path

import matplotlib
matplotlib.use("Agg")  # headless — no display needed
import matplotlib.pyplot as plt
import pandas as pd


def save_equity_chart(
    equity: pd.Series,
    benchmark: pd.Series | None,
    path: str | Path,
    title: str = "QuantDesk Phase A — strategy vs SPY buy-hold (paper, 5-min bars)",
) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    fig, ax = plt.subplots(figsize=(11, 5.5))
    ax.plot(equity.index, equity.values, label="Strategy (rotation engine)", linewidth=1.4)
    if benchmark is not None and len(benchmark) > 0:
        ax.plot(benchmark.index, benchmark.values, label="SPY buy-hold", linewidth=1.4, alpha=0.85)
    ax.set_title(title)
    ax.set_ylabel("Portfolio value ($)")
    ax.legend(loc="upper left")
    ax.grid(alpha=0.25)
    fig.autofmt_xdate()
    fig.text(
        0.99, 0.01,
        "Educational paper-trading simulation — not financial advice",
        ha="right", fontsize=7, alpha=0.6,
    )
    fig.tight_layout()
    fig.savefig(path, dpi=140)
    plt.close(fig)
    return path
