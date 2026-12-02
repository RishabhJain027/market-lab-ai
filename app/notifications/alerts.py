from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from app.core.clock import default_clock


@dataclass
class AlertEvent:
    alert_type: str  # SIGNAL | RISK_BLOCK | STALE_FEED | STOP_TARGET | KILL_SWITCH
    severity: str    # INFO | WARNING | CRITICAL
    symbol: str
    message: str
    created_at: datetime = field(default_factory=default_clock.now_utc)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "alert_type": self.alert_type,
            "severity": self.severity,
            "symbol": self.symbol,
            "message": self.message,
            "created_at": self.created_at.isoformat(),
            "metadata": self.metadata,
        }


class AlertBus:
    """In-process alert buffer & subscriber broadcast helper."""

    def __init__(self, max_items: int = 200) -> None:
        self._history: list[AlertEvent] = []
        self._max_items = max_items

    def emit(self, event: AlertEvent) -> AlertEvent:
        self._history.insert(0, event)
        if len(self._history) > self._max_items:
            self._history = self._history[: self._max_items]
        return event

    def list_recent(self, limit: int = 50) -> list[dict[str, Any]]:
        return [e.to_dict() for e in self._history[:limit]]


alert_bus = AlertBus()
