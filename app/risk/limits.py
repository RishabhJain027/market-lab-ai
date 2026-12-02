from __future__ import annotations

from dataclasses import dataclass, field
from app.core.config import get_settings


@dataclass
class RiskLimits:
    initial_capital_inr: float = 500000.0
    risk_per_trade_fraction: float = 0.005
    mean_reversion_risk_fraction: float = 0.0025
    max_total_open_risk_fraction: float = 0.02
    max_daily_loss_fraction: float = 0.015
    max_open_positions: int = 5
    max_single_stock_allocation: float = 0.15
    max_sector_allocation: float = 0.35
    max_liquidity_participation: float = 0.01
    allow_averaging_down: bool = False
    allow_martingale: bool = False
    allow_short_equity_cnc: bool = False
    block_on_stale_data: bool = True
    block_on_market_closed_intraday: bool = True
    block_on_high_impact_event: bool = True
    kill_switch_active: bool = False

    @classmethod
    def from_config(cls) -> "RiskLimits":
        cfg = get_settings().risk_limits_config()
        valid_fields = {f for f in cls.__dataclass_fields__}
        filtered = {k: v for k, v in cfg.items() if k in valid_fields}
        return cls(**filtered)


@dataclass
class PortfolioSnapshot:
    equity_inr: float
    available_cash_inr: float
    realised_pnl_today_inr: float = 0.0
    unrealised_pnl_inr: float = 0.0
    open_positions_count: int = 0
    open_symbols: set[str] = field(default_factory=set)
    open_planned_risk_inr: float = 0.0
    sector_exposure_inr: dict[str, float] = field(default_factory=dict)
    kill_switch_active: bool = False
    daily_loss_locked: bool = False
