from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

import pandas as pd

from app.core.clock import Clock, default_clock
from app.core.config import get_settings
from app.data.schemas import (
    Candle,
    FeedMode,
    FreshnessState,
    FundamentalMetric,
    Instrument,
    NewsItem,
    NormalizedQuote,
    QualityStatus,
    SignalCandidate,
)


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS instruments (
    instrument_id TEXT PRIMARY KEY,
    exchange TEXT NOT NULL,
    symbol TEXT NOT NULL,
    name TEXT,
    isin TEXT,
    sector TEXT,
    series TEXT,
    tick_size REAL NOT NULL,
    lot_size INTEGER NOT NULL,
    status TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(exchange, symbol)
);

CREATE TABLE IF NOT EXISTS quotes_raw (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,
    provider_event_id TEXT,
    exchange TEXT NOT NULL,
    symbol TEXT NOT NULL,
    raw_payload TEXT NOT NULL,
    received_at TEXT NOT NULL,
    UNIQUE(provider, provider_event_id)
);

CREATE TABLE IF NOT EXISTS quotes_normalized (
    exchange TEXT NOT NULL,
    symbol TEXT NOT NULL,
    instrument_id TEXT NOT NULL,
    ltp REAL NOT NULL,
    open REAL NOT NULL,
    high REAL NOT NULL,
    low REAL NOT NULL,
    previous_close REAL NOT NULL,
    volume INTEGER NOT NULL,
    vwap REAL,
    bid REAL,
    ask REAL,
    exchange_timestamp TEXT NOT NULL,
    received_at TEXT NOT NULL,
    provider TEXT NOT NULL,
    feed_mode TEXT NOT NULL,
    freshness TEXT NOT NULL,
    is_stale INTEGER NOT NULL,
    quality_status TEXT NOT NULL,
    quality_notes TEXT,
    PRIMARY KEY (exchange, symbol)
);

CREATE TABLE IF NOT EXISTS candles (
    exchange TEXT NOT NULL,
    symbol TEXT NOT NULL,
    interval TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    open REAL NOT NULL,
    high REAL NOT NULL,
    low REAL NOT NULL,
    close REAL NOT NULL,
    volume INTEGER NOT NULL,
    provider TEXT NOT NULL,
    feed_mode TEXT NOT NULL,
    is_adjusted INTEGER NOT NULL DEFAULT 1,
    is_complete INTEGER NOT NULL DEFAULT 1,
    quality_status TEXT NOT NULL DEFAULT 'valid',
    PRIMARY KEY (exchange, symbol, interval, timestamp)
);

CREATE TABLE IF NOT EXISTS corporate_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    exchange TEXT NOT NULL,
    symbol TEXT NOT NULL,
    action_type TEXT NOT NULL,
    ex_date TEXT NOT NULL,
    ratio_numerator REAL NOT NULL,
    ratio_denominator REAL NOT NULL,
    cash_amount REAL NOT NULL,
    source TEXT NOT NULL,
    UNIQUE(exchange, symbol, action_type, ex_date)
);

CREATE TABLE IF NOT EXISTS news_items (
    news_id TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    headline TEXT NOT NULL,
    publisher TEXT NOT NULL,
    url TEXT,
    published_at TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    event_type TEXT NOT NULL,
    is_official_filing INTEGER NOT NULL,
    is_rumor INTEGER NOT NULL,
    high_impact INTEGER NOT NULL,
    summary TEXT
);

CREATE TABLE IF NOT EXISTS fundamentals (
    symbol TEXT NOT NULL,
    period TEXT NOT NULL,
    published_at TEXT NOT NULL,
    metric_json TEXT NOT NULL,
    source TEXT NOT NULL,
    PRIMARY KEY (symbol, period)
);

CREATE TABLE IF NOT EXISTS features (
    instrument_id TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    feature_version TEXT NOT NULL,
    values_json TEXT NOT NULL,
    PRIMARY KEY (instrument_id, timeframe, timestamp, feature_version)
);

