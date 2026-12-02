# Risk Policy

Default conservative paper-trading parameters (`configs/risk_limits.yaml`):

- **Risk per trade**: 0.5% of virtual equity (0.25% for Mean Reversion).
- **Max total open planned risk**: 2.0% of virtual equity.
- **Max daily loss limit**: 1.5% of virtual equity; breaches trigger `daily_loss_locked=1` and block new entries.
- **Max open positions**: 5.
- **Max single-stock allocation**: 15%.
- **Max sector allocation**: 35%.
- **Liquidity participation cap**: 1% of 20-day average daily volume.
- **No averaging down / no martingale sizing**.
- **Fail-closed guarantee**: Any exception inside `RiskGate.evaluate()` returns `BLOCK`, never `PASS`.
- **Manual kill switch**: Immediately blocks all new paper orders via API or UI.
