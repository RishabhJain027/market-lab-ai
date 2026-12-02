from __future__ import annotations

from datetime import date
import pandas as pd

from app.data.schemas import CorporateAction


def adjust_ohlcv_for_actions(
    df: pd.DataFrame, actions: list[CorporateAction], price_cols: tuple[str, ...] = ("open", "high", "low", "close")
) -> pd.DataFrame:
    """
    Backward-adjust historical OHLCV bars for splits, bonuses, and dividends.

    Assumes `df` has a `timestamp` (or `date`) column and `price_cols` + `volume`.
    Rows strictly before `ex_date` (in IST date) are adjusted so price continuity holds.
    """
    if df.empty or not actions:
        return df.copy()

    out = df.copy()
    if "timestamp" in out.columns:
        bar_dates = pd.to_datetime(out["timestamp"], utc=True).dt.tz_convert("Asia/Kolkata").dt.date
    elif "date" in out.columns:
        bar_dates = pd.to_datetime(out["date"]).dt.date
    else:
        raise ValueError("DataFrame must have 'timestamp' or 'date' column")

    sorted_actions = sorted(actions, key=lambda a: a.ex_date, reverse=True)
    for act in sorted_actions:
        mask = bar_dates < act.ex_date
        if not mask.any():
            continue

        atype = act.action_type.upper()
        if atype in {"SPLIT", "BONUS"}:
            # Example: 1:5 split (1 old share -> 5 new shares) -> numerator=5, denominator=1 -> factor = 1/5 = 0.2
            if act.ratio_numerator <= 0 or act.ratio_denominator <= 0:
                continue
            price_factor = act.ratio_denominator / act.ratio_numerator
            vol_factor = act.ratio_numerator / act.ratio_denominator
            for col in price_cols:
                if col in out.columns:
                    out.loc[mask, col] = out.loc[mask, col] * price_factor
            if "volume" in out.columns:
                out.loc[mask, "volume"] = (out.loc[mask, "volume"] * vol_factor).round().astype(int)
        elif atype == "DIVIDEND" and act.cash_amount > 0:
            # Standard proportional dividend adjustment using last close before ex_date
            pre_ex = out.loc[mask]
            if not pre_ex.empty and "close" in out.columns:
                prev_close = float(pre_ex["close"].iloc[-1])
                if prev_close > act.cash_amount > 0:
                    factor = (prev_close - act.cash_amount) / prev_close
                    for col in price_cols:
                        if col in out.columns:
                            out.loc[mask, col] = out.loc[mask, col] * factor

    return out
