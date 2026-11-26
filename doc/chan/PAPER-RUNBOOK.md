# 模拟盘本地台账运行手册（B1 方案）

| 项 | 值 |
|---|---|
| 启用方式 | 启动后端时设置 `QA_CHAN_PAPER=1` |
| 台账目录 | `~/.local/share/quantaxis-local/chan_paper/<run_id>/` |
| 收盘作业 | 周一至周五 **16:40**（`chan_paper_close`）生成次日委托 |
| 开盘确认 | 周一至周五 **09:35**（`chan_paper_confirm`）核对成交 |
| 失败重试 | 3 次，日志前缀 `chan_paper_close` / `chan_paper_confirm` |
| 数据库 | **不写数据库**（本地 JSON） |
| 启动日期 | 2026-11-14（day 0 台账已生成，`as_of=2026-11-13`，0 委托） |
| 60 日计数 | 从 2026-11-17（周一）16:40 起，约 12 周 |

## 每日产物

```
<run_id>/orders_<as_of>.json   # 收盘生成的次日委托
<run_id>/fills_<as_of>.json    # 开盘确认结果（matched/missing/unexpected/rejections）
```

## 检查方法

```bash
ls -la ~/.local/share/quantaxis-local/chan_paper/*/
python - <<'PY'
import json, pathlib
root = pathlib.Path.home()/".local/share/quantaxis-local/chan_paper"
for f in sorted(root.rglob("fills_*.json")):
    d = json.loads(f.read_text())
    print(d["as_of"], d["status"], d["expected"], d["executed"], len(d["missing"]), len(d["unexpected"]))
PY
```

## 通过标准（D5）

- 连续 **60 个交易日**；
- 每日 `fills_*.json` 的 `missing` / `unexpected` 为 0；
- 拒单必须能在 `rejections` 中解释（涨跌停/资金/仓位/停牌）。

## 关闭方式

移除 `QA_CHAN_PAPER` 环境变量并重启后端；已生成的台账文件保留，不自动清理。

## 说明

- 该台账由回测同一撮合引擎生成，不是券商实盘回报；
- 台账用于验证“调度 → 委托 → 成交 → 对账”链路，不构成收益承诺。
