from __future__ import annotations

import hashlib
import json
from pathlib import Path
import uuid
import joblib
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from app.core.clock import default_clock
from app.core.config import get_settings
from app.ml.calibration import ProbabilityCalibrator, evaluate_calibration
from app.ml.dataset import FEATURE_VERSION, ChronologicalDataset


def _build_estimator(model_name: str):
    if model_name == "logistic_regression":
        return Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
            ("clf", LogisticRegression(max_iter=1000, class_weight="balanced", random_state=42)),
        ])
    if model_name == "random_forest":
        return Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("clf", RandomForestClassifier(n_estimators=120, max_depth=6, class_weight="balanced", random_state=42)),
        ])
    if model_name == "hist_gb":
        return Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("clf", HistGradientBoostingClassifier(max_depth=4, max_iter=120, learning_rate=0.05, random_state=42)),
        ])
    raise ValueError(f"Unsupported model baseline: {model_name}")


def train_and_evaluate(
    dataset: ChronologicalDataset,
    model_name: str = "logistic_regression",
    calibration_method: str = "platt",
    model_dir: Path | None = None,
) -> dict:
    """
    Train baseline model strictly on chronological train split, fit calibration on validation split,
    and evaluate on untouched holdout test split.
    """
    settings = get_settings()
    out_dir = model_dir or settings.models_path
    out_dir.mkdir(parents=True, exist_ok=True)

    est = _build_estimator(model_name)
    est.fit(dataset.X_train, dataset.y_train)

    val_raw = est.predict_proba(dataset.X_val)[:, 1]
    calibrator = ProbabilityCalibrator(method=calibration_method)
    if len(np.unique(dataset.y_val)) >= 2:
        calibrator.fit(val_raw, dataset.y_val.to_numpy())

    test_raw = est.predict_proba(dataset.X_test)[:, 1]
    test_cal = calibrator.transform(test_raw)
    y_test = dataset.y_test.to_numpy()
    preds = (test_cal >= 0.5).astype(int)

    has_two_classes = len(np.unique(y_test)) >= 2
    pr_auc = float(average_precision_score(y_test, test_cal)) if has_two_classes else 0.0
    roc_auc = float(roc_auc_score(y_test, test_cal)) if has_two_classes else 0.5
    cal_report = evaluate_calibration(y_test, test_raw, test_cal, method=calibration_method)

    metrics = {
        "pr_auc": round(pr_auc, 4),
        "roc_auc": round(roc_auc, 4),
        "precision": round(float(precision_score(y_test, preds, zero_division=0)), 4),
        "recall": round(float(recall_score(y_test, preds, zero_division=0)), 4),
        "f1": round(float(f1_score(y_test, preds, zero_division=0)), 4),
        "brier_before": cal_report.brier_before,
        "brier_after": cal_report.brier_after,
        "calibration_bins": cal_report.bins,
        "positive_rate_test": round(float(np.mean(y_test)), 4),
        "n_train": int(len(dataset.X_train)),
        "n_val": int(len(dataset.X_val)),
        "n_test": int(len(dataset.X_test)),
    }

    run_id = f"{model_name}_{uuid.uuid4().hex[:8]}"
    version = f"{FEATURE_VERSION}.{run_id[-6:]}"

    # Compute training reference feature summary for drift detection
    ref_stats = {
        col: dataset.X_train[col].dropna().quantile([0.0, 0.2, 0.4, 0.6, 0.8, 1.0]).tolist()
        for col in dataset.feature_columns
    }

    artifact = {
        "run_id": run_id,
        "model_name": model_name,
        "model_version": version,
        "feature_version": FEATURE_VERSION,
        "dataset_version": dataset.dataset_version,
        "feature_columns": dataset.feature_columns,
        "calibration_status": cal_report.calibration_status,
        "horizon": "10_bars_1R_before_neg1R",
        "estimator": est,
        "calibrator": calibrator,
        "metrics": metrics,
        "reference_quantiles": ref_stats,
    }
    art_path = out_dir / f"{model_name}_latest.joblib"
    joblib.dump(artifact, art_path)

    art_hash = hashlib.sha256(art_path.read_bytes()).hexdigest()[:16]
    meta = {
        "run_id": run_id,
        "model_name": model_name,
        "model_version": version,
        "feature_version": FEATURE_VERSION,
        "train_start": dataset.train_start,
        "train_end": dataset.train_end,
        "validation_end": dataset.val_end,
        "test_end": dataset.test_end,
        "dataset_version": dataset.dataset_version,
        "metrics": metrics,
        "params": {"calibration": calibration_method},
        "artifact_hash": art_hash,
        "artifact_path": str(art_path),
        "calibration_status": cal_report.calibration_status,
        "created_at": default_clock.now_utc().isoformat(),
    }
    (out_dir / f"{model_name}_latest.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta
