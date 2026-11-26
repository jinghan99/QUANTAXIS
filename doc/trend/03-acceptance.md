# 趋势榜验收方案

- 状态：已执行（2026-11-25/26）
- 对应规格：[01-spec-v1.md](01-spec-v1.md)

## 1. 测试分层

| 层级 | 内容 | 是否写库 |
| --- | --- | --- |
| 纯计算单测 | 因子、缩尾、排名、EMA、滞回 | 否 |
| 过滤单测 | ST、上市、停牌、缺口、流动性、一字板、北交所 | 否 |
| 仓库单测 | mongomock 幂等 upsert、run 状态、最新结果 | 否 |
| 接口契约 | 参数、400/503、`board_kind`、`stale` | 否 |
| 前端单测 | API 映射、状态分支、二级切换 | 否 |
| 真实 dry-run | 全市场读取与计算 | 否 |
| 真实写入 | 两个集合与索引 | **是，需授权** |
| 浏览器验收 | 页面、请求、console、截图 | 否（只读页面） |

## 2. 纯计算测试

### 2.1 因子 1

- 对数价格严格线性：斜率精确、`R²=1`。
- 平坦价格：`R²=0`、`f1=0`。
- 有效 bar 不足 `min_valid`：剔除。
- 年化斜率超过 3 或低于 -2：被截断。
- 同样的走势，不同价格水平：`f1` 可比。

### 2.2 因子 2

- 单调直线上涨：`ER=1`、`f2=1`。
- 单调直线下跌：`ER=1`、`f2=-1`。
- 来回震荡：`ER` 接近 0。
- `path=0`：`ER=0`。
- 窗口差分数不足：剔除。

### 2.3 因子 3

- 中期 4/4、3/4、0/4。
- 启动 4/4、3/4、0/4。
- 启动榜 24 根 bar：无法计算条件 ③，剔除。
- MA 计算使用有效 bar，不补值。

### 2.4 合成

- 缩尾只影响 1%/99% 极值。
- 百分位并列取平均，范围 0–1。
- 权重合计为 1，分数范围 0–100。
- EMA 首日等于 raw；连续三日符合 `0.5` 递推。
- 历史缺失时标记 `insufficient_history`，不伪造前值。

### 2.5 滞回

- 昨日未在榜、今日 75 且条件满足：新进。
- 昨日在榜、今日 70：留榜。
- 昨日在榜、今日 64：出榜。
- 昨日在榜、今日 70 但跌破 MA20：出榜。
- 昨日未在榜、今日 74：观察区，不入榜。
- 两个榜单的 `in_strong_list` 互不影响。

## 3. 过滤测试

每条规则至少覆盖“通过 / 剔除 / 边界值”：

- 上市 119/120/121 交易日。
- ST、*ST、退市整理名称。
- 停牌 6/7 天（长）、2/3 天（短）。
- 数据缺口 6/7 天（长）、2/3 天（短）。
- 20 日均成交额 2999 万 / 3000 万 / 5000 万。
- 一字板 2/3 次（长）、1/2 次（短）。
- 北交所 `all` 剔除、`board=bj` 保留。
- canonical `last_date` 落后 `as_of`。
- 有效 bar 64/65（长）、24/25（短）。

验证被剔除股票**没有进入**百分位分布。

## 4. 仓库测试

使用 `mongomock`，不连真实库：

- `initialize()` 显式建索引，重复调用幂等。
- 同一天同榜单重复写入不产生重复文档。
- 不同 `board_kind` 数据互不覆盖。
- `run` 状态 `completed/partial/failed` 正确。
- 读取最新成功结果：优先最新 `as_of`，失败运行不作为成功结果。
- 旧 `run_id` 清理只影响同日期同榜单。

## 5. 接口测试

```bash
/home/jinghan/.venvs/quantaxis/bin/python -m unittest tests.test_desk_api -v
```

覆盖：

- 默认 `board_kind=long_60`。
- `board_kind=launch_20` 正确传递。
- `board/limit/offset/min_score/strong_only` 参数校验。
- 非法参数返回 `400 failed`。
- 无结果返回 `503 unavailable`。
- 假仓库异常映射不泄露堆栈。
- 响应字段与前端类型一致。

## 6. 前端测试

```bash
npm --prefix frontend test
npm --prefix frontend run build
```

覆盖：

