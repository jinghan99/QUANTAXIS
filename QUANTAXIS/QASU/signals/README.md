# 信号消息持久化（QASU/signals）

写入职责：只维护 `signal_messages`、`signal_settings`、`signal_deliveries` 三个新增集合，
不触碰行情、账户、策略结果集合。

## 集合契约

### `signal_messages`

| 字段 | 说明 |
| --- | --- |
| `_id` / `message_id` | `环境\|渠道\|证券\|信号类型\|信号日期`，稳定主键 |
| `environment` | `dev` / `prod` |
| `channel` / `channel_label` | `chan` / `vpa` / `risk` / `funnel` + 中文名称 |
| `signal_type` / `signal_label` | `B1`/`S1`/`vpa_event`/`stop_loss`/`funnel_buy` 等 + 中文名称 |
| `severity` | `info` / `warning` / `critical` |
| `direction` | `bullish` / `bearish` / `neutral` |
| `scope` / `scope_label` | `position` / `watchlist` / `other` |
| `security_id` / `name` | `SH:600018` 格式；名称可能为空（未采集） |
| `as_of` | 投递时的数据日（最后完整交易日） |
| `observed_on` / `confirmed_on` / `signal_date` | 信号自身日期 |
| `title` / `summary` / `metrics` / `link` / `source` | 展示与跳转数据；数值已做有限性清洗 |
| `created_at` / `delivered_at` / `updated_at` / `read_at` | 首次创建、首次投递、最近更新、已读时间 |

索引：`message_id`（唯一）、`environment+delivered_at`、`environment+signal_date`、
`environment+read_at+delivered_at`、`environment+channel+delivered_at`、`environment+security_id`。

### `signal_settings`

单文档 `_id='default'`，字段为 `channels`（渠道/类型/参数）、`scopes`、`severity_min`、
`environment`、`updated_at`、`updated_by`。读取时对历史文档做白名单补齐；保存时未知字段、
非法类型、越界参数返回 400（`SignalSettingsError`）。

### `signal_deliveries`

每次投递一个回执：`delivery_id`、`trigger`、`status`、`as_of`、`scopes`、`counts`、
`sources`、`notes`、`settings_hash`、`started_at`/`finished_at`/`duration_ms`、`dry_run`。
索引：`environment+started_at`。

## 写入规则

- `upsert_messages`：有限批量 `UpdateOne(upsert=True)`；优先 `bulk_write`，
  驱动不支持时逐条 upsert（语义相同）。`delivered_at` 只在插入时写，重复投递不改。
- `list_messages` / `summary`：除用户筛选外接受 `types=[(渠道, 类型)]` 与 `scopes=[...]`，
  关闭的渠道/类型/范围不再显示（历史文档保留，不删除）。
- `mark_read` / `mark_all_read`：条件更新只处理 `read_at=null` 的文档，返回实际更新数。
- `save_settings`：先校验再 upsert，单文档。
- `record_delivery`：`dry_run` 不调用。

## 验证

```bash
/home/jinghan/.venvs/quantaxis/bin/python -m unittest tests.QASU.signals.test_repository -v
```

使用 `mongomock`，不连接共享库。覆盖唯一索引、幂等 upsert 与已读保留、
筛选/汇总、设置校验、回执排序。
