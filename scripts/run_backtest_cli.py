from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.service import MarketLabService


def main(symbol: str, strategy: str) -> None:
    svc = MarketLabService()
    if not svc.storage.list_latest_quotes():
        svc.bootstrap_sync()
    res = svc.run_strategy_backtest(symbol=symbol, strategy_id=strategy)
    print(res["markdown_report"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run chronological Market Lab AI backtest")
    parser.add_argument("--symbol", default="RELIANCE")
    parser.add_argument("--strategy", default="trend_pullback_v1")
    args = parser.parse_args()
    main(args.symbol, args.strategy)
