# Model Card — Trade Outcome Barrier Classifier

- **Task**: Estimate conditional probability `P(+1R before -1R within 10 bars)` where `1R = 1.5 * ATR(14)` starting at next bar open.
- **Baselines**: Logistic Regression, Random Forest, HistGradientBoostingClassifier (`scikit-learn`).
- **Splitting & Leakage Controls**: Strictly chronological `train / validation / test` splits with a 10-bar purge/embargo gap between splits. Never randomly shuffled.
- **Calibration**: Platt sigmoid or Isotonic regression fitted ONLY on the chronological validation split.
- **Suppression Rule**: If validation sample size `< 30` or Brier score fails validation threshold (`> 0.26`), `calibration_status` is set to `UNVALIDATED` and `ModelPredictor` suppresses probability output (`None`), falling back to rule-only scoring.
- **Monitoring**: Tracks PR-AUC, ROC-AUC, Brier score, reliability curve bins, and Population Stability Index (PSI) feature drift.
