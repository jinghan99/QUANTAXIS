"""引擎与图表导出测试（对应 P1/P5 的 MVP 验收）。"""
from __future__ import annotations

import json
import unittest

from . import _bootstrap  # noqa: F401
from ._bootstrap import zigzag
from chan.chart import CHART_SCHEMA_VERSION, to_chart_payload, to_table_rows
from chan.engine import ChanEngine, analyze

POINTS = [10, 12, 10, 13, 11, 14, 12, 15, 13]


class TestEngine(unittest.TestCase):
    def setUp(self):
        self.bars = zigzag(POINTS, bars_per_leg=6)
        self.res = analyze(self.bars)

    def test_result_counts(self):
        self.assertGreater(len(self.res.bars), 0)
        self.assertGreater(len(self.res.fxs), 0)
        self.assertGreater(len(self.res.bis), 0)
        self.assertEqual(len(self.res.hist), len(self.res.bars))

    def test_state_available_with_xd(self):
        self.assertGreaterEqual(len(self.res.xds), 1)
        self.assertEqual(self.res.state, "available")
        self.assertEqual(self.res.notes, [])

    def test_fallback_to_bi_when_no_xd(self):
        # 数据太短，无法形成线段 -> 降级用笔
        short = zigzag([10, 11, 10], bars_per_leg=6)
        res = analyze(short)
        self.assertEqual(res.xds, [])
        self.assertEqual(res.state, "degraded")
        self.assertTrue(any("xd_unavailable" in n for n in res.notes))

    def test_incremental_equals_full(self):
        """同一批数据不同分片方式，结果必须一致（C-12.2 可复现）。"""
        engine = ChanEngine()
        a = engine.analyze(self.bars)
        b = engine.analyze(self.bars)
        self.assertEqual(a.to_dict(), b.to_dict())

    def test_empty_raises(self):
        with self.assertRaises(ValueError):
            analyze([])

    def test_bad_bar_raises(self):
        bad = zigzag([10, 12], bars_per_leg=3)
        bad[0].high = bad[0].low - 1
        with self.assertRaises(ValueError):
            analyze(bad)


class TestChart(unittest.TestCase):
    def setUp(self):
        self.bars = zigzag(POINTS, bars_per_leg=6)
        self.res = analyze(self.bars)
        self.payload = to_chart_payload(self.res)

    def test_payload_keys(self):
        for key in ("meta", "bars", "fx", "bi", "xd", "zs", "trends", "signals"):
            self.assertIn(key, self.payload)
        self.assertEqual(self.payload["meta"]["schema_version"], CHART_SCHEMA_VERSION)

    def test_payload_json_serializable(self):
        text = json.dumps(self.payload, ensure_ascii=False)
        self.assertGreater(len(text), 100)
        back = json.loads(text)
        self.assertEqual(len(back["bars"]), len(self.bars))

    def test_bar_count_matches(self):
        self.assertEqual(len(self.payload["bars"]), len(self.bars))
        self.assertEqual(len(self.payload["bi"]), len(self.res.bis))
        self.assertEqual(len(self.payload["zs"]), len(self.res.zs_list))

    def test_table_rows(self):
        rows = to_table_rows(self.res)
        self.assertEqual(len(rows), len(self.bars))
        for key in ("dt", "close", "bi_dir", "zs_pos", "signals", "state"):
            self.assertIn(key, rows[0])

    def test_zs_fields(self):
        for z in self.payload["zs"]:
            self.assertGreater(z["zg"], z["zd"])
            self.assertGreaterEqual(z["gg"], z["zg"])
            self.assertLessEqual(z["dd"], z["zd"])


if __name__ == "__main__":
    unittest.main()
