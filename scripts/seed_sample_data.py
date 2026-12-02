from __future__ import annotations

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.service import MarketLabService


def main() -> None:
    svc = MarketLabService()
    res = svc.bootstrap_sync()
    print("Bootstrap complete:", res)


if __name__ == "__main__":
    main()
