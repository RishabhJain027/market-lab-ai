from __future__ import annotations

import asyncio
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from app.core.clock import Clock
from app.data.schemas import SignalState
from app.execution.paper_broker import PaperOrderRequest
from app.features.order_blocks import compute_smc_analysis
from app.service import MarketLabService


st.set_page_config(
    page_title="Market Lab AI — Indian Equity, Order-Block & Multi-Agent Terminal",
    page_icon="📊",
    layout="wide",
)


@st.cache_resource
def get_svc() -> MarketLabService:
    svc = MarketLabService()
    if not svc.storage.list_latest_quotes():
        svc.bootstrap_sync()
    return svc


svc = get_svc()

if "selected_symbol" not in st.session_state:
    st.session_state["selected_symbol"] = "RELIANCE"
if "nav_page" not in st.session_state:
    st.session_state["nav_page"] = "1. Overview"

NAV_PAGES = [
    "1. Overview",
    "2. Live Screener & Filters",
    "3. Stock Terminal (Charts & Order-Blocks)",
    "4. AI Signals & Buy/Sell/Hold",
    "5. AI Agents Hub (7-Agent Desk)",
    "6. Strategy Lab & Backtest",
    "7. Paper Portfolio",
    "8. News & Events",
    "9. Model Monitor",
    "10. System Health & Settings",
]

# Sidebar Controls
st.sidebar.title("Market Lab AI")
st.sidebar.caption("NSE/BSE Intelligence · Order Blocks · Multi-Agent Paper Terminal")
st.sidebar.info("Mode: **PAPER_ONLY** (Real-money live execution disabled)")

page = st.sidebar.radio(
    "Navigation",
    NAV_PAGES,
    index=NAV_PAGES.index(st.session_state["nav_page"]) if st.session_state["nav_page"] in NAV_PAGES else 0,
)
st.session_state["nav_page"] = page

st.sidebar.markdown("---")
st.sidebar.subheader("Data Feed Controls")
if st.sidebar.button("Fetch Live Yahoo Quotes (UNOFFICIAL)", use_container_width=True):
    with st.spinner("Fetching Yahoo Finance India (.NS) quotes & candles..."):
        try:
            res = asyncio.run(svc.refresh_live_yahoo(max_symbols=12))
            if res["updated"] > 0:
                st.sidebar.success(f"Updated {res['updated']} symbols (UNOFFICIAL feed)")
            else:
                st.sidebar.warning(f"No symbols updated. Errors: {res['errors'][:2]}")
        except Exception as exc:
            st.sidebar.error(f"Live Yahoo fetch failed (offline/throttled): {exc}")

if st.sidebar.button("Re-seed Local Replay Data", use_container_width=True):
    with st.spinner("Seeding deterministic NSE dataset through DataQualityGate..."):
        res = svc.bootstrap_sync()
    st.sidebar.success(f"Seeded {res['quotes_updated']} symbols ({res['feed_mode']})")

# Prominent non-negotiable data provenance banner
health_info = svc.get_data_health()
prov = health_info["provider"]
st.warning(
    f"**PRIMARY PROVIDER:** `{prov['provider']}` | **FEED MODE:** `{prov['feed_mode'].upper()}` | "
    f"**EXECUTION GRADE:** `{'YES' if prov['is_execution_grade'] else 'NO (RESEARCH / UNOFFICIAL)'}` | "
    f"**AS OF:** `{health_info['as_of_ist']}` — *All signals are decision-support only, not investment advice.*"
)

# Global Top Stock Search & Quick-Jump Bar
all_equities = svc.symbol_master.list_equities()
search_col1, search_col2, search_col3, search_col4 = st.columns([2.2, 2.2, 1.3, 1.3])
search_query = search_col1.text_input(
    "🔍 Search Stock (Symbol, Company Name, Sector, or BSE Code)",
    placeholder="e.g. RELIANCE, TCS, HDFC, BANKING, 500325...",
)
if search_query.strip():
    matched_insts = [i for i in svc.symbol_master.search(search_query) if not i.is_index]
    if not matched_insts:
        matched_insts = all_equities
else:
    matched_insts = all_equities

label_map = {f"{i.symbol} — {i.name} ({i.sector})": i.symbol for i in matched_insts}
labels = list(label_map.keys())
cur_sym = st.session_state["selected_symbol"]
default_idx = next((idx for idx, lbl in enumerate(labels) if label_map[lbl] == cur_sym), 0) if labels else 0
chosen_label = search_col2.selectbox("Select Stock from Search Results", labels, index=default_idx)
chosen_sym = label_map[chosen_label]
st.session_state["selected_symbol"] = chosen_sym

if search_col3.button("📈 Open Chart & OBs", use_container_width=True):
    st.session_state["nav_page"] = "3. Stock Terminal (Charts & Order-Blocks)"
    st.rerun()
if search_col4.button("🤖 Run 7 AI Agents", use_container_width=True):
    st.session_state["nav_page"] = "5. AI Agents Hub (7-Agent Desk)"
    st.rerun()


