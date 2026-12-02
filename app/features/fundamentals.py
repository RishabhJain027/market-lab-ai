from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path

from app.core.clock import Clock
from app.core.config import get_settings
from app.data.schemas import FundamentalMetric


def load_reference_fundamentals(path: Path | None = None) -> list[FundamentalMetric]:
    settings = get_settings()
    p = path or (settings.reference_path / "sample_fundamentals.json")
    if not p.exists():
        return []
    raw = json.loads(p.read_text(encoding="utf-8"))
    return [FundamentalMetric.model_validate(item) for item in raw]


def get_point_in_time_fundamental(
    metrics: list[FundamentalMetric], symbol: str, as_of: datetime
) -> FundamentalMetric | None:
    """Return only the most recent fundamental record whose `published_at <= as_of` (no leakage)."""
    as_of_utc = Clock.ensure_utc(as_of)
    eligible = [
        m
        for m in metrics
        if m.symbol.upper() == symbol.upper() and Clock.ensure_utc(m.published_at) <= as_of_utc
    ]
    if not eligible:
        return None
    eligible.sort(key=lambda m: Clock.ensure_utc(m.published_at), reverse=True)
    return eligible[0]
