# 缠论结构计算（QAIndicator/chan）

口径文档：`doc/chan/01-spec-v0.1.md`（内容版本 v0.2）
任务分解：`doc/chan/00-plan-tasks-tests.md`
裁定记录：`doc/chan/03-decisions.md`

## 职责

只做**纯计算**：K 线 → 包含处理 → 分型 → 笔 → 线段 → 中枢 → 走势类型
→ 力度/背驰 → 三类买卖点。不访问数据库、不发网络请求、不写文件。

## 模块

| 模块 | 职责 | 对应条款 |
|---|---|---|
| `params.py` | 口径参数、`params_hash` | C-12.1、Q1–Q10 |
| `bars.py` | K 线校验、包含处理 | C-1.1、C-2.1~C-2.6 |
| `fx.py` | 分型、强弱评分 | C-3.1~C-3.7 |
| `bi.py` | 旧笔 / 新笔 | C-4.1~C-4.8 |
| `xd.py` | 线段、特征序列、标准化 | C-5.1~C-5.11 |
| `zs.py` | 中枢、延伸、升级、`Z_n` | C-6.1~C-6.11 |
| `trend.py` | 盘整 / 上涨 / 下跌 | C-7.1~C-7.5 |
| `force.py` | MACD、面积、力度 | C-8.1~C-8.8 |
| `observe.py` | DIF/DEA 0 轴、回拉、c/a 对照、走势阶段（**仅观测**） | C-8.15 |
| `signals.py` | B1/B2/B3、S1/S2/S3 | C-9.1~C-9.10 |
| `engine.py` | 全量分析入口 | — |
| `nesting.py` | 区间套递归（逐级降级确认） | C-8.11、P2-11 |
| `chart.py` | 图表 / 表格 JSON | P5-01、P5-02 |

## 执行逻辑

1. `validate_bars`：拒绝 OHLC 非法、时间非递增、负成交量的数据。
2. `to_new_bars`：按时间顺序消除相邻包含，保留全部原始 K 线。
3. `find_fxs`：三 K 双条件分型，顶底交替，应用相邻价格约束。
4. `find_bis`：按 `bi_mode`（old/new）连接相邻反向分型。
5. `build_xds`：前三笔重叠成立，按特征序列分型延伸/结束。
6. `build_zs_seq`：连续 3 段重叠成中枢，后续段相交则延伸。
7. `classify_trends`：中枢区间重叠合并，按高低关系判定趋势。
8. `macd` / `segment_force`：计算力度；`is_weaker` 判定背驰。
9. `find_signals`：B3/S3 结构判定；B1/S1 趋势背驰；B2/S2 回调结束点。
10. `to_chart_payload` / `to_table_rows`：输出前端图层与逐 bar 表格。
11. `observe.*`：把 DIF/DEA 的 0 轴位置、中枢回拉（`touched` 为主口径）、
    c/a 对照与走势阶段写入 `evidence["obs"]`；**只观测**，不改变信号集、
    强度与确认时间。观测参数独立于 `params_hash`，以 `obs-v1` 版本化（C-8.15）。

异常与边界：数据为空、线段不足、参数非法时抛 `ValueError` 或标记
`degraded`，不返回伪造结构。

## 验证

```bash
# 单元测试（不依赖 MongoDB，不导入 QUANTAXIS 顶层包）
/home/jinghan/.venvs/quantaxis/bin/python -m unittest discover \
    -s tests/QAIndicator/chan -t . -v

# 生成图表（自包含 HTML）
/home/jinghan/.venvs/quantaxis/bin/python doc/chan/demo/render_chan.py
```

测试覆盖：

- 参数哈希稳定性与浮点噪声（C-12.1）
- 向上/向下合并、包含顺序、序列无相邻包含（C-2.x）
- 分型数量、交替、强度区间（C-3.x）
- 旧笔最少 7 根、方向交替、共享端点、过短段拒绝（C-4.x）
- 线段奇笔、前三笔重叠、首尾同向、标准化端点（C-5.x）
- 中枢 ZG/ZD、延伸、断开、`Z_n`、`first3` 对照（C-6.x）
- 盘整 / 上涨 / 下跌（C-7.x）
- B3 / S3 成立与不成立、信号 UID 稳定（C-9.x）
- 引擎两次运行结果一致、图表 JSON 可序列化、表格行数 = K 线数
- 0 轴观测：价格缩放齐次性、空段/短段/弱分母降级、`reclaim_zero` 无前视、
  极端观测阈值不改变信号集（`tests/QAIndicator/chan/test_observe.py`）

## 已验证 / 未验证

| 项 | 状态 |
|---|---|
| 分型 / 笔 / 线段 / 中枢 / 走势 / B3 | 已实现，单测通过 |
| B1 / B2（MACD 面积判据） | 已实现，仅 1 个合成场景覆盖，**未用真实数据验证** |
| 0 轴观测（C-8.15） | 已实现，25 条单测通过；真实数据分组胜率见 `doc/chan/cases/obs_validation_*.md` |
| 0 轴作**过滤门槛** | **未启用**：预登记闸门未通过（样本量/edge/AUC），不得据此过滤 |
| 增量更新（增量 == 全量） | 已实现 `update_bar` / `replay`，单测覆盖 |
| 多周期共振 | 未实现 |
| 回测 / 绩效 / 交易成本 | 已在 `QAStrategy/chan` 实现，组合净值见验证报告 |
| 真实行情验证 | 已跑 30 只 / 2021-01-01~2026-11-09（`adj_mode=raw`），见 `doc/chan/cases/obs_validation_*.md` |

## 副作用

无数据库、无网络、无文件写入（`chart.py` 只返回内存对象）。
创建 MongoDB 集合与索引**尚未授权**，见 `doc/chan/02-data-model.md` §8。
