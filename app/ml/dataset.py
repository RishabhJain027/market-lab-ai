from __future__ import annotations

from dataclasses import dataclass
import pandas as pd

from app.ml.labels import create_barrier_labels


FEATURE_VERSION = "1.0.0"

FEATURE_COLUMNS = [
    "dist_ema_20_pct",
    "dist_sma_200_pct",
    "ema_20_slope",
    "atr_pct",
    "adx_14",
    "plus_di_14",
    "minus_di_14",
    "rsi_14",
    "macd_hist",
    "roc_10",
    "stoch_k_14",
    "bb_width_pct",
    "zscore_20",
    "rel_volume",
    "gap_pct",
]


@dataclass
class ChronologicalDataset:
    X_train: pd.DataFrame
    y_train: pd.Series
    X_val: pd.DataFrame
    y_val: pd.Series
    X_test: pd.DataFrame
    y_test: pd.Series
    feature_columns: list[str]
    train_start: str
    train_end: str
    val_end: str
    test_end: str
    dataset_version: str


def build_chronological_dataset(
    frames: list[pd.DataFrame],
    horizon_bars: int = 10,
    embargo_bars: int = 10,
    train_frac: float = 0.60,
    val_frac: float = 0.20,
) -> ChronologicalDataset:
    """
    Assemble point-in-time feature matrix and strictly chronological train/val/test splits
    with purge/embargo gaps so overlapping barrier labels never leak across boundaries.
    """
    parts: list[pd.DataFrame] = []
    for df in frames:
        if df.empty:
            continue
        w = df.sort_values("timestamp").reset_index(drop=True).copy()
        w["target"] = create_barrier_labels(w, horizon_bars=horizon_bars)
        for col in FEATURE_COLUMNS:
            if col not in w.columns:
                w[col] = 0.0
        w = w.dropna(subset=FEATURE_COLUMNS + ["target"]).copy()
        if not w.empty:
            parts.append(w)

    if not parts:
        raise ValueError("No valid labeled rows available to build ML dataset.")

    combined = pd.concat(parts, ignore_index=True)
    combined["timestamp"] = pd.to_datetime(combined["timestamp"], utc=True)
    combined = combined.sort_values("timestamp").reset_index(drop=True)

    unique_ts = combined["timestamp"].sort_values().unique()
    n_ts = len(unique_ts)
    if n_ts < 60:
        raise ValueError(f"Insufficient chronological timestamps ({n_ts}) for train/val/test split.")

    train_cut_idx = int(n_ts * train_frac)
    val_start_idx = min(n_ts - 20, train_cut_idx + embargo_bars)
    val_cut_idx = min(n_ts - 10, val_start_idx + int(n_ts * val_frac))
    test_start_idx = min(n_ts - 5, val_cut_idx + embargo_bars)

    t_train_end = unique_ts[train_cut_idx - 1]
    t_val_start = unique_ts[val_start_idx]
    t_val_end = unique_ts[val_cut_idx - 1]
    t_test_start = unique_ts[test_start_idx]

    train_df = combined[combined["timestamp"] <= t_train_end]
    val_df = combined[(combined["timestamp"] >= t_val_start) & (combined["timestamp"] <= t_val_end)]
    test_df = combined[combined["timestamp"] >= t_test_start]

    return ChronologicalDataset(
        X_train=train_df[FEATURE_COLUMNS].reset_index(drop=True),
        y_train=train_df["target"].astype(int).reset_index(drop=True),
        X_val=val_df[FEATURE_COLUMNS].reset_index(drop=True),
        y_val=val_df["target"].astype(int).reset_index(drop=True),
        X_test=test_df[FEATURE_COLUMNS].reset_index(drop=True),
        y_test=test_df["target"].astype(int).reset_index(drop=True),
        feature_columns=list(FEATURE_COLUMNS),
        train_start=str(train_df["timestamp"].min()),
        train_end=str(train_df["timestamp"].max()),
        val_end=str(val_df["timestamp"].max()),
        test_end=str(test_df["timestamp"].max()),
        dataset_version=f"v{FEATURE_VERSION}_{n_ts}ts",
    )