def _freshness_badge(freshness: str) -> str:
    icons = {
        "LIVE": "🟢 LIVE",
        "DELAYED": "🟡 DELAYED",
        "STALE": "🔴 STALE",
        "HISTORICAL": "📘 HISTORICAL",
        "UNOFFICIAL": "⚠️ UNOFFICIAL",
        "MARKET_CLOSED": "🌙 MARKET_CLOSED",
    }
    return icons.get(freshness, freshness)


def render_candlestick_smc_chart(
    df: pd.DataFrame,
    symbol: str,
    show_ema: bool = True,
    show_vwap: bool = True,
    show_bb: bool = False,
    show_supertrend: bool = True,
    show_ob: bool = True,
    show_fvg: bool = True,
    show_bos: bool = True,
    entry_zone: tuple[float, float] | None = None,
    stop_loss: float | None = None,
    targets: list[float] | None = None,
    height: int = 640,
) -> go.Figure:
    sub = df.tail(140).reset_index(drop=True)
    smc = compute_smc_analysis(sub, swing_n=3, lookback=140)

    fig = make_subplots(
        rows=3,
        cols=1,
        shared_xaxes=True,
        row_heights=[0.62, 0.18, 0.20],
        vertical_spacing=0.04,
        subplot_titles=(f"{symbol} Price · Order Blocks · FVGs · Structure", "Volume", "RSI (14) & MACD Hist"),
    )

    fig.add_trace(
        go.Candlestick(
            x=sub["timestamp"],
            open=sub["open"],
            high=sub["high"],
            low=sub["low"],
            close=sub["close"],
            name="Price",
        ),
        row=1,
        col=1,
    )

    if show_ema:
        for col_name, label, color in [
            ("ema_20", "EMA 20", "#1f77b4"),
            ("ema_50", "EMA 50", "#ff7f0e"),
            ("sma_200", "SMA 200", "#9467bd"),
        ]:
            if col_name in sub.columns and sub[col_name].notna().any():
                fig.add_trace(
                    go.Scatter(x=sub["timestamp"], y=sub[col_name], name=label, mode="lines", line=dict(width=1.4, color=color)),
                    row=1,
                    col=1,
                )

    if show_vwap and "vwap" in sub.columns and sub["vwap"].notna().any():
        fig.add_trace(
            go.Scatter(x=sub["timestamp"], y=sub["vwap"], name="VWAP", mode="lines", line=dict(width=1.3, dash="dot", color="#17becf")),
            row=1,
            col=1,
        )

    if show_bb and "bb_upper" in sub.columns and sub["bb_upper"].notna().any():
        fig.add_trace(go.Scatter(x=sub["timestamp"], y=sub["bb_upper"], name="BB Upper", line=dict(width=1, dash="dash", color="rgba(150,150,150,0.6)")), row=1, col=1)
        fig.add_trace(go.Scatter(x=sub["timestamp"], y=sub["bb_lower"], name="BB Lower", line=dict(width=1, dash="dash", color="rgba(150,150,150,0.6)")), row=1, col=1)

    if show_supertrend and "supertrend_line" in sub.columns and sub["supertrend_line"].notna().any():
        fig.add_trace(
            go.Scatter(x=sub["timestamp"], y=sub["supertrend_line"], name="Supertrend(10,3)", mode="lines", line=dict(width=1.5, color="#e377c2")),
            row=1,
            col=1,
        )

    x_end = sub["timestamp"].iloc[-1]
    if show_ob:
        for ob in smc.active_order_blocks[:5]:
            fill = "rgba(0, 176, 116, 0.18)" if ob.direction > 0 else "rgba(220, 53, 69, 0.18)"
            border = "#00b074" if ob.direction > 0 else "#dc3545"
            lbl = f"{'Bull OB' if ob.direction > 0 else 'Bear OB'} ({ob.structure_type})"
            fig.add_shape(
                type="rect",
                x0=pd.to_datetime(ob.origin_ts),
                x1=x_end,
                y0=ob.lo,
                y1=ob.hi,
                fillcolor=fill,
                line=dict(color=border, width=1),
                row=1,
                col=1,
            )
            fig.add_annotation(
                x=x_end,
                y=(ob.lo + ob.hi) / 2.0,
                text=lbl,
                showarrow=False,
                xanchor="right",
                font=dict(size=10, color=border),
                row=1,
                col=1,
            )

    if show_fvg:
        for fvg in smc.active_fvgs[:4]:
            fill = "rgba(46, 134, 222, 0.14)" if fvg.direction > 0 else "rgba(255, 159, 67, 0.14)"
            fig.add_shape(
                type="rect",
                x0=pd.to_datetime(fvg.timestamp),
                x1=x_end,
                y0=fvg.lo,
                y1=fvg.hi,
                fillcolor=fill,
                line=dict(width=0),
                row=1,
                col=1,
            )

    if show_bos and smc.structure_events:
        evs = smc.structure_events[-10:]
        fig.add_trace(
            go.Scatter(
                x=[pd.to_datetime(e.timestamp) for e in evs],
                y=[e.level for e in evs],
                mode="markers+text",
                text=[f"{e.event_type}({'▲' if e.direction == 'bull' else '▼'})" for e in evs],
                textposition="top center",
                marker=dict(size=7, symbol="diamond", color=["#00b074" if e.direction == "bull" else "#dc3545" for e in evs]),
                name="BOS / CHoCH",
            ),
            row=1,
            col=1,
        )

    if entry_zone is not None:
        fig.add_hrect(y0=entry_zone[0], y1=entry_zone[1], fillcolor="rgba(52, 152, 219, 0.12)", line_width=0, annotation_text="Entry Zone", row=1, col=1)
    if stop_loss is not None and stop_loss > 0:
        fig.add_hline(y=stop_loss, line_dash="dash", line_color="#dc3545", annotation_text=f"Stop ₹{stop_loss:.2f}", row=1, col=1)
    if targets:
        for idx_t, t in enumerate(targets[:2], start=1):
            fig.add_hline(y=t, line_dash="dot", line_color="#00b074", annotation_text=f"Target {idx_t} ₹{t:.2f}", row=1, col=1)

    # Volume subplot
    fig.add_trace(go.Bar(x=sub["timestamp"], y=sub["volume"], name="Volume", marker_color="rgba(100,149,237,0.6)"), row=2, col=1)

    # RSI & MACD Hist subplot
    if "rsi_14" in sub.columns:
        fig.add_trace(go.Scatter(x=sub["timestamp"], y=sub["rsi_14"], name="RSI(14)", line=dict(color="#6c5ce7", width=1.4)), row=3, col=1)
        fig.add_hline(y=70, line_dash="dot", line_color="rgba(220,53,69,0.5)", row=3, col=1)
        fig.add_hline(y=30, line_dash="dot", line_color="rgba(0,176,116,0.5)", row=3, col=1)

    fig.update_layout(height=height, xaxis_rangeslider_visible=False, margin=dict(l=10, r=10, t=35, b=10))
    return fig


