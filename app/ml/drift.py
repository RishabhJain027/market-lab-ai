from __future__ import annotations

import numpy as np
import pandas as pd


def compute_psi(expected_edges: list[float], actual_values: np.ndarray) -> float:
    """Compute Population Stability Index (PSI) between training bin edges and recent values."""
    if len(expected_edges) < 3 or len(actual_values) == 0:
        return 0.0
    edges = np.array(expected_edges, dtype=float)
    edges[0] = -np.inf
    edges[-1] = np.inf
    # Deduplicate non-increasing edges cleanly
    edges = np.unique(edges)
    if len(edges) < 3:
        return 0.0

    n_bins = len(edges) - 1
    expected_pct = np.full(n_bins, 1.0 / n_bins)
    counts, _ = np.histogram(actual_values, bins=edges)
    actual_pct = np.maximum(counts / max(1, len(actual_values)), 1e-4)
    psi = float(np.sum((actual_pct - expected_pct) * np.log(actual_pct / expected_pct)))
    return round(max(0.0, psi), 4)


def evaluate_feature_drift(
    reference_quantiles: dict[str, list[float]], recent_df: pd.DataFrame
) -> dict[str, dict[str, float | str]]:
    """Evaluate PSI drift across model features."""
    report: dict[str, dict[str, float | str]] = {}
    for col, edges in reference_quantiles.items():
        if col not in recent_df.columns:
            continue
        vals = recent_df[col].dropna().to_numpy(dtype=float)
        psi = compute_psi(edges, vals)
        status = "STABLE" if psi < 0.10 else ("MODERATE_DRIFT" if psi < 0.25 else "HIGH_DRIFT")
        report[col] = {"psi": psi, "status": status}
    return report
