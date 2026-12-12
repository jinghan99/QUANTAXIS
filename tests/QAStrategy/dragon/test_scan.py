"""Scanner orchestration tests with a deterministic fake input source."""
import unittest
from datetime import date, timedelta

from tests.QAStrategy.dragon._bootstrap import dragon  # noqa: F401
from QUANTAXIS.QAData.dragon.bars import Bar
from QUANTAXIS.QAFetch.dragon.inputs import BoardUniverse
from QUANTAXIS.QAStrategy.dragon.contracts import ScanRequest
from QUANTAXIS.QAStrategy.dragon.parameters import DragonParameters
from QUANTAXIS.QAStrategy.dragon.scan import DragonScanner


def _dates(count=40):
    start = date(2026, 1, 1)
    return [(start + timedelta(days=index)).isoformat() for index in range(count)]


def _bars(closes, dates, amount=100_000_000.0):
    result = []
    for day, close in zip(dates, closes):
        result.append(Bar(day, close * 0.995, close * 1.02, close * 0.98,
                          close, 1000.0, amount))
    return result


class FakeSource:
    def __init__(self):
        self._dates = _dates()
        self._universe = [
            {"security_id": "SH:600000", "market": "SH", "code": "600000", "name": "甲"},
            {"security_id": "SH:600001", "market": "SH", "code": "600001", "name": "乙"},
            {"security_id": "SH:600002", "market": "SH", "code": "600002", "name": "丙"},
            {"security_id": "SZ:000001", "market": "SZ", "code": "000001", "name": "丁"},
            {"security_id": "SZ:000002", "market": "SZ", "code": "000002", "name": "戊"},
            {"security_id": "SZ:000003", "market": "SZ", "code": "000003", "name": "己"},
        ]
        self._closes = {
            "SH:600000": [10.0] * 39 + [11.0],
            "SH:600001": [10.0] * 39 + [10.3],
            "SH:600002": [10.0] * 39 + [10.1],
            "SZ:000001": [20.0] * 39 + [20.5],
            "SZ:000002": [20.0] * 39 + [20.2],
            "SZ:000003": [20.0] * 39 + [20.1],
        }
        self._bars = {sid: _bars(values, self._dates) for sid, values in self._closes.items()}
        self.boards = BoardUniverse(
            status="available", basis="test", pit=True, as_of=self._dates[-1],
            boards={
                "b1": {"board_id": "b1", "board_name": "板块一", "board_type": "concept",
                       "members": {"SH:600000", "SH:600001", "SH:600002"}},
                "b2": {"board_id": "b2", "board_name": "板块二", "board_type": "industry",
                       "members": {"SZ:000001", "SZ:000002", "SZ:000003"}},
            })

    def latest_trade_date(self):
        return self._dates[-1]

    def recent_trade_dates(self, count=5, *, as_of=None):
        values = [day for day in self._dates if as_of is None or day <= as_of]
        return list(reversed(values))[:count]

    def universe(self, *, exclude_bj=True, exclude_st=True):
        return list(self._universe)

    def load_boards(self, as_of, *, max_age_days=None):
        return self.boards

    def first_dates(self, security_ids):
        return {security_id: self._dates[0] for security_id in security_ids}

    def load_xdxr_dates(self, security_ids, start, end):
        return set(), "empty"

    def amount_history(self, as_of, days=250):
        return []

    def index_trend(self, as_of):
        return None

    def qfq_snapshot(self):
        return None

    def load_cross_section(self, dates):
        wanted = set(dates)
        result = {day: [] for day in dates}
        for security_id, bars in self._bars.items():
            for bar in bars:
                if bar.date in wanted:
                    result[bar.date].append({
                        "security_id": security_id, "date": bar.date,
                        "close": bar.close, "high": bar.high,
                        "amount": bar.amount,
                    })
        return result

    def load_bars(self, security_ids, start, end, *, adjust="raw"):
        selected = {value for value in security_ids}
        result = {sid: [bar for bar in bars if start <= bar.date <= end]
                  for sid, bars in self._bars.items() if sid in selected}
        all_dates = [bar.date for values in result.values() for bar in values]
        return result, {"collection": "fake", "adjust": adjust,
                        "requested": len(selected), "with_bars": len(result),
                        "bar_count": len(all_dates),
                        "first_date": min(all_dates) if all_dates else None,
                        "last_date": max(all_dates) if all_dates else None}


