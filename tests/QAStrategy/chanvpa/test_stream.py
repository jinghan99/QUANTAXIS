"""流式确认簿测试。"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
import unittest

from . import _bootstrap  # noqa: F401
from QUANTAXIS.QAIndicator.chan.bars import RawBar
from QUANTAXIS.QAStrategy.chanvpa.stream import collect_ever_confirmed, merge_ever_confirmed


def bars(count: int = 80):
    start = date(2024, 1, 1)
    out = []
    price = 10.0
    for index in range(count):
        price = 10.0 + (index % 12) * 0.1
        out.append(RawBar(
            symbol="SH600000", dt=datetime.combine(start + timedelta(days=index), time.min),
            open=price - 0.05, high=price + 0.1, low=price - 0.1, close=price,
            vol=1000.0, amount=1000.0 * price, freq="D", idx=index,
        ))
    return out


class StreamTests(unittest.TestCase):
    def test_collect_returns_unique_confirmed_signals(self):
        series = bars()
        signals = collect_ever_confirmed(series, as_of=series[-1].dt.date())
        self.assertIsInstance(signals, list)
        uids = [signal.uid for signal in signals]
        self.assertEqual(len(uids), len(set(uids)))
        for signal in signals:
            self.assertIsNotNone(signal.dt_confirm)
            self.assertLessEqual(signal.dt_confirm.date(), series[-1].dt.date())

    def test_merge_adds_only_new_uids(self):
        existing = SimpleNamespace(uid="a", dt=datetime(2024, 1, 2), dt_confirm=datetime(2024, 1, 2),
                                   type="B2")
        duplicate = SimpleNamespace(uid="a", dt=datetime(2024, 1, 2), dt_confirm=datetime(2024, 1, 2),
                                    type="B2")
        new = SimpleNamespace(uid="b", dt=datetime(2024, 1, 3), dt_confirm=datetime(2024, 1, 3),
                              type="B2")
        result = SimpleNamespace(signals=[existing])
        added = merge_ever_confirmed(result, [duplicate, new])
        self.assertEqual(added, 1)
        self.assertEqual([signal.uid for signal in result.signals], ["a", "b"])


if __name__ == "__main__":
    unittest.main()
