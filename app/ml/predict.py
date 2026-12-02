from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import joblib
import numpy as np
import pandas as pd

from app.core.config import get_settings
from app.ml.dataset import FEATURE_VERSION


@dataclass(frozen=True)
class PredictionResult:
    probability: float | None
    calibration_status: str  # VALIDATED | UNVALIDATED | VERSION_MISMATCH | MODEL_UNAVAILABLE
    horizon: str | None
    model_version: str | None
    reason: str = ""


class ModelPredictor:
    """Safe ML inference wrapper: checks version match and suppresses unvalidated probabilities."""

    def __init__(self, model_path: Path | None = None) -> None:
        settings = get_settings()
        self.model_path = model_path or (settings.models_path / "logistic_regression_latest.joblib")
        self._artifact: dict | None = None

    def load(self) -> bool:
        if not self.model_path.exists():
            return False
        self._artifact = joblib.load(self.model_path)
        return True

    def predict_row(
        self, row: pd.Series, expected_feature_version: str = FEATURE_VERSION
    ) -> PredictionResult:
        if self._artifact is None and not self.load():
            return PredictionResult(None, "MODEL_UNAVAILABLE", None, None, "Model artifact not found; rule-only mode active")

        art = self._artifact
        assert art is not None

        if art.get("feature_version") != expected_feature_version:
            return PredictionResult(
                None,
                "VERSION_MISMATCH",
                art.get("horizon"),
                art.get("model_version"),
                f"Feature version mismatch: model={art.get('feature_version')} vs runtime={expected_feature_version}",
            )

        cols = art["feature_columns"]
        X = pd.DataFrame([{c: float(row.get(c, 0.0) if pd.notna(row.get(c)) else 0.0) for c in cols}])
        raw_p = float(art["estimator"].predict_proba(X)[:, 1][0])
        cal_p = float(art["calibrator"].transform(np.array([raw_p]))[0])
        cal_status = art.get("calibration_status", "UNVALIDATED")

        if cal_status != "VALIDATED":
            return PredictionResult(
                None,
                "UNVALIDATED",
                art.get("horizon"),
                art.get("model_version"),
                "Calibration unvalidated or insufficient sample size; probability suppressed",
            )

        return PredictionResult(
            probability=round(cal_p, 4),
            calibration_status="VALIDATED",
            horizon=art.get("horizon"),
            model_version=art.get("model_version"),
            reason="ok",
        )