# ----------------------------------------------------------------------
# 1. OVERVIEW
# ----------------------------------------------------------------------
if page == "1. Overview":
    st.header("Indian Market Overview & Smart Money Map")
    ov = svc.get_market_overview()
    sess = ov["session"]
    st.markdown(f"**Session:** `{sess['exchange']}` · `{sess['state']}` ({sess['session_name']})")

    idx_cols = st.columns(min(5, max(1, len(ov["indices"]))))
    for i, idx in enumerate(ov["indices"][:5]):
        with idx_cols[i]:
            st.metric(
                label=f"{idx['symbol']} [{idx['freshness']}]",
                value=f"₹{idx['ltp']:,.2f}",
                delta=f"{idx['change_pct']:+.2f}%",
            )

    b = ov["breadth"]
    bcols = st.columns(5)
    bcols[0].metric("Advances / Declines", f"{b['advances']} / {b['declines']}", f"A/D {b['ad_ratio']}")
    bcols[1].metric("% Above 50 EMA", f"{b['pct_above_sma50']}%")
    bcols[2].metric("% Above 200 SMA", f"{b['pct_above_sma200']}%")
    bcols[3].metric("20D Highs / Lows", f"{b['new_20d_highs']} / {b['new_20d_lows']}")
    bcols[4].metric("Breadth Regime", str(b["breadth_regime"]))

    c_left, c_right = st.columns([1.4, 1.0])
    with c_left:
        nifty_df = svc.get_feature_frame("NIFTY 50", "1d", "NSE")
        if not nifty_df.empty:
            st.plotly_chart(
                render_candlestick_smc_chart(nifty_df, "NIFTY 50", show_vwap=False, show_ob=True, show_fvg=False, height=450),
                use_container_width=True,
            )
    with c_right:
        sec_df = pd.DataFrame(ov["sectors"])
        if not sec_df.empty:
            fig_sec = px.bar(
                sec_df.sort_values("avg_change_pct", ascending=True),
                x="avg_change_pct",
                y="sector",
                orientation="h",
                color="avg_change_pct",
                color_continuous_scale="RdYlGn",
                title="Sector Performance vs Session",
            )
            fig_sec.update_layout(height=450)
            st.plotly_chart(fig_sec, use_container_width=True)

    st.subheader("Smart Money Waterfall (Strongest vs Weakest) & Action Summary")
    recs = svc.get_actionable_recommendations()
    rec_df = pd.DataFrame(recs)
    if not rec_df.empty:
        w1, w2 = st.columns(2)
        with w1:
            top_movers = rec_df.sort_values("change_pct", ascending=False).head(10)
            fig_top = px.bar(top_movers, x="symbol", y="change_pct", color="action", title="Top Movers & Current Action")
            st.plotly_chart(fig_top, use_container_width=True)
        with w2:
            fig_scat = px.scatter(
                rec_df,
                x="rsi_14",
                y="rel_volume",
                color="action",
                size="score",
                hover_data=["symbol", "sector", "ltp", "smc_bias", "smc_zone"],
                title="RSI(14) vs Relative Volume (Bubble = Scorecard)",
            )
            st.plotly_chart(fig_scat, use_container_width=True)

        st.dataframe(
            rec_df[["symbol", "sector", "ltp", "change_pct", "action", "when_to_act", "stop_loss", "target_1", "smc_bias", "smc_zone", "supertrend", "freshness"]],
            use_container_width=True,
        )