class ScannerTests(unittest.TestCase):
    def test_scan_ranks_board_and_emits_leader_event(self):
        params = DragonParameters(min_amount_ma20=0.0)
        scanner = DragonScanner(FakeSource(), None, params)
        result = scanner.scan(ScanRequest(scope="all", as_of=_dates()[-1]))
        self.assertEqual(result["status"], "completed")
        self.assertTrue(result["boards"]["pit"])
        self.assertEqual(result["boards"]["selected"][0]["board_id"], "b1")
        self.assertTrue(result["candidates"])
        self.assertEqual(result["candidates"][0]["security_id"], "SH:600000")
        self.assertIn("leader_first", {event["event_type"] for event in result["events"]})

    def test_specified_scope_filters_universe(self):
        params = DragonParameters(min_amount_ma20=0.0)
        scanner = DragonScanner(FakeSource(), None, params)
        result = scanner.scan(ScanRequest(scope="specified",
                                          securities=("SH:600000",),
                                          as_of=_dates()[-1]))
        self.assertEqual(result["coverage"]["universe"], 1)
        self.assertTrue(all(item["security_id"] == "SH:600000"
                            for item in result["candidates"]))

    def test_liquidity_filter_marks_filtered(self):
        params = DragonParameters(min_amount_ma20=1e12)
        scanner = DragonScanner(FakeSource(), None, params)
        result = scanner.scan(ScanRequest(scope="all", as_of=_dates()[-1]))
        self.assertEqual(result["candidates"], [])
        self.assertTrue(result["filtered"])
        self.assertEqual(result["filtered"][0]["reason"], "20日均成交额低于门槛")
        self.assertIn("没有候选", "；".join(result["diagnostics"]))

    def test_missing_specified_security_marks_partial(self):
        params = DragonParameters(min_amount_ma20=0.0)
        scanner = DragonScanner(FakeSource(), None, params)
        result = scanner.scan(ScanRequest(
            scope="specified", securities=("SH:600000", "SH:999999"),
            as_of=_dates()[-1]))
        self.assertEqual(result["status"], "partial")
        self.assertIn("SH:999999", result["coverage"]["missing"])
        self.assertTrue(any("指定证券不在股票池" in item
                            for item in result["diagnostics"]))

    def test_same_security_in_two_boards_keeps_both_candidates_and_events(self):
        source = FakeSource()
        source.boards.boards["b2"]["members"].add("SH:600000")
        scanner = DragonScanner(source, None, DragonParameters(
            min_amount_ma20=0.0, board_kinds=("concept", "industry")))
        result = scanner.scan(ScanRequest(scope="all", as_of=_dates()[-1]))
        rows = [item for item in result["candidates"] if item["security_id"] == "SH:600000"]
        self.assertEqual({item["board_id"] for item in rows}, {"b1", "b2"})
        events = [item for item in result["events"] if item["security_id"] == "SH:600000"]
        self.assertEqual(len(events), 2)
        self.assertEqual(len({item["event_id"] for item in events}), 2)

    def test_default_excludes_industry_boards(self):
        source = FakeSource()
        source.boards.boards["b2"]["members"].add("SH:600000")
        scanner = DragonScanner(source, None, DragonParameters(min_amount_ma20=0.0))
        result = scanner.scan(ScanRequest(scope="all", as_of=_dates()[-1]))
        boards = {item["board_id"] for item in result["candidates"]}
        self.assertNotIn("b2", boards, "行业板块不得参与题材选股")


class RoleAndGateTests(unittest.TestCase):
    def test_roles_follow_score_order_within_board(self):
        from QUANTAXIS.QAStrategy.dragon.scan import _assign_roles

        rows = [
            {"security_id": "SH:600001", "board_id": "b1", "evidence": {"D1_limit_up": 1}},
            {"security_id": "SH:600002", "board_id": "b1", "evidence": {"D1_limit_up": 1}},
            {"security_id": "SH:600003", "board_id": "b1", "evidence": {"D1_limit_up": 1}},
            {"security_id": "SH:600004", "board_id": "b1", "evidence": {"D1_limit_up": 0}},
            {"security_id": "SH:600005", "board_id": "b2", "evidence": {"D1_limit_up": 1}},
        ]
        _assign_roles(rows)
        self.assertEqual([row["role"] for row in rows],
                         ["龙一", "龙二", "涨停跟风", "跟风", "龙一"])

    def test_defense_regime_only_allows_leaders_with_reduced_position(self):
        from QUANTAXIS.QAStrategy.dragon.scan import DragonScanner

        scanner = DragonScanner(None, None, DragonParameters())
        params = DragonParameters()
        # 防守：龙一/龙二可交易，但仓位折算 30%
        for role in ("龙一", "龙二"):
            ok, reason, scale = scanner._tradability(
                {"stage": "candidate", "role": role, "metrics": {}},
                regime_state="defense", params=params)
            self.assertTrue(ok)
            self.assertIsNone(reason)
            self.assertAlmostEqual(scale, 0.30)
        # 防守：跟风不可交易
        ok, reason, scale = scanner._tradability(
            {"stage": "candidate", "role": "跟风", "metrics": {}},
            regime_state="defense", params=params)
        self.assertFalse(ok)
        self.assertIn("龙一", reason)
        self.assertEqual(scale, 0.0)
        # 进攻：可交易且不折算
        ok, reason, scale = scanner._tradability(
            {"stage": "leader", "role": "龙一", "metrics": {}},
            regime_state="offense", params=params)
        self.assertTrue(ok)
        self.assertIsNone(reason)
        self.assertEqual(scale, 1.0)

    def test_regime_gate_can_be_disabled(self):
        from QUANTAXIS.QAStrategy.dragon.scan import DragonScanner

        scanner = DragonScanner(None, None, DragonParameters(regime_gate=False))
        ok, _, scale = scanner._tradability({"stage": "leader", "role": "跟风", "metrics": {}},
                                            regime_state="defense",
                                            params=DragonParameters(regime_gate=False))
        self.assertTrue(ok)
        self.assertEqual(scale, 1.0)

    def test_top_risk_stage_is_not_tradable(self):
        from QUANTAXIS.QAStrategy.dragon.scan import DragonScanner

        scanner = DragonScanner(None, None, DragonParameters())
        ok, reason, scale = scanner._tradability({"stage": "top_risk", "metrics": {}},
                                                 regime_state="offense",
                                                 params=DragonParameters())
        self.assertFalse(ok)
        self.assertIn("顶部", reason)

    def test_first_limit_gate_is_optional(self):
        from QUANTAXIS.QAStrategy.dragon.scan import DragonScanner

        scanner = DragonScanner(None, None, DragonParameters())
        item = {"stage": "candidate", "metrics": {"first_limit_rank": 3}}
        self.assertTrue(scanner._tradability(item, regime_state="offense",
                                             params=DragonParameters())[0])
        strict = DragonParameters(require_first_limit=True)
        ok, reason, scale = scanner._tradability(item, regime_state="offense", params=strict)
        self.assertFalse(ok)
        self.assertIn("率先", reason)


if __name__ == "__main__":
    unittest.main()
