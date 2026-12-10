"""End-to-end scan through the real input layer with a fake Mongo database."""
import unittest
from datetime import date, timedelta

from tests.QAStrategy.dragon._bootstrap import dragon  # noqa: F401
from QUANTAXIS.QAFetch.dragon.inputs import DragonInputSource
from QUANTAXIS.QAStrategy.dragon.contracts import ScanRequest
from QUANTAXIS.QAStrategy.dragon.parameters import DragonParameters
from QUANTAXIS.QAStrategy.dragon.scan import DragonScanner


def _match(row, query):
    for key, cond in query.items():
        if key == "$and":
            if not all(_match(row, part) for part in cond):
                return False
        elif key == "$or":
            if not any(_match(row, part) for part in cond):
                return False
        else:
            value = row.get(key)
            if isinstance(cond, dict):
                if "$in" in cond and value not in cond["$in"]:
                    return False
                if "$gte" in cond and (value is None or value < cond["$gte"]):
                    return False
                if "$lte" in cond and (value is None or value > cond["$lte"]):
                    return False
                if "$ne" in cond and value == cond["$ne"]:
                    return False
            elif value != cond:
                return False
    return True


class FakeCursor:
    def __init__(self, rows):
        self.rows = list(rows)

    def sort(self, key, direction=None):
        if isinstance(key, list):
            for field, order in reversed(key):
                self.rows.sort(key=lambda row: row.get(field) or "", reverse=order < 0)
        else:
            self.rows.sort(key=lambda row: row.get(key) or "", reverse=direction == -1)
        return self

    def limit(self, count):
        self.rows = self.rows[:count]
        return self

    def __iter__(self):
        return iter(self.rows)


class FakeCollection:
    def __init__(self, rows=None):
        self.rows = list(rows or [])

    def find(self, query=None, projection=None, **kwargs):
        return FakeCursor([row for row in self.rows if _match(row, query or {})])

    def find_one(self, query=None, projection=None, sort=None, **kwargs):
        rows = [row for row in self.rows if _match(row, query or {})]
        if sort:
            for field, order in reversed(sort):
                rows.sort(key=lambda row: row.get(field), reverse=order < 0)
        return rows[0] if rows else None

    def estimated_document_count(self):
        return len(self.rows)

    def aggregate(self, pipeline, **kwargs):
        # 仅实现 first_dates 使用的 $match($or) → $group(min date) 流水线
        clauses = pipeline[0]["$match"]["$or"]
        wanted_ids = {clause["security_id"] for clause in clauses if "security_id" in clause}
        wanted_pairs = {(clause["market"], clause["code"]) for clause in clauses if "market" in clause}
        firsts = {}
        for row in self.rows:
            sid = row.get("security_id") or f"{row.get('market')}:{row.get('code')}"
            if row.get("security_id") in wanted_ids or (row.get("market"), row.get("code")) in wanted_pairs:
                if sid not in firsts or row["date"] < firsts[sid]:
                    firsts[sid] = row["date"]
        return [{"_id": sid, "first": first} for sid, first in firsts.items()]


class FakeDB(dict):
    def __getitem__(self, name):
        if name not in self:
            dict.__setitem__(self, name, FakeCollection())
        return dict.__getitem__(self, name)

    def __getattr__(self, name):
        if name.startswith('_'):
            raise AttributeError(name)
        return self[name]


def _build():
    dates = [(date(2026, 1, 1) + timedelta(days=index)).isoformat() for index in range(40)]
    last = dates[-1]
    members = {
        "b1": [("SH:600000", "SH", "600000", "甲"),
               ("SH:600001", "SH", "600001", "乙"),
               ("SH:600002", "SH", "600002", "丙")],
        "b2": [("SZ:000001", "SZ", "000001", "丁"),
               ("SZ:000002", "SZ", "000002", "戊"),
               ("SZ:000003", "SZ", "000003", "己")],
    }
    stock_list = []
    stock_day = []
    for board_members in members.values():
        for security_id, market, code, name in board_members:
            stock_list.append({"code": code, "name": name, "sse": market.lower()})
            for day in dates:
                close = 10.0
                if security_id == "SH:600000" and day == last:
                    close = 11.0
                stock_day.append({
                    "security_id": security_id, "market": market, "code": code,
                    "date": day, "open": close * 0.995, "high": close * 1.02,
                    "low": close * 0.98, "close": close, "vol": 1000,
                    "amount": 100_000_000.0,
                })
    qfq_rows = [dict(row, snapshot_id="snap-1") for row in stock_day]
    canonical_rows = []
    for board_members in members.values():
        for security_id, market, code, _name in board_members:
            canonical_rows.append({"environment": "dev", "security_id": security_id,
                                   "status": "completed", "snapshot_id": "snap-1",
                                   "first_date": dates[0], "last_date": last})
    db = FakeDB()
    db["stock_list"] = FakeCollection(stock_list)
    db["stock_day"] = FakeCollection(stock_day)
    db["stock_day_qfq"] = FakeCollection(qfq_rows)
    db["stock_day_qfq_canonical"] = FakeCollection(canonical_rows)
    db["trading_calendar_days"] = FakeCollection([
        {"environment": "dev", "market": "SH", "date": day} for day in dates])
    db["funnel_board_definitions"] = FakeCollection([
        {"board_id": "b1", "board_name": "板块一", "board_type": "concept"},
        {"board_id": "b2", "board_name": "板块二", "board_type": "industry"},
    ])
    db["funnel_board_memberships"] = FakeCollection([
        {"board_id": board_id, "as_of_date": last, "active": True,
         "security_id": security_id, "exchange": market, "code": code}
        for board_id, board_members in members.items()
        for security_id, market, code, _ in board_members
    ])
    return db, last


class EndToEndTests(unittest.TestCase):
    def test_real_input_layer_reaches_candidates_and_events(self):
        db, last = _build()
        source = DragonInputSource(db, environment="dev")
        scanner = DragonScanner(source, None, DragonParameters(min_amount_ma20=0.0))
        result = scanner.scan(ScanRequest(scope="all", as_of=last))
        self.assertEqual(result["status"], "completed")
        self.assertTrue(result["boards"]["pit"])
        self.assertEqual(result["boards"]["selected"][0]["board_id"], "b1")
        self.assertTrue(result["candidates"])
        self.assertEqual(result["candidates"][0]["security_id"], "SH:600000")
        self.assertIn("leader_first", {event["event_type"] for event in result["events"]})


if __name__ == "__main__":
    unittest.main()