# ----------------------------------------------------------------------
# 2. LIVE SCREENER & FILTERS
# ----------------------------------------------------------------------
elif page == "2. Live Screener & Filters":
    st.header("NSE Equity Screener & Multi-Factor Filter Engine")
    recs = svc.get_actionable_recommendations()
    scr_rows = svc.run_screener()
    scr_map = {r["symbol"]: r for r in scr_rows}
    merged = []
    for r in recs:
        extra = scr_map.get(r["symbol"], {})
        merged.append({**extra, **r})
    df_all = pd.DataFrame(merged)

    with st.expander("🔎 Filter Panel (Sector, Action, SMC Bias, Supertrend, RSI, Volume, Trend)", expanded=True):
        f1, f2, f3, f4 = st.columns(4)
        sectors = ["ALL"] + sorted(df_all["sector"].dropna().unique().tolist()) if not df_all.empty else ["ALL"]
        f_sector = f1.selectbox("Sector", sectors)
        f_actions = f2.multiselect(
            "Recommendation Action",
            ["BUY_SETUP", "SELL_SETUP", "HOLD", "WATCH", "EXIT", "NO_TRADE"],
            default=["BUY_SETUP", "SELL_SETUP", "HOLD", "WATCH", "EXIT", "NO_TRADE"],
        )
        f_smc = f3.multiselect("SMC Order-Block Bias", ["BULLISH", "BEARISH", "NEUTRAL"], default=["BULLISH", "BEARISH", "NEUTRAL"])
        f_st = f4.multiselect("Supertrend", ["BULL", "BEAR"], default=["BULL", "BEAR"])

        f5, f6, f7, f8 = st.columns(4)
        rsi_range = f5.slider("RSI(14) Range", 0.0, 100.0, (0.0, 100.0))
        min_rv = f6.slider("Min Relative Volume", 0.0, 3.0, 0.0, 0.1)
        only_above_50 = f7.checkbox("Above 50 EMA only", value=False)
        only_above_200 = f8.checkbox("Above 200 SMA only", value=False)

    fdf = df_all.copy()
    if not fdf.empty:
        if f_sector != "ALL":
            fdf = fdf[fdf["sector"] == f_sector]
        fdf = fdf[fdf["action"].isin(f_actions)]
        fdf = fdf[fdf["smc_bias"].isin(f_smc)]
        fdf = fdf[fdf["supertrend"].isin(f_st)]
        fdf = fdf[(fdf["rsi_14"].fillna(50) >= rsi_range[0]) & (fdf["rsi_14"].fillna(50) <= rsi_range[1])]
        fdf = fdf[fdf["rel_volume"].fillna(0) >= min_rv]
        if only_above_50 and "above_ema50" in fdf.columns:
            fdf = fdf[fdf["above_ema50"] == True]
        if only_above_200 and "above_sma200" in fdf.columns:
            fdf = fdf[fdf["above_sma200"] == True]

    st.caption(f"Matched **{len(fdf)}** instruments.")
    if not fdf.empty:
        c_chart, c_preview = st.columns([1.2, 1.3])
        with c_chart:
            fig_rs = px.scatter(
                fdf,
                x="rs_nifty_20d" if "rs_nifty_20d" in fdf.columns else "change_pct",
                y="rel_volume",
                color="action",
                text="symbol",
                hover_data=["ltp", "smc_bias", "smc_zone", "when_to_act"],
                title="Filtered Screener Map (RS vs NIFTY 20D vs RelVolume)",
            )
            fig_rs.update_traces(textposition="top center")
            fig_rs.update_layout(height=420)
            st.plotly_chart(fig_rs, use_container_width=True)

        with c_preview:
            pick_sym = st.selectbox("Quick Chart Preview", fdf["symbol"].tolist(), index=0)
            st.session_state["selected_symbol"] = pick_sym
            pdf = svc.get_feature_frame(pick_sym, "1d", "NSE")
            if not pdf.empty:
                st.plotly_chart(
                    render_candlestick_smc_chart(pdf, pick_sym, show_bb=False, show_vwap=False, height=420),
                    use_container_width=True,
                )

        st.dataframe(
            fdf[["symbol", "sector", "ltp", "change_pct", "action", "when_to_act", "entry_zone", "stop_loss", "target_1", "reward_risk", "smc_bias", "smc_zone", "supertrend", "rsi_14", "rel_volume", "freshness"]],
            use_container_width=True,
        )


