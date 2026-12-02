# MARKET LAB AI
## Engineering Blueprint for an Indian Equity Market Intelligence, Research, Backtesting & Paper-Trading Platform

**Project type:** Open-source, local-first, AI/ML-assisted market intelligence platform  
**Primary market:** NSE + BSE cash equities; index monitoring  
**Initial mode:** Read-only analytics + paper trading  
**Later mode:** Broker-connected order preview and explicitly approved execution  
**Primary language:** Python  
**Document status:** Project specification / implementation blueprint  
**Target:** A reliable, auditable student/developer project — not a profit guarantee

---

## 0. Executive summary

Market Lab AI is a local-first platform that ingests Indian market data, validates and stores it, computes technical/fundamental/market-regime features, evaluates multiple transparent strategies, and presents ranked trade setups with entry zones, invalidation levels, stop-loss, targets, position sizing, risk/reward, evidence and data freshness.

It should answer questions such as:

- Which NSE/BSE stocks are showing a technically valid setup today?
- Which stocks have unusual volume, relative strength, sector strength or volatility?
- What is the current trend and market regime?
- What entry, stop and target levels follow from the selected strategy?
- What is the maximum rupee risk for a proposed quantity?
- How did this exact strategy perform on unseen historical data after brokerage, taxes, slippage and gaps?
- Is the feed current, stale, incomplete or inconsistent?
- Why did the engine produce BUY, SELL, HOLD or NO TRADE?

**Core principle:** the platform is a decision-support and research system. A model score is not a promise, a stop is not a guaranteed fill, and a backtest is not a forecast. The product must be allowed to say **NO TRADE** whenever data quality, liquidity, risk or evidence is inadequate.

### Non-negotiable design rules

1. Never label unofficial Yahoo Finance/NSE website scraping as a guaranteed real-time exchange feed.
2. Every quote and signal must show source, exchange, timestamp, delay/freshness and quality status.
3. Never silently forward-fill missing intraday prices or use future data in historical features.
4. Never train and test on randomly shuffled time-series rows.
5. Never place a live order in the MVP. Paper trading is the default.
6. No live order without explicit user confirmation and a second risk-gate approval.
7. Keep API secrets out of source code, notebooks, logs, screenshots and Git history.
8. Do not scrape websites against their terms or redistribute exchange data without the required rights.
9. Every signal must be reproducible from versioned inputs, strategy parameters and model version.
10. If data is stale, the market is closed, a symbol is suspended, or the risk engine fails, block the signal.

---

## 1. Review of the two starting repositories

### 1.1 `heysanjeevv/market-lab`

Repository: <https://github.com/heysanjeevv/market-lab>

The README describes a free MIT-licensed local dashboard for the Indian market. It runs on the user's computer, calculates locally and uses public data sources. Its described features include:

- Smart Money view for F&O stocks, strongest/weakest movers, sector chips and market structure labels.
- Sector map comparing sectors against Nifty over daily, weekly and monthly windows.
- Charts from 1-minute to daily intervals, with swing-rule signals, stops and targets.
- Company research notes using NSE filings, quarterly results, valuation and peer comparisons.
- Swing Lab with 23 swing strategies and roughly five years of daily history.
- Data sources listed in the README: NSE public website, Yahoo Finance, Google News RSS and Wikipedia.
- Windows batch installer and local browser dashboard; Python 3.10+; initial setup downloads daily history for roughly 520 NSE stocks.

**How to use it in this project**

Use this repository as the first working Indian-market baseline. Clone it, run it unchanged, inspect its data pipeline and calculations, and record a reproducible baseline before adding features. Reuse or adapt modules only after reviewing their source, dependencies, licence and data-source terms. Keep upstream attribution and licence notices.

**Important limitations to validate in code, not assume away**

- Public website endpoints and Yahoo Finance chart endpoints are not equivalent to a contracted exchange-grade live feed.
- “Live tiles” in a dashboard do not automatically mean tick-by-tick or guaranteed real-time data.
- Validate symbol mapping, corporate-action adjustment, missing candles, timezone handling, rate limits and NSE/BSE coverage.
- The README's five-year daily dataset is useful for swing research, but is not enough by itself to validate intraday execution strategies.
- Review how the 23 strategies avoid look-ahead bias, survivorship bias, unrealistic fills and transaction-cost omissions.
- Check whether historical prices are adjusted consistently for splits, bonuses and dividends.
- Verify all data usage rights before making the dashboard public or redistributing its data.

### 1.2 `Jakeschincariol/day-trader-skill`

Repository: <https://github.com/Jakeschincariol/day-trader-skill>

The README describes an MIT-licensed collection of 11 Python-based day-trading skills. It includes scanner, news monitor, entry timer, exit planner, Monte Carlo-style time-machine/replay, risk manager, position sizing, broker ticket, alerts and earnings analysis. It uses public US-oriented data sources such as Yahoo Finance, Nasdaq symbol lists, SEC EDGAR and House Clerk records. The README states that paper trading is the default and that orders require explicit approval.

**How to use it in this project**

Port the *workflow concepts*, not its US market assumptions:

`scanner -> news/context -> entry trigger -> exit plan -> replay/backtest -> position size -> risk gate -> paper order -> alerts`

Adapt all of the following for India:

- NSE/BSE instrument master, symbols, exchange segments and trading sessions.
- IST timezone, Indian market holidays, special sessions and pre-open/closing sessions.
- Indian corporate announcements, results, shareholding disclosures and exchange filings.
- Indian brokerage APIs, tick sizes, lot sizes, circuit limits, market protection and order types.
- Indian costs: brokerage, STT, exchange transaction charges, GST, SEBI charges, stamp duty and applicable taxes.
- Indian cash-equity settlement and broker-specific product/order rules.

Do not use US tickers, Nasdaq universes, SEC filing assumptions or US market hours in the Indian engine.

### 1.3 Integration recommendation

Do not merge both repositories blindly. Keep the upstream repositories as separate references/submodules initially. Build a clean adapter layer and a common internal data schema. The Indian Market Lab becomes the market-data and dashboard foundation; the day-trader workflow becomes the strategy lifecycle and risk-control inspiration.

Suggested first commands:

```bash
git clone https://github.com/heysanjeevv/market-lab.git
git clone https://github.com/Jakeschincariol/day-trader-skill.git

# Run and inspect Market Lab independently first.
# Then inspect the day-trader-skill Python scripts and tests.
```

Before copying code, read each repository's `LICENSE`, README, dependency files and relevant source files. MIT permits broad reuse subject to its notice requirements, but dependencies may have different licences.

---

