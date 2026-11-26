# 账户分析（accounts）

## 职责

- `/accounts`：「账户分析」页，按「回测账户 / 实时账户」切换，展示账户列表、总权益、可用资金、持仓数、组合与来源。
- 抽屉（`components/accounts/AccountDrawer.vue`）：账户详情、可用现金、资产曲线、月度盈亏、持仓管理、成交明细、操作记录（资金调整、建仓、平仓、期初导入）。
- 「期初导入」（`views/accounts/AccountsView.vue` + `components/accounts/openingImport.ts`）：按券商快照一次性写入真实可用现金与逐只持仓（数量、成本价、现价），用于把实盘持仓登记进系统。

## 入口与接口

| 操作 | 接口 |
| --- | --- |
| 账户列表 | `GET /desk/accounts?model=` |
| 账户详情 / 持仓 / 操作 | `GET /desk/accounts/{cookie}?model=` |
| 新建账户 | `POST /desk/accounts` |
| 入金 / 出金 | `POST /desk/accounts/{cookie}/funds` |
| 建仓 / 加仓 | `POST /desk/accounts/{cookie}/positions` |
| 平仓 | `DELETE /desk/accounts/{cookie}/positions/{security_id}?model=` |
| 期初导入 | `POST /desk/accounts/{cookie}/imports` |
| 资产曲线 / 月度盈亏 / 成交 | `GET /qifi?action=acchistory|monthprofit|historytrade` |

数据访问在后端 `QUANTAXIS/QASU/desk/account_repository.py`，页面与组件不直接访问 MongoDB。

## 数据来源与口径

- 回测账户写入 `quantaxis.history`（每交易日一份），实时账户写入 `QAREALTIME.account`（dev/prod 共用 192.168.1.35）。
- 资金与持仓变更记录到 `quantaxis.account_operations`，`kind` 取值 `deposit`、`withdraw`、`position_open`、`position_close`、`position_import`。
- 建仓：`price` 同时作为成本价与最新价，从可用现金扣减；`balance = 现金 + 持仓市值`。
- 期初导入：现金、成本价、现价分开保存，不产生买卖流水；`balance = 可用现金 + Σ(数量 × 现价)`；只有 `source=desk_import` 的账户可重复导入覆盖，其他来源账户返回 `409 conflict`。
- 金额保留 2 位整数分，价格保留 4 位小数（ETF 如 2.349 不被截断）。

## 状态与错误

- 加载中显示 `StateBlock loading`；无账户、无持仓、无操作分别显示中文空态；接口失败以 `warning` 提示并保留原因原文，不渲染成空表。
- 缺失证券名称显示「名称未采集」（`SecurityTag` 读取 `stock_list`），不伪造名称。
- 平仓按 `last_price` 回补现金，确认框展示证券代码。

## 验证

```bash
npm --prefix frontend test           # 含 tests/frontend/account-import.test.ts
npm --prefix frontend run build
/home/jinghan/.venvs/quantaxis/bin/python -m unittest tests.test_desk_accounts -v
```

浏览器验收：打开 `#/accounts`，切到「实时账户」，点「期初导入」填写账户标识、可用现金与持仓明细，提交后抽屉应展示现金、持仓成本/现价/浮盈与「期初导入」操作记录。

## 边界

- 不连接交易网关、不产生真实委托、不做银证转账；不处理 T+1、涨跌停、停牌与手续费结算。
- 实时账户没有自动按最新收盘价重估的入口（`mark_positions` 目前仅漏斗模拟盘使用），持仓市值停留在导入时填写的现价。
- 期初导入只做整体覆盖，不提供增量修正或删除账户的界面。
