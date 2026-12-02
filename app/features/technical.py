from __future__ import annotations

import numpy as np
import pandas as pd


def _wilder_rma(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()


def compute_technical_features(df: pd.DataFrame, allow_incomplete: bool = False) -> pd.DataFrame:
    """
    Compute causal trend, momentum, and volatility features on OHLCV DataFrame.

    All rolling/exponential windows look strictly backward (`t` and earlier).
    Incomplete candles (`is_complete == False`) are excluded by default.
    """
    if df.empty:
        return df.copy()

    work = df.copy()
    if "is_complete" in work.columns and not allow_incomplete:
        work = work[work["is_complete"].astype(bool)].copy()
    if work.empty:
        return work

    work = work.sort_values("timestamp").reset_index(drop=True)
    close = work["close"].astype(float)
    high = work["high"].astype(float)
    low = work["low"].astype(float)
    open_ = work["open"].astype(float)
    prev_close = close.shift(1)

    # Trend MAs
    for p in (20, 50, 100, 200):
        work[f"sma_{p}"] = close.rolling(window=p, min_periods=p).mean()
    for p in (9, 20, 50):
        work[f"ema_{p}"] = close.ewm(span=p, adjust=False, min_periods=p).mean()

    work["ema_20_slope"] = work["ema_20"].diff(5) / work["ema_20"].shift(5)
    work["dist_ema_20_pct"] = ((close - work["ema_20"]) / work["ema_20"]) * 100.0
    work["dist_sma_200_pct"] = ((close - work["sma_200"]) / work["sma_200"]) * 100.0

    # True Range & ATR(14)
    tr1 = high - low
    tr2 = (high - prev_close).abs()
    tr3 = (low - prev_close).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    work["atr_14"] = _wilder_rma(tr, 14)
    work["atr_pct"] = (work["atr_14"] / close) * 100.0

    # ADX(14)
    up_move = high.diff()
    dn_move = -low.diff()
    plus_dm = pd.Series(np.where((up_move > dn_move) & (up_move > 0), up_move, 0.0), index=work.index)
    minus_dm = pd.Series(np.where((dn_move > up_move) & (dn_move > 0), dn_move, 0.0), index=work.index)
    atr_smooth = work["atr_14"].replace(0.0, np.nan)
    work["plus_di_14"] = 100.0 * (_wilder_rma(plus_dm, 14) / atr_smooth)
    work["minus_di_14"] = 100.0 * (_wilder_rma(minus_dm, 14) / atr_smooth)
    di_sum = (work["plus_di_14"] + work["minus_di_14"]).replace(0.0, np.nan)
    dx = 100.0 * ((work["plus_di_14"] - work["minus_di_14"]).abs() / di_sum)
    work["adx_14"] = _wilder_rma(dx, 14)

    # Higher-high / Higher-low structure (causal 10-bar vs prior 10-bar window)
    hh_recent = high.rolling(10, min_periods=10).max()
    hh_prior = high.shift(10).rolling(10, min_periods=10).max()
    ll_recent = low.rolling(10, min_periods=10).min()
    ll_prior = low.shift(10).rolling(10, min_periods=10).min()
    work["hh_hl_structure"] = (hh_recent > hh_prior) & (ll_recent > ll_prior)

    # RSI(14)
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = _wilder_rma(gain, 14)
    avg_loss = _wilder_rma(loss, 14)
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    work["rsi_14"] = 100.0 - (100.0 / (1.0 + rs))
    work.loc[(avg_loss == 0) & (avg_gain > 0), "rsi_14"] = 100.0
    work.loc[(avg_gain == 0) & (avg_loss > 0), "rsi_14"] = 0.0

    # MACD(12, 26, 9)
    ema12 = close.ewm(span=12, adjust=False, min_periods=12).mean()
    ema26 = close.ewm(span=26, adjust=False, min_periods=26).mean()
    work["macd"] = ema12 - ema26
    work["macd_signal"] = work["macd"].ewm(span=9, adjust=False, min_periods=9).mean()
    work["macd_hist"] = work["macd"] - work["macd_signal"]

    # ROC(10) & Stochastic(14, 3)
    work["roc_10"] = ((close - close.shift(10)) / close.shift(10)) * 100.0
    low14 = low.rolling(14, min_periods=14).min()
    high14 = high.rolling(14, min_periods=14).max()
    denom14 = (high14 - low14).replace(0.0, np.nan)
    work["stoch_k_14"] = 100.0 * ((close - low14) / denom14)
    work["stoch_d_3"] = work["stoch_k_14"].rolling(3, min_periods=3).mean()

    # Volatility & Bollinger Bands(20, 2)
    log_ret = np.log(close / prev_close)
    work["return_1"] = close.pct_change()
    work["rolling_std_20"] = work["return_1"].rolling(20, min_periods=20).std()
    work["hist_vol_20"] = log_ret.rolling(20, min_periods=20).std() * np.sqrt(252.0) * 100.0
    bb_mid = work["sma_20"]
    bb_std = close.rolling(20, min_periods=20).std()
    work["bb_upper"] = bb_mid + 2.0 * bb_std
    work["bb_lower"] = bb_mid - 2.0 * bb_std
    work["bb_width_pct"] = ((work["bb_upper"] - work["bb_lower"]) / bb_mid) * 100.0
    work["zscore_20"] = (close - bb_mid) / bb_std.replace(0.0, np.nan)

    # Gap & Intraday range / ATR
    work["gap_pct"] = ((open_ - prev_close) / prev_close) * 100.0
    work["range_atr_ratio"] = (high - low) / atr_smooth

    # Prior 20-bar breakout high / swing low (shifted by 1 so causal at bar t)
    work["prior_20_high"] = high.shift(1).rolling(20, min_periods=20).max()
    work["prior_10_low"] = low.shift(1).rolling(10, min_periods=10).min()
    work["prior_20_low"] = low.shift(1).rolling(20, min_periods=20).min()

    # Volatility regime classification (causal expanding/rolling quantile)
    hv_med = work["hist_vol_20"].rolling(60, min_periods=20).median()
    work["vol_regime"] = np.where(
        work["hist_vol_20"] > hv_med * 1.35,
        "HIGH_VOL",
        np.where(work["hist_vol_20"] < hv_med * 0.75, "LOW_VOL", "NORMAL_VOL"),
    )
    work.loc[work["hist_vol_20"].isna(), "vol_regime"] = "UNKNOWN"

    # Supertrend (10, 3.0) — strictly causal bar-by-bar loop
    atr_st = _wilder_rma(tr, 10)
    hl2 = (high + low) / 2.0
    upper_basic = hl2 + 3.0 * atr_st
    lower_basic = hl2 - 3.0 * atr_st
    n = len(work)
    st_dir = np.ones(n, dtype=int)
    st_line = np.full(n, np.nan, dtype=float)
    f_up = upper_basic.to_numpy(dtype=float).copy()
    f_dn = lower_basic.to_numpy(dtype=float).copy()
    c_arr = close.to_numpy(dtype=float)

    for i in range(1, n):
        if np.isnan(f_up[i]) or np.isnan(f_dn[i]):
            continue
        if not np.isnan(f_up[i - 1]):
            if not (upper_basic.iloc[i] < f_up[i - 1] or c_arr[i - 1] > f_up[i - 1]):
                f_up[i] = f_up[i - 1]
        if not np.isnan(f_dn[i - 1]):
            if not (lower_basic.iloc[i] > f_dn[i - 1] or c_arr[i - 1] < f_dn[i - 1]):
                f_dn[i] = f_dn[i - 1]

        prev_dir = st_dir[i - 1]
        if prev_dir == 1:
            st_dir[i] = -1 if c_arr[i] < f_dn[i] else 1
        else:
            st_dir[i] = 1 if c_arr[i] > f_up[i] else -1
        st_line[i] = f_dn[i] if st_dir[i] == 1 else f_up[i]

    work["supertrend_dir"] = st_dir
    work["supertrend_line"] = st_line

    # Prior-bar Pivot & CPR (Central Pivot Range)
    p_h = high.shift(1)
    p_l = low.shift(1)
    p_c = prev_close
    work["pivot_p"] = (p_h + p_l + p_c) / 3.0
    work["pivot_bc"] = (p_h + p_l) / 2.0
    work["pivot_tc"] = 2.0 * work["pivot_p"] - work["pivot_bc"]
    work["pivot_r1"] = 2.0 * work["pivot_p"] - p_l
    work["pivot_s1"] = 2.0 * work["pivot_p"] - p_h

    return work