## 2. Product scope and feature roadmap

### Phase 1 — Reliable Indian market dashboard

- NSE and BSE cash-equity watchlists.
- NIFTY 50, NIFTY BANK, NIFTY NEXT 50, NIFTY MIDCAP indices and relevant sector indices.
- Quote cards: LTP, previous close, open, high, low, volume, VWAP, percentage change and timestamp.
- Candlestick charts: 1m/5m/15m/1h/1D, only where provider entitlement supports the interval.
- Market breadth: advances/declines, new highs/lows, sector strength and volume leaders.
- Stock search, watchlists, filters and favourites.
- Data-source health indicator and market-open/closed status.
- Historical EOD data ingestion and local database.

### Phase 2 — Signal and research engine

- Trend, momentum, volatility, volume and relative-strength indicators.
- Strategy rules with explainable conditions.
- BUY / SELL / HOLD / WATCH / NO TRADE classification.
- Entry zone, invalidation, stop, targets, reward:risk and position sizing.
- News and corporate-announcement context.
- Company overview, quarterly financial trends and valuation context.
- Signal history and audit trail.

### Phase 3 — Quant research, ML and backtesting

- Walk-forward validation and out-of-sample testing.
- Multiple strategy families and parameter sensitivity tests.
- ML probability estimates with calibration.
- Market-regime classifier.
- Monte Carlo trade-sequence analysis and bootstrap confidence intervals.
- Realistic transaction costs, slippage, gaps, partial fills and liquidity constraints.
- Strategy comparison and experiment tracking.

### Phase 4 — Paper trading

- Virtual portfolio and cash ledger.
- Simulated market/limit orders with conservative fill assumptions.
- Order lifecycle and trade journal.
- Stop/target alerts and end-of-day square-off rules where relevant.
- P&L, drawdown, win rate, expectancy, profit factor and exposure dashboard.
- Daily loss lock and kill switch.

### Phase 5 — Optional broker integration

Only after the read-only and paper-trading stages are stable:

- Broker OAuth/token flow and encrypted secrets.
- Account/positions/funds read-only sync.
- Preview order ticket with quantity, price, estimated charges and worst-case risk.
- Explicit human approval for every live order.
- Broker-side order status reconciliation and idempotency.
- Compliance review of current SEBI/exchange/broker requirements.
- Start with one broker and one simple cash-equity order type; do not add options, leverage, shorting or unattended execution in the first live release.

---

## 3. System architecture

```text
                  EXTERNAL DATA PROVIDERS
      ┌─────────────────────────────────────────────┐
      │ Broker WebSocket / REST APIs                │
      │ NSE/BSE authorised data products & filings  │
      │ Yahoo Finance (research/fallback only)      │
      │ News RSS / company announcements           │
      │ Fundamentals / corporate actions           │
      └──────────────────────┬──────────────────────┘
                             │
                    PROVIDER ADAPTERS
      ┌──────────────────────▼──────────────────────┐
      │ Auth, rate limits, retries, reconnect       │
      │ Symbol mapping, timezone, source timestamps │
      │ Schema validation, deduplication             │
      └──────────────────────┬──────────────────────┘
                             │
                     DATA QUALITY GATE
      ┌──────────────────────▼──────────────────────┐
      │ Freshness / missing bars / stale feed       │
      │ OHLCV sanity / duplicate ticks              │
      │ Exchange calendar / corporate actions      │
      │ Quarantine invalid data; emit health events │
      └──────────────────────┬──────────────────────┘
                             │
                     STORAGE + EVENT BUS
      ┌──────────────────────▼──────────────────────┐
      │ SQLite initially; DuckDB for analytics      │
      │ Parquet historical partitions               │
      │ Redis optional for live cache/pub-sub       │
      │ Raw immutable data + normalized tables      │
      └──────────────────────┬──────────────────────┘
                             │
                     FEATURE ENGINEERING
      ┌──────────────────────▼──────────────────────┐
      │ OHLCV, VWAP, EMA/SMA, RSI, ATR, ADX         │
      │ Relative strength, breadth, volatility      │
      │ Volume profile proxies, gaps, pivots        │
      │ Fundamentals, news/event features           │
      └──────────────────────┬──────────────────────┘
                             │
                   STRATEGY + MODEL ENSEMBLE
      ┌──────────────────────▼──────────────────────┐
      │ Rule-based strategies                       │
      │ ML ranking / probability / regime model     │
      │ News/event context                          │
      │ Calibration + uncertainty + abstention      │
      └──────────────────────┬──────────────────────┘
                             │
                      RISK GATE
      ┌──────────────────────▼──────────────────────┐
      │ Position sizing / max loss / exposure       │
      │ Liquidity / spread / volatility filters     │
      │ Daily loss lock / concentration limits      │
      │ Data-health and market-session checks       │
      └──────────────────────┬──────────────────────┘
                             │
               ┌─────────────┴─────────────┐
               │                           │
        SIGNAL & ALERTS               PAPER EXECUTOR
               │                           │
      ┌────────▼─────────┐       ┌─────────▼─────────┐
      │ FastAPI backend  │       │ Simulated orders  │
      │ Streamlit UI     │       │ Positions / fills │
      │ WebSocket UI     │       │ Ledger / journal  │
      │ Charts & reports │       └───────────────────┘
      └──────────────────┘
               │
       OPTIONAL LATER STAGE
      ┌────────▼────────────────────────────────────┐
      │ Broker adapter -> preview -> risk recheck   │
      │ -> human confirmation -> broker API         │
      │ -> reconcile broker order/trade updates     │
      └─────────────────────────────────────────────┘
```

### Recommended technology stack

| Layer | Recommended tool | Reason |
|---|---|---|
| Core language | Python 3.11+ | Ecosystem for data, ML and APIs |
| API backend | FastAPI + Pydantic | Typed, testable API contracts |
| First UI | Streamlit | Fast dashboard development |
| Later UI | React / Next.js | Rich interactive charts and layout |
| Live transport | WebSockets | Push updates rather than rapid polling |
| Data processing | pandas, NumPy, Polars (optional) | Tabular and time-series calculations |
| Technical indicators | pandas-ta or TA-Lib (licence/build review) | Indicator calculations |
| Storage MVP | SQLite + Parquet | Lightweight local-first storage |
| Analytics | DuckDB | Fast SQL over local Parquet |
| Cache / pub-sub | Redis (optional) | Multi-process live event distribution |
| ML baseline | scikit-learn | CPU-friendly models and pipelines |
| Boosting | LightGBM / XGBoost | Tabular classification/ranking |
| Deep learning | PyTorch only if justified | Not needed for MVP; GPU not required initially |
| Explainability | SHAP (optional) | Feature contribution analysis |
| Backtesting | vectorbt / backtesting.py / Backtrader | Research and strategy simulation |
| Tests | pytest + hypothesis | Unit, property and integration tests |
| Observability | Python logging + Prometheus/Grafana later | Operational health |
| Packaging | venv + requirements/pyproject | Reproducible setup |

