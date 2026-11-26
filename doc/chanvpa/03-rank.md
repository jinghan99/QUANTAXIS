# 沪市 B2 上涨概率榜（实现说明）

> 页面：ChanVPA 页「沪市 B2 上涨概率榜」卡片；接口：`GET/POST /chanvpa/api/rank`。
> 2026-11-23 实装。概率是历史频率/收缩估计，不是预测保证，也不构成买卖指令。

## 1. 口径

| 项 | 口径 |
| --- | --- |
| 股票池 | `stock_list` 中 `market=SH` 的 A 股（600/601/603/605/688/689），默认排除名称含 ST/退 |
| 信号 | 仅 **B2**（B1/B3 未实现，不参与） |
| 候选 | 最近 `window=10` 根内 `dt_confirm` 的 B2 |
| 概率 | 个股历史 B2 的 `horizon=5` 日上涨率，向**全池 B2 基准率**做经验贝叶斯收缩（先验强度 10） |
| 排序 | 默认 `up_probability` 降序；可选 `ranking=composite`（未通过验证，仅研究对照） |
| 时间 | `as_of` = 最新完整交易日；非盘中实时 |

个股样本 `n` 为已走完 horizon 的历史 B2 数；`n=0` 时直接使用池基准（`basis=base_rate`），
`n>0` 时为收缩估计（`basis=stock_shrunk`）。页面同时展示 `edge = 概率 − 池基准`。

## 2. 扫描流程（两阶段）

1. **预筛**：按 400 只/块批量读 canonical QFQ（`snapshot_id=dev-qfq-canonical`），
   跑缠论引擎，保留最近 `window` 根内确认 B2 的股票；同时收集**全部**沪市历史 B2 的
   horizon 日收益，用于池基准。
2. **完整分析**：仅对候选调用 `ChanVpaInputSource + ChanVpaStrategy`（严格证据、VPA 评分）。

实测（2026-11-20，沪市 2239 只，排除 80）：

```
预筛 2198 只（6 块）→ 候选 18 → 完整分析 15 成功 / 3 失败
总耗时 170–250s（3 线程）；池样本 117 条 B2，5 日基准上涨率 73.50%
```

## 3. 缓存与状态

- 缓存键 = `(scope, horizon, window, exclude_st, lookback_days, as_of, 算法版本)`；
  **不含 limit**（limit 只截断返回行数）；
- 落盘目录 `~/.local/share/quantaxis-local/chanvpa_rank`（可用 `QA_CHANVPA_RANK_CACHE_DIR` 覆盖），
  临时文件 + 原子替换，保留 30 天；
- 同一进程内内存缓存；`as_of` 变化自动失效；
- 扫描在后台线程执行；接口立即返回 `warming`（含 `phase/done/total/progress`），页面轮询；
- 失败结果留在内存并返回 `failed`，不会因为刷新页面自动重扫；只有「刷新榜单」(`POST`) 强制重试。

## 4. 接口

```
GET  /chanvpa/api/rank?horizon=5&window=10&exclude_st=true&lookback_days=730&limit=100
POST /chanvpa/api/rank   {horizon, window, exclude_st, lookback_days, limit}   # 强制刷新
```

校验：`scope=sh`、`horizon ∈ {1,3,5,10,20}`、`window 1..60`、`lookback 250..2000`、`limit 1..200`。
错误映射：参数 400、证据不足 422、数据库 503。

返回：`status / as_of / coverage{universe,excluded,prefiltered,candidates,analyzed,failed} /
pooled{horizon,sample_size,up_probability,prior_strength} / rows[] / notes`。

## 5. 页面

- 卡片位于 K 线图之后；表格列：排名、证券、综合分、建议/阶段、上涨概率（+edge）、
  口径/样本、评分、可执行、确认日；可切换排序口径（默认概率，综合分标注未验证）；
- 点击行 → 回填证券并重新分析；
- 覆盖与池基准说明固定展示；`warming` 显示进度条与阶段；
- 首次扫描需数分钟，页面明确提示，不伪装成即时结果。

## 6. 边界与已知限制

- 只含当前 `stock_list` 的沪市 A 股，**退市股缺失**（幸存者偏差）；
- 概率为样本内历史频率/收缩，未做样本外验证；`n=0` 的行全部等于池基准，只能按评分区分；
- B2 之外买点未实现；
- 预筛与完整分析都用 canonical QFQ，但 `prepare_bars` 的日历/单位校验可能淘汰少量候选（本次 3 只）；
- 首次扫描约 3–4 分钟；如需每日自动刷新，应另批增加调度与集合（当前不写库）。

## 7. 验证

```bash
# 纯逻辑（排序/窗口/收益/缓存键）
python -m unittest tests.QAStrategy.chanvpa.test_rank -v
# HTTP 契约（GET/POST/400）
python -m unittest discover -s tests/QAWebServer/chanvpa -t . -v
# 前端
npm --prefix frontend test
npm --prefix frontend run build
```

2026-11-23 实测：`GET /rank` 缓存命中 52–55ms；榜单 15 行、覆盖 2239 只；
浏览器点击第 1 名回填 `SH:600760` 并重算，console error = 0。
截图：`.playwright-mcp/chanvpa_rank.png`。