# ----------------------------------------------------------------------
# 3. STOCK TERMINAL (CHARTS & ORDER-BLOCKS)
# ----------------------------------------------------------------------
elif page == "3. Stock Terminal (Charts & Order-Blocks)":
    sel_sym = st.session_state["selected_symbol"]
    st.header(f"Stock Research & Order-Block Terminal — {sel_sym}")

    c1, c2, c3, c4 = st.columns([1.5, 1, 1, 2.5])
    sel_sym = c1.selectbox("Symbol", [i.symbol for i in all_equities], index=[i.symbol for i in all_equities].index(sel_sym))
    st.session_state["selected_symbol"] = sel_sym
    sel_iv = c2.selectbox("Timeframe", ["1d", "5m"])
    show_ob = c3.checkbox("Order Blocks & FVGs", value=True)
    layers = c4.multiselect(
        "Technical Overlays",
        ["EMA 20/50/200", "Supertrend", "VWAP", "Bollinger Bands", "BOS / CHoCH"],
        default=["EMA 20/50/200", "Supertrend", "VWAP", "BOS / CHoCH"],
    )

    note = svc.get_symbol_research_note(sel_sym)
    q = note.get("quote")
    if q:
        st.markdown(
            f"### {q['symbol']} · {q['exchange']} — **₹{q['ltp']:,.2f}** (`{q['change_pct'] if 'change_pct' in q else 0:+.2f}%`) "
            f"| {_freshness_badge(q['freshness'])} | Source: `{q['provider']}` | "
            f"Updated: `{Clock.format_ist(pd.to_datetime(q['exchange_timestamp'], utc=True).to_pydatetime())}`"
        )

    df = svc.get_feature_frame(sel_sym, sel_iv, "NSE")
    recs = [r for r in svc.get_actionable_recommendations() if r["symbol"] == sel_sym]
    rec = recs[0] if recs else None
    sigs = [s for s in svc.storage.list_signals(limit=200) if s.symbol == sel_sym]
    best_sig = sigs[0] if sigs else None

    if rec:
        act = rec["action"]
        banner_fn = st.success if act == "BUY_SETUP" else (st.error if act in {"SELL_SETUP", "EXIT", "NO_TRADE"} else st.info)
        banner_fn(f"**RECOMMENDATION: `{act}`** — {rec['when_to_act']} | SMC Bias: `{rec['smc_bias']}` (`{rec['smc_zone']}`) | Supertrend: `{rec['supertrend']}`")

    if not df.empty:
        fig = render_candlestick_smc_chart(
            df,
            sel_sym,
            show_ema=("EMA 20/50/200" in layers),
            show_vwap=("VWAP" in layers),
            show_bb=("Bollinger Bands" in layers),
            show_supertrend=("Supertrend" in layers),
            show_ob=show_ob,
            show_fvg=show_ob,
            show_bos=("BOS / CHoCH" in layers),
            entry_zone=best_sig.entry_zone if best_sig else None,
            stop_loss=best_sig.stop_loss if best_sig else None,
            targets=best_sig.targets if best_sig else None,
            height=650,
        )
        st.plotly_chart(fig, use_container_width=True)

        # Order-Block.com SMC Structure Breakdown
        smc = compute_smc_analysis(df)
        smc_c1, smc_c2, smc_c3 = st.columns(3)
        with smc_c1:
            st.subheader("Smart Money Structure & Zone")
            st.metric("Market Structure Bias", smc.bias, f"Zone: {smc.premium_discount_zone} ({smc.range_position_pct}%)")
            st.write(f"**Swing High:** ₹{smc.swing_high} | **Equilibrium (50%):** ₹{smc.equilibrium_50} | **Swing Low:** ₹{smc.swing_low}")
            if smc.sweeps:
                for sw in smc.sweeps:
                    st.warning(f"⚡ {sw}")
            else:
                st.caption("No liquidity sweeps detected on latest bar.")
        with smc_c2:
            st.subheader("Active Order Blocks")
            if smc.active_order_blocks:
                st.dataframe(
                    pd.DataFrame([
                        {
                            "Type": "Bullish Demand" if ob.direction > 0 else "Bearish Supply",
                            "Zone": f"₹{ob.lo}–₹{ob.hi}",
                            "50% EQ": ob.eq_50,
                            "Dist %": ob.dist_pct,
                            "Tested": ob.tested,
                        }
                        for ob in smc.active_order_blocks[:5]
                    ]),
                    use_container_width=True,
                )
            else:
                st.info("No unbroken order blocks in lookback.")
        with smc_c3:
            st.subheader("Fair Value Gaps & S/R")
            if smc.active_fvgs:
                st.dataframe(
                    pd.DataFrame([
                        {
                            "FVG": "Bullish" if f.direction > 0 else "Bearish",
                            "Gap": f"₹{f.lo}–₹{f.hi}",
                            "Status": f.status,
                            "Dist %": f.dist_pct,
                        }
                        for f in smc.active_fvgs[:4]
                    ]),
                    use_container_width=True,
                )
            if smc.sr_zones:
                st.caption("ATR S/R Clusters: " + ", ".join(f"{z['type'].upper()} ₹{z['mid']} ({z['touches']}x)" for z in smc.sr_zones[:4]))

    # Paper Order Ticket directly in Stock Terminal
    with st.expander("🧾 Paper Order Ticket (Simulated Execution with Fail-Closed RiskGate)", expanded=False):
        t1, t2, t3, t4, t5 = st.columns(5)
        o_side = t1.selectbox("Side", ["BUY", "SELL"])
        o_prod = t2.selectbox("Product", ["CNC", "MIS"])
        o_qty = t3.number_input("Qty", min_value=1, value=max(1, best_sig.suggested_qty if best_sig and best_sig.suggested_qty > 0 else 10))
        o_sl = t4.number_input("Stop Loss (₹)", min_value=0.05, value=float(best_sig.stop_loss if best_sig else (q["ltp"] * 0.97 if q else 100.0)))
        o_tgt = t5.number_input("Target (₹)", min_value=0.05, value=float(best_sig.targets[0] if best_sig and best_sig.targets else (q["ltp"] * 1.05 if q else 105.0)))
        if st.button(f"Submit Paper {o_side} Order for {sel_sym}") and q:
            inst = svc.symbol_master.get(sel_sym, "NSE")
            portfolio_snap = svc.paper_broker.get_portfolio_snapshot({sel_sym: svc.storage.get_latest_quote("NSE", sel_sym)})
            decision = None
            if o_side == "BUY" and best_sig:
                decision = svc.risk_gate.evaluate(best_sig, portfolio_snap, instrument=inst, is_intraday_strategy=(o_prod == "MIS"), allow_research_historical=True)
            order = svc.paper_broker.place_order(
                PaperOrderRequest(
                    exchange="NSE",
                    symbol=sel_sym,
                    side=o_side,
                    quantity=int(o_qty),
                    product=o_prod,
                    stop_loss=float(o_sl),
                    target_price=float(o_tgt),
                    strategy_id=best_sig.strategy_id if best_sig else "terminal_manual",
                ),
                market_price=float(q["ltp"]),
                risk_decision=decision,
            )
            st.success(f"Paper Order `{order['order_id']}` -> `{order['status']}`" + (f" ({order['reject_reason']})" if order.get("reject_reason") else ""))

    col_f, col_n = st.columns(2)
    with col_f:
        st.subheader("Point-in-Time Fundamentals & Sector Peers")
        st.json(note.get("fundamental_point_in_time"))
        if note.get("sector_peers"):
            st.dataframe(pd.DataFrame(note["sector_peers"]), use_container_width=True)
    with col_n:
        st.subheader("News, Filings & Research Assistant")
        for n in note.get("news", []):
            tag = "OFFICIAL FILING" if n["is_official_filing"] else ("UNVERIFIED RUMOR" if n["is_rumor"] else "NEWS")
            st.markdown(f"- **[{tag}]** {n['headline']} ({n['event_type']}) — *{n['publisher']}*")
        q_text = st.text_input("Ask Evidence-Grounded Assistant", value="Why did the latest signal trigger or get blocked, and what do fundamentals show?")
        if q_text:
            ans = svc.answer_research_query(sel_sym, q_text)
            st.info(ans["answer"])
            if ans["citations"]:
                st.caption(f"Citations: {', '.join(ans['citations'])}")