**Hardware approach:** start CPU-only. Do not train a large neural network. A modest laptop can run a watchlist, indicators, LightGBM/scikit-learn and local backtests if data scope is controlled. Start with 50–100 liquid symbols, then expand after profiling.

---

## 4. Indian market data plan

### 4.1 Data categories required

| Data | Minimum fields | Why it matters |
|---|---|---|
| Instrument master | exchange, symbol, token/security ID, series, tick size, lot size, status | Correct instrument identity |
| Live quote | LTP, timestamp, open/high/low/close, volume | Current market state |
| Intraday candles | timestamp, OHLCV, interval | Signals and execution research |
| Daily candles | date, OHLCV, adjusted flag | Swing analysis and long history |
| Market depth | bid/ask prices and quantities | Spread/liquidity context |
| Index data | index value, constituents, weights if licensed | Regime and breadth |
| Corporate actions | split, bonus, dividend, rights, merger | Correct adjusted history |
| Company filings | results, announcements, board actions | Event risk and fundamentals |
| Fundamentals | revenue, profit, EPS, debt, cash flow, ratios | Company context |
| News | headline, publisher, time, symbols, URL | Event and sentiment context |
| Exchange calendar | trading days, holidays, special sessions | Avoid false signals |

### 4.2 Data-source priority

**Priority A — Broker-authorised API (best practical starting point for live development)**

Choose one provider whose current terms, plan and API entitlements fit the project. Verify pricing, exchange coverage, historical interval depth, WebSocket limits, redistribution restrictions and rate limits before implementation.

- Zerodha Kite Connect: <https://kite.trade/docs/connect/v3/>  
  WebSocket market streaming documentation: <https://kite.trade/docs/connect/v3/websocket/>
- Upstox Developer API: <https://upstox.com/developer/api-documentation/>  
  Market Data Feed V3: <https://upstox.com/developer/api-documentation/v3/get-market-data-feed/>
- FYERS API: <https://fyers.in/api-docs/>  
  Data Socket: <https://fyers.in/api-docs/v3/api/websockets/data-socket/overview/>
- DhanHQ: <https://docs.dhanhq.co/>  
  Pricing: <https://docs.dhanhq.co/pricing>  
  Live market feed: <https://dhanhq.co/docs/v1/live-market-feed/>

**Cost reality:** a broker's order/trading API may be free while live/historical market-data access is a separate paid entitlement. For example, Dhan's published pricing page distinguishes free trading APIs from paid data APIs. Confirm current pricing directly before choosing. Do not assume “API available” means “free real-time data”.

**Priority B — Exchange-authorised market data**

- NSE real-time data products: <https://www.nseindia.com/market-data/real-time-data-subscription>
- NSE data policy: <https://www.nseindia.com/static/market-data/nse-data-policy>
- BSE information products: <https://www.bseindia.com/marketdata/>

Official exchange feeds are the reference for exchange-grade data, but real-time access, non-display algorithmic use, redistribution and display rights may require a subscription/agreement. This is not a free shortcut.

**Priority C — Public research/fallback sources**

- Yahoo Finance via `yfinance`: useful for prototyping and historical research where available; unofficial endpoint, may lag, throttle, change or have gaps. Do not use as an execution-grade live feed.
- NSE/BSE public company filings and announcements: useful for research; use permitted downloads/feeds and respect website terms.
- Google News RSS: discovery only; verify material claims against the original company/exchange filing.
- Screener.in: useful for manual fundamental research; do not assume a public supported API or scrape without permission.
- TradingView: excellent charting and visual analysis; its website/widget is not a blanket licence to consume or redistribute exchange data through your own backend.

**Important:** NSE's website terms prohibit systematic/automated collection from its website. NSE's data-sharing policy governs use, display, non-display and redistribution of market data. Use a broker feed or properly licensed data product; do not build the production pipeline around scraping NSE pages.

### 4.3 Data provider abstraction

Build adapters behind one interface so a provider can be replaced without rewriting the strategy engine.

```python
from typing import Protocol
from datetime import datetime

class MarketDataProvider(Protocol):
    async def connect(self) -> None: ...
    async def subscribe(self, instruments: list[str]) -> None: ...
    async def get_quote(self, instrument: str) -> dict: ...
    async def get_historical(
        self, instrument: str, start: datetime, end: datetime, interval: str
    ) -> list[dict]: ...
    async def close(self) -> None: ...
```

Implement separate adapters such as:

- `DhanMarketDataProvider`
- `KiteMarketDataProvider`
- `UpstoxMarketDataProvider`
- `FyersMarketDataProvider`
- `YahooResearchProvider`

The research provider must be labelled as non-execution-grade. Never silently switch from a broker feed to Yahoo and continue showing the same “LIVE” badge.

### 4.4 Normalized quote schema

Every stored market event should include provenance and quality metadata.

```json
{
  "exchange": "NSE",
  "symbol": "RELIANCE",
  "instrument_id": "provider-specific-id",
  "event_type": "quote",
  "ltp": 0.0,
  "open": 0.0,
  "high": 0.0,
  "low": 0.0,
  "previous_close": 0.0,
  "volume": 0,
  "bid": null,
  "ask": null,
  "exchange_timestamp": "ISO-8601 with timezone",
  "received_at": "ISO-8601 with timezone",
  "provider": "provider-name",
  "feed_mode": "realtime|delayed|historical|unofficial",
  "is_stale": false,
  "quality_status": "valid|warning|invalid"
}
```

Use Decimal or integer paise/ticks for money-sensitive calculations where appropriate. Keep raw provider payloads separately for audit/debugging. Store timestamps in UTC internally and render in `Asia/Kolkata`.

---

## 5. Data quality, reliability and fault tolerance

A trading signal is only as good as the data that generated it. Implement a quality gate before any feature or strategy runs.

### 5.1 Validation rules

