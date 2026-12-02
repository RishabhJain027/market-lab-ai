from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
import numpy as np
import pandas as pd


@dataclass
class SwingPoint:
    idx: int
    timestamp: str
    kind: str  # H | L
    price: float
    confirmed_idx: int
    label: str  # HH | HL | LH | LL | H | L


@dataclass
class StructureEvent:
    idx: int
    timestamp: str
    event_type: str  # BOS | CHoCH
    direction: str   # bull | bear
    level: float


@dataclass
class OrderBlockZone:
    direction: int   # 1 = bullish demand OB, -1 = bearish supply OB
    lo: float
    hi: float
    eq_50: float
    origin_ts: str
    formed_ts: str
    structure_type: str  # BOS | CHoCH
    tested: bool
    broken: bool
    dist_pct: float


@dataclass
class FairValueGap:
    direction: int   # 1 = bullish FVG, -1 = bearish FVG
    lo: float
    hi: float
    timestamp: str
    status: str      # untouched | touched | filled
    dist_pct: float


@dataclass
class SMCAnalysis:
    bias: str  # BULLISH | BEARISH | NEUTRAL
    last_price: float
    swing_high: float | None
    swing_low: float | None
    equilibrium_50: float | None
    premium_discount_zone: str  # DISCOUNT | EQUILIBRIUM | PREMIUM | UNKNOWN
    range_position_pct: float | None
    structure_events: list[StructureEvent] = field(default_factory=list)
    active_order_blocks: list[OrderBlockZone] = field(default_factory=list)
    active_fvgs: list[FairValueGap] = field(default_factory=list)
    sr_zones: list[dict[str, Any]] = field(default_factory=list)
    liquidity_levels: dict[str, Any] = field(default_factory=dict)
    sweeps: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "bias": self.bias,
            "last_price": self.last_price,
            "swing_high": self.swing_high,
            "swing_low": self.swing_low,
            "equilibrium_50": self.equilibrium_50,
            "premium_discount_zone": self.premium_discount_zone,
            "range_position_pct": self.range_position_pct,
            "structure_events": [e.__dict__ for e in self.structure_events[-20:]],
            "active_order_blocks": [ob.__dict__ for ob in self.active_order_blocks],
            "active_fvgs": [f.__dict__ for f in self.active_fvgs],
            "sr_zones": self.sr_zones,
            "liquidity_levels": self.liquidity_levels,
            "sweeps": self.sweeps,
        }


def detect_causal_swings(df: pd.DataFrame, left_right: int = 3) -> list[SwingPoint]:
    """
    Detect fractal swing highs/lows with strict confirmation lag `left_right`.
    A pivot at index `i` is ONLY confirmed at `i + left_right` (zero look-ahead).
    """
    n = len(df)
    if n < 2 * left_right + 1:
        return []

    h = df["high"].to_numpy(dtype=float)
    l = df["low"].to_numpy(dtype=float)
    ts = df["timestamp"].astype(str).tolist()
    swings: list[SwingPoint] = []
    last_h: float | None = None
    last_l: float | None = None

    for i in range(left_right, n - left_right):
        win_h = h[i - left_right : i + left_right + 1]
        win_l = l[i - left_right : i + left_right + 1]
        if h[i] == float(np.max(win_h)):
            lbl = "H" if last_h is None else ("HH" if h[i] > last_h else "LH")
            last_h = float(h[i])
            swings.append(SwingPoint(i, ts[i], "H", float(h[i]), i + left_right, lbl))
        if l[i] == float(np.min(win_l)):
            lbl = "L" if last_l is None else ("HL" if l[i] > last_l else "LL")
            last_l = float(l[i])
            swings.append(SwingPoint(i, ts[i], "L", float(l[i]), i + left_right, lbl))

    swings.sort(key=lambda s: s.confirmed_idx)
    return swings


