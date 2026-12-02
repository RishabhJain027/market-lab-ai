# Market Lab AI — System Architecture

## Data Flow

1. **Provider Adapters (`app/data/providers/`)**: Abstracted behind `MarketDataProvider`. Includes `SampleReplayProvider` (`historical`), `YahooResearchProvider` (`unofficial`), and broker stubs (`dhan`, `kite`, `upstox`, `fyers`) that fail closed without valid credentials.
2. **Data Quality Gate (`app/data/quality.py`)**: Validates OHLC invariants (`low <= min(open, close) <= max(open, close) <= high`), non-negative volume, positive prices, duplicates, ordering, stale timestamps, and bar completeness against `ExchangeCalendar`. Invalid rows go to `quarantined_data`.
3. **Storage (`app/data/storage.py`)**: SQLite stores normalized quotes, candles, corporate actions, filings, fundamentals, features, signals, orders, fills, positions, risk events, model runs, and system events. Candles are also partitioned to Parquet.
4. **Feature & Strategy Engine (`app/features/`, `app/strategies/`)**: Evaluates causal indicators strictly on closed bars and outputs `SignalCandidate` payloads with evidence, invalidations, and heuristic scorecards.
5. **Risk Gate & Execution (`app/risk/`, `app/execution/`)**: `RiskGate` verifies kill switch, daily loss lock, data freshness, liquidity, concentration, and sizing before `PaperBroker` persists simulated orders and fills. `LiveBrokerDisabledStub` blocks live execution in the MVP.