- Reject unknown instruments and invalid exchange/series mappings.
- Reject negative prices, negative volume and impossible OHLC relationships.
- Check `low <= min(open, close) <= max(open, close) <= high`.
- Detect duplicate events using provider event IDs or deterministic keys.
- Detect out-of-order timestamps and late arrivals.
- Detect stale feed using provider timestamp and receive timestamp.
- Detect missing bars against the official exchange session calendar.
- Do not fabricate missing bars. Mark gaps and decide whether the strategy can safely continue.
- Detect zero-volume or illiquid instruments.
- Validate tick-size rounding and lot-size rules.
- Reconcile corporate actions before comparing historical price levels.
- Compare overlapping sources for large unexplained price deviations.
- Quarantine invalid rows; never silently overwrite raw history.
- Track API status, latency, reconnect count, rate-limit errors and last successful event.

### 5.2 Fail-safe behaviour

| Failure | Required behaviour |
|---|---|
| WebSocket disconnect | Reconnect with exponential backoff + jitter; mark feed stale |
| No ticks for expected interval | Raise stale-feed warning; suppress fresh signals |
| REST rate limit | Backoff; use cached data only with stale label |
| Provider authentication expires | Stop subscriptions; show re-authentication state |
| Invalid candle | Quarantine; skip dependent strategy |
| Database unavailable | Stop new signal generation; preserve logs locally if possible |
| Model unavailable | Fall back only to explicitly configured rule-only mode |
| Model/data version mismatch | Block prediction |
| Broker API unavailable | No order; retain paper/review state |
| Risk engine error | Hard block all orders |
| Clock/calendar mismatch | Block intraday strategy until resolved |

### 5.3 Freshness states

- `LIVE`: current authorised real-time stream and within configured latency threshold.
- `DELAYED`: provider explicitly identifies delayed data.
- `STALE`: no valid update within the configured threshold.
- `HISTORICAL`: historical data query.
- `UNOFFICIAL`: non-contractual public source such as Yahoo Finance.
- `MARKET_CLOSED`: exchange calendar says closed; last close is displayed with its timestamp.

Never call data LIVE merely because the page refreshes every second.

---

## 6. Market calendar and Indian session logic

Use an exchange calendar, not hard-coded weekdays alone. Normal NSE equity trading is generally 09:15–15:30 IST, but holidays, special sessions, Muhurat trading, pre-open and exchange notices can change the schedule.

Required behaviour:

- All internal times timezone-aware.
- Exchange calendar stored/versioned by date.
- No signal from incomplete candles unless the strategy explicitly supports intrabar logic.
- Distinguish pre-open, regular session, closing session and market closed.
- Define strategy-specific entry windows.
- Handle circuit limits, trading halts and symbol suspensions.
- Do not assume every NSE symbol is also tradable on BSE or vice versa.
- Handle corporate-action ex-dates and adjusted prices.
- Use exchange-published holiday/special-session updates as the authoritative calendar source.

---

## 7. Feature engineering and technical analysis

Compute features on closed candles unless the feature is explicitly designed for live intrabar use. Each feature must declare its timeframe and lookback.

### 7.1 Trend

- SMA 20 / 50 / 100 / 200
- EMA 9 / 20 / 50
- EMA slope and price distance from moving average
- ADX and directional indicators
- Higher-high / higher-low structure
- Multi-timeframe trend alignment

### 7.2 Momentum

- RSI 14
- MACD (12, 26, 9)
- Rate of Change
- Stochastic oscillator
- Relative strength vs NIFTY 50 and sector index

### 7.3 Volatility and risk

- ATR 14
- Rolling standard deviation
- Historical volatility
- Bollinger Band width
- Gap percentage
- Intraday range / ATR
- Realised volatility regime

### 7.4 Volume and liquidity

- Relative volume vs same time-of-day historical baseline
- Volume moving average
- VWAP and distance from VWAP
- Delivery volume where a permitted source exists
- Bid/ask spread and depth when provider entitlement supplies it
- Average traded value
- Impact/slippage proxy

### 7.5 Market and sector context

- NIFTY trend and volatility regime
- Sector index relative strength
- Advance/decline breadth
- % of watchlist above key moving averages
- New 20-day / 52-week highs and lows
- F&O open interest and option chain only where data rights/entitlements allow it

Do not claim to detect “institutional buying”, “smart money” or “operator activity” from a single indicator. These labels are hypotheses, not directly observed facts. Present the underlying evidence (volume, price, breadth, order-book imbalance) and uncertainty.

---

## 8. Strategy engine

Start with transparent rule-based strategies. Keep every strategy independently testable and versioned.

### Strategy A — Trend pullback

Example conditions:

- Daily close above 50 EMA and 200 SMA.
- 20 EMA above 50 EMA.
- Pullback approaches a defined moving-average/VWAP zone.
- RSI recovers through a configured threshold.
- Volume confirms the rebound.
- Sector and index regime are not strongly adverse.

Invalidation: close below structural swing low or volatility-adjusted stop.

### Strategy B — Opening range breakout (intraday)

- Define the opening range using completed 5-minute candles.
- Trigger only after a completed candle closes above the range high (long) or below the range low (short, only if the product/rules permit).
- Optional relative-volume filter.
- Reject if spread is wide, price is too extended, or market regime is adverse.
- Stop based on opening-range structure or ATR.
- Define mandatory intraday exit time and no overnight carry for the intraday strategy.

### Strategy C — VWAP reclaim

- Price trades below VWAP and reclaims it on a completed candle.
- Confirm with relative volume and trend context.
- Avoid low-liquidity symbols and excessive distance to stop.
- Stop below the reclaim swing low or ATR boundary.

### Strategy D — Relative-strength momentum

- Stock outperforms NIFTY and its sector over multiple windows.
- Price breaks a defined consolidation/high with volume confirmation.
- Avoid entries immediately before known high-impact events unless event strategy explicitly handles them.

### Strategy E — Mean reversion (separate risk bucket)

- Use only in a range-bound regime.
- Require statistically defined deviation from a rolling mean/band.
- Avoid strong trend days and event gaps.
- Use smaller risk limits; do not combine blindly with momentum scores.

Each strategy should return a structured `SignalCandidate`, not directly place an order.

```json
{
  "strategy_id": "opening_range_breakout_v1",
  "symbol": "RELIANCE",
  "side": "BUY",
  "status": "WATCH",
  "timeframe": "5m",
  "entry_type": "stop_limit_or_confirmation",
  "entry_zone": [0.0, 0.0],
  "stop_loss": 0.0,
  "targets": [0.0, 0.0],
  "risk_per_share": 0.0,
  "reward_risk": 0.0,
  "evidence": ["completed_close_above_range", "relative_volume_confirmed"],
  "invalidations": ["feed_stale", "spread_too_wide", "index_regime_adverse"],
  "data_timestamp": "ISO-8601",
  "strategy_version": "1.0.0"
}
```

---

## 9. ML / AI design

