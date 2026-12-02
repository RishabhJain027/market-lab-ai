# Data Sources & Provenance Policy

Market Lab AI enforces explicit source and freshness labelling on every quote, candle, API response, and UI card:

- **`sample_replay` (`feed_mode="historical"`, `is_execution_grade=false`)**: Deterministic offline NSE simulation dataset used for testing, backtesting prototyping, and local UI verification.
- **`yahoo_research` (`feed_mode="unofficial"`, `is_execution_grade=false`)**: Uses Yahoo Finance Chart JSON API for research/prototyping only. Never labelled `LIVE` and never used for execution-grade intraday signals.
- **Broker APIs (`dhan`, `kite`, `upstox`, `fyers`)**: Authorised broker endpoints (`is_execution_grade=true`). Require user-supplied credentials in `.env` and appropriate market-data subscriptions.

### Non-Negotiable Rules
1. Never scrape NSE/BSE web pages against terms of use.
2. Never relabel `unofficial` or `historical` feeds as `LIVE`.
3. Never silently forward-fill missing intraday candles.
