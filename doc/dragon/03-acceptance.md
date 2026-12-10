# 龙头战法 v1 验收

## 1. 已执行（纯逻辑 + HTTP，无 MongoDB）

```bash
cd /vol2/1000/fn/workspace/QUANTAXIS
python3 -m unittest \
  tests.QAStrategy.dragon.test_inputs \
  tests.QAStrategy.dragon.test_factors \
  tests.QAStrategy.dragon.test_parameters \
  tests.QAStrategy.dragon.test_backtest \
  tests.QAStrategy.dragon.test_scan \
  tests.QAStrategy.dragon.test_insight \
  tests.QAStrategy.dragon.test_pit \
  tests.QAStrategy.dragon.test_end_to_end \
  tests.QASU.dragon.test_repository \
  tests.QAWebServer.dragon.test_api \
  tests.QAWebServer.dragon.test_mount -v
```

结果：**59 项通过**（含 `test_api`/`test_mount`，2026-12-09）。

覆盖：

- 回测时序：信号日净值不含次日开盘持仓、涨停不买/跌停不卖、最长持有、可配置止损、T+1 对账；
- 跨板块：同一证券在多个板块的候选/事件均保留；
- 第二春：弱 A 浪、回撤越界、未放量突破均不进入 breakout；
- 行情开关：M8 成交额分位、M9 指数均线、M10 已移除；
- 顶部：T8 在短历史下可用/不可用显式标注；
- 龙头评分：D7/D11/D12 进入评分与证据；除权日跳过涨跌停/收益；
- PIT：过期成员快照降级、快照回退、除权日、qfq 锚点警告；
- 扫描：板块排序、事件、指定范围、流动性过滤、缺失证券 partial；
- 四区块：提醒/事件/回测/概率、样本不足展示基准、`run_id` 龙头事件口径；
- HTTP：defaults/scan/404/400（含 JSON/证券身份）/insight 四区块/filtered；
- 仓库幂等/排序/环境隔离；
- 适配器挂载与关闭。

## 2. 前端与浏览器

已执行：

```bash
cd frontend
npm run build          # 通过
npm test               # 63 个测试文件 / 326 项通过
```

浏览器（Playwright MCP）仍待执行（当前工具目录无 Playwright MCP）：

1. 打开 `http://127.0.0.1:19091/#/strategies/dragon`；
2. 点击“开始扫描”，轮询 run 状态；
3. 核对候选表、四区块、`pit`/`pit_warnings` 标注、过滤明细、`unavailable` 列表；
4. 核对 `/dragon/api/*` 请求、console error；
5. 留存截图。

## 3. 验收标准

- 四区块齐全；缺失字段显示 `—` 或明确原因；
- `pit=false` 时页面显示“快照”，不宣称历史有效；
- 概率样本不足显示“基准降级”；
- 不产生账户/订单/持仓写入；
- 后端纯逻辑测试通过；前端 build/test 通过；浏览器流程通过。

## 4. 已知阻塞

- 本机系统 Python 缺 pymongo/tornado/mongomock；纯逻辑测试通过 bootstrap 运行。
- 本机 Node 不在默认 PATH；可用 `/vol1/@appcenter/nodejs_v24/bin`。
- 真实扫描依赖 `stock_day`/`stock_list`/板块成员覆盖，需按 AGENTS 0.1 报告并授权。

## 5. 回退

- 从 `QUANTAXIS/QAWebServer/strategies/__init__.py` 的 `STRATEGIES` 移除 `dragon`；
- 前端移除路由/导航/代理/环境字段；
- 如需清理数据，按 `environment+run_id` 删除 `dragon_scan_*`，不动行情集合。