### 9.1 What ML should do

Use ML to rank setups, estimate conditional probabilities and classify market regimes. Do not ask a neural network to output an unqualified “tomorrow's exact price”.

Recommended prediction targets:

- Probability that a trade reaches +1R before -1R within a fixed horizon.
- Probability of positive net return after estimated costs over a fixed horizon.
- Expected return distribution or quantiles, not a single point estimate.
- Volatility/regime class: trending, range-bound, high-volatility, low-volatility.
- Setup ranking among eligible stocks.
- Anomaly detection for unusual volume/volatility, with human-readable evidence.

Define `R` as the initial per-share risk between entry and stop. Specify the horizon and event ordering unambiguously.

### 9.2 Start with baselines

1. Rule-only strategy with no ML.
2. Logistic regression.
3. Random forest / ExtraTrees.
4. LightGBM or XGBoost for tabular features.
5. Calibrated probability layer (isotonic or Platt, fitted only on validation data).
6. Optional ensemble only if it beats simple baselines out-of-sample.

Deep learning (LSTM, Transformers) is not an MVP requirement. Use it only if there is enough clean, correctly aligned data and it outperforms simpler models after costs.

### 9.3 Avoid leakage

- Use chronological splits, never random row shuffling.
- Use walk-forward training and testing.
- Purge/embargo overlapping labels where necessary.
- Fit scalers, imputers, feature selection and calibration on training/validation data only.
- Do not use today's final high/low/close to predict a trade earlier today.
- Align news by publication timestamp and availability timestamp.
- Align fundamentals by the date they became public, not the quarter they describe.
- Avoid survivorship bias: retain delisted/suspended symbols where the dataset permits.
- Apply corporate-action adjustments consistently.
- Keep a final untouched holdout period.
- Log model training cutoff, features, labels, hyperparameters and dataset version.

### 9.4 Model evaluation

Do not report only accuracy. For imbalanced trade outcomes, accuracy can be misleading.

Track:

- Precision, recall, F1 and PR-AUC for classification.
- ROC-AUC as a secondary metric.
- Brier score and reliability/calibration curves.
- Confusion matrix by market regime.
- Net expectancy per trade after costs.
- Profit factor, Sharpe/Sortino, max drawdown and recovery time.
- Turnover, exposure, average holding time and trade count.
- Performance by symbol, sector, year and volatility regime.
- Confidence intervals and out-of-sample degradation.

A displayed `confidence` must be a calibrated probability for a clearly defined event and horizon, not a made-up 0–100 score. If calibration is poor or sample size is insufficient, display `UNVALIDATED` and suppress the probability.

### 9.5 AI research assistant

Use an LLM only as a summarisation/explanation layer over retrieved, timestamped evidence:

- Explain which indicators/conditions triggered a signal.
- Summarise official company announcements and results.
- Compare a company with sector peers using sourced numbers.
- Explain why a candidate was rejected.
- Answer questions about the user's own paper-trade history.

The LLM must not invent quotes, filings, prices, probabilities or stop-loss levels. It must cite the underlying records and say “data unavailable” when retrieval is empty. The deterministic strategy/risk engine—not the LLM—calculates quantities, stop prices and order constraints.

---

## 10. Signal scoring and recommendation policy

Use a transparent scorecard rather than one opaque AI output. Example components (weights must be validated on out-of-sample data):

| Component | Example weight |
|---|---:|
| Trend alignment | 20% |
| Momentum | 15% |
| Relative volume / liquidity | 15% |
| Relative strength vs index/sector | 15% |
| Volatility suitability | 10% |
| Strategy setup quality | 15% |
| Event/news risk | 10% |

This score is a ranking heuristic, **not probability**. Do not call it “90% chance of profit”.

Possible states:

- `BUY_SETUP`: all strategy and risk conditions pass; still requires user review.
- `SELL_SETUP`: exit/reduction setup for an existing holding or a permitted short strategy; explain which.
- `HOLD`: no exit trigger for an existing position.
- `WATCH`: setup is forming but confirmation is missing.
- `NO_TRADE`: data, liquidity, event, regime or risk gate blocks the trade.
- `EXIT`: a pre-defined exit condition has triggered.

Every recommendation card must show:

- Symbol, exchange and instrument.
- Current price and timestamp/source.
- Signal state and strategy name/version.
- Entry zone and trigger condition.
- Stop-loss and why that level was selected.
- Target 1/2 and reward:risk.
- Quantity from user risk budget.
- Maximum planned rupee loss at stop (not guaranteed realised loss).
- Estimated charges/slippage.
- Time horizon and forced-exit rule.
- Evidence and invalidation conditions.
- Model probability only if properly calibrated, with horizon and validation date.
- “Data stale / delayed / unofficial” warning where applicable.

---

## 11. Stop-loss, targets and position sizing

### 11.1 Stop-loss methods

Use strategy-specific structure, not an arbitrary fixed percentage:

- Swing low/high invalidation.
- ATR multiple.
- Opening-range boundary.
- VWAP reclaim failure.
- Volatility-adjusted trailing stop.

For a long trade:

`risk_per_share = entry_price - stop_price`

For a short trade (only if enabled and legally/broker-permitted):

`risk_per_share = stop_price - entry_price`

If risk per share is zero/negative, reject the setup.

### 11.2 Position size

`risk_budget = account_equity * risk_fraction`

`quantity_by_risk = floor(risk_budget / risk_per_share)`

Then cap quantity by:

- Available cash/margin.
- Maximum position value.
- Average traded value / liquidity participation limit.
- Broker lot size and exchange rules.
- Portfolio concentration and sector exposure.
- Daily loss limit and remaining risk budget.

Example only: ₹50,000 account and 0.5% risk budget gives ₹250 planned risk. If entry is ₹500 and stop is ₹495, risk per share is ₹5, so risk-based size is 50 shares before cash/liquidity/cost caps. The stop can slip or gap, so actual loss may exceed ₹250.

### 11.3 Target logic

- Target 1: strategy-defined level or 1R.
- Target 2: next structural resistance / 2R / trailing exit.
- Define partial exit logic and remaining quantity.
- Include costs and realistic fill assumptions in reward:risk.
- Never show a target as guaranteed.

### 11.4 Risk guardrails (configurable)

Conservative initial paper defaults, not investment advice:

- Risk per trade: 0.25%–0.5% of virtual equity.
- Max total open planned risk: 1%–2%.
- Max daily realised + unrealised loss: 1%–1.5%; lock trading after breach.
- Max positions: 3–5 initially.
- Max single-stock allocation: 10%–15%.
- Max sector allocation: configurable.
- No averaging down by default.
- No martingale sizing.
- No revenge-trade reset.
- No new position if the feed is stale or a high-impact event rule blocks it.
- Manual kill switch always available.

