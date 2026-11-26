"""D3：模拟盘收盘/开盘作业（本地台账，不写数据库）。

流程
----
- **16:40 收盘作业**：用截至 ``as_of`` 的数据重算，产出「次日开盘委托」，
  写入 ``<ledger>/<run_id>/orders_<as_of>.json``；
- **09:35 开盘确认**：用截至当日的数据重算，把当日实际成交与昨日委托逐笔比对，
  写入 ``fills_<as_of>.json``，差异必须为 0（拒单/涨跌停需在报告中显式列出）。

设计说明
--------
- 引擎与回测同源（``paper.simulate``），因此「委托 → 成交」的差异只可能来自
  撮合规则本身，不会因为两套实现而漂移；
- 台账是本地 JSON：D4 的 ``chan_paper_*`` 集合需用户授权后再替换存储层；
- 本模块不注册调度、不自动运行；``QASU`` 调度接线要单独确认。
"""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Dict, Iterable, Optional

from .paper import simulate
from .portfolio import PortfolioConfig

__all__ = [
    "close_job", "confirm_job", "account_snapshot", "write_account_snapshot",
    "latest_account",
]


def _ledger_dir(root: Path, run_id: str) -> Path:
    path = Path(root) / run_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def account_snapshot(out: dict, initial_cash: float) -> dict:
    """从成交序列还原账户快照（Wave 6：``account_<as_of>.json``）。

    口径：``simulate`` 仍从空账户逐日重算，因此这里的现金/持仓是**成交回放**
    的结果，用于次日续跑核对与断点排查，不改变撮合逻辑：
    - ``cash = initial_cash - Σ(买入 amount + fee) + Σ(卖出 amount - fee)``
    - 持仓按 ``(symbol)`` 累计股数与成本（买入成本含费用，卖出按加权成本冲减）
    - ``peak_price`` 取持仓期间收盘最高价（由 ``Trade.peak_price`` 提供）

    返回的 ``status`` 只有在成交全部可解析且现金非负时才是 ``available``。
    """
    cash = float(initial_cash)
    lots: Dict[str, dict] = {}
    problems: list[str] = []
    for trade in out.get("trades", []):
        symbol = getattr(trade, "symbol", "") or ""
        if not symbol:
            problems.append("缺少 symbol 的成交")
            continue
        if trade.side == "buy":
            cash -= float(trade.amount) + float(trade.fee)
            lot = lots.setdefault(symbol, {"shares": 0, "cost": 0.0, "peak": 0.0})
            lot["shares"] += int(trade.shares)
            lot["cost"] += float(trade.amount) + float(trade.fee)
            lot["peak"] = max(lot["peak"], float(getattr(trade, "peak_price", 0.0) or 0.0))
        elif trade.side == "sell":
            cash += float(trade.amount) - float(trade.fee)
            lot = lots.get(symbol)
            if lot is None:
                problems.append(f"卖出无对应持仓：{symbol}")
                continue
            if int(trade.shares) >= lot["shares"]:
                lots.pop(symbol)
            else:
                ratio = int(trade.shares) / lot["shares"]
                lot["cost"] -= lot["cost"] * ratio
                lot["shares"] -= int(trade.shares)
        else:
            problems.append(f"未知方向：{trade.side}")
    equity = cash + sum(lot["cost"] for lot in lots.values())
    return {
        "status": "available" if not problems and cash >= -1e-6 else "degraded",
        "initial_cash": round(float(initial_cash), 4),
        "cash": round(cash, 4),
        "equity_cost_basis": round(equity, 4),
        "holdings": {
            symbol: {
                "shares": lot["shares"],
                "cost": round(lot["cost"], 4),
                "peak": round(lot["peak"], 4),
            }
            for symbol, lot in sorted(lots.items())
        },
        "problems": problems,
    }