# ----------------------------------------------------------------------
# 4. AI SIGNALS & BUY/SELL/HOLD
# ----------------------------------------------------------------------
elif page == "4. AI Signals & Buy/Sell/Hold":
    st.header("Actionable Signals, Order-Block Setups & Risk Cards")
    b1, b2 = st.columns([1, 3])
    if b1.button("🔄 Scan All 6 Strategies Now", use_container_width=True):
        with st.spinner("Evaluating Trend Pullback, ORB, VWAP Reclaim, RS Momentum, Mean Reversion & Order-Block SMC..."):
            svc.scan_signals(allow_research_historical=True)
        st.success("Scan completed across all strategies & RiskGate.")

    signals = svc.storage.list_signals(limit=200)
    if not signals:
        signals = svc.scan_signals(allow_research_historical=True)

    f1, f2, f3 = st.columns(3)
    status_filter = f1.multiselect(
        "Signal States",
        [s.value for s in SignalState],
        default=[SignalState.BUY_SETUP.value, SignalState.SELL_SETUP.value, SignalState.WATCH.value, SignalState.NO_TRADE.value],
    )
    strat_filter = f2.multiselect("Strategies", list(svc.strategies.keys()), default=list(svc.strategies.keys()))
    min_score = f3.slider("Min Heuristic Score", 0.0, 100.0, 0.0, 5.0)

    filtered = [
        s for s in signals
        if s.status.value in status_filter and s.strategy_id in strat_filter and s.scorecard.total_score >= min_score
    ]
    st.caption(f"Showing **{len(filtered)}** signal cards. Heuristic score is a ranking tool, NOT probability of profit.")

    for sig in filtered[:25]:
        with st.container(border=True):
            top1, top2 = st.columns([3, 2])
            top1.markdown(f"#### {sig.symbol} · {sig.exchange} | `{sig.status.value}` ({sig.side}) · `{sig.strategy_id}` ({sig.timeframe})")
            top2.markdown(f"**{_freshness_badge(sig.freshness.value)}** | Source: `{sig.source}` | Score: **{sig.scorecard.total_score:.1f}/100**")
            m1, m2, m3, m4, m5 = st.columns(5)
            m1.metric("Price", f"₹{sig.current_price:,.2f}")
            m2.metric("Stop Loss", f"₹{sig.stop_loss:,.2f}")
            m3.metric("Target 1", f"₹{sig.targets[0]:,.2f}" if sig.targets else "N/A")
            m4.metric("Reward:Risk", f"{sig.reward_risk:.2f}R")
            m5.metric("Qty / Max Risk", f"{sig.suggested_qty} / ₹{sig.max_planned_loss_inr:,.0f}")
            st.markdown(f"**Entry Zone:** ₹{sig.entry_zone[0]:,.2f}–₹{sig.entry_zone[1]:,.2f} | **Est. Charges:** ₹{sig.estimated_charges_inr:,.2f} | **Horizon:** `{sig.horizon}`")
            st.markdown(f"**Evidence:** {', '.join(sig.evidence) or 'None'} | **Invalidations:** {', '.join(sig.invalidations)}")
            if sig.block_reasons:
                st.error(f"**Blocked Reasons:** {', '.join(sig.block_reasons)}")
            if sig.ml_probability is not None and sig.ml_calibration_status == "VALIDATED":
                st.info(f"Calibrated ML P(+1R before -1R, {sig.ml_horizon}): **{sig.ml_probability:.1%}**")
            else:
                st.caption(f"ML Probability: `{sig.ml_calibration_status}`")


