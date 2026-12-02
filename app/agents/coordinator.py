from __future__ import annotations

from dataclasses import dataclass
from typing import Any
import pandas as pd

from app.core.clock import Clock
from app.data.schemas import SignalCandidate, SignalState, sanitize_for_json
from app.features.order_blocks import compute_smc_analysis


@dataclass
class AgentStepResult:
    agent_name: str
    role: str
    status: str  # OK | WARNING | BLOCKED
    summary: str
    data: dict[str, Any]


class TradingAgentsCoordinator:
    """
    7-Agent Decision-Support Pipeline (adapted from Day Trader Skill & Market Lab):
    1. ScannerAgent         -> Universe rank, liquidity, Supertrend, RS
    2. OrderBlockAgent      -> Smart Money Concepts (OBs, FVGs, BOS/CHoCH, Liquidity Sweeps)
    3. ContextAgent         -> Point-in-time fundamentals, sector peers, news & event flags
    4. TradePlannerAgent    -> Actionable BUY / SELL / HOLD / WATCH / EXIT / NO_TRADE plan
    5. RiskAgent            -> Fail-closed RiskGate sizing, rupee risk, charges, PASS/BLOCK
    6. ReplayAgent          -> Historical backtest & Monte Carlo expectancy check
    7. ExecutionMonitorAgent-> Paper position monitoring & Order Ticket Preview
    """

    def __init__(self, service) -> None:
        self.svc = service

    def run_for_symbol(self, symbol: str, exchange: str = "NSE") -> dict[str, Any]:
        sym = symbol.upper().strip()
        ex = exchange.upper().strip()
        inst = self.svc.symbol_master.get(sym, ex)
        if inst is None:
            return {"error": f"Unknown instrument: {ex}:{sym}", "steps": []}

        steps: list[AgentStepResult] = []
        daily_df = self.svc.get_feature_frame(sym, "1d", ex)
        intra_df = self.svc.get_feature_frame(sym, "5m", ex)
        quotes = {q.symbol: q for q in self.svc.storage.list_latest_quotes()}
        q = quotes.get(sym)

        # 1. ScannerAgent
        screener_rows = self.svc.run_screener()
        rank_idx = next((i + 1 for i, r in enumerate(screener_rows) if r["symbol"] == sym), None)
        last_d = daily_df.iloc[-1] if not daily_df.empty else None
        st_dir = int(last_d["supertrend_dir"]) if (last_d is not None and pd.notna(last_d.get("supertrend_dir"))) else 0
        rsi_val = round(float(last_d["rsi_14"]), 1) if (last_d is not None and pd.notna(last_d.get("rsi_14"))) else None
        rel_vol = round(float(last_d["rel_volume"]), 2) if (last_d is not None and pd.notna(last_d.get("rel_volume"))) else None
        scanner_summary = (
            f"Screener Rank #{rank_idx}/{len(screener_rows)} | Supertrend={'BULL' if st_dir > 0 else 'BEAR'} | "
            f"RSI(14)={rsi_val} | RelVol={rel_vol}x"
        )
        steps.append(
            AgentStepResult(
                agent_name="ScannerAgent",
                role="Market & Screener Scanner",
                status="OK",
                summary=scanner_summary,
                data={
                    "rank": rank_idx,
                    "universe_size": len(screener_rows),
                    "supertrend": "BULL" if st_dir > 0 else "BEAR",
                    "rsi_14": rsi_val,
                    "rel_volume": rel_vol,
                },
            )
        )

        # 2. OrderBlockAgent (SMC)
        smc = compute_smc_analysis(daily_df)
        smc_dict = smc.to_dict()
        ob_cnt = len(smc.active_order_blocks)
        fvg_cnt = len(smc.active_fvgs)
        ob_summary = (
            f"SMC Bias={smc.bias} | Zone={smc.premium_discount_zone} ({smc.range_position_pct}%) | "
            f"Active OBs={ob_cnt}, FVGs={fvg_cnt}, Sweeps={len(smc.sweeps)}"
        )
        steps.append(
            AgentStepResult(
                agent_name="OrderBlockAgent",
                role="Order-Block & Smart Money Structure",
                status="OK",
                summary=ob_summary,
                data=smc_dict,
            )
        )

        # 3. ContextAgent
        note = self.svc.get_symbol_research_note(sym)
        news_items = note.get("news", [])
        high_impact = any(n.get("high_impact") and not n.get("is_rumor") for n in news_items)
        ctx_status = "WARNING" if high_impact else "OK"
        ctx_summary = (
            f"Fundamentals={'available' if isinstance(note.get('fundamental_point_in_time'), dict) else 'unavailable'} | "
            f"News/Filings={len(news_items)} | High-Impact Event={'YES (CAUTION)' if high_impact else 'NO'}"
        )
        steps.append(
            AgentStepResult(
                agent_name="ContextAgent",
                role="News, Filings & Fundamental Context",
                status=ctx_status,
                summary=ctx_summary,
                data={
                    "fundamentals": note.get("fundamental_point_in_time"),
                    "sector_peers": note.get("sector_peers", []),
                    "news": news_items,
                    "high_impact_event": high_impact,
                },
            )
        )

        # 4. TradePlannerAgent (BUY / SELL / HOLD / WATCH / EXIT / NO_TRADE)
        sigs = self.svc.scan_signals(symbols=[sym], allow_research_historical=True)
        portfolio_summary = self.svc.paper_broker.get_portfolio_summary(quotes)
        held_pos = next((p for p in portfolio_summary["positions"] if p["symbol"] == sym), None)

        action_label = "WATCH"
        guidance = "No high-conviction entry right now; monitor key support / Order-Block zones."
        best_sig: SignalCandidate | None = sigs[0] if sigs else None

        if held_pos:
            ltp = float(held_pos["ltp"])
            sl = held_pos.get("stop_loss")
            tgt = held_pos.get("target_price")
            sell_sigs = [s for s in sigs if s.status == SignalState.SELL_SETUP]
            if sl is not None and ltp <= float(sl):
                action_label = "EXIT"
                guidance = f"HOLDING STOP HIT: LTP ₹{ltp:.2f} <= Stop ₹{float(sl):.2f}. Exit position."
            elif tgt is not None and ltp >= float(tgt):
                action_label = "EXIT"
                guidance = f"TARGET REACHED: LTP ₹{ltp:.2f} >= Target ₹{float(tgt):.2f}. Book profit / trail."
            elif sell_sigs:
                action_label = "SELL_SETUP"
                guidance = f"Bearish OB / structure rejection while holding qty={held_pos['quantity']}. Consider partial/full exit."
                best_sig = sell_sigs[0]
            else:
                action_label = "HOLD"
                guidance = f"Holding {held_pos['quantity']} sh @ ₹{held_pos['avg_price']:.2f} (LTP ₹{ltp:.2f}). No exit trigger yet."
        elif best_sig is not None:
            action_label = best_sig.status.value
            if best_sig.status == SignalState.BUY_SETUP:
                guidance = (
                    f"BUY SETUP via {best_sig.strategy_id}: Entry ₹{best_sig.entry_zone[0]:.2f}–₹{best_sig.entry_zone[1]:.2f}, "
                    f"Stop ₹{best_sig.stop_loss:.2f}, Targets {[round(t, 2) for t in best_sig.targets]} ({best_sig.reward_risk:.2f}R)."
                )
            elif best_sig.status == SignalState.NO_TRADE:
                guidance = f"NO TRADE (Blocked): {', '.join(best_sig.block_reasons)}"
            elif best_sig.status == SignalState.WATCH:
                guidance = f"WATCH ({best_sig.strategy_id}): Setup forming near ₹{best_sig.entry_zone[0]:.2f}; wait for confirmation."

        steps.append(
            AgentStepResult(
                agent_name="TradePlannerAgent",
                role="Entry, Exit & Buy/Sell/Hold Planner",
                status="BLOCKED" if action_label == "NO_TRADE" else "OK",
                summary=f"Recommendation: {action_label} — {guidance}",
                data={
                    "recommended_action": action_label,
                    "guidance": guidance,
                    "primary_signal": best_sig.model_dump() if best_sig else None,
                    "all_signals": [s.model_dump() for s in sigs],
                },
            )
        )

        # 5. RiskAgent
        portfolio_snap = self.svc.paper_broker.get_portfolio_snapshot(quotes)
        adv = float(daily_df["volume"].tail(20).mean()) if not daily_df.empty else None
        if best_sig is not None:
            risk_dec = self.svc.risk_gate.evaluate(
                best_sig,
                portfolio=portfolio_snap,
                instrument=inst,
                is_intraday_strategy=(best_sig.timeframe == "5m"),
                high_impact_event=high_impact,
                avg_daily_volume=adv,
                allow_research_historical=True,
            )
            risk_status = "OK" if risk_dec.approved else "BLOCKED"
            risk_summary = (
                f"RiskGate={risk_dec.decision} | Qty={risk_dec.adjusted_qty} | "
                f"Planned Loss=₹{risk_dec.max_planned_loss_inr:,.2f} | "
                f"Est Charges=₹{risk_dec.estimated_charges_inr:,.2f}"
                + (f" | Reasons={risk_dec.reasons}" if risk_dec.reasons else "")
            )
            risk_data = risk_dec.model_dump()
        else:
            risk_status = "OK"
            risk_summary = "No active BUY/SELL signal to size; capital preserved (cash intact)."
            risk_data = {"decision": "NO_SIGNAL", "available_cash_inr": portfolio_snap.available_cash_inr}

        steps.append(
            AgentStepResult(
                agent_name="RiskAgent",
                role="Position Sizing & Fail-Closed Risk Gate",
                status=risk_status,
                summary=risk_summary,
                data=risk_data,
            )
        )

        # 6. ReplayAgent (Historical Backtest Validation)
        bt_strat_id = best_sig.strategy_id if (best_sig and best_sig.strategy_id in self.svc.strategies) else "order_block_smc_v1"
        try:
            bt = self.svc.run_strategy_backtest(sym, strategy_id=bt_strat_id, run_wf=False)
            m = bt["metrics"]
            replay_summary = (
                f"Historical Replay ({bt_strat_id}): Return={m['total_return_pct']:+.2f}%, "
                f"WinRate={m['win_rate_pct']}%, PF={m['profit_factor']}, Trades={m['trade_count']}, "
                f"MC P50={bt['monte_carlo'].get('p50_return_pct', 0.0):+.2f}%"
            )
            replay_data = {"metrics": m, "monte_carlo": bt["monte_carlo"], "strategy_id": bt_strat_id}
            replay_status = "OK"
        except Exception as exc:
            replay_summary = f"Replay skipped: {exc}"
            replay_data = {}
            replay_status = "WARNING"

        steps.append(
            AgentStepResult(
                agent_name="ReplayAgent",
                role="Backtest & Monte Carlo Time-Machine",
                status=replay_status,
                summary=replay_summary,
                data=replay_data,
            )
        )

        # 7. ExecutionMonitorAgent
        ticket_preview = None
        if best_sig is not None and best_sig.status == SignalState.BUY_SETUP and best_sig.suggested_qty > 0:
            ticket_preview = {
                "mode": "PAPER_ONLY (Live trading disabled in MVP)",
                "exchange": ex,
                "symbol": sym,
                "side": best_sig.side,
                "quantity": best_sig.suggested_qty,
                "entry_price_ref": best_sig.current_price,
                "stop_loss": best_sig.stop_loss,
                "targets": best_sig.targets,
                "max_planned_loss_inr": best_sig.max_planned_loss_inr,
                "estimated_charges_inr": best_sig.estimated_charges_inr,
                "requires_human_confirmation": True,
            }
        exec_summary = (
            f"Paper Cash=₹{portfolio_summary['available_cash_inr']:,.2f} | "
            f"Live Execution=DISABLED | "
            f"Ticket={'READY FOR PAPER REVIEW' if ticket_preview else 'STANDBY'}"
        )
        steps.append(
            AgentStepResult(
                agent_name="ExecutionMonitorAgent",
                role="Paper Ticket & Position Monitor",
                status="OK",
                summary=exec_summary,
                data={
                    "ticket_preview": ticket_preview,
                    "held_position": held_pos,
                    "live_trading_enabled": False,
                },
            )
        )

        return sanitize_for_json({
            "symbol": sym,
            "exchange": ex,
            "as_of_ist": Clock.format_ist(self.svc.clock.now_utc()),
            "quote": q.model_dump() if q else None,
            "recommended_action": action_label,
            "guidance": guidance,
            "steps": [s.__dict__ for s in steps],
        })
