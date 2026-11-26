# XGBoost 训练、激活与漏斗详情迁移证据（2026-11-04）

## 训练实现

- 训练数据：MongoDB `quantaxis.funnel_bars`，11-04 快照 `946ea88f...`，QFQ 日线，训练截止 2026-11-03。
- 特征：`ma5_ma20_diff, rsi, vol_short_term, volume_ratio, adx`，沿用 `QAIndicator/funnel/features.feature_frame` 的 t-1 移位。
- 标签：未来 10 根 bar 收益 > 1%。
- 切分：按交易日，train / gap / valid / gap / test；训练和验证标签在边界前 purge。
- 产物：`QUANTAXIS/QAFetch/funnel/models/xgb_20261104_124117_4aeb1159.json` + `manifest_xgb_20261104_124117_4aeb1159.json`。
- 注册：`funnel_model_versions`，active key `dev:xgboost`；训练记录 `funnel_training_runs`；激活审计 `funnel_model_activations`。

## 全量训练结果

```text
train_n=947,255
valid_n=162,691
test_n=108,353
train_pos_rate=0.396472
valid_auc=0.398545
test_auc=0.475740
test_brier=0.249955
test_precision=0.202029
test_recall=0.456689
test_rank_ic=-0.103606
top_decile_positive_rate=0.236672
top_decile_mean_return=-0.060340
best_iteration=0
train_window=2025-10-09..2026-07-06
valid_window=2026-07-21..2026-08-31
test_window=2026-09-15..2026-11-03
```

结论：训练链路、artifact、manifest、注册表、激活和 reload 全部可用；但该模型在时间外样本上 **AUC < 0.5、RankIC < 0**，没有正 OOS 证据。页面如实展示，不把“训练成功”写成“模型有效”或“生产准入”。

## 训练 API 验证

`POST /api/models/train`（limit=20, n_estimators=5）返回 202：

```json
{"status":"queued","training_run_id":"xgb_train_879b213fe9b64e0a8009","pid":34973}
```

随后 `/api/training`：

```text
xgb_train_879b213fe9b64e0a8009 success xgb_20261104_134110_60564fe5
```

全量训练通过 CLI：

```bash
python run/train_funnel_model.py --as-of 2026-11-04 --n-estimators 300 --n-jobs 4 --activate
```

## 最新模型扫描

- 200 只有界扫描 `1f0de40303d2401d9ec1195131472e94`：`completed`，180 只，buy=2 / watch=22 / skip=156。
- 买入候选 `SH:603993 洛阳钼业`、`SH:600276 恒瑞医药`，候选 `details.model_version` 均为 `xgb_20261104_124117_4aeb1159`。
- 最终全市场扫描 `f7b0a9333f554008a62a2047b8cf6831`：`partial`，`processed=total=5049`，`buy=14 / watch=40 / skip=4995`，`unavailable=3`，平均总分 51.71，`funnel_scan_logs=209`。
- 运行结果明确记录 `model_version=xgb_20261104_124117_4aeb1159`、`model_artifact_sha256=54d745f1...`、`calibration_version=source_default_platt_v1_unvalidated`。
- 买入前五：惠泰医疗、健帆生物、联赢激光、大丰实业、西测测试。
- 该运行由独立稳定进程执行并写入同一 Mongo 仓储；18089 前端可读取。原因是 18089 当时被外部以 `autoreload=true` 重启，长扫描会被中断。

## 统一前端验收

- 路由：`#/strategies/funnel`、`#/strategies/funnel/runs/:id`、`#/strategies/funnel/stocks/:security?run=`、`#/strategies/funnel/models`。
- Windows Chrome 实际截图：
  - `frontend/shot-stock-final.png`：新模型 run f7b0a933、276 根日线、3 条历史时间线、MA/BOLL/VOL/MACD/RSI/KDJ、原始/前复权、漏斗时间线、候选快照。
  - `frontend/shot-models.png`：active 模型、AUC/RankIC、训练记录、训练表单。
  - `frontend/shot-funnel.png`：预检、模型/参数版本、扫描记录。
- 前端构建：`npm --prefix frontend run build` 通过。
- 前端测试：42/42 通过（9 个测试文件）。
- 后端测试：345/345 通过（skipped=2）。

## 端口架构

```text
19091 统一前端（Vite）
18089 主后端：API + 采集 + 调度 + 漏斗/VPA 策略适配器
```

18091/18092 已停止，不再是开发入口。
