from __future__ import annotations

from app.core.config import get_settings


class LiveTradingDisabledError(PermissionError):
    """Raised whenever live broker execution is attempted while disabled in MVP."""


class LiveBrokerDisabledStub:
    """
    Safety guard enforcing Non-Negotiable Rules 5 & 6:
    - Never place a live order in the MVP.
    - No live order without explicit user confirmation, second risk-gate approval, and compliance sign-off.
    """

    def __init__(self) -> None:
        settings = get_settings()
        self.live_enabled = bool(settings.live_trading_enabled)

    def submit_live_order(self, *args, **kwargs):
        raise LiveTradingDisabledError(
            "Live broker order execution is explicitly DISABLED in this MVP. "
            "Use PaperBroker for simulated trading."
        )