# ----------------------------------------------------------------------
# 5. AI AGENTS HUB (7-AGENT DESK)
# ----------------------------------------------------------------------
elif page == "5. AI Agents Hub (7-Agent Desk)":
    sel_sym = st.session_state["selected_symbol"]
    st.header(f"7-Agent Trading Desk Workflow — {sel_sym}")
    st.caption("Adapted from Day Trader Skill & Market Lab: Scanner -> Order-Block SMC -> News/Fundamentals -> Trade Planner -> Risk Gate -> Historical Replay -> Execution Monitor")

    c1, c2 = st.columns([2, 1])
    agent_sym = c1.selectbox("Target NSE Symbol", [i.symbol for i in all_equities], index=[i.symbol for i in all_equities].index(sel_sym))
    st.session_state["selected_symbol"] = agent_sym
    run_btn = c2.button("🚀 Run Full 7-Agent Analysis", use_container_width=True)

    if run_btn or True:
        res = svc.run_agents(agent_sym, "NSE")
        act = res.get("recommended_action", "WATCH")
        st.subheader(f"Final Desk Verdict: `{act}`")
        st.info(res.get("guidance", ""))

        for step in res.get("steps", []):
            badge = "✅" if step["status"] == "OK" else ("⚠️" if step["status"] == "WARNING" else "🛑")
            with st.expander(f"{badge} **{step['agent_name']}** ({step['role']}) — {step['summary']}", expanded=(step["agent_name"] in {"TradePlannerAgent", "RiskAgent", "OrderBlockAgent"})):
                st.json(step["data"])


# ----------------------------------------------------------------------
# 6. STRATEGY LAB & BACKTEST
# ----------------------------------------------------------------------
elif page == "6. Strategy Lab & Backtest":
    st.header("Strategy Backtesting, Walk-Forward & Sensitivity Lab")
    c1, c2, c3 = st.columns(3)
    bt_sym = c1.selectbox("Symbol", [i.symbol for i in all_equities], index=[i.symbol for i in all_equities].index(st.session_state["selected_symbol"]))
    bt_strat = c2.selectbox("Strategy", list(svc.strategies.keys()))
    bt_slip = c3.number_input("Slippage (bps)", min_value=0.0, max_value=50.0, value=5.0, step=1.0)

    if st.button("Run Chronological Backtest + Walk-Forward + Monte Carlo"):
        res = svc.run_strategy_backtest(bt_sym, bt_strat, slippage_bps=bt_slip, run_wf=True)
        m = res["metrics"]
        k1, k2, k3, k4, k5 = st.columns(5)
        k1.metric("Total Return", f"{m['total_return_pct']:+.2f}%", f"B&H {m['benchmark_return_pct']:+.2f}%")
        k2.metric("Max Drawdown", f"{m['max_drawdown_pct']:.2f}%")
        k3.metric("Sharpe / PF", f"{m['sharpe_ratio']} / {m['profit_factor']}")
        k4.metric("Trades / Win%", f"{m['trade_count']} / {m['win_rate_pct']}%")
        k5.metric("Cost % Gross Edge", f"{m['cost_pct_of_gross_edge']}%")

        eq_df = pd.DataFrame(res["equity_curve"])
        if not eq_df.empty:
            eq_df["peak"] = eq_df["equity"].cummax()
            eq_df["drawdown_pct"] = -((eq_df["peak"] - eq_df["equity"]) / eq_df["peak"]) * 100.0
            fig_eq = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.7, 0.3], subplot_titles=("Equity Curve (INR)", "Drawdown (%)"))
            fig_eq.add_trace(go.Scatter(x=eq_df["timestamp"], y=eq_df["equity"], mode="lines", name="Equity"), row=1, col=1)
            fig_eq.add_trace(go.Scatter(x=eq_df["timestamp"], y=eq_df["drawdown_pct"], fill="tozeroy", name="Drawdown %", line=dict(color="#dc3545")), row=2, col=1)
            fig_eq.update_layout(height=460)
            st.plotly_chart(fig_eq, use_container_width=True)

        w1, w2 = st.columns(2)
        with w1:
            if res.get("walk_forward"):
                st.subheader("Walk-Forward Out-of-Sample Folds")
                st.dataframe(pd.DataFrame(res["walk_forward"]), use_container_width=True)
        with w2:
            if res.get("sensitivity"):
                st.subheader("Parameter Sensitivity (Slippage vs Hold)")
                st.dataframe(pd.DataFrame(res["sensitivity"]), use_container_width=True)

        st.subheader("Monte Carlo Resampling")
        st.json(res["monte_carlo"])
        if res["trades"]:
            st.subheader("Executed Backtest Trades")
            st.dataframe(pd.DataFrame(res["trades"]), use_container_width=True)


