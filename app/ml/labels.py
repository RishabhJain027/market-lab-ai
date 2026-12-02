from __future__ import annotations

import numpy as np
import pandas as pd


def create_barrier_labels(
    df: pd.DataFrame,
    horizon_bars: int = 10,
    atr_multiple: float = 1.5,
) -> pd.Series:
    """
    Create binary outcome labels:
    1 if forward price hits +1R before -1R within `horizon_bars` (entry at next bar open, R = atr_multiple * ATR_14),
    0 if -1R is hit first (conservative: if both hit on same bar, label=0) or horizon expires without hitting +1R.
    Final `horizon_bars` rows receive NaN (cannot be labeled without future bars).
    """
    work = df.sort_values("timestamp").reset_index(drop=True)
    n = len(work)
    labels = np.full(n, np.nan, dtype=float)

    opens = work["open"].to_numpy(dtype=float)
    highs = work["high"].to_numpy(dtype=float)
    lows = work["low"].to_numpy(dtype=float)
    atrs = work["atr_14"].to_numpy(dtype=float)

    for i in range(n - horizon_bars - 1):
        atr = atrs[i]
        if np.isnan(atr) or atr <= 0:
            continue
        entry = opens[i + 1]
        r_dist = atr_multiple * atr
        target = entry + r_dist
        stop = entry - r_dist

        outcome = 0.0
        for j in range(i + 1, min(n, i + 1 + horizon_bars)):
            hit_stop = lows[j] <= stop
            hit_target = highs[j] >= target
            if hit_stop and hit_target:
                outcome = 0.0  # conservative ordering
                break
            if hit_stop:
                outcome = 0.0
                break
            if hit_target:
                outcome = 1.0
                break
        labels[i] = outcome

    return pd.Series(labels, index=work.index, name="label_1r_before_neg1r")