CREATE TABLE IF NOT EXISTS signals (
    signal_id TEXT PRIMARY KEY,
    strategy_id TEXT NOT NULL,
    strategy_version TEXT NOT NULL,
    exchange TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    status TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    data_timestamp TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    idempotency_key TEXT UNIQUE NOT NULL,
    mode TEXT NOT NULL, -- PAPER | LIVE_DISABLED
    exchange TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    order_type TEXT NOT NULL,
    product TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    filled_qty INTEGER NOT NULL DEFAULT 0,
    limit_price REAL,
    stop_loss REAL,
    target_price REAL,
    strategy_id TEXT,
    signal_id TEXT,
    status TEXT NOT NULL,
    reject_reason TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fills (
    fill_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    exchange TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    fill_price REAL NOT NULL,
    charges_inr REAL NOT NULL,
    slippage_inr REAL NOT NULL,
    is_simulated INTEGER NOT NULL DEFAULT 1,
    filled_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS positions (
    exchange TEXT NOT NULL,
    symbol TEXT NOT NULL,
    product TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    avg_price REAL NOT NULL,
    stop_loss REAL,
    target_price REAL,
    strategy_id TEXT,
    realised_pnl_inr REAL NOT NULL DEFAULT 0.0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (exchange, symbol, product)
);

CREATE TABLE IF NOT EXISTS paper_account (
    account_id TEXT PRIMARY KEY,
    initial_capital_inr REAL NOT NULL,
    cash_inr REAL NOT NULL,
    realised_pnl_today_inr REAL NOT NULL DEFAULT 0.0,
    trading_date TEXT NOT NULL,
    daily_loss_locked INTEGER NOT NULL DEFAULT 0,
    kill_switch_active INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS risk_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    strategy_id TEXT,
    decision TEXT NOT NULL, -- PASS | BLOCK
    reasons_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS model_runs (
    run_id TEXT PRIMARY KEY,
    model_name TEXT NOT NULL,
    model_version TEXT NOT NULL,
    train_start TEXT NOT NULL,
    train_end TEXT NOT NULL,
    validation_end TEXT NOT NULL,
    dataset_version TEXT NOT NULL,
    metrics_json TEXT NOT NULL,
    params_json TEXT NOT NULL,
    artifact_hash TEXT,
    calibration_status TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS system_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    component TEXT NOT NULL,
    level TEXT NOT NULL,
    event_type TEXT NOT NULL,
    message TEXT NOT NULL,
    metadata_json TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quarantined_data (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    data_type TEXT NOT NULL,
    symbol TEXT NOT NULL,
    reasons_json TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


class MarketStorage:
    """Local-first SQLite + Parquet storage manager."""

    def __init__(self, db_path: Path | None = None, parquet_dir: Path | None = None) -> None:
        settings = get_settings()
        self.db_path = db_path or settings.db_path
        self.parquet_dir = parquet_dir or settings.parquet_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.parquet_dir.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)

    # --- Instruments ---
    def upsert_instruments(self, instruments: list[Instrument]) -> int:
        now = default_clock.now_utc().isoformat()
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT INTO instruments (
                    instrument_id, exchange, symbol, name, isin, sector, series,
                    tick_size, lot_size, status, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(instrument_id) DO UPDATE SET
                    name=excluded.name, sector=excluded.sector, status=excluded.status,
                    tick_size=excluded.tick_size, lot_size=excluded.lot_size, updated_at=excluded.updated_at
                """,
                [
                    (
                        i.instrument_id,
                        i.exchange,
                        i.symbol,
                        i.name,
                        i.isin,
                        i.sector,
                        i.series,
                        i.tick_size,
                        i.lot_size,
                        i.status.value,
                        now,
                    )
                    for i in instruments
                ],
            )
        return len(instruments)

    # --- Quotes ---
    def save_raw_quote(
        self, provider: str, exchange: str, symbol: str, payload: dict[str, Any], provider_event_id: str | None = None
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO quotes_raw (
                    provider, provider_event_id, exchange, symbol, raw_payload, received_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    provider,
                    provider_event_id,
                    exchange,
                    symbol,
                    json.dumps(payload, default=str),
                    default_clock.now_utc().isoformat(),
                ),
            )

    def upsert_normalized_quote(self, q: NormalizedQuote) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO quotes_normalized (
                    exchange, symbol, instrument_id, ltp, open, high, low, previous_close,
                    volume, vwap, bid, ask, exchange_timestamp, received_at, provider,
                    feed_mode, freshness, is_stale, quality_status, quality_notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(exchange, symbol) DO UPDATE SET
                    ltp=excluded.ltp, open=excluded.open, high=excluded.high, low=excluded.low,
                    previous_close=excluded.previous_close, volume=excluded.volume, vwap=excluded.vwap,
                    bid=excluded.bid, ask=excluded.ask, exchange_timestamp=excluded.exchange_timestamp,
                    received_at=excluded.received_at, provider=excluded.provider,
                    feed_mode=excluded.feed_mode, freshness=excluded.freshness,
                    is_stale=excluded.is_stale, quality_status=excluded.quality_status,
                    quality_notes=excluded.quality_notes
                """,
                (
                    q.exchange,
                    q.symbol,
                    q.instrument_id,
                    q.ltp,
                    q.open,
                    q.high,
                    q.low,
                    q.previous_close,
                    q.volume,
                    q.vwap,
                    q.bid,
                    q.ask,
                    Clock.ensure_utc(q.exchange_timestamp).isoformat(),
                    Clock.ensure_utc(q.received_at).isoformat(),
                    q.provider,
                    q.feed_mode.value,
                    q.freshness.value,
                    1 if q.is_stale else 0,
                    q.quality_status.value,
                    json.dumps(q.quality_notes),
                ),
            )

    def get_latest_quote(self, exchange: str, symbol: str) -> NormalizedQuote | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM quotes_normalized WHERE exchange=? AND symbol=?",
                (exchange.upper(), symbol.upper()),
            ).fetchone()
        if row is None:
            return None
        return NormalizedQuote(
            exchange=row["exchange"],
            symbol=row["symbol"],
            instrument_id=row["instrument_id"],
            ltp=row["ltp"],
            open=row["open"],
            high=row["high"],
            low=row["low"],
            previous_close=row["previous_close"],
            volume=row["volume"],
            vwap=row["vwap"],
            bid=row["bid"],
            ask=row["ask"],
            exchange_timestamp=datetime.fromisoformat(row["exchange_timestamp"]),
            received_at=datetime.fromisoformat(row["received_at"]),
            provider=row["provider"],
            feed_mode=FeedMode(row["feed_mode"]),
            freshness=FreshnessState(row["freshness"]),
            is_stale=bool(row["is_stale"]),
            quality_status=QualityStatus(row["quality_status"]),
            quality_notes=json.loads(row["quality_notes"] or "[]"),
        )

    def list_latest_quotes(self) -> list[NormalizedQuote]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM quotes_normalized ORDER BY symbol").fetchall()
        out: list[NormalizedQuote] = []
        for row in rows:
            out.append(
                NormalizedQuote(
                    exchange=row["exchange"],
                    symbol=row["symbol"],
                    instrument_id=row["instrument_id"],
                    ltp=row["ltp"],
                    open=row["open"],
                    high=row["high"],
                    low=row["low"],
                    previous_close=row["previous_close"],
                    volume=row["volume"],
                    vwap=row["vwap"],
                    bid=row["bid"],
                    ask=row["ask"],
                    exchange_timestamp=datetime.fromisoformat(row["exchange_timestamp"]),
                    received_at=datetime.fromisoformat(row["received_at"]),
                    provider=row["provider"],
                    feed_mode=FeedMode(row["feed_mode"]),
                    freshness=FreshnessState(row["freshness"]),
                    is_stale=bool(row["is_stale"]),
                    quality_status=QualityStatus(row["quality_status"]),
                    quality_notes=json.loads(row["quality_notes"] or "[]"),
                )
            )
        return out

    # --- Candles (SQLite + Parquet) ---
    def save_candles(self, candles: list[Candle], also_write_parquet: bool = True) -> int:
        if not candles:
            return 0
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT INTO candles (
                    exchange, symbol, interval, timestamp, open, high, low, close,
                    volume, provider, feed_mode, is_adjusted, is_complete, quality_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(exchange, symbol, interval, timestamp) DO UPDATE SET
                    open=excluded.open, high=excluded.high, low=excluded.low, close=excluded.close,
                    volume=excluded.volume, provider=excluded.provider, feed_mode=excluded.feed_mode,
                    is_adjusted=excluded.is_adjusted, is_complete=excluded.is_complete,
                    quality_status=excluded.quality_status
                """,
                [
                    (
                        c.exchange,
                        c.symbol,
                        c.interval,
                        Clock.ensure_utc(c.timestamp).isoformat(),
                        c.open,
                        c.high,
                        c.low,
                        c.close,
                        c.volume,
                        c.provider,
                        c.feed_mode.value,
                        1 if c.is_adjusted else 0,
                        1 if c.is_complete else 0,
                        c.quality_status.value,
                    )
                    for c in candles
                ],
            )
        if also_write_parquet:
            grouped: dict[tuple[str, str, str], list[Candle]] = {}
            for c in candles:
                grouped.setdefault((c.exchange, c.symbol, c.interval), []).append(c)
            for (ex, sym, iv), items in grouped.items():
                self._write_candles_parquet(ex, sym, iv, items)
        return len(candles)

    def _write_candles_parquet(self, exchange: str, symbol: str, interval: str, candles: list[Candle]) -> None:
        part_dir = self.parquet_dir / f"exchange={exchange}" / f"interval={interval}"
        part_dir.mkdir(parents=True, exist_ok=True)
        safe_sym = symbol.replace(" ", "_").replace("&", "_")
        file_path = part_dir / f"{safe_sym}.parquet"

        new_df = pd.DataFrame([
            {
                "timestamp": Clock.ensure_utc(c.timestamp),
                "open": c.open,
                "high": c.high,
                "low": c.low,
                "close": c.close,
                "volume": c.volume,
                "provider": c.provider,
                "feed_mode": c.feed_mode.value,
                "is_complete": c.is_complete,
            }
            for c in candles
        ])
        if file_path.exists():
            try:
                existing = pd.read_parquet(file_path)
                combined = pd.concat([existing, new_df], ignore_index=True)
                combined = combined.drop_duplicates(subset=["timestamp"], keep="last").sort_values("timestamp")
            except ImportError:
                return
        else:
            combined = new_df.sort_values("timestamp")
        try:
            combined.to_parquet(file_path, index=False)
        except ImportError:
            return

    def load_candles_df(
        self, exchange: str, symbol: str, interval: str, limit: int | None = None
    ) -> pd.DataFrame:
        with self.connect() as conn:
            query = """
                SELECT exchange, symbol, interval, timestamp, open, high, low, close, volume, provider, feed_mode, is_adjusted, is_complete, quality_status
                FROM candles
                WHERE exchange=? AND symbol=? AND interval=?
                ORDER BY timestamp ASC
            """
            rows = conn.execute(query, (exchange.upper(), symbol.upper(), interval)).fetchall()
        if not rows:
            return pd.DataFrame()
        df = pd.DataFrame([dict(r) for r in rows])
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        df["is_adjusted"] = df["is_adjusted"].astype(bool)
        df["is_complete"] = df["is_complete"].astype(bool)
        if limit is not None and len(df) > limit:
            df = df.iloc[-limit:].reset_index(drop=True)
        return df

    # --- Quarantine & Audit ---
    def quarantine(self, data_type: str, symbol: str, reasons: list[str], payload: dict[str, Any]) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO quarantined_data (data_type, symbol, reasons_json, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    data_type,
                    symbol,
                    json.dumps(reasons),
                    json.dumps(payload, default=str),
                    default_clock.now_utc().isoformat(),
                ),
            )

    def log_system_event(
        self, component: str, level: str, event_type: str, message: str, metadata: dict[str, Any] | None = None
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO system_events (component, level, event_type, message, metadata_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    component,
                    level,
                    event_type,
                    message,
                    json.dumps(metadata or {}, default=str),
                    default_clock.now_utc().isoformat(),
                ),
            )

    def get_system_events(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM system_events ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    # --- Signals & Risk Events ---
    def save_signal(self, signal: SignalCandidate) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO signals (
                    signal_id, strategy_id, strategy_version, exchange, symbol, side,
                    status, timeframe, payload_json, data_timestamp, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    signal.signal_id,
                    signal.strategy_id,
                    signal.strategy_version,
                    signal.exchange,
                    signal.symbol,
                    signal.side,
                    signal.status.value,
                    signal.timeframe,
                    signal.model_dump_json(),
                    Clock.ensure_utc(signal.data_timestamp).isoformat(),
                    Clock.ensure_utc(signal.created_at).isoformat(),
                ),
            )

    def list_signals(self, status: str | None = None, limit: int = 100) -> list[SignalCandidate]:
        with self.connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT payload_json FROM signals WHERE status=? ORDER BY created_at DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT payload_json FROM signals ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [SignalCandidate.model_validate_json(r["payload_json"]) for r in rows]

    def log_risk_event(self, symbol: str, strategy_id: str | None, decision: str, reasons: list[str]) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO risk_events (symbol, strategy_id, decision, reasons_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (symbol, strategy_id, decision, json.dumps(reasons), default_clock.now_utc().isoformat()),
            )

    def list_risk_events(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM risk_events ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    # --- News & Fundamentals ---
    def save_news(self, items: list[NewsItem]) -> int:
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT OR REPLACE INTO news_items (
                    news_id, symbol, headline, publisher, url, published_at, retrieved_at,
                    event_type, is_official_filing, is_rumor, high_impact, summary
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        n.news_id,
                        n.symbol.upper(),
                        n.headline,
                        n.publisher,
                        n.url,
                        Clock.ensure_utc(n.published_at).isoformat(),
                        Clock.ensure_utc(n.retrieved_at).isoformat(),
                        n.event_type,
                        1 if n.is_official_filing else 0,
                        1 if n.is_rumor else 0,
                        1 if n.high_impact else 0,
                        n.summary,
                    )
                    for n in items
                ],
            )
        return len(items)

    def list_news(self, symbol: str | None = None, limit: int = 50) -> list[NewsItem]:
        with self.connect() as conn:
            if symbol:
                rows = conn.execute(
                    "SELECT * FROM news_items WHERE symbol=? ORDER BY published_at DESC LIMIT ?",
                    (symbol.upper(), limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM news_items ORDER BY published_at DESC LIMIT ?", (limit,)
                ).fetchall()
        return [
            NewsItem(
                news_id=r["news_id"],
                symbol=r["symbol"],
                headline=r["headline"],
                publisher=r["publisher"],
                url=r["url"] or "",
                published_at=datetime.fromisoformat(r["published_at"]),
                retrieved_at=datetime.fromisoformat(r["retrieved_at"]),
                event_type=r["event_type"],
                is_official_filing=bool(r["is_official_filing"]),
                is_rumor=bool(r["is_rumor"]),
                high_impact=bool(r["high_impact"]),
                summary=r["summary"] or "",
            )
            for r in rows
        ]

    def save_fundamentals(self, metrics: list[FundamentalMetric]) -> int:
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT OR REPLACE INTO fundamentals (symbol, period, published_at, metric_json, source)
                VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (
                        m.symbol.upper(),
                        m.period,
                        Clock.ensure_utc(m.published_at).isoformat(),
                        m.model_dump_json(),
                        m.source,
                    )
                    for m in metrics
                ],
            )
        return len(metrics)

    def list_fundamentals(self, symbol: str | None = None) -> list[FundamentalMetric]:
        with self.connect() as conn:
            if symbol:
                rows = conn.execute(
                    "SELECT metric_json FROM fundamentals WHERE symbol=? ORDER BY published_at DESC",
                    (symbol.upper(),),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT metric_json FROM fundamentals ORDER BY published_at DESC"
                ).fetchall()
        return [FundamentalMetric.model_validate_json(r["metric_json"]) for r in rows]

    # --- Model Runs ---
    def save_model_run(self, run: dict[str, Any]) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO model_runs (
                    run_id, model_name, model_version, train_start, train_end, validation_end,
                    dataset_version, metrics_json, params_json, artifact_hash, calibration_status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run["run_id"],
                    run["model_name"],
                    run["model_version"],
                    run["train_start"],
                    run["train_end"],
                    run["validation_end"],
                    run["dataset_version"],
                    json.dumps(run.get("metrics", {})),
                    json.dumps(run.get("params", {})),
                    run.get("artifact_hash", ""),
                    run.get("calibration_status", "UNVALIDATED"),
                    run.get("created_at", default_clock.now_utc().isoformat()),
                ),
            )

    def list_model_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM model_runs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["metrics"] = json.loads(d.pop("metrics_json") or "{}")
            d["params"] = json.loads(d.pop("params_json") or "{}")
            out.append(d)
        return out
