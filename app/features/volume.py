from __future__ import annotations

import numpy as np
import pandas as pd


def compute_volume_features(df: pd.DataFrame) -> pd.DataFrame:
    """
    Compute causal volume, session VWAP, relative volume, and liquidity proxies.
    """
    if df.empty:
        return df.copy()

    work = df.sort_values("timestamp").reset_index(drop=True).copy()
    vol = work["volume"].astype(float)
    close = work["close"].astype(float)
    typical = (work["high"].astype(float) + work["low"].astype(float) + close) / 3.0

    work["vol_sma_20"] = vol.rolling(20, min_periods=5).mean()
    work["rel_volume"] = vol / work["vol_sma_20"].replace(0.0, np.nan)

    # Time-of-day relative volume when intraday timestamps exist
    ts_ist = pd.to_datetime(work["timestamp"], utc=True).dt.tz_convert("Asia/Kolkata")
    work["_ist_date"] = ts_ist.dt.date
    work["_ist_hm"] = ts_ist.dt.strftime("%H:%M")

    # Expanding causal baseline for same HH:MM across prior sessions
    tod_baseline = (
        work.groupby("_ist_hm")["volume"]
        .transform(lambda s: s.shift(1).rolling(10, min_periods=3).mean())
    )
    work["rel_volume_tod"] = np.where(
        tod_baseline.notna() & (tod_baseline > 0),
        vol / tod_baseline,
        work["rel_volume"],
    )

    # Session VWAP resetting each IST trading date
    tp_vol = typical * vol
    cum_tp_vol = tp_vol.groupby(work["_ist_date"]).cumsum()
    cum_vol = vol.groupby(work["_ist_date"]).cumsum().replace(0.0, np.nan)
    work["vwap"] = cum_tp_vol / cum_vol
    work["dist_vwap_pct"] = ((close - work["vwap"]) / work["vwap"]) * 100.0

    # Traded value & slippage/impact proxy (bps)
    work["traded_value_inr"] = close * vol
    work["avg_traded_value_20_inr"] = work["traded_value_inr"].rolling(20, min_periods=5).mean()
    # Simple conservative slippage proxy in bps based on range & liquidity
    hl_bps = ((work["high"] - work["low"]) / close.replace(0.0, np.nan)) * 10000.0
    work["slippage_proxy_bps"] = np.clip(hl_bps * 0.08, 2.0, 35.0)

    work.drop(columns=["_ist_date", "_ist_hm"], inplace=True)
    return work
