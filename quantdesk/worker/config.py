"""Central configuration for QuantDesk Phase A.

Single source of truth for universe, feature windows, and risk knobs. Every
other module takes a `Config` instance rather than reading globals, so tests
can swap in cheap synthetic configs.
"""

from __future__ import annotations

from dataclasses import dataclass, field


DEFAULT_UNIVERSE: list[str] = [
    "AAPL", "MSFT", "GOOGL", "AMZN", "NVDA", "META", "TSLA", "JPM", "V", "MA",
    "UNH", "JNJ", "PG", "HD", "KO", "PEP", "WMT", "XOM", "CVX", "MRK",
    "ABBV", "AVGO", "COST", "ORCL", "CRM", "NFLX", "AMD", "INTC", "SPY", "QQQ",
]


@dataclass(frozen=True)
class Config:
    universe: list[str] = field(default_factory=lambda: list(DEFAULT_UNIVERSE))
    benchmark: str = "SPY"

    # Data
    bar_interval: str = "5m"

    # Signal windows, expressed in bars (not minutes). At 5m bars, 78 bars
    # covers one regular 6.5-hour US trading session (6.5h * 60 / 5 = 78).
    momentum_windows: tuple[int, ...] = (12, 36, 78)  # ~1h, ~3h, ~1 session
    rsi_period: int = 14
    macd_fast: int = 12
    macd_slow: int = 26
    macd_signal: int = 9
    volume_zscore_window: int = 20

    # Composite score weights (must sum to 1.0)
    weight_momentum: float = 0.5
    weight_macd: float = 0.2
    weight_rsi: float = 0.15
    weight_volume: float = 0.15

    # Risk / execution
    stop_loss_pct: float = 0.03
    circuit_breaker_pct: float = 0.05
    max_positions: int = 10
    rotation_underperform_cycles: int = 3
    cooldown_cycles: int = 12
    max_rotations_per_day: int = 5
    slippage_bps: float = 5.0

    # Backtest
    initial_cash: float = 100_000.0
