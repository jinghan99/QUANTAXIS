"""Live MongoDB four-layer input composition for the funnel research UI.

The reader owns market/board/benchmark/financial reads; this module owns the
strategy-side composition only. It never connects to PostgreSQL and never
falls back to a frozen snapshot, cache or member aggregate when live inputs are
missing.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal
import logging
from typing import Any, Callable
from zoneinfo import ZoneInfo

from QUANTAXIS.QAFetch.funnel.board_flow_snapshot import BoardFlowSnapshotReader
from QUANTAXIS.QAFetch.funnel.mongo_source import MongoFunnelReader

from .model import FrozenXgbModel
from .source_pg_adapter import SourcePgFunnelInputs

SHANGHAI = ZoneInfo('Asia/Shanghai')
LOGGER = logging.getLogger(__name__)


class MongoLiveFunnelInputs:
    """UI-facing inputs with the same lifecycle as ``MongoSnapshotInputs``."""

    def __init__(
        self,
        database: Any,
        *,
        model_source: Any,
        feature_builder: Any = None,
        board_flow_source: str = 'sina',
        universe_limit: int = 6000,
    ):
        if database.name != 'quantaxis':
            raise ValueError('funnel data must use configured quantaxis database')
        self.database = database
        self.model_source = model_source
        if feature_builder is None:
            from QUANTAXIS.QAIndicator.features import feature_frame
            feature_builder = feature_frame
        self.feature_builder = feature_builder
        self.board_flow_source = board_flow_source
        self.universe_limit = int(universe_limit)

    # ------------------------------------------------------------------ UI
    def _latest_trade_date(self, today: date) -> str:
        """Latest exchange trading day at or before ``today``.

        Uses the project calendar when available and falls back to the latest
        weekday without claiming holiday accuracy.
        """
        try:
            row = self.database.trading_calendar_days.find_one(
                {'environment': 'dev', 'market': 'SH',
                 'date': {'$lte': today.isoformat()}},
                {'_id': 0, 'date': 1}, sort=[('date', -1)], max_time_ms=15000)
            if row and row.get('date'):
                return str(row['date'])
        except Exception:
            LOGGER.warning('trading calendar lookup failed; using weekday fallback', exc_info=True)
        day = today
        while day.weekday() >= 5:
            day -= timedelta(days=1)
        return day.isoformat()

    def defaults(self) -> dict[str, Any]:
        row = self.database.funnel_bar_snapshots.find_one(
            {'status': {'$in': ['completed', 'partial']},
             'security_count': {'$gte': 50}},
            {'_id': 1, 'as_of_date': 1, 'security_count': 1, 'status': 1},
            sort=[('as_of_date', -1), ('created_at', -1)], max_time_ms=15000)
        today = datetime.now(SHANGHAI).date()
        latest_trade_date = self._latest_trade_date(today)
        if row is None:
            return {
                'as_of_date': None,
                'target_date': str(today + timedelta(days=1)),
                'latest_trade_date': latest_trade_date,
                'date_semantics': 'No complete funnel_bar_snapshots row is available; collect bars first.',
            }
        as_of = date.fromisoformat(str(row['as_of_date']))
        return {
            'as_of_date': as_of.isoformat(),
            'target_date': str(as_of + timedelta(days=1)),
            'latest_trade_date': latest_trade_date,
            'date_semantics': (
                f"funnel_bar_snapshots {row['_id']} status={row.get('status')} "
                f"securities={row.get('security_count')}; "
                f"latest_trade_date={latest_trade_date} from project calendar when available"),
        }

    def preflight(self, as_of_date: str) -> dict[str, Any]:
        day = self._date(as_of_date)
        reader = self._reader()
        report = dict(reader.preflight(day))
        model = self.model_source.describe()
        components = list(report.get('components', [])) + [model]
        missing = list(report.get('blocking_reasons', []))
        if model.get('status') != 'available':
            missing.append('xgb_model_runtime: ' + str(model.get('reason', 'unavailable')))
        report.update({
            'status': 'ready' if not missing else 'unavailable',
            'ready': not missing,
            'as_of_date': day.isoformat(),
            'source': 'MongoDB quantaxis live four-layer inputs',
            'data_source': 'configured MongoDB quantaxis; no source PostgreSQL, cache or proxy fallback',
            'components': components,
            'blocking_reasons': missing,
            'universe_limit': self.universe_limit,
            'board_flow_source': self.board_flow_source,
        })
        return report

    def training_window(self, as_of_date: str, *, horizon: int = 10) -> dict[str, Any]:
        """Recommend a data-feasible time split without training a model."""
        day = self._date(as_of_date)
        if not 1 <= int(horizon) <= 60:
            raise ValueError('horizon must be 1..60')
        horizon = int(horizon)
        reader = self._reader()
        dates = reader.snapshot_dates(day)
        available = len(dates)
        if available == 0:
            raise ValueError(f'no funnel QFQ dates at or before {day.isoformat()}')
        gap_days = max(10, horizon)
        valid_days = 30
        test_days = 30
        max_train_days = available - valid_days - test_days - 2 * gap_days - horizon
        feasible = max_train_days >= 60
        if max_train_days >= 180:
            train_days = 180
            reason = ('默认训练 180 个交易日；验证/测试各 30 天，间隔 10 天，'
                      '标签 10 天，数据长度满足')
        elif max_train_days >= 60:
            train_days = max_train_days
            reason = f'可用交易日 {available}，训练窗口收缩到 {max_train_days} 天'
        else:
            train_days = 60
            reason = (f'可用交易日仅 {available}，不足最小窗口 '
                      f'(60+30+30+{2 * gap_days}+{horizon}='
                      f'{60 + 30 + 30 + 2 * gap_days + horizon})')
        return {
            'as_of': day.isoformat(),
            'available_dates': available,
            'first_date': dates[0],
            'last_date': dates[-1],
            'recommended': {
                'train_days': int(train_days), 'valid_days': valid_days,
                'test_days': test_days, 'gap_days': gap_days, 'horizon': horizon,
            },
            'max_train_days': int(max_train_days),
            'feasible': feasible,
            'reason': reason,
            'constraints': {
                'min_train_days': 60, 'default_train_days': 180,
                'valid_days': valid_days, 'test_days': test_days,
                'gap_days': gap_days, 'horizon': horizon,
                'formula': 'train + valid + test + 2*gap + horizon <= available_dates',
            },
        }

    def load(self, request: dict[str, Any], run_id: str, parameters: Any, *,
             cancelled: Callable[[], bool] | None = None,
             progress: Callable[[int, int], None] | None = None):
        as_of = self._date(str(request.get('as_of_date') or ''))
        budget_text = request.get('budget_yuan')
        budget = Decimal(str(budget_text))
        if not budget.is_finite() or budget <= 0:
            raise ValueError('positive budget_yuan required')
        decision = datetime.combine(as_of, time(23, 59), SHANGHAI)
        model = FrozenXgbModel(self.model_source, self.feature_builder)
        reader = self._reader()
        adapter = SourcePgFunnelInputs(
            reader,
            parameters=parameters,
            model=model,
            feature_builder=self.feature_builder,
            as_of_date=as_of,
            decision_time=decision,
            universe_limit=self.universe_limit,
            name_map=self._name_map(),
            board_flow_mode='snapshot',
            board_flow_reader=BoardFlowSnapshotReader(
                self.database, source=self.board_flow_source),
            require_after_close=True,
        )
        return adapter.load(run_id, budget, cancelled=cancelled, progress=progress)

    def read_model_window(self, security_id: str, as_of_date: str):
        raise NotImplementedError(
            'Use the live four-layer load for the funnel UI; single-window reads are '
            'available through MongoFunnelReader.bars.')

    # -------------------------------------------------------------- helpers
    @staticmethod
    def _date(value: str) -> date:
        day = date.fromisoformat(value)
        if day.isoformat() != value:
            raise ValueError('as_of_date requires YYYY-MM-DD')
        return day

    def _reader(self) -> MongoFunnelReader:
        return MongoFunnelReader(self.database,
                                 board_flow_source=self.board_flow_source)

    def _name_map(self) -> dict[str, str]:
        return {
            str(row['code']): str(row.get('name') or '')
            for row in self.database.stock_list.find(
                {'market': {'$exists': True}, 'code': {'$exists': True}},
                {'_id': 0, 'code': 1, 'name': 1}, max_time_ms=15000)
            if row.get('code')
        }
