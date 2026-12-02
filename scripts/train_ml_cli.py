from __future__ import annotations

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.service import MarketLabService


def main() -> None:
    svc = MarketLabService()
    if not svc.storage.list_latest_quotes():
        svc.bootstrap_sync()
    res = svc.train_ml_models()
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
