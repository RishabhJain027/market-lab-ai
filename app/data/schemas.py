from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import Enum
import math
from typing import Any
from pydantic import BaseModel, Field, field_validator


def sanitize_for_json(obj: Any) -> Any:
    """Recursively convert NaN/Inf and numpy/pandas scalars into strict JSON-compliant Python primitives."""
    if obj is None:
        return None
    if isinstance(obj, float):
        return None if (math.isnan(obj) or math.isinf(obj)) else obj
    if isinstance(obj, (int, str, bool)):
        return obj
    if isinstance(obj, dict):
        return {str(k): sanitize_for_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [sanitize_for_json(v) for v in obj]
    if hasattr(obj, "item") and callable(obj.item):
        return sanitize_for_json(obj.item())
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    return obj


class FeedMode(str, Enum):
    REALTIME = "realtime"
    DELAYED = "delayed"
    HISTORICAL = "historical"
    UNOFFICIAL = "unofficial"


class QualityStatus(str, Enum):
    VALID = "valid"
    WARNING = "warning"
    INVALID = "invalid"


class FreshnessState(str, Enum):
    LIVE = "LIVE"
    DELAYED = "DELAYED"
    STALE = "STALE"
    HISTORICAL = "HISTORICAL"
    UNOFFICIAL = "UNOFFICIAL"
    MARKET_CLOSED = "MARKET_CLOSED"


class InstrumentStatus(str, Enum):
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    DELISTED = "DELISTED"


class SignalState(str, Enum):
    BUY_SETUP = "BUY_SETUP"
    SELL_SETUP = "SELL_SETUP"
    HOLD = "HOLD"
    WATCH = "WATCH"
    NO_TRADE = "NO_TRADE"
    EXIT = "EXIT"


class Instrument(BaseModel):
    exchange: str = "NSE"
    symbol: str
    name: str = ""
    instrument_id: str
    isin: str = ""
    sector: str = "UNKNOWN"
    bse_code: str = ""
    yahoo_symbol: str = ""
    series: str = "EQ"
    tick_size: float = 0.05
    lot_size: int = 1
    is_fno: bool = False
    is_index: bool = False
    base_price: float = 0.0
    status: InstrumentStatus = InstrumentStatus.ACTIVE


class NormalizedQuote(BaseModel):
    exchange: str
    symbol: str
    instrument_id: str
    event_type: str = "quote"
    ltp: float
    open: float
    high: float
    low: float
    previous_close: float
    volume: int = 0
    vwap: float | None = None
    bid: float | None = None
    ask: float | None = None
    exchange_timestamp: datetime
    received_at: datetime
    provider: str
    feed_mode: FeedMode
    is_stale: bool = False
    freshness: FreshnessState = FreshnessState.HISTORICAL
    quality_status: QualityStatus = QualityStatus.VALID
    quality_notes: list[str] = Field(default_factory=list)
    provider_event_id: str | None = None

    @field_validator("exchange_timestamp", "received_at")
    @classmethod
    def _require_tz(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("Timestamps must be timezone-aware")
        return v

    @property
    def change_pct(self) -> float:
        if self.previous_close <= 0:
            return 0.0
        return round(((self.ltp - self.previous_close) / self.previous_close) * 100.0, 2)


class Candle(BaseModel):
    exchange: str = "NSE"
    symbol: str
    instrument_id: str = ""
    interval: str  # "1m", "5m", "15m", "1h", "1d"
    timestamp: datetime  # Bar start timestamp (UTC)
    open: float
    high: float
    low: float
    close: float
    volume: int = 0
    provider: str = "sample_replay"
    feed_mode: FeedMode = FeedMode.HISTORICAL
    is_adjusted: bool = True
    is_complete: bool = True
    quality_status: QualityStatus = QualityStatus.VALID


class CorporateAction(BaseModel):
    exchange: str = "NSE"
    symbol: str
    action_type: str  # SPLIT, BONUS, DIVIDEND
    ex_date: date
    ratio_numerator: float = 1.0
    ratio_denominator: float = 1.0
    cash_amount: float = 0.0
    source: str = "reference"


class NewsItem(BaseModel):
    news_id: str
    symbol: str
    headline: str
    publisher: str
    url: str = ""
    published_at: datetime
    retrieved_at: datetime
    event_type: str = "general"
    is_official_filing: bool = False
    is_rumor: bool = False
    high_impact: bool = False
    summary: str = ""


class FundamentalMetric(BaseModel):
    symbol: str
    period: str
    published_at: datetime
    revenue_cr: float | None = None
    ebitda_cr: float | None = None
    operating_margin_pct: float | None = None
    net_profit_cr: float | None = None
    eps: float | None = None
    debt_to_equity: float | None = None
    roe_pct: float | None = None
    roce_pct: float | None = None
    pe: float | None = None
    pb: float | None = None
    promoter_holding_pct: float | None = None
    promoter_pledge_pct: float | None = None
    source: str = "reference"


class ScorecardBreakdown(BaseModel):
    trend_alignment: float = 0.0
    momentum: float = 0.0
    relative_volume: float = 0.0
    relative_strength: float = 0.0
    volatility_suitability: float = 0.0
    setup_quality: float = 0.0
    event_news_risk: float = 0.0
    total_score: float = 0.0
    note: str = "Ranking heuristic only — not a probability of profit"


class SignalCandidate(BaseModel):
    signal_id: str
    strategy_id: str
    strategy_version: str = "1.0.0"
    exchange: str = "NSE"
    symbol: str
    side: str  # BUY | SELL
    status: SignalState
    timeframe: str
    entry_type: str = "stop_limit_or_confirmation"
    current_price: float
    entry_zone: tuple[float, float]
    stop_loss: float
    stop_reason: str
    targets: list[float]
    risk_per_share: float
    reward_risk: float
    suggested_qty: int = 0
    max_planned_loss_inr: float = 0.0
    estimated_charges_inr: float = 0.0
    horizon: str = "swing_5_15d"
    forced_exit_rule: str = "Exit on close below stop or invalidation"
    scorecard: ScorecardBreakdown = Field(default_factory=ScorecardBreakdown)
    ml_probability: float | None = None
    ml_calibration_status: str = "UNVALIDATED"
    ml_horizon: str | None = None
    evidence: list[str] = Field(default_factory=list)
    invalidations: list[str] = Field(default_factory=list)
    block_reasons: list[str] = Field(default_factory=list)
    data_timestamp: datetime
    source: str
    feed_mode: FeedMode
    freshness: FreshnessState
    quality_status: QualityStatus
    created_at: datetime


class RiskDecision(BaseModel):
    approved: bool
    decision: str  # PASS | BLOCK
    reasons: list[str] = Field(default_factory=list)
    adjusted_qty: int = 0
    max_planned_loss_inr: float = 0.0
    estimated_charges_inr: float = 0.0
    checked_at: datetime


class ProviderHealth(BaseModel):
    provider: str
    feed_mode: FeedMode
    is_execution_grade: bool = False
    connected: bool = False
    authenticated: bool = False
    last_success_at: datetime | None = None
    latency_ms: float | None = None
    reconnect_count: int = 0
    rate_limit_errors: int = 0
    last_error: str | None = None


def round_to_tick(price: float, tick_size: float = 0.05) -> float:
    """Round a price to the nearest valid exchange tick size using Decimal arithmetic."""
    if tick_size <= 0:
        return round(price, 2)
    d_price = Decimal(str(price))
    d_tick = Decimal(str(tick_size))
    steps = (d_price / d_tick).quantize(Decimal("1"))
    return float(steps * d_tick)
