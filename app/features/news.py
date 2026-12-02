from __future__ import annotations

from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
import defusedxml.ElementTree as ET

from app.core.clock import Clock, default_clock
from app.core.config import get_settings
from app.data.schemas import NewsItem


EVENT_KEYWORDS = {
    "results": ["quarter", "q1", "q2", "q3", "q4", "ebitda", "profit", "results"],
    "order_win": ["order", "contract", "epc", "awarded", "deal", "partnership"],
    "regulatory_action": ["sebi", "usfda", "rbi", "penalty", "observation", "notice", "show cause"],
    "merger": ["merger", "acquisition", "demerger", "buyout", "restructuring"],
    "dividend": ["dividend", "interim dividend", "final dividend"],
    "split": ["split", "bonus"],
    "management_change": ["ceo", "cfo", "md", "resigns", "appointed"],
}


def classify_event_type(headline: str) -> str:
    low = headline.lower()
    for etype, kws in EVENT_KEYWORDS.items():
        if any(kw in low for kw in kws):
            return etype
    return "general"


def deduplicate_news(items: list[NewsItem]) -> list[NewsItem]:
    """Deduplicate syndicated headlines by normalized symbol + headline prefix."""
    seen: set[tuple[str, str]] = set()
    out: list[NewsItem] = []
    for item in sorted(items, key=lambda x: (not x.is_official_filing, Clock.ensure_utc(x.published_at))):
        norm = "".join(ch for ch in item.headline.lower() if ch.isalnum() or ch.isspace()).strip()[:64]
        key = (item.symbol.upper(), norm)
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def load_reference_news(path: Path | None = None) -> list[NewsItem]:
    settings = get_settings()
    p = path or (settings.reference_path / "sample_news.json")
    if not p.exists():
        return []
    raw = json.loads(p.read_text(encoding="utf-8"))
    return [NewsItem.model_validate(item) for item in raw]


def has_active_high_impact_event(
    news_items: list[NewsItem], symbol: str, as_of: datetime, lookback_hours: int = 48
) -> tuple[bool, list[NewsItem]]:
    """Return True if an official, non-rumor high-impact event occurred within `lookback_hours` before `as_of`."""
    as_of_utc = Clock.ensure_utc(as_of)
    cutoff = as_of_utc - timedelta(hours=lookback_hours)
    hits = [
        n
        for n in news_items
        if n.symbol.upper() == symbol.upper()
        and not n.is_rumor
        and n.high_impact
        and cutoff <= Clock.ensure_utc(n.published_at) <= as_of_utc
    ]
    return len(hits) > 0, hits


def parse_rss_items(xml_text: str, symbol: str, publisher_fallback: str = "RSS Feed") -> list[NewsItem]:
    """Parse RSS 2.0 XML securely with defusedxml into timestamped, classified NewsItem records."""
    root = ET.fromstring(xml_text)
    now_utc = default_clock.now_utc()
    parsed: list[NewsItem] = []
    for idx, item in enumerate(root.findall(".//item")):
        title = (item.findtext("title") or "").strip()
        if not title:
            continue
        link = (item.findtext("link") or "").strip()
        pub_raw = (item.findtext("pubDate") or "").strip()
        source_el = item.find("source")
        publisher = (source_el.text.strip() if source_el is not None and source_el.text else publisher_fallback)
        try:
            pub_dt = parsedate_to_datetime(pub_raw)
            if pub_dt.tzinfo is None:
                pub_dt = pub_dt.replace(tzinfo=timezone.utc)
            pub_dt = pub_dt.astimezone(timezone.utc)
        except Exception:
            pub_dt = now_utc

        etype = classify_event_type(title)
        parsed.append(
            NewsItem(
                news_id=f"RSS_{symbol.upper()}_{int(pub_dt.timestamp())}_{idx}",
                symbol=symbol.upper(),
                headline=title,
                publisher=publisher,
                url=link,
                published_at=pub_dt,
                retrieved_at=now_utc,
                event_type=etype,
                is_official_filing=("nse" in publisher.lower() or "bse" in publisher.lower()),
                is_rumor=False,
                high_impact=(etype in {"regulatory_action", "results", "merger"}),
                summary=title,
            )
        )
    return deduplicate_news(parsed)
