"""Explicit, validated wake-up of the calendar source before a Mongo write.

This module migrates the source project's calendar-refresh pattern
(`akshare.tool_trade_date_hist_sina()` + local trading-day table) into VPA.
It performs no I/O by itself; the CLI and `QASU/trading_calendar.py`
own the explicit Mongo write. The JSON calendar format has been removed.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from typing import Iterable
from zoneinfo import ZoneInfo


# Official SSE/SZSE notices. The 2020 Spring Festival interval uses the later
# 2020-01-27 extension notice, not the original 2020-01-24..01-30 arrangement.
OFFICIAL_SNAPSHOTS: dict[int, dict[str, object]] = {
    2020: {
        "source_url": "http://www.sse.com.cn/disclosure/announcement/general/c/c_20200127_4991582.shtml",
        "corroboration_url": "http://www.sse.com.cn/disclosure/announcement/general/c/c_20191220_4969627.shtml",
        "source_title": "关于调整2020年春节休市相关安排的公告",
        "publication_date": "2020-01-27",
        "intervals": [
            ("2020-01-01", "2020-01-01"),
            ("2020-01-24", "2020-02-02"),
            ("2020-04-04", "2020-04-06"),
            ("2020-05-01", "2020-05-05"),
            ("2020-06-25", "2020-06-27"),
            ("2020-10-01", "2020-10-08"),
        ],
        "source_excerpt": "延长2020年春节休市至2月2日（星期日），2月3日（星期一）正常开市。全年其余休市按2020年全年休市安排通知执行。",
    },
    2021: {
        "source_url": "http://www.sse.com.cn/disclosure/announcement/general/c/c_20201224_5286949.shtml",
        "corroboration_url": "https://www.sse.com.cn/disclosure/dealinstruc/closed/",
        "source_title": "关于上海证券交易所2021年全年休市安排的通知",
        "publication_date": "2020-12-24",
        "intervals": [
            ("2021-01-01", "2021-01-03"),
            ("2021-02-11", "2021-02-17"),
            ("2021-04-03", "2021-04-05"),
            ("2021-05-01", "2021-05-05"),
            ("2021-06-12", "2021-06-14"),
            ("2021-09-19", "2021-09-21"),
            ("2021-10-01", "2021-10-07"),
        ],
        "source_excerpt": "元旦1月1日至1月3日休市；春节2月11日至2月17日休市；清明4月3日至4月5日休市；劳动节5月1日至5月5日休市；端午6月12日至6月14日休市；中秋9月19日至9月21日休市；国庆10月1日至10月7日休市。",
    },
    2022: {
        "source_url": "http://www.sse.com.cn/disclosure/announcement/general/c/c_20211220_5662606.shtml",
        "corroboration_url": "https://www.sse.com.cn/disclosure/dealinstruc/closed/",
        "source_title": "关于上海证券交易所2022年全年休市安排的通知",
        "publication_date": "2021-12-20",
        "intervals": [
            ("2022-01-01", "2022-01-03"),
            ("2022-01-31", "2022-02-06"),
            ("2022-04-03", "2022-04-05"),
            ("2022-04-30", "2022-05-04"),
            ("2022-06-03", "2022-06-05"),
            ("2022-09-10", "2022-09-12"),
            ("2022-10-01", "2022-10-07"),
        ],
        "source_excerpt": "元旦1月1日至1月3日休市；春节1月31日至2月6日休市；清明4月3日至4月5日休市；劳动节4月30日至5月4日休市；端午6月3日至6月5日休市；中秋9月10日至9月12日休市；国庆10月1日至10月7日休市。",
    },
    2023: {
        "source_url": "https://www.sse.com.cn/disclosure/announcement/general/c/c_20221227_5714458.shtml",
        "corroboration_url": "https://www.sse.com.cn/disclosure/dealinstruc/closed/",
        "source_title": "关于上海证券交易所2023年全年休市安排的通知",
        "publication_date": "2022-12-27",
        "intervals": [
            ("2023-01-01", "2023-01-02"),
            ("2023-01-21", "2023-01-27"),
            ("2023-04-05", "2023-04-05"),
            ("2023-04-29", "2023-05-03"),
            ("2023-06-22", "2023-06-24"),
            ("2023-09-29", "2023-10-06"),
        ],
        "source_excerpt": "元旦1月1日至1月2日休市；春节1月21日至1月27日休市；清明4月5日休市；劳动节4月29日至5月3日休市；端午6月22日至6月24日休市；中秋、国庆9月29日至10月6日休市。",
    },
    2024: {
        "source_url": "https://www.sse.com.cn/disclosure/announcement/general/c/c_20231226_5733939.shtml",
        "corroboration_url": "https://www.sse.com.cn/disclosure/dealinstruc/closed/",
        "source_title": "关于上海证券交易所2024年部分节假日休市安排的通知",
        "publication_date": "2023-12-26",
        "intervals": [
            ("2024-01-01", "2024-01-01"),
            ("2024-02-09", "2024-02-17"),
            ("2024-04-04", "2024-04-06"),
            ("2024-05-01", "2024-05-05"),
            ("2024-06-10", "2024-06-10"),
            ("2024-09-15", "2024-09-17"),
            ("2024-10-01", "2024-10-07"),
        ],
        "source_excerpt": "元旦1月1日休市；春节2月9日至2月17日休市；清明4月4日至4月6日休市；劳动节5月1日至5月5日休市；端午6月10日休市；中秋9月15日至9月17日休市；国庆10月1日至10月7日休市。",
    },
    2025: {
        "source_url": "https://www.sse.com.cn/disclosure/announcement/general/c/c_20241223_10767108.shtml",
        "corroboration_url": "https://www.sse.com.cn/disclosure/dealinstruc/closed/",
        "source_title": "关于上海证券交易所2025年部分节假日休市安排的通知",
        "publication_date": "2024-12-23",
        "intervals": [
            ("2025-01-01", "2025-01-01"),
            ("2025-01-28", "2025-02-04"),
            ("2025-04-04", "2025-04-06"),
            ("2025-05-01", "2025-05-05"),
            ("2025-05-31", "2025-06-02"),
            ("2025-10-01", "2025-10-08"),
        ],
        "source_excerpt": "元旦1月1日休市；春节1月28日至2月4日休市；清明4月4日至4月6日休市；劳动节5月1日至5月5日休市；端午5月31日至6月2日休市；国庆、中秋10月1日至10月8日休市。",
    },
    2026: {
        "source_url": "https://investor.szse.cn/disclosure/notice/general/t20251222_618087.html",
        "corroboration_url": "https://www.sse.com.cn/disclosure/dealinstruc/closed/",
        "source_title": "关于2026年部分节假日休市安排的通知",
        "publication_date": "2025-12-22",
        "intervals": [
            ("2026-01-01", "2026-01-03"),
            ("2026-02-15", "2026-02-23"),
            ("2026-04-04", "2026-04-06"),
            ("2026-05-01", "2026-05-05"),
            ("2026-06-19", "2026-06-21"),
            ("2026-09-25", "2026-09-27"),
            ("2026-10-01", "2026-10-07"),
        ],
        "source_excerpt": "元旦1月1日至1月3日休市；春节2月15日至2月23日休市；清明4月4日至4月6日休市；劳动节5月1日至5月5日休市；端午6月19日至6月21日休市；中秋9月25日至9月27日休市；国庆10月1日至10月7日休市。",
    },
}


def expected_sessions(year: int, intervals: Iterable[tuple[str, str]]) -> list[str]:
    closed = [(date.fromisoformat(start), date.fromisoformat(end)) for start, end in intervals]
    sessions = []
    cursor = date(year, 1, 1)
    limit = date(year, 12, 31)
    while cursor <= limit:
        if cursor.weekday() < 5 and not any(start <= cursor <= end for start, end in closed):
            sessions.append(cursor.isoformat())
        cursor += timedelta(days=1)
    return sessions


def read_sqlite_trade_dates(path: str | Path) -> list[str]:
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"trading-day SQLite not found: {path}")
    connection = sqlite3.connect(str(path))
    try:
        rows = connection.execute("SELECT date FROM trading_days ORDER BY date").fetchall()
    finally:
        connection.close()
    return [str(row[0])[:10] for row in rows]


def fetch_akshare_trade_dates() -> list[str]:
    """Migrated source-project interface; called only by the explicit refresher."""
    try:
        import akshare as ak
    except ImportError as exc:
        raise RuntimeError("akshare is not installed; pass --source-db or install akshare explicitly") from exc
    frame = ak.tool_trade_date_hist_sina()
    return sorted(str(value)[:10] for value in frame["trade_date"].tolist())


def validate_year(year: int, trade_dates: Iterable[str],
                  intervals: Iterable[tuple[str, str]] | None) -> dict[str, object]:
    actual = sorted({str(value)[:10] for value in trade_dates if str(value).startswith(f"{year}-")})
    if intervals is None:
        return {
            "method": "akshare_only_no_official_interval_installed",
            "matched": True, "expected_sessions": len(actual), "source_sessions": len(actual),
            "missing_in_source": [], "extra_in_source": [],
        }
    expected = expected_sessions(year, intervals)
    missing = sorted(set(expected) - set(actual))
    extra = sorted(set(actual) - set(expected))
    return {
        "method": "official_closures_vs_migrated_trade_dates",
        "matched": not missing and not extra,
        "expected_sessions": len(expected), "source_sessions": len(actual),
        "missing_in_source": missing, "extra_in_source": extra,
    }


def build_snapshot(year: int, trade_dates: Iterable[str], *,
                   source_kind: str, retrieved_at: datetime) -> dict[str, object]:
    dates = sorted({str(value)[:10] for value in trade_dates if str(value).startswith(f"{year}-")})
    if not dates:
        raise ValueError(f"no migrated trade dates for {year}")
    official = OFFICIAL_SNAPSHOTS.get(year)
    intervals = official["intervals"] if official else None
    validation = validate_year(year, dates, intervals)
    if official and not validation["matched"]:
        raise ValueError(f"{year} calendar mismatch, refusing to write: {validation}")
    if official:
        publication = date.fromisoformat(str(official["publication_date"]))
        available_at = datetime.combine(publication, datetime.min.time(), ZoneInfo("Asia/Shanghai")).replace(
            hour=23, minute=59, second=59)
        metadata = {
            "source_url": official["source_url"],
            "corroboration_url": official["corroboration_url"],
            "source_title": official["source_title"],
            "publication_date": official["publication_date"],
            "source_excerpt": official["source_excerpt"],
            "closed_intervals": [list(item) for item in official["intervals"]],
        }
    else:
        available_at = retrieved_at.astimezone(ZoneInfo("Asia/Shanghai"))
        metadata = {
            "source_url": "akshare.tool_trade_date_hist_sina",
            "corroboration_url": "https://akshare.akfamily.xyz/data/tool/tool.html",
            "source_title": "AKShare 交易日历",
            "publication_date": available_at.date().isoformat(),
            "source_excerpt": "AKShare tool_trade_date_hist_sina 全部交易日",
            "closed_intervals": [],
        }
    fingerprint_payload = {
        "year": year, "dates": dates, "source_kind": source_kind,
        "source_url": metadata["source_url"], "validation": validation,
    }
    content_hash = sha256(json.dumps(fingerprint_payload, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()
    return {
        "version": f"sse_szse_{year}_closures_v1",
        "year": year,
        "markets": ["SH", "SZ"],
        "min_date": dates[0],
        "max_date": dates[-1],
        "count": len(dates),
        "availability_precision": "publication_day_end_conservative",
        "available_at": available_at.isoformat(),
        "source_kind": source_kind,
        "retrieved_at": retrieved_at.astimezone(ZoneInfo("Asia/Shanghai")).isoformat(),
        "validation": dict(validation, source_kind=source_kind),
        "content_hash": content_hash,
        **metadata,
    }
