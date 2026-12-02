from __future__ import annotations

import json
from pathlib import Path

from app.core.config import get_settings
from app.data.schemas import Instrument, InstrumentStatus


class SymbolMaster:
    """Canonical NSE/BSE instrument master with sector & provider mappings."""

    def __init__(self, reference_file: Path | None = None) -> None:
        settings = get_settings()
        path = reference_file or (settings.reference_path / "nse_instruments.json")
        self.version: str = "0.0.0"
        self._by_symbol: dict[str, Instrument] = {}
        self._by_bse: dict[str, Instrument] = {}
        self._by_yahoo: dict[str, Instrument] = {}

        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            self.version = data.get("version", "1.0.0")
            for idx in data.get("indices", []):
                inst = Instrument(
                    exchange=idx.get("exchange", "NSE"),
                    symbol=idx["symbol"],
                    name=idx["symbol"],
                    instrument_id=idx["instrument_id"],
                    sector=idx.get("sector", "INDEX"),
                    yahoo_symbol=idx.get("yahoo_symbol", ""),
                    series="INDEX",
                    tick_size=idx.get("tick_size", 0.05),
                    lot_size=idx.get("lot_size", 1),
                    is_index=True,
                    status=InstrumentStatus(idx.get("status", "ACTIVE")),
                )
                self._register(inst)

            for eq in data.get("equities", []):
                sym = eq["symbol"].upper()
                inst = Instrument(
                    exchange=eq.get("exchange", "NSE"),
                    symbol=sym,
                    name=eq.get("name", sym),
                    instrument_id=eq.get("instrument_id", f"NSE_EQ_{sym}"),
                    isin=eq.get("isin", ""),
                    sector=eq.get("sector", "UNKNOWN"),
                    bse_code=eq.get("bse_code", ""),
                    yahoo_symbol=eq.get("yahoo_symbol", f"{sym}.NS"),
                    series=eq.get("series", "EQ"),
                    tick_size=eq.get("tick_size", 0.05),
                    lot_size=eq.get("lot_size", 1),
                    is_fno=eq.get("is_fno", False),
                    is_index=False,
                    base_price=eq.get("base_price", 0.0),
                    status=InstrumentStatus(eq.get("status", "ACTIVE")),
                )
                self._register(inst)

    def _register(self, inst: Instrument) -> None:
        key = f"{inst.exchange.upper()}:{inst.symbol.upper()}"
        self._by_symbol[key] = inst
        if inst.bse_code:
            self._by_bse[inst.bse_code] = inst
        if inst.yahoo_symbol:
            self._by_yahoo[inst.yahoo_symbol.upper()] = inst

    def get(self, symbol: str, exchange: str = "NSE") -> Instrument | None:
        sym = symbol.upper().strip()
        ex = exchange.upper().strip()
        inst = self._by_symbol.get(f"{ex}:{sym}")
        if inst is not None:
            return inst
        if ex == "BSE" and sym in self._by_bse:
            base = self._by_bse[sym]
            return base.model_copy(update={"exchange": "BSE", "instrument_id": f"BSE_EQ_{base.bse_code}"})
        if sym in self._by_yahoo:
            return self._by_yahoo[sym]
        return None

    def resolve_from_bse_or_yahoo(self, identifier: str) -> Instrument | None:
        ident = identifier.upper().strip()
        if ident in self._by_bse:
            return self._by_bse[ident]
        if ident in self._by_yahoo:
            return self._by_yahoo[ident]
        return self.get(ident, "NSE")

    def list_equities(self, sector: str | None = None, active_only: bool = True) -> list[Instrument]:
        items = [i for i in self._by_symbol.values() if not i.is_index]
        if active_only:
            items = [i for i in items if i.status == InstrumentStatus.ACTIVE]
        if sector:
            items = [i for i in items if i.sector.upper() == sector.upper()]
        return items

    def list_indices(self) -> list[Instrument]:
        return [i for i in self._by_symbol.values() if i.is_index]

    def set_status(self, symbol: str, status: InstrumentStatus, exchange: str = "NSE") -> None:
        key = f"{exchange.upper()}:{symbol.upper()}"
        if key in self._by_symbol:
            self._by_symbol[key] = self._by_symbol[key].model_copy(update={"status": status})

    def search(self, query: str) -> list[Instrument]:
        q = query.strip().upper()
        if not q:
            return self.list_equities()
        return [
            inst
            for inst in self._by_symbol.values()
            if q in inst.symbol.upper() or q in inst.name.upper() or q in inst.sector.upper()
        ]
