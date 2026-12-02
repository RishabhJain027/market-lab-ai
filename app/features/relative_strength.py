from __future__ import annotations

import numpy as np
import pandas as pd


def compute_relative_strength(
    stock_df: pd.DataFrame,
    benchmark_df: pd.DataFrame,
    prefix: str = "nifty",
) -> pd.DataFrame:
    """
    Compute causal relative strength of a stock vs benchmark index (e.g., NIFTY 50 or sector index).
    """
    if stock_df.empty or benchmark_df.empty:
        out = stock_df.copy()
        out[f"rs_{prefix}_20d"] = np.nan
        out[f"rs_{prefix}_60d"] = np.nan
        return out

    s = stock_df.sort_values("timestamp").copy()
    b = benchmark_df[["timestamp", "close"]].sort_values("timestamp").rename(columns={"close": "_bench_close"})

    s["timestamp"] = pd.to_datetime(s["timestamp"], utc=True)
    b["timestamp"] = pd.to_datetime(b["timestamp"], utc=True)

    merged = pd.merge_asof(s, b, on="timestamp", direction="backward")
    s_ret_20 = merged["close"].pct_change(20)
    b_ret_20 = merged["_bench_close"].pct_change(20)
    s_ret_60 = merged["close"].pct_change(60)
    b_ret_60 = merged["_bench_close"].pct_change(60)

    merged[f"rs_{prefix}_20d"] = (s_ret_20 - b_ret_20) * 100.0
    merged[f"rs_{prefix}_60d"] = (s_ret_60 - b_ret_60) * 100.0
    merged[f"rs_{prefix}_ratio"] = merged["close"] / merged["_bench_close"].replace(0.0, np.nan)
    merged[f"rs_{prefix}_ratio_sma20"] = merged[f"rs_{prefix}_ratio"].rolling(20, min_periods=20).mean()
    merged.drop(columns=["_bench_close"], inplace=True)
    return merged


def compute_market_breadth(
    universe_frames: dict[str, pd.DataFrame],
) -> dict[str, float | int | str]:
    """Compute cross-sectional market breadth from latest closed daily bars."""
    advances = 0
    declines = 0
    unchanged = 0
    above_sma50 = 0
    above_sma200 = 0
    new_20d_highs = 0
    new_20d_lows = 0
    eligible = 0

    for sym, df in universe_frames.items():
        if df.empty or len(df) < 2:
            continue
        last = df.iloc[-1]
        prev = df.iloc[-2]
        eligible += 1
        if last["close"] > prev["close"]:
            advances += 1
        elif last["close"] < prev["close"]:
            declines += 1
        else:
            unchanged += 1

        if pd.notna(last.get("sma_50")) and last["close"] > last["sma_50"]:
            above_sma50 += 1
        if pd.notna(last.get("sma_200")) and last["close"] > last["sma_200"]:
            above_sma200 += 1
        if pd.notna(last.get("prior_20_high")) and last["close"] > last["prior_20_high"]:
            new_20d_highs += 1
        if pd.notna(last.get("prior_20_low")) and last["close"] < last["prior_20_low"]:
            new_20d_lows += 1

    pct_50 = round((above_sma50 / eligible) * 100.0, 1) if eligible else 0.0
    pct_200 = round((above_sma200 / eligible) * 100.0, 1) if eligible else 0.0
    ad_ratio = round(advances / max(1, declines), 2)

    regime = "NEUTRAL"
    if pct_50 >= 65.0 and ad_ratio >= 1.5:
        regime = "BULLISH_TRENDING"
    elif pct_50 <= 35.0 and ad_ratio <= 0.67:
        regime = "BEARISH_PRESSURE"

    return {
        "eligible_symbols": eligible,
        "advances": advances,
        "declines": declines,
        "unchanged": unchanged,
        "ad_ratio": ad_ratio,
        "pct_above_sma50": pct_50,
        "pct_above_sma200": pct_200,
        "new_20d_highs": new_20d_highs,
        "new_20d_lows": new_20d_lows,
        "breadth_regime": regime,
    }