All limits must be configurable, logged and tested. A risk engine exception must return BLOCK, never PASS.

---

## 12. Backtesting and simulation

A credible backtest must simulate the way orders could actually have filled.

### Required realism

- Brokerage and all applicable statutory/exchange charges.
- STT, GST, exchange transaction charges, SEBI charges and stamp duty as applicable to the segment/product/date.
- Slippage based on spread, volatility and liquidity.
- Market/limit order fill assumptions.
- Partial fills and missed fills.
- Gap-through-stop handling.
- Circuit limits and trading halts where data is available.
- Intrabar ambiguity when both stop and target are touched in the same candle; use conservative ordering or finer data.
- No fills at a candle's close if the signal only became known after that close.
- No look-ahead in indicators or corporate announcements.
- Delisted/suspended stocks and survivorship bias.
- Realistic session timing and square-off logic.

### Research protocol

1. Define strategy hypothesis before parameter tuning.
2. Freeze the universe and point-in-time membership.
3. Build clean adjusted data.
4. Split chronologically into train / validation / final test.
5. Tune only on training/validation windows.
6. Use walk-forward evaluation across multiple market regimes.
7. Run parameter sensitivity; reject brittle parameter peaks.
8. Compare against NIFTY buy-and-hold and simple baselines.
9. Report all trades and costs, not only profitable examples.
10. Paper trade live for a meaningful period before considering any live order integration.

### Metrics

- Total return and CAGR.
- Max drawdown and drawdown duration.
- Sharpe and Sortino (with assumptions disclosed).
- Win rate and average win/loss.
- Expectancy per trade.
- Profit factor.
- Number of trades and turnover.
- Exposure and capital utilisation.
- Cost as percentage of gross edge.
- Tail loss and worst day.
- Stability by year, sector and regime.

Monte Carlo resampling can estimate outcome variability; it cannot predict the next session or eliminate regime change.

---

## 13. News, filings and fundamentals

### Data pipeline

1. Poll permitted RSS/API endpoints on a controlled schedule.
2. Save raw headline, publisher, URL, publication timestamp and retrieval timestamp.
3. Resolve the issuer/security using a symbol mapping table.
4. Deduplicate syndicated headlines.
5. Classify event type: results, order win, management change, merger, dividend, split, regulatory action, litigation, rating change, macro.
6. Prefer original NSE/BSE/company filings for material facts.
7. Extract entities and summarise only from retrieved source text.
8. Store source references and confidence.
9. Mark rumours/unverified social posts separately and never treat them as official filings.

### Fundamental fields

- Revenue, EBITDA, operating margin, net profit, EPS.
- Debt/equity, interest coverage, operating cash flow, free cash flow.
- ROE, ROCE, PE, PB, EV/EBITDA where definitions are consistent.
- Quarterly and annual growth.
- Shareholding pattern, promoter pledge and changes when available.
- Sector peer comparisons.
- Corporate actions and earnings calendar.

Use point-in-time data. Do not backtest a historical strategy using financial data that was published later.

---

## 14. Dashboard and visual representation

### Main navigation

1. **Overview** — indices, market breadth, sector map, feed health.
2. **Live Screener** — filters, movers, relative volume, strength and volatility.
3. **Stock Terminal** — chart, indicators, levels, filings, fundamentals and signal evidence.
4. **AI Signals** — ranked candidates, BUY/SELL/WATCH/NO TRADE and risk cards.
5. **Strategy Lab** — strategy settings, backtests, walk-forward results and comparisons.
6. **Paper Portfolio** — virtual cash, holdings, orders, P&L, exposure and trade journal.
7. **News & Events** — official filings, news, event calendar and impact labels.
8. **Model Monitor** — model version, calibration, drift, data coverage and last evaluation.
9. **System Health** — provider status, latency, stale symbols, failed jobs and logs.
10. **Settings** — providers, API keys, watchlists, risk limits and notifications.

### Signal card wireframe

```text
┌───────────────────────────────────────────────────────────┐
│ RELIANCE · NSE                         DATA: LIVE / STALE  │
│ ₹xxx.xx   +x.xx%                     Updated: 10:35:00 IST │
├───────────────────────────────────────────────────────────┤
│ BUY SETUP · Opening Range Breakout · 5 minute              │
│ Entry zone: ₹xxx–₹xxx                                      │
│ Stop: ₹xxx  | Target 1: ₹xxx | Target 2: ₹xxx             │
│ Reward/Risk: x.xx | Suggested qty: xx                      │
│ Planned risk: ₹xxx (before slippage)                       │
├───────────────────────────────────────────────────────────┤
│ Evidence: close above range, relative volume, sector trend │
│ Invalid if: close back inside range / feed stale           │
│ Model probability: only if calibrated + validated          │
│ [View backtest] [Add to paper watch] [Dismiss]              │
└───────────────────────────────────────────────────────────┘
```

### Visualisations

- Candlestick chart with VWAP, EMA, ATR bands and volume.
- Market heatmap by sector and stock.
- Relative-strength scatter plot.
- Advance/decline breadth timeline.
- Equity curve and drawdown chart.
- Strategy comparison table.
- Probability calibration plot.
- Feature importance / SHAP explanation.
- Paper portfolio allocation and exposure.
- Feed freshness and latency panel.

Use neutral, consistent visual encoding. Red/green must not be the only indication; add labels and icons for accessibility.

---

## 15. Suggested repository structure

