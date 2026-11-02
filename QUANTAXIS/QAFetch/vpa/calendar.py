"""Read explicitly versioned exchange calendars, never infer from stock bars."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from hashlib import sha256
import json
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo


class CalendarUnavailable(ValueError):
    status = "unsupported"


def calendar_window(market: str, start: date, end: date) -> dict[str, Any]:
    if market not in ("SH", "SZ"):
        raise CalendarUnavailable("an evidenced calendar for this market is not installed")
    sessions: list[date] = []
    sources = []
    available = []
    for year in range(start.year, end.year + 1):
        path = Path(__file__).with_name("resources") / f"calendar_{year}.json"
        if not path.is_file():
            raise CalendarUnavailable(f"official calendar snapshot missing for {year}")
        raw = path.read_bytes()
        source = json.loads(raw.decode("utf-8"))
        if source["year"] != year or market not in source["markets"]:
            raise CalendarUnavailable("calendar snapshot identity mismatch")
        intervals = [(date.fromisoformat(a), date.fromisoformat(b)) for a, b in source["closed_intervals"]]
        cursor = max(start, date(year, 1, 1))
        limit = min(end, date(year, 12, 31))
        while cursor <= limit:
            if cursor.weekday() < 5 and not any(a <= cursor <= b for a, b in intervals):
                sessions.append(cursor)
            cursor += timedelta(days=1)
        sources.append(dict(source, content_hash=sha256(raw).hexdigest()))
        available.append(datetime.combine(date.fromisoformat(source["publication_date"]),
                                          time(23, 59, 59), ZoneInfo("Asia/Shanghai")))
    fingerprint = sha256("".join(s["content_hash"] for s in sources).encode()).hexdigest()
    return {"sessions": tuple(sessions), "sources": sources, "data_version": fingerprint,
            "available_at": max(available)}
