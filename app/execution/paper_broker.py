from __future__ import annotations

from dataclasses import dataclass
from typing import Any
import uuid

from app.core.clock import Clock, default_clock
from app.core.config import get_settings
from app.data.schemas import NormalizedQuote, RiskDecision
from app.data.storage import MarketStorage
from app.data.symbol_master import SymbolMaster
from app.execution.order_state import OrderSide, OrderStatus, OrderType
from app.research.costs import compute_indian_equity_leg_cost
from app.risk.limits import PortfolioSnapshot, RiskLimits


@dataclass
class PaperOrderRequest:
    exchange: str
    symbol: str
    side: str  # BUY | SELL
    quantity: int
    order_type: str = "MARKET"  # MARKET | LIMIT
    product: str = "CNC"  # CNC | MIS
    limit_price: float | None = None
    stop_loss: float | None = None
    target_price: float | None = None
    strategy_id: str | None = None
    signal_id: str | None = None
    idempotency_key: str | None = None


class PaperBroker:
    """
    Persistent local paper-trading broker backed by SQLite.

    Simulates conservative fills with slippage & Indian statutory charges,
    enforces daily loss lock & kill switch, and reconciles cleanly across restarts.
    """

    ACCOUNT_ID = "default_paper"

    def __init__(
        self,
        storage: MarketStorage,
        symbol_master: SymbolMaster | None = None,
        limits: RiskLimits | None = None,
        clock: Clock = default_clock,
        slippage_bps: float = 5.0,
    ) -> None:
        self.storage = storage
        self.symbol_master = symbol_master or SymbolMaster()
        self.limits = limits or RiskLimits.from_config()
        self.clock = clock
        self.slippage_bps = slippage_bps
        self._ensure_account()

    def _ensure_account(self) -> None:
        settings = get_settings()
        init_cap = settings.paper_initial_capital_inr or self.limits.initial_capital_inr
        today = self.clock.now_ist().date().isoformat()
        now_utc = self.clock.now_utc().isoformat()
        with self.storage.connect() as conn:
            row = conn.execute(
                "SELECT * FROM paper_account WHERE account_id=?", (self.ACCOUNT_ID,)
            ).fetchone()
            if row is None:
                conn.execute(
                    """
                    INSERT INTO paper_account (
                        account_id, initial_capital_inr, cash_inr, realised_pnl_today_inr,
                        trading_date, daily_loss_locked, kill_switch_active, updated_at
                    ) VALUES (?, ?, ?, 0.0, ?, 0, 0, ?)
                    """,
                    (self.ACCOUNT_ID, init_cap, init_cap, today, now_utc),
                )
            elif row["trading_date"] != today:
                conn.execute(
                    """
                    UPDATE paper_account
                    SET realised_pnl_today_inr=0.0, trading_date=?, daily_loss_locked=0, updated_at=?
                    WHERE account_id=?
                    """,
                    (today, now_utc, self.ACCOUNT_ID),
                )

    def get_account(self) -> dict[str, Any]:
        self._ensure_account()
        with self.storage.connect() as conn:
            row = conn.execute(
                "SELECT * FROM paper_account WHERE account_id=?", (self.ACCOUNT_ID,)
            ).fetchone()
        return dict(row)

    def set_kill_switch(self, active: bool) -> dict[str, Any]:
        now_utc = self.clock.now_utc().isoformat()
        with self.storage.connect() as conn:
            conn.execute(
                "UPDATE paper_account SET kill_switch_active=?, updated_at=? WHERE account_id=?",
                (1 if active else 0, now_utc, self.ACCOUNT_ID),
            )
        self.storage.log_system_event(
            "paper_broker",
            "WARNING" if active else "INFO",
            "kill_switch_toggled",
            f"Manual kill switch {'ACTIVATED' if active else 'CLEARED'}",
        )
        return self.get_account()

    def get_positions(self) -> list[dict[str, Any]]:
        with self.storage.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM positions WHERE quantity != 0 ORDER BY symbol"
            ).fetchall()
        return [dict(r) for r in rows]

    def get_orders(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.storage.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM orders ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    def get_fills(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.storage.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM fills ORDER BY filled_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    def get_portfolio_snapshot(self, quotes_by_symbol: dict[str, NormalizedQuote] | None = None) -> PortfolioSnapshot:
        acct = self.get_account()
        positions = self.get_positions()
        quotes_by_symbol = quotes_by_symbol or {}

        unrealised = 0.0
        open_planned_risk = 0.0
        sector_exposure: dict[str, float] = {}
        open_syms: set[str] = set()

        for p in positions:
            sym = p["symbol"].upper()
            qty = int(p["quantity"])
            avg = float(p["avg_price"])
            open_syms.add(sym)
            q = quotes_by_symbol.get(sym)
            ltp = q.ltp if q else avg
            unrealised += (ltp - avg) * qty
            if p["stop_loss"] is not None and p["stop_loss"] < avg:
                open_planned_risk += (avg - float(p["stop_loss"])) * qty
            inst = self.symbol_master.get(sym, p["exchange"])
            sec = inst.sector if inst else "UNKNOWN"
            sector_exposure[sec] = sector_exposure.get(sec, 0.0) + (ltp * qty)

        equity = float(acct["cash_inr"]) + sum(
            (quotes_by_symbol[p["symbol"]].ltp if p["symbol"] in quotes_by_symbol else float(p["avg_price"]))
            * int(p["quantity"])
            for p in positions
        )
        return PortfolioSnapshot(
            equity_inr=round(equity, 2),
            available_cash_inr=round(float(acct["cash_inr"]), 2),
            realised_pnl_today_inr=round(float(acct["realised_pnl_today_inr"]), 2),
            unrealised_pnl_inr=round(unrealised, 2),
            open_positions_count=len(positions),
            open_symbols=open_syms,
            open_planned_risk_inr=round(open_planned_risk, 2),
            sector_exposure_inr=sector_exposure,
            kill_switch_active=bool(acct["kill_switch_active"]),
            daily_loss_locked=bool(acct["daily_loss_locked"]),
        )

    def place_order(
        self,
        req: PaperOrderRequest,
        market_price: float,
        risk_decision: RiskDecision | None = None,
    ) -> dict[str, Any]:
        """Place and conservatively simulate execution of a paper order with idempotency."""
        idem_key = req.idempotency_key or uuid.uuid4().hex
        with self.storage.connect() as conn:
            existing = conn.execute(
                "SELECT * FROM orders WHERE idempotency_key=?", (idem_key,)
            ).fetchone()
            if existing is not None:
                return dict(existing)

        acct = self.get_account()
        now_utc = self.clock.now_utc().isoformat()
        order_id = f"PO_{uuid.uuid4().hex[:10]}"
        side = OrderSide(req.side.upper())
        otype = OrderType(req.order_type.upper())
        symbol = req.symbol.upper().strip()
        exchange = req.exchange.upper().strip()

        reject_reason: str | None = None
        if acct["kill_switch_active"]:
            reject_reason = "kill_switch_active"
        elif acct["daily_loss_locked"] and side == OrderSide.BUY:
            reject_reason = "daily_loss_locked"
        elif req.quantity <= 0:
            reject_reason = "quantity_must_be_positive"
        elif market_price <= 0:
            reject_reason = "invalid_market_price"
        elif risk_decision is not None and not risk_decision.approved and side == OrderSide.BUY:
            reject_reason = ";".join(risk_decision.reasons) or "risk_gate_blocked"

        if reject_reason is not None:
            with self.storage.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO orders (
                        order_id, idempotency_key, mode, exchange, symbol, side, order_type, product,
                        quantity, filled_qty, limit_price, stop_loss, target_price, strategy_id,
                        signal_id, status, reject_reason, created_at, updated_at
                    ) VALUES (?, ?, 'PAPER', ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        order_id, idem_key, exchange, symbol, side.value, otype.value, req.product.upper(),
                        req.quantity, req.limit_price, req.stop_loss, req.target_price, req.strategy_id,
                        req.signal_id, OrderStatus.REJECTED.value, reject_reason, now_utc, now_utc,
                    ),
                )
            self.storage.log_risk_event(symbol, req.strategy_id, "BLOCK", [reject_reason])
            return self.get_order(order_id)

        # Conservative limit order check
        if otype == OrderType.LIMIT and req.limit_price is not None:
            can_fill_now = (market_price <= req.limit_price) if side == OrderSide.BUY else (market_price >= req.limit_price)
            if not can_fill_now:
                with self.storage.connect() as conn:
                    conn.execute(
                        """
                        INSERT INTO orders (
                            order_id, idempotency_key, mode, exchange, symbol, side, order_type, product,
                            quantity, filled_qty, limit_price, stop_loss, target_price, strategy_id,
                            signal_id, status, reject_reason, created_at, updated_at
                        ) VALUES (?, ?, 'PAPER', ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
                        """,
                        (
                            order_id, idem_key, exchange, symbol, side.value, otype.value, req.product.upper(),
                            req.quantity, req.limit_price, req.stop_loss, req.target_price, req.strategy_id,
                            req.signal_id, OrderStatus.OPEN.value, now_utc, now_utc,
                        ),
                    )
                return self.get_order(order_id)

        # Simulate market fill with conservative adverse slippage
        slip_mult = (1.0 + self.slippage_bps / 10000.0) if side == OrderSide.BUY else (1.0 - self.slippage_bps / 10000.0)
        fill_price = round(market_price * slip_mult, 2)
        if otype == OrderType.LIMIT and req.limit_price is not None:
            fill_price = min(fill_price, req.limit_price) if side == OrderSide.BUY else max(fill_price, req.limit_price)

        cost = compute_indian_equity_leg_cost(fill_price, req.quantity, side.value, product=req.product.upper())
        slippage_inr = round(abs(fill_price - market_price) * req.quantity, 2)

        with self.storage.connect() as conn:
            acct_row = conn.execute("SELECT * FROM paper_account WHERE account_id=?", (self.ACCOUNT_ID,)).fetchone()
            cash = float(acct_row["cash_inr"])
            realised_today = float(acct_row["realised_pnl_today_inr"])

            pos_row = conn.execute(
                "SELECT * FROM positions WHERE exchange=? AND symbol=? AND product=?",
                (exchange, symbol, req.product.upper()),
            ).fetchone()

            if side == OrderSide.BUY:
                total_debit = (fill_price * req.quantity) + cost.total_charges_inr
                if total_debit > cash:
                    conn.execute(
                        """
                        INSERT INTO orders (
                            order_id, idempotency_key, mode, exchange, symbol, side, order_type, product,
                            quantity, filled_qty, limit_price, stop_loss, target_price, strategy_id,
                            signal_id, status, reject_reason, created_at, updated_at
                        ) VALUES (?, ?, 'PAPER', ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, 'insufficient_virtual_cash', ?, ?)
                        """,
                        (
                            order_id, idem_key, exchange, symbol, side.value, otype.value, req.product.upper(),
                            req.quantity, req.limit_price, req.stop_loss, req.target_price, req.strategy_id,
                            req.signal_id, OrderStatus.REJECTED.value, now_utc, now_utc,
                        ),
                    )
                    return self.get_order(order_id)

                new_cash = cash - total_debit
                if pos_row and int(pos_row["quantity"]) > 0:
                    old_q = int(pos_row["quantity"])
                    old_avg = float(pos_row["avg_price"])
                    new_q = old_q + req.quantity
                    new_avg = ((old_q * old_avg) + (req.quantity * fill_price)) / new_q
                    realised_cum = float(pos_row["realised_pnl_inr"])
                else:
                    new_q = req.quantity
                    new_avg = fill_price
                    realised_cum = float(pos_row["realised_pnl_inr"]) if pos_row else 0.0

                conn.execute(
                    """
                    INSERT INTO positions (
                        exchange, symbol, product, quantity, avg_price, stop_loss, target_price,
                        strategy_id, realised_pnl_inr, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(exchange, symbol, product) DO UPDATE SET
                        quantity=excluded.quantity, avg_price=excluded.avg_price,
                        stop_loss=COALESCE(excluded.stop_loss, positions.stop_loss),
                        target_price=COALESCE(excluded.target_price, positions.target_price),
                        updated_at=excluded.updated_at
                    """,
                    (
                        exchange, symbol, req.product.upper(), new_q, round(new_avg, 2),
                        req.stop_loss, req.target_price, req.strategy_id, realised_cum, now_utc,
                    ),
                )
            else:
                # SELL against existing paper holding
                if pos_row is None or int(pos_row["quantity"]) < req.quantity:
                    conn.execute(
                        """
                        INSERT INTO orders (
                            order_id, idempotency_key, mode, exchange, symbol, side, order_type, product,
                            quantity, filled_qty, limit_price, stop_loss, target_price, strategy_id,
                            signal_id, status, reject_reason, created_at, updated_at
                        ) VALUES (?, ?, 'PAPER', ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, 'insufficient_holding_quantity', ?, ?)
                        """,
                        (
                            order_id, idem_key, exchange, symbol, side.value, otype.value, req.product.upper(),
                            req.quantity, req.limit_price, req.stop_loss, req.target_price, req.strategy_id,
                            req.signal_id, OrderStatus.REJECTED.value, now_utc, now_utc,
                        ),
                    )
                    return self.get_order(order_id)

                old_q = int(pos_row["quantity"])
                avg_p = float(pos_row["avg_price"])
                trade_pnl = (fill_price - avg_p) * req.quantity - cost.total_charges_inr
                new_cash = cash + (fill_price * req.quantity) - cost.total_charges_inr
                realised_today += trade_pnl
                new_q = old_q - req.quantity
                realised_cum = float(pos_row["realised_pnl_inr"]) + trade_pnl

                conn.execute(
                    """
                    UPDATE positions SET quantity=?, realised_pnl_inr=?, updated_at=?
                    WHERE exchange=? AND symbol=? AND product=?
                    """,
                    (new_q, round(realised_cum, 2), now_utc, exchange, symbol, req.product.upper()),
                )

            # Check daily loss lock trigger
            daily_lock = 1 if realised_today <= -(float(acct_row["initial_capital_inr"]) * self.limits.max_daily_loss_fraction) else int(acct_row["daily_loss_locked"])
            conn.execute(
                """
                UPDATE paper_account
                SET cash_inr=?, realised_pnl_today_inr=?, daily_loss_locked=?, updated_at=?
                WHERE account_id=?
                """,
                (round(new_cash, 2), round(realised_today, 2), daily_lock, now_utc, self.ACCOUNT_ID),
            )

            conn.execute(
                """
                INSERT INTO orders (
                    order_id, idempotency_key, mode, exchange, symbol, side, order_type, product,
                    quantity, filled_qty, limit_price, stop_loss, target_price, strategy_id,
                    signal_id, status, reject_reason, created_at, updated_at
                ) VALUES (?, ?, 'PAPER', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
                """,
                (
                    order_id, idem_key, exchange, symbol, side.value, otype.value, req.product.upper(),
                    req.quantity, req.quantity, req.limit_price, req.stop_loss, req.target_price,
                    req.strategy_id, req.signal_id, OrderStatus.FILLED.value, now_utc, now_utc,
                ),
            )
            fill_id = f"PF_{uuid.uuid4().hex[:10]}"
            conn.execute(
                """
                INSERT INTO fills (
                    fill_id, order_id, exchange, symbol, side, quantity, fill_price,
                    charges_inr, slippage_inr, is_simulated, filled_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    fill_id, order_id, exchange, symbol, side.value, req.quantity,
                    fill_price, cost.total_charges_inr, slippage_inr, now_utc,
                ),
            )

        return self.get_order(order_id)

    def get_order(self, order_id: str) -> dict[str, Any]:
        with self.storage.connect() as conn:
            row = conn.execute("SELECT * FROM orders WHERE order_id=?", (order_id,)).fetchone()
        if row is None:
            raise KeyError(f"Order not found: {order_id}")
        return dict(row)

    def cancel_order(self, order_id: str) -> dict[str, Any]:
        now_utc = self.clock.now_utc().isoformat()
        with self.storage.connect() as conn:
            row = conn.execute("SELECT * FROM orders WHERE order_id=?", (order_id,)).fetchone()
            if row is None:
                raise KeyError(f"Order not found: {order_id}")
            if row["status"] not in (OrderStatus.NEW.value, OrderStatus.OPEN.value):
                raise ValueError(f"Cannot cancel order in status {row['status']}")
            conn.execute(
                "UPDATE orders SET status=?, updated_at=? WHERE order_id=?",
                (OrderStatus.CANCELLED.value, now_utc, order_id),
            )
        return self.get_order(order_id)

    def check_exits_and_square_off(
        self, quotes_by_symbol: dict[str, NormalizedQuote], force_mis_square_off: bool = False
    ) -> list[dict[str, Any]]:
        """Trigger stop-loss / target exits or mandatory MIS square-off against latest quotes."""
        triggered_orders: list[dict[str, Any]] = []
        for pos in self.get_positions():
            sym = pos["symbol"].upper()
            q = quotes_by_symbol.get(sym)
            if q is None:
                continue
            qty = int(pos["quantity"])
            if qty <= 0:
                continue
            reason = None
            if force_mis_square_off and pos["product"] == "MIS":
                reason = "mandatory_intraday_square_off"
            elif pos["stop_loss"] is not None and q.ltp <= float(pos["stop_loss"]):
                reason = "stop_loss_triggered"
            elif pos["target_price"] is not None and q.ltp >= float(pos["target_price"]):
                reason = "target_triggered"

            if reason:
                order = self.place_order(
                    PaperOrderRequest(
                        exchange=pos["exchange"],
                        symbol=sym,
                        side="SELL",
                        quantity=qty,
                        order_type="MARKET",
                        product=pos["product"],
                        strategy_id=pos["strategy_id"],
                    ),
                    market_price=q.ltp,
                )
                self.storage.log_system_event("paper_broker", "INFO", reason, f"Closed {sym} qty={qty} @ {q.ltp}")
                triggered_orders.append(order)
        return triggered_orders

    def get_portfolio_summary(self, quotes_by_symbol: dict[str, NormalizedQuote] | None = None) -> dict[str, Any]:
        quotes_by_symbol = quotes_by_symbol or {}
        acct = self.get_account()
        positions = self.get_positions()
        snap = self.get_portfolio_snapshot(quotes_by_symbol)
        fills = self.get_fills(limit=500)

        enriched_positions = []
        for p in positions:
            sym = p["symbol"].upper()
            q = quotes_by_symbol.get(sym)
            ltp = q.ltp if q else float(p["avg_price"])
            qty = int(p["quantity"])
            avg = float(p["avg_price"])
            unrealised = round((ltp - avg) * qty, 2)
            enriched_positions.append({
                **p,
                "ltp": ltp,
                "market_value_inr": round(ltp * qty, 2),
                "unrealised_pnl_inr": unrealised,
            })

        return {
            "mode": "PAPER_ONLY",
            "account": acct,
            "equity_inr": snap.equity_inr,
            "available_cash_inr": snap.available_cash_inr,
            "unrealised_pnl_inr": snap.unrealised_pnl_inr,
            "realised_pnl_today_inr": snap.realised_pnl_today_inr,
            "open_planned_risk_inr": snap.open_planned_risk_inr,
            "sector_exposure_inr": snap.sector_exposure_inr,
            "positions": enriched_positions,
            "recent_orders": self.get_orders(limit=50),
            "recent_fills": fills[:50],
        }
