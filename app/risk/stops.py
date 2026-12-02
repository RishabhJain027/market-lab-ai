from __future__ import annotations

from app.data.schemas import round_to_tick


def compute_risk_per_share(entry_price: float, stop_price: float, side: str = "BUY") -> float:
    """Compute positive risk per share; returns <= 0 if stop is invalid for the side."""
    if side.upper() == "BUY":
        return round(entry_price - stop_price, 4)
    return round(stop_price - entry_price, 4)


def compute_atr_stop(
    entry_price: float, atr: float, multiplier: float = 1.5, side: str = "BUY", tick_size: float = 0.05
) -> float:
    raw = entry_price - multiplier * atr if side.upper() == "BUY" else entry_price + multiplier * atr
    return round_to_tick(max(tick_size, raw), tick_size)


def compute_trailing_stop(
    current_stop: float,
    current_price: float,
    atr: float,
    multiplier: float = 2.0,
    side: str = "BUY",
    tick_size: float = 0.05,
) -> float:
    """Ratchet stop only in the direction of profit (never widen risk)."""
    if side.upper() == "BUY":
        candidate = round_to_tick(current_price - multiplier * atr, tick_size)
        return max(current_stop, candidate)
    candidate = round_to_tick(current_price + multiplier * atr, tick_size)
    return min(current_stop, candidate)