```text
market-lab-ai/
├── README.md
├── PROJECT_SPEC.md
├── LICENSE
├── pyproject.toml
├── .env.example
├── .gitignore
├── configs/
│   ├── app.yaml
│   ├── market_sessions.yaml
│   ├── risk_limits.yaml
│   └── providers.example.yaml
├── app/
│   ├── main.py
│   ├── api/
│   │   ├── routes_market.py
│   │   ├── routes_signals.py
│   │   ├── routes_portfolio.py
│   │   └── websocket.py
│   ├── dashboard/
│   ├── core/
│   │   ├── config.py
│   │   ├── logging.py
│   │   ├── clock.py
│   │   └── calendar.py
│   ├── data/
│   │   ├── schemas.py
│   │   ├── quality.py
│   │   ├── symbol_master.py
│   │   ├── storage.py
│   │   └── providers/
│   │       ├── base.py
│   │       ├── dhan.py
│   │       ├── kite.py
│   │       ├── upstox.py
│   │       ├── fyers.py
│   │       └── yahoo_research.py
│   ├── features/
│   │   ├── technical.py
│   │   ├── volume.py
│   │   ├── relative_strength.py
│   │   ├── fundamentals.py
│   │   └── news.py
│   ├── strategies/
│   │   ├── base.py
│   │   ├── trend_pullback.py
│   │   ├── opening_range.py
│   │   ├── vwap_reclaim.py
│   │   └── mean_reversion.py
│   ├── ml/
│   │   ├── dataset.py
│   │   ├── labels.py
│   │   ├── train.py
│   │   ├── predict.py
│   │   ├── calibration.py
│   │   └── drift.py
│   ├── risk/
│   │   ├── sizing.py
│   │   ├── stops.py
│   │   ├── limits.py
│   │   └── gate.py
│   ├── execution/
│   │   ├── paper_broker.py
│   │   ├── order_state.py
│   │   └── broker_live_disabled.py
│   ├── research/
│   │   ├── backtest.py
│   │   ├── costs.py
│   │   ├── walk_forward.py
│   │   └── reports.py
│   └── notifications/
├── data/
│   ├── raw/                 # gitignored
│   ├── processed/            # gitignored
│   ├── reference/            # permitted instrument/calendar files
│   └── paper/                # local paper ledger
├── models/                   # versioned model artefacts; large files ignored
├── notebooks/
├── scripts/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── fixtures/
│   └── test_no_lookahead.py
└── docs/
    ├── ARCHITECTURE.md
    ├── DATA_SOURCES.md
    ├── RISK_POLICY.md
    └── MODEL_CARD.md
```

---

## 16. Database design

Suggested core tables:

- `instruments`: canonical instrument identity and provider mappings.
- `quotes_raw`: immutable raw provider events.
- `quotes_normalized`: validated normalized quote snapshots.
- `candles`: exchange, symbol, interval, start timestamp, OHLCV, source and adjustment status.
- `corporate_actions`: action type, ex-date, ratio/value and source.
- `news_items`: source, URL, published_at, retrieved_at, entities, event type.
- `fundamentals`: company, period, metric, value, publication timestamp and source.
- `features`: instrument, timeframe, timestamp, feature version and values.
- `signals`: strategy/model version, status, evidence, levels and source timestamps.
- `orders`: paper/live flag, side, quantity, order type, status and idempotency key.
- `fills`: fill price, quantity, timestamp, simulated/actual and costs.
- `positions`: quantity, average price, realised/unrealised P&L.
- `risk_events`: blocked/approved decision and exact reason.
- `model_runs`: training window, data version, metrics, parameters and artefact hash.
- `system_events`: feed disconnects, stale alerts, provider errors and recovery.

Use unique constraints for instrument + interval + candle timestamp and provider event IDs. Use migrations (Alembic) once the schema stabilises.

---

## 17. API contract examples

```text
GET  /api/v1/health
GET  /api/v1/market/indices
GET  /api/v1/market/quote/{exchange}/{symbol}
GET  /api/v1/market/candles/{exchange}/{symbol}?interval=5m
GET  /api/v1/screener?strategy=momentum
GET  /api/v1/signals?status=BUY_SETUP
GET  /api/v1/signals/{signal_id}
POST /api/v1/watchlists
GET  /api/v1/portfolio/paper
POST /api/v1/paper/orders
POST /api/v1/paper/orders/{order_id}/cancel
GET  /api/v1/research/backtests/{run_id}
GET  /api/v1/system/data-health
WS   /ws/market
WS   /ws/alerts
```

Every response should include `as_of`, `source`, `feed_mode` and `quality_status` where market data is involved. Use pagination, input validation, typed response schemas and rate limiting.

---

## 18. Testing strategy — “without error” engineering

No software can be promised error-free. The engineering target is to detect, contain and recover from faults safely.

### Unit tests

- Indicator calculations against known fixtures.
- Tick-size rounding and quantity calculations.
- Stop/target arithmetic.
- Timezone conversion and session boundaries.
- Corporate-action adjustment.
- Data-quality rules.
- Risk gate returns BLOCK on invalid/missing data.
- Strategy signals only use completed bars.

### Integration tests

- Provider adapter authentication and reconnect.
- WebSocket message parsing.
- REST pagination/rate-limit handling.
- Database writes and duplicate protection.
- API response schemas.
- Paper order lifecycle.
- Restart recovery and ledger reconciliation.

### Quant correctness tests

- No look-ahead test: perturb future candles and verify past signals do not change.
- No random train/test leakage.
- Corporate-action split test.
- Holiday and special-session test.
- Same-bar stop/target ambiguity test.
- Transaction-cost test.
- Survivorship-bias review.
- Walk-forward reproducibility.
- Model calibration and drift checks.

### Operational tests

- Kill network mid-stream.
- Expire credentials.
- Return malformed provider messages.
- Simulate clock skew.
- Fill disk / make database read-only.
- Restart app while a paper order is open.
- Trigger daily loss limit.
- Force risk engine exception and verify order is blocked.

### Release gates

Do not move to the next phase unless:

- Unit and integration tests pass.
- Data freshness and error states are visible.
- No critical security findings remain.
- Backtests include costs and chronological out-of-sample testing.
- Paper trading reconciles correctly.
- A manual kill switch works.
- Model and strategy versions are recorded.
- A complete audit trail exists.

---

## 19. Security and privacy

- Store credentials in `.env` or OS secret storage; `.env` must be gitignored.
- `.env.example` contains placeholder names only, never real keys.
- Encrypt sensitive local tokens at rest where practical.
- Do not expose broker tokens to the browser.
- Backend only handles broker authentication and API calls.
- Use least-privilege scopes; start read-only.
- Rotate/revoke tokens after exposure.
- Redact tokens, account IDs and personal information from logs.
- Add CSRF protection and secure session handling if deployed publicly.
- Bind local development server to localhost by default.
- Require authentication before remote deployment.
- Keep an append-only audit log for signal, risk and order decisions.
- Pin dependencies and scan them for known vulnerabilities.
- Review licences before distributing the application.

---

## 20. Regulatory and data-rights checklist for India

This is an engineering checklist, not a legal opinion. Re-check current circulars and broker/exchange requirements before any public deployment or live execution.

- Read SEBI's February 4, 2025 circular on safer participation of retail investors in algorithmic trading:  
  <https://www.sebi.gov.in/legal/circulars/feb-2025/safer-participation-of-retail-investors-in-algorithmic-trading_91614.html>