- `getTrendRanking()` 参数拼装。
- 两个榜单切换时重新请求并清空旧数据。
- loading / empty / error / stale 分支。
- 启动榜列与中期榜列的差异。
- `SecurityTag` 名称缺失时的占位。
- 分页与最低分筛选。

## 7. 真实数据 dry-run

```bash
/home/jinghan/.venvs/quantaxis/bin/python run/run_trend_ranking.py \
  --as-of 2026-11-25 --dry-run
```

核对：

- `stock_list=5582`。
- canonical 覆盖数量与 `as_of`。
- 两个榜单各自的入池数、剔除原因计数、评分数。
- 剔除原因合计 = `stock_list - eligible`（无重复计数）。
- 抽样 `SH:600000` 独立复算 `slope/r2/er/ma_score`。
- 同一输入重复 dry-run 结果一致。

## 8. 真实写入验收（需授权）

```bash
/home/jinghan/.venvs/quantaxis/bin/python run/run_trend_ranking.py \
  --as-of 2026-11-25 --write
```

检查：

- 只新增 `trend_daily_scores`、`trend_daily_runs`。
- 索引唯一且存在。
- 两个 `board_kind` 的文档数正确。
- `stock_day`、`stock_day_qfq`、`stock_day_qfq_canonical` 未被修改。
- 再次 `--write` 幂等。
- `run` 回执状态与实际写入一致。
- 读回排名前 20，核对趋势分降序、同分 R² 降序。

## 9. 浏览器验收

使用 Playwright MCP，打开：

```text
http://127.0.0.1:19091/#/market
```

步骤：

1. 切到“趋势榜”。
2. 默认显示“中期趋势（60 日）”。
3. 检查摘要、表格、分页、证券名称。
4. 切换到“趋势启动（20 日）”，确认列差异和提示。
5. 设置“仅强趋势”和最低分，检查结果变化。
6. 点击一行进入 K 线详情。
7. 检查网络请求 `/desk/trend-ranking` 参数与响应。
8. 检查 console 无 error。
9. 截图留证。

异常场景：

- 后端未计算：页面显示 503 原因，不显示空表。
- 运行部分失败：显示 `stale` 和原因。
- 名称缺失：显示“名称未采集”。

## 10. 验收标准

- [ ] 纯计算、过滤、仓库、接口、前端测试全部通过。
- [ ] `npm --prefix frontend run build` 通过。
- [ ] dry-run 统计自洽，抽样复算一致。
- [ ] 真实写入只新增两个集合，行情集合未变。
- [ ] 两个榜单独立排名、独立 EMA、独立滞回。
- [ ] 接口热读 <2 秒，批量任务 <5 分钟。
- [ ] 页面无 console error，截图与请求证据保留。
- [ ] 文档与实际实现一致，未实现项明确列出。

## 11. 回退

- 前端隐藏“趋势榜”标签，原行情中心不受影响。
- 后端移除路由。
- 调度通过 `QA_ENABLE_TREND_RANKING_JOB=0` 关闭，默认随日线采集注册。
- 集合与索引保留；删除需单独确认。
- 不修改行情集合，数据侧无回滚动作。

## 12. 本次实际验收记录（2026-11-25/26）

- Python：92 项通过（因子、过滤、评分、服务、读取、仓储、Desk API、调度）。
- 前端：51 个测试文件、289 项通过；`npm run build` 通过。
- dry-run：`long_60 main` 4599 评分 / 81 强趋势；`launch_20 main` 4611 / 113；北交所两榜各 90。
- 真实写入：`trend_daily_scores` 9390 条，`trend_daily_runs` 4 条，唯一索引与查询索引均存在。
- 抽样复算：`SH:601328`（long）与 `SH:600410`（launch）的 `f1/f2/f3/r2/er/ma_score/slope_annual` 与落库值一致。
- API：`/desk/trend-ranking` 两榜 200，单次热读约 0.08–0.37 秒；非法 `board_kind` 返回 400。
- 浏览器：行情中心“趋势榜”二级切换、强趋势筛选、京证A股空态、分页均正常；console 0 error / 0 warning；截图保存在 `.playwright-mcp/`。
- 调度：`qascheduler.jobs_dev` 存在 `trend_daily_scores`，下次运行 18:00；`run_if_due` 在已完成后正确跳过。
- 重启：后端 `--enable-collection` 重启后打印“Trend ranking job enabled”，`/readiness` 200。
