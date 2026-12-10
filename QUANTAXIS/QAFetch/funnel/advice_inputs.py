"""漏斗建议卡的只读输入：候选、运行与 canonical 前复权日线。"""

from __future__ import annotations

from typing import Any

from QUANTAXIS.QAStrategy.funnel.advice import AdviceUnavailable

TIMEOUT_MS = 15000
BAR_FIELDS = {"_id": 0, "date": 1, "open": 1, "high": 1, "low": 1,
              "close": 1, "vol": 1, "amount": 1}
RUN_PROJECTION = {
    "_id": 0, "run_id": 1, "status": 1, "environment": 1, "created_at": 1,
    "parameter_version": 1, "parameters": 1, "result": 1,
}


def _num(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _bar(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "date": row.get("date"),
        "open": _num(row.get("open")),
        "high": _num(row.get("high")),
        "low": _num(row.get("low")),
        "close": _num(row.get("close")),
        "vol": _num(row.get("vol")),
        "amount": _num(row.get("amount")),
    }


class FunnelAdviceInputs:
    def __init__(self, database: Any, environment: str = "dev"):
        self.db = database
        self.environment = environment

    # ------------------------------------------------------------------ runs
    def run(self, run_id: str) -> dict[str, Any]:
        doc = self.db.funnel_scan_runs.find_one(
            {"run_id": run_id, "environment": self.environment},
            RUN_PROJECTION, max_time_ms=TIMEOUT_MS)
        if not doc:
            raise AdviceUnavailable("扫描运行不存在或不属于当前环境")
        return doc

    def candidate(self, run_id: str, security_id: str) -> dict[str, Any] | None:
        return self.db.funnel_scan_candidates.find_one(
            {"run_id": run_id, "environment": self.environment,
             "security_id": security_id}, {"_id": 0}, max_time_ms=TIMEOUT_MS)

    def resolve(self, security_id: str, run_id: str | None = None
                ) -> tuple[dict[str, Any], dict[str, Any]]:
        if run_id:
            run = self.run(run_id)
            candidate = self.candidate(run_id, security_id)
            if not candidate:
                raise AdviceUnavailable("该运行没有这只证券的候选")
            return run, candidate
        runs = list(self.db.funnel_scan_runs.find(
            {"environment": self.environment}, RUN_PROJECTION,
            max_time_ms=TIMEOUT_MS).sort("created_at", -1).limit(40))
        for run in runs:
            candidate = self.candidate(run["run_id"], security_id)
            if candidate:
                return run, candidate
        raise AdviceUnavailable("没有该证券的漏斗扫描记录")

    def history(self, security_id: str, limit: int = 20) -> list[dict[str, Any]]:
        """按证券索引取候选，再一次性取运行；避免逐运行扫描。"""
        candidates = list(self.db.funnel_scan_candidates.find(
            {"environment": self.environment, "security_id": security_id},
            {"_id": 0}, max_time_ms=TIMEOUT_MS).limit(max(limit * 4, 40)))
        run_ids = list({candidate.get("run_id") for candidate in candidates
                        if candidate.get("run_id")})
        if not run_ids:
            return []
        runs = {row["run_id"]: row for row in self.db.funnel_scan_runs.find(
            {"environment": self.environment, "run_id": {"$in": run_ids}},
            RUN_PROJECTION, max_time_ms=TIMEOUT_MS)}
        items = [{"run": runs[candidate["run_id"]], "candidate": candidate}
                 for candidate in candidates
                 if candidate.get("run_id") in runs]
        items.sort(key=lambda item: str((item["run"].get("parameters") or {}).get("as_of_date") or ""))
        return items[-limit:]

    # ------------------------------------------------------------------ bars
    def bars(self, security_id: str, *, as_of: str | None = None,
             limit: int = 600) -> dict[str, Any]:
        market, code = security_id.split(":")
        meta = self.db.stock_day_qfq_canonical.find_one(
            {"environment": self.environment, "security_id": security_id,
             "status": "completed"},
            {"_id": 0, "snapshot_id": 1, "last_date": 1, "first_date": 1},
            max_time_ms=TIMEOUT_MS)
        if not meta or not meta.get("snapshot_id"):
            raise AdviceUnavailable("该证券没有可用的前复权 canonical 快照")
        selector: dict[str, Any] = {
            "snapshot_id": meta["snapshot_id"], "market": market, "code": code,
        }
        if as_of:
            selector["date"] = {"$lte": as_of}
        rows = list(self.db.stock_day_qfq.find(
            selector, BAR_FIELDS, max_time_ms=TIMEOUT_MS)
            .sort("date", -1).limit(limit))
        rows.reverse()
        if not rows:
            raise AdviceUnavailable("canonical 快照中没有该证券的日线")
        bars = [_bar(row) for row in rows]
        return {
            "security_id": security_id,
            "snapshot_id": meta["snapshot_id"],
            "as_of": as_of,
            "bars": bars,
            "first_date": bars[0]["date"],
            "last_date": bars[-1]["date"],
            "count": len(bars),
        }