- Read the subsequent implementation timeline updates, including the September 30, 2025 extension:  
  <https://www.sebi.gov.in/legal/circulars/sep-2025/extension-of-timeline-for-implementation-of-sebi-circular-dated-february-04-2025-on-safer-participation-of-retail-investors-in-algorithmic-trading-_96979.html>
- Read NSE Data Sharing & Usage Policy:  
  <https://www.nseindia.com/static/market-data/nse-data-policy>
- Read NSE Terms of Use:  
  <https://www.nseindia.com/static/nse-terms-of-use>
- Verify broker API terms, rate limits, authentication, IP/static-IP requirements (if any), order tagging, approvals, audit and algo-provider rules.
- Verify whether the intended use is personal display, non-display algorithmic processing, commercial use or redistribution; these can have different data permissions.
- Do not redistribute exchange data to other users unless the agreement permits it.
- Do not advertise the product as a SEBI-registered adviser or research analyst unless the relevant registration and compliance requirements are met.
- Do not sell personalised investment recommendations without checking the applicable SEBI registration/compliance obligations.
- Keep the initial app educational/research-oriented and paper-only until the compliance path is understood.

---

## 21. Open-source repositories and tools to evaluate

Do not install every project. Choose a small, compatible set and check licence, maintenance, API compatibility and security before adoption.

| Project | Use | Link / notes |
|---|---|---|
| Market Lab | Indian market dashboard baseline | <https://github.com/heysanjeevv/market-lab> |
| Day Trader Skill | Scanner-to-risk workflow ideas | <https://github.com/Jakeschincariol/day-trader-skill> |
| DhanHQ Python SDK | Dhan broker API integration | <https://github.com/dhan-oss/DhanHQ-py> |
| Indian Stock Market API | Experimental REST wrapper using Yahoo Finance | <https://github.com/0xramm/Indian-Stock-Market-API>; verify source, freshness and limits |
| vectorbt | Fast vectorised research/backtesting | <https://github.com/polakowo/vectorbt>; review exact edition/licence before use |
| Backtrader | Event-driven backtesting and strategy framework | <https://github.com/mementum/backtrader>; GPL-3.0, assess obligations |
| backtesting.py | Lightweight strategy backtesting | <https://github.com/kernc/backtesting.py>; inspect licence and execution assumptions |
| yfinance | Historical research/prototyping adapter | <https://github.com/ranaroussi/yfinance>; unofficial Yahoo interface |
| pandas | Data processing | <https://github.com/pandas-dev/pandas> |
| scikit-learn | Baseline ML, preprocessing and evaluation | <https://github.com/scikit-learn/scikit-learn> |
| LightGBM | CPU-friendly gradient boosting | <https://github.com/microsoft/LightGBM> |
| FastAPI | Backend API | <https://github.com/fastapi/fastapi> |
| Streamlit | Initial dashboard | <https://github.com/streamlit/streamlit> |
| DuckDB | Local analytical database | <https://github.com/duckdb/duckdb> |

### Recommended initial combination

- Market Lab as the initial Indian dashboard/data-research baseline.
- FastAPI + Streamlit for a clean service/UI boundary if the baseline needs extension.
- One broker's official SDK/WebSocket for authorised live quotes.
- SQLite + Parquet + DuckDB for storage.
- pandas/NumPy + scikit-learn + LightGBM for features and ML.
- One backtesting engine (choose vectorbt **or** Backtrader/backtesting.py after licence and realism review).
- Day Trader Skill's scanner/entry/exit/risk workflow adapted to NSE/BSE.

---

## 22. Development sequence: build in this order

### Sprint 0 — Repository audit

- Clone both repositories.
- Run Market Lab without modifications.
- Record Python version, dependencies, startup steps, data sources and current feature set.
- Run existing tests in day-trader-skill.
- Create a gap analysis: what works, what is US-specific, what is missing for India.
- Create a clean project repo and preserve attribution.

### Sprint 1 — Data foundation

- Define canonical instrument schema.
- Implement one historical provider and one live broker provider.
- Add source timestamps, freshness status and exchange calendar.
- Store raw and normalized data.
- Add data-quality tests.

### Sprint 2 — Dashboard

- Overview, watchlist, quote, chart and feed-health views.
- Add NIFTY/sector context.
- Make stale/delayed/unofficial labels impossible to miss.

### Sprint 3 — Rule-based signals

- Implement trend pullback and opening-range breakout first.
- Add entry/stop/target and quantity calculations.
- Add NO TRADE states and risk gate.
- Save every signal with evidence and version.

### Sprint 4 — Backtesting

- Add realistic cost model.
- Add chronological walk-forward validation.
- Add strategy comparison and equity/drawdown reporting.
- Verify no-look-ahead and corporate-action handling.

### Sprint 5 — ML

- Build point-in-time datasets and labels.
- Train logistic regression and LightGBM baselines.
- Calibrate probabilities.
- Compare to rule-only baseline.
- Add drift monitor and model card.

### Sprint 6 — Paper trading

- Simulate orders and fills.
- Add ledger, P&L, risk limits and alerts.
- Run continuously during market hours.
- Reconcile every paper order and position.
- Review paper performance across different market regimes.

### Sprint 7 — Optional broker connection

- Read-only account integration first.
- Order preview only.
- Risk re-check immediately before submission.
- Human approval for each order.
- Broker reconciliation and emergency disable.
- Complete compliance review before enabling any live order path.

---

## 23. Definition of done

The MVP is complete when it can:

1. Load a permitted NSE/BSE instrument universe.
2. Fetch and display source-labelled quotes and historical candles.
3. Detect stale or malformed data and suppress unsafe signals.
4. Show index/sector context and a working screener.
5. Generate explainable rule-based setups with entry, stop, targets and quantity.
6. Show maximum planned loss, costs and reward:risk.
7. Backtest with realistic costs and chronological out-of-sample evaluation.
8. Run a paper portfolio with a persistent ledger.
9. Produce reproducible reports and an audit trail.
10. Pass automated tests for data quality, risk blocks and no-look-ahead.
11. Keep all live trading disabled by default.

A later ML release is complete only when the model beats a simple baseline out-of-sample, remains calibrated, survives walk-forward tests and has documented failure modes. If it does not, keep the rule-based system.

---

## 24. Final product philosophy

The most valuable output is not a flashy “BUY NOW” label. It is a trustworthy answer with evidence:

- What is happening?
- What data supports it?
- How fresh is that data?
- What would invalidate the setup?
- How much can be lost under the planned stop?
- What did this strategy do after realistic costs on unseen data?
- What does the system not know?

Build the platform to protect the user from bad data, overconfidence, hidden assumptions and uncontrolled execution. A robust **NO TRADE** decision is a successful system outcome.

