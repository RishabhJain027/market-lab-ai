# Market Lab AI

Local-first Indian equity (NSE/BSE) market intelligence, research, backtesting, and paper-trading platform built in Python.

> **Disclaimer:** Market Lab AI is an educational, research, and paper-trading decision-support platform. It is not a SEBI-registered investment adviser or research analyst, does not guarantee profit, and keeps live order execution disabled by default.

## Key Capabilities

- **Indian Market Data & Quality Gate (`app/data/`)**: Canonical NSE/BSE symbol master, UTC internal / `Asia/Kolkata` IST rendering, NSE/BSE session & holiday calendar (`app/core/calendar.py`), corporate-action adjustment (`app/data/corporate_actions.py`), SQLite + Parquet storage, and strict `DataQualityGate` that quarantines malformed bars and labels feed freshness (`LIVE`, `DELAYED`, `STALE`, `HISTORICAL`, `UNOFFICIAL`, `MARKET_CLOSED`).
- **Causal Feature Engineering (`app/features/`)**: Technical indicators (SMA, EMA, ADX, RSI, MACD, ROC, Stochastic, ATR, Bollinger Bands, volatility regime), session VWAP & relative volume, relative strength vs NIFTY 50, market breadth, point-in-time fundamentals, and deduplicated news/filings.
- **Transparent Rule-Based Strategies (`app/strategies/`)**:
  - `trend_pullback_v1` (Daily Swing)
  - `opening_range_breakout_v1` (5m Intraday with 15:15 IST square-off)
  - `vwap_reclaim_v1` (5m Intraday)
  - `relative_strength_momentum_v1` (Daily Swing)
  - `mean_reversion_v1` (Range-bound, separate smaller risk bucket)
- **Fail-Closed Risk Gate (`app/risk/`)**: Structure/ATR stops, risk-budget position sizing capped by cash/allocation/liquidity, concentration limits, daily loss lock, manual kill switch, and fail-closed `BLOCK` on exceptions or stale/invalid data.
- **Realistic Indian Backtesting (`app/research/`)**: Bar-by-bar simulation with next-bar open execution, gap-through-stop fills, conservative same-bar stop/target ambiguity, Indian statutory charges (STT, GST, exchange txn, SEBI fee, stamp duty, brokerage), slippage, walk-forward validation, and Monte Carlo resampling.
- **Leakage-Free ML Pipeline (`app/ml/`)**: Chronological splits with purge/embargo, +1R before -1R barrier labels, Logistic Regression / Random Forest / HistGradientBoosting baselines, validation-only Platt/Isotonic calibration, `UNVALIDATED` probability suppression, and PSI drift monitoring.
- **Persistent Paper Trading (`app/execution/`)**: SQLite-backed virtual portfolio, idempotent orders, conservative fills, and an explicit `LiveBrokerDisabledStub`.
- **FastAPI + WebSocket Backend & 10-View Streamlit Terminal (`app/api/`, `app/dashboard/`)**.

## Quick Start

```bash
# 1. Copy environment template
cp .env.example .env

# 2. Seed local research data (SQLite + Parquet)
python scripts/seed_sample_data.py

# 3. Start FastAPI backend (localhost only)
uvicorn app.main:app --host 127.0.0.1 --port 8000

# 4. Start Streamlit dashboard (in another terminal)
streamlit run app/dashboard/streamlit_app.py

# 5. Run automated tests
pytest
```

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [Data Sources & Licensing](docs/DATA_SOURCES.md)
- [Risk Policy](docs/RISK_POLICY.md)
- [Model Card](docs/MODEL_CARD.md)