# ----------------------------------------------------------------------
# 7. PAPER PORTFOLIO
# ----------------------------------------------------------------------
elif page == "7. Paper Portfolio":
    st.header("Paper Portfolio, Holdings & Kill Switch")
    quotes = {q.symbol: q for q in svc.storage.list_latest_quotes()}
    summary = svc.paper_broker.get_portfolio_summary(quotes)
    acct = summary["account"]

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Virtual Equity", f"₹{summary['equity_inr']:,.2f}")
    c2.metric("Available Cash", f"₹{summary['available_cash_inr']:,.2f}")
    c3.metric("Unrealised P&L", f"₹{summary['unrealised_pnl_inr']:+,.2f}")
    c4.metric("Realised Today", f"₹{summary['realised_pnl_today_inr']:+,.2f}")

    ks_active = bool(acct["kill_switch_active"])
    if st.button("Clear Kill Switch" if ks_active else "ACTIVATE MANUAL KILL SWITCH"):
        svc.paper_broker.set_kill_switch(not ks_active)
        st.rerun()

    if summary["sector_exposure_inr"]:
        sec_exp = pd.DataFrame([{"sector": k, "value_inr": v} for k, v in summary["sector_exposure_inr"].items()])
        fig_pie = px.pie(sec_exp, values="value_inr", names="sector", title="Paper Sector Exposure")
        st.plotly_chart(fig_pie, use_container_width=True)

    st.subheader("Open Paper Positions")
    st.dataframe(pd.DataFrame(summary["positions"]), use_container_width=True)
    st.subheader("Order Lifecycle & Fills")
    st.dataframe(pd.DataFrame(summary["recent_orders"]), use_container_width=True)


# ----------------------------------------------------------------------
# 8. NEWS & EVENTS
# ----------------------------------------------------------------------
elif page == "8. News & Events":
    st.header("Corporate Filings, News & Event Risk")
    items = svc.storage.list_news(limit=50)
    st.dataframe(pd.DataFrame([i.model_dump() for i in items]), use_container_width=True)


# ----------------------------------------------------------------------
# 9. MODEL MONITOR
# ----------------------------------------------------------------------
elif page == "9. Model Monitor":
    st.header("ML Model Calibration & PSI Drift Monitor")
    if st.button("Train Chronological ML Baselines"):
        with st.spinner("Training LogisticRegression, RandomForest, and HistGradientBoosting..."):
            res = svc.train_ml_models()
        st.success(f"Trained {len(res['runs'])} baseline models chronologically.")

    runs = svc.storage.list_model_runs(limit=10)
    if runs:
        st.dataframe(
            pd.DataFrame([
                {
                    "run_id": r["run_id"],
                    "model_name": r["model_name"],
                    "model_version": r["model_version"],
                    "calibration_status": r["calibration_status"],
                    "pr_auc": r["metrics"].get("pr_auc"),
                    "roc_auc": r["metrics"].get("roc_auc"),
                    "brier_after": r["metrics"].get("brier_after"),
                }
                for r in runs
            ]),
            use_container_width=True,
        )
        latest_bins = runs[0]["metrics"].get("calibration_bins", [])
        if latest_bins:
            bdf = pd.DataFrame(latest_bins)
            fig = go.Figure()
            fig.add_trace(go.Scatter(x=bdf["mean_predicted"], y=bdf["empirical_rate"], mode="lines+markers", name="Model Calibration"))
            fig.add_trace(go.Scatter(x=[0, 1], y=[0, 1], mode="lines", name="Perfect Calibration", line=dict(dash="dash")))
            fig.update_layout(height=360, xaxis_title="Mean Predicted Probability", yaxis_title="Empirical Frequency")
            st.plotly_chart(fig, use_container_width=True)

    drift = svc.get_ml_drift_report()
    if drift.get("features"):
        ddf = pd.DataFrame([{"feature": k, "psi": v["psi"], "status": v["status"]} for k, v in drift["features"].items()])
        fig_d = px.bar(ddf, x="feature", y="psi", color="status", title="Feature Distribution Drift (PSI)")
        st.plotly_chart(fig_d, use_container_width=True)


# ----------------------------------------------------------------------
# 10. SYSTEM HEALTH & SETTINGS
# ----------------------------------------------------------------------
elif page == "10. System Health & Settings":
    st.header("System Health, Broker Integration & Risk Policy")
    c1, c2 = st.columns(2)
    with c1:
        st.subheader("Data Health & Audit Log")
        st.json(health_info)
    with c2:
        st.subheader("Risk Limits (configs/risk_limits.yaml)")
        st.json(svc.settings.risk_limits_config())
        st.subheader("Authorised Indian Broker Adapters")
        st.info("Configure `.env` keys for DhanHQ, Zerodha Kite, Upstox, or FYERS to enable authorised broker feeds. Live real-money execution remains locked in MVP.")