def compute_smc_analysis(df: pd.DataFrame, swing_n: int = 3, lookback: int = 250) -> SMCAnalysis:
    """
    Compute causal Smart Money Concepts (Order Blocks, FVGs, BOS/CHoCH, Liquidity Sweeps,
    Premium/Discount range, and ATR S/R clusters) adapted from MIT-licensed market-lab/sm/smc.py.
    """
    if df.empty or len(df) < 15:
        last_p = float(df["close"].iloc[-1]) if not df.empty else 0.0
        return SMCAnalysis("NEUTRAL", last_p, None, None, None, "UNKNOWN", None)

    work = df.sort_values("timestamp").tail(lookback).reset_index(drop=True).copy()
    n = len(work)
    o = work["open"].to_numpy(dtype=float)
    h = work["high"].to_numpy(dtype=float)
    l = work["low"].to_numpy(dtype=float)
    c = work["close"].to_numpy(dtype=float)
    ts = work["timestamp"].astype(str).tolist()
    last_price = float(c[-1])

    swings = detect_causal_swings(work, left_right=swing_n)
    events: list[StructureEvent] = []
    trend = 0
    hi_sw: SwingPoint | None = None
    lo_sw: SwingPoint | None = None
    used_hi_idx: int | None = None
    used_lo_idx: int | None = None
    sw_ptr = 0

    for i in range(n):
        while sw_ptr < len(swings) and swings[sw_ptr].confirmed_idx <= i:
            sp = swings[sw_ptr]
            if sp.kind == "H":
                hi_sw = sp
            else:
                lo_sw = sp
            sw_ptr += 1

        if hi_sw is not None and c[i] > hi_sw.price and used_hi_idx != hi_sw.idx:
            ev_type = "CHoCH" if trend < 0 else "BOS"
            events.append(StructureEvent(i, ts[i], ev_type, "bull", hi_sw.price))
            trend = 1
            used_hi_idx = hi_sw.idx
        elif lo_sw is not None and c[i] < lo_sw.price and used_lo_idx != lo_sw.idx:
            ev_type = "CHoCH" if trend > 0 else "BOS"
            events.append(StructureEvent(i, ts[i], ev_type, "bear", lo_sw.price))
            trend = -1
            used_lo_idx = lo_sw.idx

    # Order Blocks: last opposing candle before the impulse that broke structure
    obs: list[OrderBlockZone] = []
    for ev in events:
        k = ev.idx
        s = 1 if ev.direction == "bull" else -1
        origin_idx: int | None = None
        for m in range(k - 1, max(k - 15, -1), -1):
            if (c[m] < o[m]) if s > 0 else (c[m] > o[m]):
                origin_idx = m
                break
        if origin_idx is None:
            continue
        ob_lo = float(l[origin_idx])
        ob_hi = float(h[origin_idx])
        eq_50 = round((ob_lo + ob_hi) / 2.0, 2)
        after_l = l[k + 1 :]
        after_h = h[k + 1 :]
        after_c = c[k + 1 :]

        if s > 0:
            tested = bool((after_l <= ob_hi).any()) if len(after_l) else False
            broken = bool((after_c < ob_lo).any()) if len(after_c) else False
            ref = ob_hi if last_price > ob_hi else (ob_lo if last_price < ob_lo else last_price)
        else:
            tested = bool((after_h >= ob_lo).any()) if len(after_h) else False
            broken = bool((after_c > ob_hi).any()) if len(after_c) else False
            ref = ob_lo if last_price < ob_lo else (ob_hi if last_price > ob_hi else last_price)

        dist_pct = round(((ref - last_price) / last_price) * 100.0, 2) if last_price > 0 else 0.0
        obs.append(
            OrderBlockZone(
                direction=s,
                lo=round(ob_lo, 2),
                hi=round(ob_hi, 2),
                eq_50=eq_50,
                origin_ts=ts[origin_idx],
                formed_ts=ts[k],
                structure_type=ev.event_type,
                tested=tested,
                broken=broken,
                dist_pct=dist_pct,
            )
        )

    active_obs = [ob for ob in obs if not ob.broken]
    active_obs.sort(key=lambda ob: abs(((ob.lo + ob.hi) / 2.0) - last_price))
    active_obs = active_obs[:8]

    # Fair Value Gaps (3-candle imbalances)
    fvgs: list[FairValueGap] = []
    for i in range(2, n):
        gap_dir = 0
        g_lo = g_hi = 0.0
        if l[i] > h[i - 2]:
            gap_dir = 1
            g_lo, g_hi = float(h[i - 2]), float(l[i])
        elif h[i] < l[i - 2]:
            gap_dir = -1
            g_lo, g_hi = float(h[i]), float(l[i - 2])
        if gap_dir == 0 or (g_hi - g_lo) / max(1e-6, c[i]) < 0.001:
            continue

        after_l = l[i + 1 :]
        after_h = h[i + 1 :]
        if gap_dir > 0:
            touched = bool((after_l <= g_hi).any()) if len(after_l) else False
            filled = bool((after_l <= g_lo).any()) if len(after_l) else False
        else:
            touched = bool((after_h >= g_lo).any()) if len(after_h) else False
            filled = bool((after_h >= g_hi).any()) if len(after_h) else False

        if not filled:
            status = "touched" if touched else "untouched"
            mid = (g_lo + g_hi) / 2.0
            dist_pct = round(((mid - last_price) / last_price) * 100.0, 2) if last_price > 0 else 0.0
            fvgs.append(FairValueGap(gap_dir, round(g_lo, 2), round(g_hi, 2), ts[i], status, dist_pct))

    fvgs.sort(key=lambda g: abs(((g.lo + g.hi) / 2.0) - last_price))
    active_fvgs = fvgs[:8]

    # Premium / Discount dealing range from latest confirmed swing high & low
    sh = max((s.price for s in swings if s.kind == "H"), default=None)
    sl = min((s.price for s in swings if s.kind == "L"), default=None)
    # Use recent 40-bar confirmed swing extremes if available for tighter dealing range
    recent_h = [s.price for s in swings[-12:] if s.kind == "H"]
    recent_l = [s.price for s in swings[-12:] if s.kind == "L"]
    if recent_h:
        sh = max(recent_h)
    if recent_l:
        sl = min(recent_l)

    eq_50 = round((sh + sl) / 2.0, 2) if (sh is not None and sl is not None) else None
    range_pos_pct: float | None = None
    pd_zone = "UNKNOWN"
    if sh is not None and sl is not None and sh > sl:
        range_pos_pct = round(((last_price - sl) / (sh - sl)) * 100.0, 1)
        if range_pos_pct <= 42.0:
            pd_zone = "DISCOUNT"
        elif range_pos_pct >= 58.0:
            pd_zone = "PREMIUM"
        else:
            pd_zone = "EQUILIBRIUM"

    # Liquidity pools & sweeps (PDH/PDL, prior 20-bar high/low sweep)
    liquidity_levels: dict[str, Any] = {}
    sweeps: list[str] = []
    if n >= 2:
        prev_h = float(h[-2])
        prev_l = float(l[-2])
        liquidity_levels["prev_bar_high"] = round(prev_h, 2)
        liquidity_levels["prev_bar_low"] = round(prev_l, 2)
        if h[-1] > prev_h and c[-1] < prev_h:
            sweeps.append(f"Bearish Liquidity Sweep above {prev_h:.2f}")
        if l[-1] < prev_l and c[-1] > prev_l:
            sweeps.append(f"Bullish Liquidity Sweep below {prev_l:.2f}")

    if n >= 21:
        p20_h = float(np.max(h[-21:-1]))
        p20_l = float(np.min(l[-21:-1]))
        liquidity_levels["swing_20_high"] = round(p20_h, 2)
        liquidity_levels["swing_20_low"] = round(p20_l, 2)
        if h[-1] > p20_h and c[-1] < p20_h:
            sweeps.append(f"20-Bar High Sweep (Fakeout) @ {p20_h:.2f}")
        if l[-1] < p20_l and c[-1] > p20_l:
            sweeps.append(f"20-Bar Low Sweep (Spring) @ {p20_l:.2f}")

    # ATR-clustered Support / Resistance zones
    atr_val = float(work["atr_14"].iloc[-1]) if "atr_14" in work.columns and pd.notna(work["atr_14"].iloc[-1]) else last_price * 0.015
    sr_zones: list[dict[str, Any]] = []
    if swings and atr_val > 0:
        pts = sorted(swings, key=lambda s: s.price)
        clusters: list[list[SwingPoint]] = [[pts[0]]]
        for sp in pts[1:]:
            if sp.price - clusters[-1][-1].price <= atr_val * 0.6 and sp.price - clusters[-1][0].price <= atr_val * 1.2:
                clusters[-1].append(sp)
            else:
                clusters.append([sp])
        for cl in clusters:
            ps = [x.price for x in cl]
            mid = float(np.mean(ps))
            sr_zones.append({
                "low": round(min(ps), 2),
                "high": round(max(ps), 2),
                "mid": round(mid, 2),
                "touches": len(cl),
                "type": "resistance" if mid > last_price else "support",
            })
        sr_zones.sort(key=lambda z: (-z["touches"], abs(z["mid"] - last_price)))
        sr_zones = sr_zones[:6]

    bias = "BULLISH" if trend > 0 else ("BEARISH" if trend < 0 else "NEUTRAL")
    return SMCAnalysis(
        bias=bias,
        last_price=round(last_price, 2),
        swing_high=round(sh, 2) if sh is not None else None,
        swing_low=round(sl, 2) if sl is not None else None,
        equilibrium_50=eq_50,
        premium_discount_zone=pd_zone,
        range_position_pct=range_pos_pct,
        structure_events=events,
        active_order_blocks=active_obs,
        active_fvgs=active_fvgs,
        sr_zones=sr_zones,
        liquidity_levels=liquidity_levels,
        sweeps=sweeps,
    )
