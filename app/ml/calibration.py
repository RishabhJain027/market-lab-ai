from __future__ import annotations

from dataclasses import dataclass
import numpy as np
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss


@dataclass
class CalibrationReport:
    method: str
    brier_before: float
    brier_after: float
    calibration_status: str  # VALIDATED | UNVALIDATED
    bins: list[dict[str, float | int]]


class ProbabilityCalibrator:
    """Fits Platt sigmoid or Isotonic calibration strictly on validation predictions."""

    def __init__(self, method: str = "platt") -> None:
        self.method = method
        self._platt: LogisticRegression | None = None
        self._iso: IsotonicRegression | None = None

    def fit(self, raw_probs_val: np.ndarray, y_val: np.ndarray) -> None:
        probs = np.clip(raw_probs_val, 1e-6, 1.0 - 1e-6)
        if self.method == "isotonic" and len(y_val) >= 50:
            self._iso = IsotonicRegression(out_of_bounds="clip")
            self._iso.fit(probs, y_val)
        else:
            logits = np.log(probs / (1.0 - probs)).reshape(-1, 1)
            self._platt = LogisticRegression(C=1.0, max_iter=500)
            self._platt.fit(logits, y_val)

    def transform(self, raw_probs: np.ndarray) -> np.ndarray:
        probs = np.clip(raw_probs, 1e-6, 1.0 - 1e-6)
        if self._iso is not None:
            return np.asarray(self._iso.transform(probs), dtype=float)
        if self._platt is not None:
            logits = np.log(probs / (1.0 - probs)).reshape(-1, 1)
            return self._platt.predict_proba(logits)[:, 1]
        return probs


def evaluate_calibration(
    y_true: np.ndarray,
    raw_probs: np.ndarray,
    calibrated_probs: np.ndarray,
    method: str,
    n_bins: int = 5,
    min_samples: int = 30,
) -> CalibrationReport:
    brier_before = float(brier_score_loss(y_true, np.clip(raw_probs, 0.0, 1.0)))
    brier_after = float(brier_score_loss(y_true, np.clip(calibrated_probs, 0.0, 1.0)))

    bins: list[dict[str, float | int]] = []
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    for b in range(n_bins):
        lo, hi = edges[b], edges[b + 1]
        if b == n_bins - 1:
            mask = (calibrated_probs >= lo) & (calibrated_probs <= hi)
        else:
            mask = (calibrated_probs >= lo) & (calibrated_probs < hi)
        cnt = int(np.sum(mask))
        if cnt > 0:
            bins.append(
                {
                    "bin_low": round(float(lo), 2),
                    "bin_high": round(float(hi), 2),
                    "count": cnt,
                    "mean_predicted": round(float(np.mean(calibrated_probs[mask])), 4),
                    "empirical_rate": round(float(np.mean(y_true[mask])), 4),
                }
            )

    is_valid = len(y_true) >= min_samples and brier_after <= 0.26 and brier_after <= brier_before + 0.01
    return CalibrationReport(
        method=method,
        brier_before=round(brier_before, 4),
        brier_after=round(brier_after, 4),
        calibration_status="VALIDATED" if is_valid else "UNVALIDATED",
        bins=bins,
    )