def write_account_snapshot(
    out: dict,
    initial_cash: float,
    as_of: date,
    ledger_root: Path | str,
) -> dict:
    """写入 ``<ledger>/<run_id>/account_<as_of>.json`` 并返回快照。"""
    account = out.get("account")
    snapshot = (
        {**account, "status": "available", "problems": []}
        if account
        else account_snapshot(out, initial_cash)
    )
    folder = _ledger_dir(Path(ledger_root), out["run_id"])
    payload = {
        "run_id": out["run_id"],
        "as_of": as_of.isoformat(),
        "digest": out.get("digest"),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        **snapshot,
        "note": "成交回放快照；simulate 仍从空账户重算，账户传递需另行确认后接线",
    }
    (folder / f"account_{as_of.isoformat()}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return payload


def latest_account(ledger_root: Path | str, as_of: date) -> Optional[dict]:
    """读取 ``as_of`` 之前最近一份 ``account_*.json``（无则 None）。"""
    root = Path(ledger_root)
    if not root.exists():
        return None
    candidates = sorted(
        (
            p for p in root.glob("*/account_*.json")
            if p.stem.replace("account_", "") < as_of.isoformat()
        ),
        key=lambda p: p.stem.replace("account_", ""),
        reverse=True,
    )
    for path in candidates:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if payload.get("status") in ("available", "degraded"):
            return payload
    return None


def close_job(
    results: Iterable,
    cfg: PortfolioConfig,
    as_of: date,
    ledger_root: Path | str,
    resume: bool = False,
    store=None,
) -> dict:
    """收盘后生成次日委托（本地台账）。

    ``resume=True`` 时读取上一份账户快照续跑（现金/持仓/未成交委托/止损状态），
    默认 ``False`` 保持「每日从空账户重算」的既有口径。
    """
    resume_state = latest_account(ledger_root, as_of) if resume else None
    out = simulate(results, cfg, end=as_of, resume=resume_state)
    folder = _ledger_dir(Path(ledger_root), out["run_id"])
    payload = {
        "run_id": out["run_id"],
        "as_of": as_of.isoformat(),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "orders": out["pending_orders"],
        "digest": out["digest"],
    }
    (folder / f"orders_{as_of.isoformat()}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    # Wave 6：同日账户快照（现金/持仓/峰值），供次日续跑核对
    snapshot = write_account_snapshot(out, cfg.initial_cash, as_of, ledger_root)
    payload["account"] = {
        "status": snapshot["status"], "cash": snapshot["cash"],
        "holdings": len(snapshot["holdings"]),
        "resumed": bool(resume_state),
    }
    if store is not None:
        # D4：本地 JSON 已写成功后再落库；写库失败向上抛错，不伪装成功
        store.save_orders(payload)
        store.save_account(payload, account_state=snapshot)
    return payload


def confirm_job(
    results: Iterable,
    cfg: PortfolioConfig,
    as_of: date,
    previous_close: date,
    ledger_root: Path | str,
    store=None,
) -> dict:
    """开盘后确认成交：把当日成交与昨日委托逐笔比对。"""
    out = simulate(results, cfg, end=as_of)
    folder = _ledger_dir(Path(ledger_root), out["run_id"])
    orders_file = folder / f"orders_{previous_close.isoformat()}.json"
    if not orders_file.exists():
        # 周末/节假日：回退到 as_of 之前最近的一份委托台账
        candidates = sorted(
            (p for p in folder.glob("orders_*.json")
             if p.stem.replace("orders_", "") < as_of.isoformat()),
            reverse=True,
        )
        if candidates:
            orders_file = candidates[0]
    expected: list[dict] = []
    if orders_file.exists():
        expected = json.loads(orders_file.read_text(encoding="utf-8")).get("orders", [])

    executed = [
        {
            "symbol": t.symbol,
            "side": t.side,
            "reason": t.reason,
            "dt": t.dt.isoformat(sep=" "),
        }
        for t in out["trades"]
        if t.dt.date() == as_of
    ]

    expected_keys = {(o["symbol"], o["side"]) for o in expected}
    executed_keys = {(e["symbol"], e["side"]) for e in executed}
    matched = sorted(expected_keys & executed_keys)
    missing = sorted(expected_keys - executed_keys)
    unexpected = sorted(executed_keys - expected_keys)

    payload = {
        "run_id": out["run_id"],
        "as_of": as_of.isoformat(),
        "orders_file": str(orders_file),
        "orders_found": bool(expected),
        "expected": len(expected),
        "executed": len(executed),
        "matched": [list(x) for x in matched],
        "missing": [list(x) for x in missing],
        "unexpected": [list(x) for x in unexpected],
        "rejections": [
            r for r in out["rejections"] if r.get("dt") == as_of.isoformat()
        ],
        "status": "pass" if not missing and not unexpected else "fail",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }
    (folder / f"fills_{as_of.isoformat()}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if store is not None:
        store.save_fills(payload)
    return payload
