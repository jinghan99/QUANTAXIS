"""D4：``chan_paper_*`` 集合与索引初始化 + 冒烟读回（会写库，需授权）。

步骤
----
1. 幂等创建三张集合的唯一索引 ``(environment, run_id, as_of)`` 与查询索引；
2. 用 ``PAPER-SMOKE-<时间戳>`` 写入 1 条委托/账户/对账，读回核对；
3. **删除本次冒烟写入的文档**（按 environment + run_id 精确过滤），不碰历史台账。

用法
----
```bash
python doc/chan/cases/run_paper_store_init.py --env dev            # 建索引 + 冒烟 + 清理
python doc/chan/cases/run_paper_store_init.py --env dev --indexes-only
```
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import types
from datetime import date, datetime

ROOT = pathlib.Path(__file__).resolve().parents[3]
for _name, _rel in (
    ("QUANTAXIS", "QUANTAXIS"),
    ("QUANTAXIS.QAIndicator", "QUANTAXIS/QAIndicator"),
    ("QUANTAXIS.QAFetch", "QUANTAXIS/QAFetch"),
    ("QUANTAXIS.QAStrategy", "QUANTAXIS/QAStrategy"),
    ("QUANTAXIS.QASU", "QUANTAXIS/QASU"),
):
    _pkg = types.ModuleType(_name)
    _pkg.__path__ = [str(ROOT / _rel)]  # type: ignore[attr-defined]
    sys.modules[_name] = _pkg

from QUANTAXIS.QASU.chan.paper_store import (  # noqa: E402
    ACCOUNTS_COLLECTION,
    FILLS_COLLECTION,
    ORDERS_COLLECTION,
    PaperLedgerStore,
)


def main(environment: str, smoke: bool) -> dict:
    from QUANTAXIS.QAUtil.QASetting import QASETTING

    database = QASETTING.client.quantaxis
    store = PaperLedgerStore(database, environment=environment)
    store.ensure_indexes()

    indexes = {
        name: [
            {"name": idx.get("name"), "key": list(idx.get("key", {}).items()),
             "unique": bool(idx.get("unique"))}
            for idx in database[name].list_indexes()
        ]
        for name in (ORDERS_COLLECTION, FILLS_COLLECTION, ACCOUNTS_COLLECTION)
    }

    report = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "environment": environment,
        "collections": list(indexes),
        "indexes": indexes,
        "before": store.counts(),
        "smoke": None,
    }
    if not smoke:
        return report

    run_id = f"PAPER-SMOKE-{datetime.now().strftime('%Y%m%d%H%M%S')}"
    as_of = date.today().isoformat()
    payload = {
        "run_id": run_id,
        "as_of": as_of,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "digest": "smoke",
        "orders": [{"symbol": "SH600000", "side": "buy", "reason": "B1",
                    "signal_type": "B1", "uid": "smoke-uid"}],
        "account": {"status": "available", "cash": 100000.0, "holdings": 0, "resumed": False},
        "account_state": {"cash": 100000.0, "holdings": {}, "pending_buy": []},
    }
    store.save_orders(payload)
    store.save_account(payload, account_state=payload["account_state"])
    store.save_fills({**payload, "status": "pass", "expected": 1, "executed": 1,
                      "missing": [], "unexpected": [], "matched": [["SH600000", "buy"]]})

    read_back = {
        "orders": store.orders.find_one({"environment": environment, "run_id": run_id}),
        "account": store.accounts.find_one({"environment": environment, "run_id": run_id}),
        "fills": store.fills.find_one({"environment": environment, "run_id": run_id}),
    }
    report["smoke"] = {
        "run_id": run_id,
        "as_of": as_of,
        "written": store.counts(),
        "read_back": {
            key: (None if doc is None else {k: doc.get(k) for k in
                  ("environment", "run_id", "as_of", "status", "count",
                   "cash", "holdings_count")})
            for key, doc in read_back.items()
        },
    }

    # 清理本次冒烟文档（只按 environment + 本次 run_id 精确过滤）
    removed = {
        name: database[name].delete_many(
            {"environment": environment, "run_id": run_id}
        ).deleted_count
        for name in (ORDERS_COLLECTION, FILLS_COLLECTION, ACCOUNTS_COLLECTION)
    }
    report["smoke"]["removed"] = removed
    report["after"] = store.counts()
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--env", default="dev", choices=("dev", "prod", "test"))
    parser.add_argument("--indexes-only", action="store_true")
    args = parser.parse_args()
    rep = main(args.env, smoke=not args.indexes_only)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    out = pathlib.Path(__file__).resolve().parent
    stamp = date.today().strftime("%Y%m%d")
    (out / f"paper_store_init_{args.env}_{stamp}.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8"
    )
