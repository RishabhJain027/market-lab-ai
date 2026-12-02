from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class SizingResult:
    quantity: int
    risk_budget_inr: float
    planned_loss_inr: float
    position_value_inr: float
    limiting_factor: str


def calculate_position_size(
    account_equity_inr: float,
    available_cash_inr: float,
    entry_price: float,
    stop_price: float,
    side: str = "BUY",
    risk_fraction: float = 0.005,
    max_single_stock_allocation: float = 0.15,
    avg_daily_volume: float | None = None,
    max_liquidity_participation: float = 0.01,
    lot_size: int = 1,
) -> SizingResult:
    """
    Compute position quantity from risk budget, capped by cash, max stock allocation,
    liquidity participation, and lot size.
    """
    if account_equity_inr <= 0 or available_cash_inr <= 0 or entry_price <= 0:
        return SizingResult(0, 0.0, 0.0, 0.0, "insufficient_capital")

    risk_per_share = (entry_price - stop_price) if side.upper() == "BUY" else (stop_price - entry_price)
    if risk_per_share <= 0:
        return SizingResult(0, 0.0, 0.0, 0.0, "invalid_risk_per_share")

    risk_budget = account_equity_inr * risk_fraction
    qty_by_risk = math.floor(risk_budget / risk_per_share)
    limiting = "risk_budget"

    qty_by_cash = math.floor(available_cash_inr / entry_price)
    if qty_by_cash < qty_by_risk:
        limiting = "available_cash"

    max_pos_val = account_equity_inr * max_single_stock_allocation
    qty_by_alloc = math.floor(max_pos_val / entry_price)
    if qty_by_alloc < min(qty_by_risk, qty_by_cash):
        limiting = "max_single_stock_allocation"

    qty = min(qty_by_risk, qty_by_cash, qty_by_alloc)

    if avg_daily_volume is not None and avg_daily_volume > 0:
        qty_by_liq = math.floor(avg_daily_volume * max_liquidity_participation)
        if qty_by_liq < qty:
            qty = qty_by_liq
            limiting = "liquidity_participation"

    if lot_size > 1:
        qty = (qty // lot_size) * lot_size

    qty = max(0, int(qty))
    return SizingResult(
        quantity=qty,
        risk_budget_inr=round(risk_budget, 2),
        planned_loss_inr=round(qty * risk_per_share, 2),
        position_value_inr=round(qty * entry_price, 2),
        limiting_factor=limiting if qty > 0 else f"zero_qty_{limiting}",
    )
