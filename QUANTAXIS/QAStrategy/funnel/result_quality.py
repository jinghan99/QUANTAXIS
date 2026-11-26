"""Pure quality checks for a saved funnel scan payload.

These checks validate contract shape and numeric safety, not investment merit
or real-market coverage. They are used before writing scan evidence and in
unit tests.
"""
from __future__ import annotations

from datetime import date, datetime
import math
from typing import Any

SIGNALS = {'buy', 'watch', 'skip'}
STATUSES = {'completed', 'partial', 'unavailable', 'unsupported', 'failed', 'cancelled'}
REQUIRED_SIGNAL_SCORES = {'total', 'macro', 'sector', 'fundamental', 'technical',
                          'probability', 'potential', 'final_rank'}


def _parse_date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _parse_datetime(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _finite_number(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(float(value)))


def validate_scan_payload(payload: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    as_of = _parse_date(payload.get('as_of_date'))
    decision = _parse_datetime(payload.get('decision_time'))
    if as_of is None:
        errors.append('as_of_date invalid')
    if decision is None or decision.tzinfo is None:
        errors.append('decision_time requires timezone')
    if payload.get('production_eligible') is not False:
        errors.append('production_eligible must be false for research scans')
    result = payload.get('result')
    if not isinstance(result, dict):
        return errors + ['result missing']
    status = result.get('status')
    if status not in STATUSES:
        errors.append(f'result.status invalid: {status!r}')
    candidates = result.get('candidates')
    if not isinstance(candidates, list):
        return errors + ['result.candidates missing']
    seen = set()
    for index, candidate in enumerate(candidates):
        prefix = f'candidate[{index}]'
        if not isinstance(candidate, dict):
            errors.append(prefix + ' not object')
            continue
        security_id = candidate.get('security_id')
        signal = candidate.get('signal')
        if not security_id:
            errors.append(prefix + ': security_id missing')
        elif security_id in seen:
            errors.append(prefix + f': duplicate security_id {security_id}')
        else:
            seen.add(security_id)
        if signal not in SIGNALS:
            errors.append(prefix + f': signal invalid {signal!r}')
        scores = candidate.get('scores') or {}
        if not isinstance(scores, dict):
            errors.append(prefix + ': scores not object')
            continue
        for key, value in scores.items():
            if value is None:
                continue
            if not _finite_number(value):
                errors.append(prefix + f': score {key} nonfinite/nonnumeric')
            elif not 0.0 <= float(value) <= 100.0:
                errors.append(prefix + f': score {key} out of range: {value}')
        if signal in ('buy', 'watch'):
            missing = REQUIRED_SIGNAL_SCORES - set(scores)
            if missing:
                errors.append(prefix + ': missing scores ' + ','.join(sorted(missing)))
        details = candidate.get('details') or {}
        evidence = details.get('evidence') if isinstance(details, dict) else None
        if isinstance(evidence, dict):
            for label, item in evidence.items():
                if not isinstance(item, dict):
                    continue
                observed = _parse_date(item.get('observed_date'))
                available = _parse_datetime(item.get('available_at'))
                if as_of is not None and observed is not None and observed > as_of:
                    errors.append(prefix + f': evidence {label} observed after as_of')
                if decision is not None and available is not None and available > decision:
                    errors.append(prefix + f': evidence {label} available after decision')
    return errors
