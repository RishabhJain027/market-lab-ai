from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CostBreakdown:
    turnover_inr: float
    brokerage_inr: float
    stt_inr: float
    exchange_txn_inr: float
    sebi_fee_inr: float
    stamp_duty_inr: float
    gst_inr: float
    total_charges_inr: float


def compute_indian_equity_leg_cost(
    price: float,
    quantity: int,
    side: str,
    product: str = "CNC",
    brokerage_per_order_inr: float = 20.0,
    intraday_brokerage_pct: float = 0.0003,
) -> CostBreakdown:
    """
    Estimate Indian cash-equity statutory and brokerage charges for a single order leg.

    Rates reflect standard Indian equity cash-segment structure (NSE):
    - Delivery (CNC): STT 0.1% on buy & sell, Stamp duty 0.015% on buy, Brokerage 0 (discount delivery) or configurable.
    - Intraday (MIS): STT 0.025% on sell, Stamp duty 0.003% on buy, Brokerage min(₹20, 0.03%).
    - Exchange txn: 0.00297% on turnover, SEBI fee: 0.0001% on turnover.
    - GST: 18% on (brokerage + exchange txn + SEBI fee).
    """
    if price <= 0 or quantity <= 0:
        return CostBreakdown(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    turnover = price * quantity
    side_u = side.upper()
    prod_u = product.upper()

    if prod_u == "MIS":
        brokerage = min(brokerage_per_order_inr, turnover * intraday_brokerage_pct)
        stt = round(turnover * 0.00025, 2) if side_u == "SELL" else 0.0
        stamp = round(turnover * 0.00003, 2) if side_u == "BUY" else 0.0
    else:
        brokerage = 0.0 if brokerage_per_order_inr == 20.0 else min(brokerage_per_order_inr, turnover * 0.001)
        stt = round(turnover * 0.001, 2)
        stamp = round(turnover * 0.00015, 2) if side_u == "BUY" else 0.0

    ex_txn = turnover * 0.0000297
    sebi = turnover * 0.000001
    gst = (brokerage + ex_txn + sebi) * 0.18
    total = brokerage + stt + ex_txn + sebi + stamp + gst

    return CostBreakdown(
        turnover_inr=round(turnover, 2),
        brokerage_inr=round(brokerage, 2),
        stt_inr=round(stt, 2),
        exchange_txn_inr=round(ex_txn, 2),
        sebi_fee_inr=round(sebi, 4),
        stamp_duty_inr=round(stamp, 2),
        gst_inr=round(gst, 2),
        total_charges_inr=round(total, 2),
    )


def compute_round_trip_cost(
    entry_price: float,
    exit_price: float,
    quantity: int,
    product: str = "CNC",
    slippage_bps: float = 5.0,
) -> tuple[float, float]:
    """Return (total_statutory_and_brokerage_charges_inr, estimated_slippage_inr)."""
    buy_cost = compute_indian_equity_leg_cost(entry_price, quantity, "BUY", product=product)
    sell_cost = compute_indian_equity_leg_cost(exit_price, quantity, "SELL", product=product)
    total_charges = round(buy_cost.total_charges_inr + sell_cost.total_charges_inr, 2)
    slippage = round(((entry_price + exit_price) * quantity) * (slippage_bps / 10000.0), 2)
    return total_charges, slippage
