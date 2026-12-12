"""Dragon scan orchestration: regime → boards → candidates → events.

The scanner reads market data, computes pure indicators, and persists only the
three ``dragon_scan_*`` collections. It never places orders or creates accounts.
"""
from __future__ import annotations

import hashlib
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Optional

from QUANTAXIS.QAFetch.dragon.inputs import FirstDateQueryError
from QUANTAXIS.QAIndicator.dragon.leaders import analyze_board, score_candidates
from QUANTAXIS.QAIndicator.dragon.limits import limit_prices, limit_ratio
from QUANTAXIS.QAIndicator.dragon.regime import compute_regime
from QUANTAXIS.QAIndicator.dragon.series import median, percentile_rank
from QUANTAXIS.QAIndicator.dragon.tops import top_signals
from QUANTAXIS.QAIndicator.dragon.waves import second_wave
from .contracts import DragonUnavailable, ScanRequest
from .parameters import DragonParameters

__all__ = ["DragonScanner"]

Progress = Optional[Callable[[dict[str, Any]], None]]


def _event_id(*parts: Any) -> str:
    payload = "|".join(str(part) for part in parts)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]


class DragonScanner:
    def __init__(self, source: Any, repository: Any, parameters: DragonParameters):
        self.source = source
        self.repository = repository
        self.parameters = parameters

    # ------------------------------------------------------------------ helpers
    def _cross_section(self, dates: list[str], names: dict[str, str]) -> tuple[dict, dict]:
        rows_by_date = self.source.load_cross_section(dates)
        ordered = sorted(date for date in dates if rows_by_date.get(date))
        if len(ordered) < 2:
            raise DragonUnavailable("可用交易日不足 2 天，无法计算横截面因子")
        latest_by_sid: dict[str, dict[str, Any]] = {}
        consecutive: dict[str, int] = {}
        previous_limit_up: dict[str, bool] = {}
        for index, day in enumerate(ordered):
            previous = ordered[index - 1] if index > 0 else None
            prev_rows = {row["security_id"]: row for row in rows_by_date.get(previous, [])}
            for row in rows_by_date.get(day, []):
                security_id = row["security_id"]
                prev = prev_rows.get(security_id)
                if prev is None or prev.get("close") in (None, 0):
                    continue
                ratio = limit_ratio(security_id, names.get(security_id))
                up, down = limit_prices(float(prev["close"]), ratio)
                close = float(row.get("close") or 0)
                high = float(row.get("high") or 0)
                limit_up = close >= up - 0.005
                limit_down = close <= down + 0.005
                consecutive[security_id] = consecutive.get(security_id, 0) + 1 if limit_up else 0
                item = {
                    "security_id": security_id,
                    "date": day,
                    "close": close,
                    "ret": close / float(prev["close"]) - 1,
                    "amount": float(row.get("amount") or 0.0),
                    "limit_up": limit_up,
                    "limit_down": limit_down,
                    "touched_limit_up": high >= up - 0.005,
                    "consec_limit": consecutive[security_id],
                }
                if day == ordered[-1]:
                    item["yesterday_limit_up"] = previous_limit_up.get(security_id, False)
                    latest_by_sid[security_id] = item
                previous_limit_up[security_id] = limit_up
        return latest_by_sid, {"dates": ordered, "rows_by_date": rows_by_date}

    def _tradability(self, item: dict[str, Any], *, regime_state: str,
                     params: DragonParameters) -> tuple[bool, Optional[str], float]:
        """行情门槛与交易约束：不可交易的候选仍列出，但标注原因，回测据此排除。

        防守行情按书中“轻仓”处理：只允许龙一/龙二，仓位折算 ``defense_position_scale``；
        其余角色不可交易。顶部风险与率先门槛优先于行情门槛。
        """
        if item.get("stage") == "top_risk":
            return False, "顶部风险信号触发", 0.0
        metrics = item.get("metrics") or {}
        if params.require_first_limit and metrics.get("first_limit_rank") != 1:
            return False, "非板块内率先涨停（率先门槛）", 0.0
        if params.regime_gate and regime_state == "defense":
            if item.get("role") in ("龙一", "龙二"):
                return True, None, float(params.defense_position_scale)
            return False, "防守行情：只做龙一/龙二", 0.0
        return True, None, 1.0

    def _rank_boards(self, boards: Any, metrics: dict[str, dict[str, Any]],
                     *, min_members: int = 3) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        allowed_kinds = set(self.parameters.board_kinds)
        for board_id, info in boards.boards.items():
            # 题材口径：只保留概念板块（书：锁定最题材），行业板块不参与选股
            if info.get("board_type") not in allowed_kinds:
                continue
            members = [sid for sid in info["members"] if sid in metrics]
            if len(members) < min_members:
                continue
            values = [metrics[sid] for sid in members]
            rets = [item["ret"] for item in values]
            rows.append({
                "board_id": board_id,
                "board_name": info.get("board_name") or board_id,
                "board_type": info.get("board_type"),
                "members": members,
                "member_count": len(members),
                "limit_up_count": sum(1 for item in values if item["limit_up"]),
                "median_ret": median(rets),
                "sum_amount": sum(item["amount"] for item in values),
                "top_gain": max(rets) if rets else None,
            })
        if not rows:
            return []
        limit_counts = [row["limit_up_count"] for row in rows]
        rets = [row["median_ret"] for row in rows if row["median_ret"] is not None]
        amounts = [row["sum_amount"] for row in rows]
        for row in rows:
            row["score"] = (
                0.50 * (percentile_rank(row["limit_up_count"], limit_counts) or 0.0)
                + 0.30 * (percentile_rank(row["median_ret"], rets) or 0.0)
                + 0.20 * (percentile_rank(row["sum_amount"], amounts) or 0.0)
            )
        rows.sort(key=lambda item: (-item["score"], item["board_id"]))
        return rows

    # ------------------------------------------------------------------ scan
    def scan(self, request: ScanRequest, *, run_id: Optional[str] = None,
             progress: Progress = None) -> dict[str, Any]:
        params = self.parameters
        as_of = request.as_of or self.source.latest_trade_date()
        if not as_of:
            raise DragonUnavailable("stock_day 无可用交易日")
        requested_as_of = as_of
        dates = self.source.recent_trade_dates(20, as_of=as_of)
        if not dates:
            raise DragonUnavailable(f"{as_of} 附近没有可用交易日")
        as_of = dates[0]
        previous = next((value for value in dates if value < as_of), None)
        if previous is None:
            raise DragonUnavailable(f"{as_of} 没有上一交易日数据")
        universe = self.source.universe(exclude_bj=params.exclude_bj,
                                        exclude_st=params.exclude_st)
        if request.scope == "specified":
            wanted = set(request.securities)
            universe = [row for row in universe if row["security_id"] in wanted]
            missing = sorted(wanted - {row["security_id"] for row in universe})
        else:
            missing = []
        if not universe:
            raise DragonUnavailable("股票池为空（可能未采集 stock_list 或全部被过滤）")
        universe = universe[:params.max_scan_universe]
        names = {row["security_id"]: row.get("name") or "" for row in universe}
        if progress:
            progress({"phase": "universe", "count": len(universe)})

        boards = self.source.load_boards(
            as_of, max_age_days=params.max_membership_age_days)
        if boards.status == "unavailable":
            raise DragonUnavailable("；".join(boards.notes) or "板块成员不可用")
        latest, _ = self._cross_section(dates, names)
        if not latest:
            raise DragonUnavailable("横截面行情为空")
        allowed = {row["security_id"] for row in universe}
        latest = {sid: item for sid, item in latest.items() if sid in allowed}
        if not latest:
            raise DragonUnavailable("股票池内没有可用横截面行情")
        index_trend = self.source.index_trend(as_of)
        regime = compute_regime(
            list(latest.values()),
            amount_history=self.source.amount_history(as_of, params.regime_amount_days),
            index_close=(index_trend or {}).get("close"),
            index_ma20=(index_trend or {}).get("ma20"),
            index_ma60=(index_trend or {}).get("ma60"),
        )
        if progress:
            progress({"phase": "regime", "state": regime["state"]})

        board_rows = self._rank_boards(
            boards, latest, min_members=1 if request.scope == "specified" else 3)
        selected = board_rows[:min(request.board_limit, params.board_limit)]
        if not selected:
            raise DragonUnavailable("没有满足成员数要求的板块")
        if progress:
            progress({"phase": "boards", "selected": [row["board_id"] for row in selected]})

        selected_ids = sorted({sid for row in selected for sid in row["members"]})
        start = (date.fromisoformat(as_of) - timedelta(days=240)).isoformat()
        try:
            first_dates = self.source.first_dates(selected_ids)
        except FirstDateQueryError as exc:
            raise DragonUnavailable(f'上市日查询失败，无法计算上市天数：{exc}') from exc
        ex_rights, ex_rights_basis = self.source.load_xdxr_dates(
            selected_ids, start, as_of)
        qfq_snapshot = self.source.qfq_snapshot()
        raw_bars, raw_cov = self.source.load_bars(selected_ids, start, as_of, adjust="raw")
        qfq_bars, qfq_cov = self.source.load_bars(selected_ids, start, as_of, adjust="qfq")
        if not raw_bars:
            raise DragonUnavailable("选中板块成员无原始日线，无法计算龙头因子")
        qfq_degraded = (not qfq_bars
                        or int(qfq_cov.get("bar_count") or 0)
                        < int(raw_cov.get("bar_count") or 0))
        if not qfq_bars:
            qfq_bars = raw_bars
        if progress:
            progress({"phase": "bars", "raw": raw_cov, "qfq": qfq_cov})

        candidates: list[dict[str, Any]] = []
        filtered: list[dict[str, Any]] = []
        for board in selected:
            analysis = analyze_board(
                board["board_id"], board["board_name"], board["members"], raw_bars,
                names=names, as_of=as_of, lookback=params.leader_lookback,
                first_limit_lookback=params.first_limit_lookback,
                first_dates=first_dates, ex_rights=ex_rights)
            scored = score_candidates(analysis, max_candidates=request.max_candidates)
            for item in scored:
                sid = item["security_id"]
                metrics = item.get("metrics") or {}
                amount_ma20 = metrics.get("amount_ma20")
                if params.min_amount_ma20 > 0 and (amount_ma20 is None
                                                   or amount_ma20 < params.min_amount_ma20):
                    item["stage"] = "filtered"
                    item["filter_reason"] = "20日均成交额低于门槛"
                    filtered.append({
                        "security_id": sid, "name": item.get("name"),
                        "board_id": item.get("board_id"),
                        "board_name": item.get("board_name"),
                        "score": item.get("score"),
                        "reason": item["filter_reason"],
                        "amount_ma20": amount_ma20,
                        "threshold": params.min_amount_ma20,
                    })
                    continue
                bars = qfq_bars.get(sid) or raw_bars.get(sid) or []
                tops = top_signals(bars, lookback=params.top_lookback,
                                   hard_signals=params.top_hard_signals)
                waves = second_wave(
                    bars, sid, name=names.get(sid), lookback=params.wave_lookback,
                    min_gain=params.second_wave_min_gain,
                    retrace_low=params.second_wave_retrace_low,
                    retrace_high=params.second_wave_retrace_high,
                    require_volume=params.second_wave_require_volume)
                item["top_risk"] = tops
                item["second_wave"] = waves
                base = item["stage"]
                if tops.get("hard_signals") or (
                        tops.get("risk_score") is not None
                        and tops["risk_score"] >= params.top_risk_threshold):
                    item["stage"] = "top_risk"
                elif waves.get("state") in ("breakout", "triggered"):
                    item["stage"] = "second_wave_triggered"
                elif waves.get("state") == "washing":
                    item["stage"] = "second_wave_watch"
                else:
                    item["stage"] = base
                candidates.append(item)

        candidates.sort(key=lambda item: (-item["score"], item["security_id"]))
        _assign_roles(candidates)
        for item in candidates:
            item["tradable"], item["gate_reason"], item["position_scale"] = self._tradability(
                item, regime_state=regime["state"], params=params)
        for rank, item in enumerate(candidates, 1):
            item["rank"] = rank
        candidates = candidates[:request.max_candidates]

        events: list[dict[str, Any]] = []
        for item in candidates:
            sid = item["security_id"]
            if item["stage"] == "leader" and (item.get("metrics") or {}).get("first_limit_rank") == 1:
                events.append({
                    "event_id": _event_id("leader", sid, item.get("board_id"), as_of),
                    "security_id": sid,
                    "name": item.get("name"), "board_id": item.get("board_id"),
                    "event_date": as_of, "event_type": "leader_first",
                    "stage": item["stage"], "score": item["score"],
                    "reason": "板块内首个涨停且涨幅第一",
                })
            if item["stage"] == "top_risk":
                events.append({
                    "event_id": _event_id("top", sid, item.get("board_id"), as_of),
                    "security_id": sid,
                    "name": item.get("name"), "board_id": item.get("board_id"),
                    "event_date": as_of, "event_type": "top_risk",
                    "stage": item["stage"], "score": item["score"],
                    "reason": "顶部风险信号触发",
                })
            if item["stage"] == "second_wave_triggered":
                events.append({
                    "event_id": _event_id("wave", sid, item.get("board_id"), as_of),
                    "security_id": sid,
                    "name": item.get("name"), "board_id": item.get("board_id"),
                    "event_date": as_of, "event_type": "second_wave_trigger",
                    "stage": item["stage"], "score": item["score"],
                    "reason": "第二春突破/点火",
                })
            if item["stage"] == "second_wave_watch":
                events.append({
                    "event_id": _event_id("watch", sid, item.get("board_id"), as_of),
                    "security_id": sid,
                    "name": item.get("name"), "board_id": item.get("board_id"),
                    "event_date": as_of, "event_type": "second_wave_watch",
                    "stage": item["stage"], "score": item["score"],
                    "reason": "第二春洗盘观察区",
                })

        status = "completed"
        diagnostics: list[str] = []
        pit_warnings: list[str] = []
        if requested_as_of != as_of:
            diagnostics.append(f"请求日 {requested_as_of} 无完整数据，实际使用最近交易日 {as_of}。")
        if boards.status != "available":
            status = "partial"
            diagnostics.extend(boards.notes)
        if qfq_degraded:
            status = "partial"
            diagnostics.append("前复权日线覆盖不足，形态/第二春退回或混用原始价计算。")
        if missing:
            status = "partial"
            diagnostics.append("指定证券不在股票池：" + "、".join(missing[:20]))
        if filtered:
            diagnostics.append(f"{len(filtered)} 只候选被流动性门槛过滤。")
        if not candidates:
            diagnostics.append("没有候选；可能是流动性门槛或数据不足。")

        today = date.today().isoformat()
        pit_warnings.append("股票池与 ST 过滤使用当前 stock_list/名称前缀，不是历史 PIT。")
        if as_of < today:
            pit_warnings.append(f"as_of={as_of} 早于今天，当前股票池存在幸存者偏差。")
        if boards.stale:
            pit_warnings.append(f"板块成员快照已 {boards.age_days} 天，超过时效。")
        if ex_rights_basis == "unavailable":
            pit_warnings.append("stock_xdxr 不可用，除权日涨跌停/收益未调整。")
        if qfq_snapshot and str(qfq_snapshot.get("last_date") or "") > as_of:
            pit_warnings.append("前复权快照最后日期晚于 as_of，历史形态可能包含未来锚点。")
        if qfq_degraded:
            pit_warnings.append("前复权覆盖不足，部分形态使用原始价。")

        result = {
            "status": status,
            "strategy_id": "dragon",
            "as_of": as_of,
            "previous_date": previous,
            "scope": request.scope,
            "regime": regime,
            "boards": {
                "basis": boards.basis, "pit": boards.pit, "as_of": boards.as_of,
                "status": boards.status, "age_days": boards.age_days,
                "stale": boards.stale,
                "selected": [{key: row[key] for key in
                              ("board_id", "board_name", "board_type", "member_count",
                               "limit_up_count", "median_ret", "sum_amount", "top_gain",
                               "score")} for row in selected],
                "notes": boards.notes,
            },
            "candidates": candidates,
            "filtered": filtered[:200],
            "events": events,
            "qfq_snapshot": qfq_snapshot,
            "ex_rights_basis": ex_rights_basis,
            "pit_warnings": pit_warnings,
            "coverage": {
                "universe": len(universe),
                "selected_securities": len(selected_ids),
                "raw_bars": raw_cov,
                "qfq_bars": qfq_cov,
                "missing": missing,
            },
            "parameters": self.parameters.to_dict(),
            "parameters_hash": self.parameters.params_hash(),
            "diagnostics": diagnostics,
        }

        if self.repository is not None and run_id:
            self.repository.update_run(run_id, {
                "status": "running", "phase": "persist", "as_of": as_of,
                "parameters_hash": self.parameters.params_hash(),
            })
            self.repository.save_candidates(run_id, candidates, as_of=as_of)
            self.repository.save_events(run_id, events, as_of=as_of)
            self.repository.update_run(run_id, {
                "status": status, "phase": "finished", "candidate_count": len(candidates),
                "event_count": len(events), "filtered_count": len(filtered),
                "filtered": filtered[:100], "diagnostics": diagnostics,
                "pit_warnings": pit_warnings,
                "board_basis": boards.basis, "board_pit": boards.pit,
                "board_count": len(selected), "board_stale": boards.stale,
                "regime_state": regime["state"], "regime_label": regime["label"],
                "regime_factors": regime["factors"],
                "qfq_snapshot": qfq_snapshot,
                "finished_at": datetime.now(timezone.utc).isoformat(),
            })
        if progress:
            progress({"phase": "finished", "status": status,
                      "candidates": len(candidates), "events": len(events)})
        return result


def _assign_roles(candidates: list[dict[str, Any]]) -> None:
    """按板块分配角色：板块内涨停且评分最高为龙一，其次为龙二，其余涨停为涨停跟风，未涨停为跟风。

    输入须已按评分降序排列；角色不改变 stage，只补充书中的“龙大/龙二/跟风”口径。
    """
    seen: dict[str, int] = {}
    for item in candidates:
        evidence = item.get("evidence") or {}
        if not evidence.get("D1_limit_up"):
            item["role"] = "跟风"
            continue
        board_id = str(item.get("board_id") or "")
        seen[board_id] = seen.get(board_id, 0) + 1
        order = seen[board_id]
        item["role"] = "龙一" if order == 1 else ("龙二" if order == 2 else "涨停跟风")
