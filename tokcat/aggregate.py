from __future__ import annotations

import time
from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from . import config, db
from .pricing import PriceBook
from .util import (
    RangeInfo,
    bucket_key_for_ts,
    format_compact,
    iter_buckets,
    local_date,
    local_midnight,
    resolve_range,
    safe_int,
    safe_str,
)

TOKEN_KEYS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")


def _tokens(event: Dict[str, Any]) -> Dict[str, int]:
    return {key: safe_int(event.get(key)) for key in TOKEN_KEYS}


def _total(event: Dict[str, Any]) -> int:
    return sum(safe_int(event.get(key)) for key in TOKEN_KEYS)


def _where(range_info: RangeInfo, source: str = "", model: str = "", project: str = "") -> Tuple[str, List[Any]]:
    clauses = ["ts >= ?", "ts < ?"]
    params: List[Any] = [range_info.start_ts, range_info.end_ts]
    if source:
        clauses.append("source = ?")
        params.append(source)
    if model:
        clauses.append("model = ?")
        params.append(model)
    if project:
        clauses.append("project_path = ?")
        params.append(project)
    return " AND ".join(clauses), params


def fetch_events(conn, range_info: RangeInfo, source: str = "", model: str = "", project: str = "") -> List[Dict[str, Any]]:
    where, params = _where(range_info, source, model, project)
    return db.fetch_events(conn, where, params)


def _empty_totals() -> Dict[str, int]:
    return {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "total_tokens": 0,
    }


def _add_event(totals: Dict[str, int], event: Dict[str, Any]) -> None:
    for key in TOKEN_KEYS:
        totals[key] += safe_int(event.get(key))
    totals["total_tokens"] += _total(event)


def _cache_hit_rate(totals: Dict[str, int]) -> float:
    denominator = totals["input_tokens"] + totals["cache_read_tokens"] + totals["cache_write_tokens"]
    if denominator <= 0:
        return 0.0
    return totals["cache_read_tokens"] / denominator


def summarize(events: List[Dict[str, Any]], pricebook: PriceBook) -> Dict[str, Any]:
    totals = _empty_totals()
    sessions: Set[Tuple[str, str]] = set()
    active_days: Set[str] = set()
    for event in events:
        _add_event(totals, event)
        sessions.add((safe_str(event.get("source")), safe_str(event.get("session_id"))))
        ts = event.get("ts")
        if ts is not None:
            active_days.add(local_date(float(ts)).isoformat())
    cost_info = pricebook.cost_and_coverage(events)
    return {
        "input_tokens": totals["input_tokens"],
        "output_tokens": totals["output_tokens"],
        "cache_read_tokens": totals["cache_read_tokens"],
        "cache_write_tokens": totals["cache_write_tokens"],
        "total_tokens": totals["total_tokens"],
        "sessions": len(sessions),
        "events": len(events),
        "active_days": len(active_days),
        "cache_hit_rate": _cache_hit_rate(totals),
        "cost": cost_info["cost"],
        "cost_coverage": cost_info["coverage"],
        "cost_known_tokens": cost_info["known_tokens"],
        "unknown_models": cost_info["unknown_models"],
    }


def timeseries(
    events: List[Dict[str, Any]],
    range_info: RangeInfo,
    granularity: str,
    pricebook: PriceBook,
) -> Dict[str, Any]:
    buckets = list(iter_buckets(range_info.start_ts, range_info.end_ts, granularity))
    index: Dict[str, Dict[str, Any]] = {}
    for bucket in buckets:
        index[bucket.key] = {
            "key": bucket.key,
            "label": bucket.label,
            "full_label": bucket.full_label,
            "start": bucket.start_ts,
            "end": bucket.end_ts,
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_read_tokens": 0,
            "cache_write_tokens": 0,
            "total_tokens": 0,
            "cost": 0.0,
            "cost_tokens": 0,
            "sessions": set(),
        }
    for event in events:
        ts = float(event.get("ts") or 0)
        key = bucket_key_for_ts(ts, granularity)
        bucket = index.get(key)
        if bucket is None:
            continue
        for token_key in TOKEN_KEYS:
            bucket[token_key] += safe_int(event.get(token_key))
        bucket["total_tokens"] += _total(event)
        cost = pricebook.cost(event)
        if cost is not None:
            bucket["cost"] += cost
            bucket["cost_tokens"] += _total(event)
        bucket["sessions"].add((safe_str(event.get("source")), safe_str(event.get("session_id"))))
    result = []
    for bucket in buckets:
        data = index[bucket.key]
        data["sessions"] = len(data["sessions"])
        data["cost_coverage"] = (data["cost_tokens"] / data["total_tokens"]) if data["total_tokens"] else 1.0
        result.append(data)
    return {"granularity": granularity, "buckets": result}


def _group_label(dimension: str, key: str, sample: Dict[str, Any]) -> str:
    if dimension == "source":
        return config.SOURCE_LABELS.get(key, key or "未知来源")
    if dimension == "model":
        return key or "未知模型"
    if dimension == "project":
        return safe_str(sample.get("project_name")) or key or "未识别项目"
    return key


def breakdown(
    events: List[Dict[str, Any]],
    dimension: str,
    pricebook: PriceBook,
    top_n: int = 8,
) -> List[Dict[str, Any]]:
    groups: Dict[str, Dict[str, Any]] = {}
    for event in events:
        if dimension == "source":
            key = safe_str(event.get("source")) or "unknown"
        elif dimension == "model":
            key = safe_str(event.get("model")) or "unknown"
        elif dimension == "project":
            key = safe_str(event.get("project_path")) or safe_str(event.get("project_name")) or ""
        else:
            key = safe_str(event.get(dimension))
        group = groups.get(key)
        if group is None:
            group = {
                "key": key,
                "label": _group_label(dimension, key, event),
                "project_path": safe_str(event.get("project_path")),
                "input_tokens": 0,
                "output_tokens": 0,
                "cache_read_tokens": 0,
                "cache_write_tokens": 0,
                "total_tokens": 0,
                "cost": 0.0,
                "cost_tokens": 0,
                "events": 0,
                "sessions": set(),
                "models": set(),
            }
            groups[key] = group
        for token_key in TOKEN_KEYS:
            group[token_key] += safe_int(event.get(token_key))
        group["total_tokens"] += _total(event)
        group["events"] += 1
        group["sessions"].add((safe_str(event.get("source")), safe_str(event.get("session_id"))))
        group["models"].add(safe_str(event.get("model")) or "unknown")
        cost = pricebook.cost(event)
        if cost is not None:
            group["cost"] += cost
            group["cost_tokens"] += _total(event)

    rows = []
    total_all = sum(group["total_tokens"] for group in groups.values())
    for group in groups.values():
        group["sessions"] = len(group["sessions"])
        group["models"] = sorted(group["models"])
        group["cost_coverage"] = (group["cost_tokens"] / group["total_tokens"]) if group["total_tokens"] else 1.0
        group["share"] = (group["total_tokens"] / total_all) if total_all else 0.0
        group["share_label"] = "{:.1f}%".format(group["share"] * 100)
        group["tokens_label"] = format_compact(group["total_tokens"])
        rows.append(group)
    rows.sort(key=lambda row: row["total_tokens"], reverse=True)
    if len(rows) > top_n:
        head = rows[:top_n]
        tail = rows[top_n:]
        other = {
            "key": "__other__",
            "label": "其他 {} 项".format(len(tail)),
            "project_path": "",
            "input_tokens": sum(row["input_tokens"] for row in tail),
            "output_tokens": sum(row["output_tokens"] for row in tail),
            "cache_read_tokens": sum(row["cache_read_tokens"] for row in tail),
            "cache_write_tokens": sum(row["cache_write_tokens"] for row in tail),
            "total_tokens": sum(row["total_tokens"] for row in tail),
            "cost": sum(row["cost"] for row in tail),
            "cost_tokens": sum(row["cost_tokens"] for row in tail),
            "events": sum(row["events"] for row in tail),
            "sessions": sum(row["sessions"] for row in tail),
            "models": [],
            "share": sum(row["share"] for row in tail),
            "share_label": "{:.1f}%".format(sum(row["share"] for row in tail) * 100),
            "tokens_label": format_compact(sum(row["total_tokens"] for row in tail)),
            "cost_coverage": 1.0,
        }
        head.append(other)
        rows = head
    if dimension == "source":
        for row in rows:
            row["color"] = config.SOURCE_COLORS.get(row["key"], "series-8")
    return rows


def _session_extras(conn) -> Dict[Tuple[str, str], Dict[str, Any]]:
    rows = conn.execute(
        "SELECT source, session_id, title, source_cost_usd FROM session_extra"
    ).fetchall()
    return {(row["source"], row["session_id"]): dict(row) for row in rows}


def session_rows(
    events: List[Dict[str, Any]],
    pricebook: PriceBook,
    conn,
    sort: str = "end",
    limit: int = 50,
    offset: int = 0,
) -> Tuple[List[Dict[str, Any]], int]:
    groups: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for event in events:
        source = safe_str(event.get("source")) or "unknown"
        session_id = safe_str(event.get("session_id")) or "未知会话"
        key = (source, session_id)
        group = groups.get(key)
        if group is None:
            group = {
                "source": source,
                "source_label": config.SOURCE_LABELS.get(source, source),
                "session_id": session_id,
                "project_path": safe_str(event.get("project_path")),
                "project_name": safe_str(event.get("project_name")),
                "start_ts": float(event.get("ts") or 0),
                "end_ts": float(event.get("ts") or 0),
                "input_tokens": 0,
                "output_tokens": 0,
                "cache_read_tokens": 0,
                "cache_write_tokens": 0,
                "total_tokens": 0,
                "cost": 0.0,
                "cost_tokens": 0,
                "events": 0,
                "models": defaultdict(int),
            }
            groups[key] = group
        ts = float(event.get("ts") or 0)
        group["start_ts"] = min(group["start_ts"], ts)
        group["end_ts"] = max(group["end_ts"], ts)
        for token_key in TOKEN_KEYS:
            group[token_key] += safe_int(event.get(token_key))
        group["total_tokens"] += _total(event)
        group["events"] += 1
        model = safe_str(event.get("model")) or "unknown"
        group["models"][model] += _total(event)
        cost = pricebook.cost(event)
        if cost is not None:
            group["cost"] += cost
            group["cost_tokens"] += _total(event)

    extras = _session_extras(conn)
    rows = []
    for group in groups.values():
        extra = extras.get((group["source"], group["session_id"]), {})
        models = sorted(group["models"].items(), key=lambda item: item[1], reverse=True)
        group["models"] = [model for model, _ in models]
        group["primary_model"] = group["models"][0] if group["models"] else "unknown"
        group["title"] = safe_str(extra.get("title")) or group["project_name"]
        group["source_cost_usd"] = extra.get("source_cost_usd")
        group["duration"] = max(0.0, group["end_ts"] - group["start_ts"])
        group["cost_coverage"] = (group["cost_tokens"] / group["total_tokens"]) if group["total_tokens"] else 1.0
        group["short_id"] = group["session_id"][:8]
        rows.append(group)

    if sort == "tokens":
        rows.sort(key=lambda row: row["total_tokens"], reverse=True)
    elif sort == "cost":
        rows.sort(key=lambda row: row["cost"], reverse=True)
    elif sort == "start":
        rows.sort(key=lambda row: row["start_ts"], reverse=True)
    else:
        rows.sort(key=lambda row: row["end_ts"], reverse=True)

    total = len(rows)
    return rows[offset : offset + limit], total


def build_heatmap(
    conn,
    pricebook: PriceBook,
    source: str = "",
    model: str = "",
    project: str = "",
    weeks: int = 52,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Daily token totals for a fixed trailing calendar window.

    The window always ends today and is independent of the dashboard's
    selected range; dimension filters still apply.
    """
    weeks = max(1, min(int(weeks or 52), 104))
    now_value = now if now is not None else time.time()
    today = local_date(now_value)
    current_monday = today - timedelta(days=today.weekday())
    grid_start = current_monday - timedelta(days=(weeks - 1) * 7)
    grid_end = current_monday + timedelta(days=6)
    start_ts = local_midnight(grid_start)
    end_ts = min(now_value + 1.0, local_midnight(grid_end + timedelta(days=1)))
    heatmap_range = RangeInfo("heatmap", "最近 {} 周".format(weeks), start_ts, end_ts, None, None, "day")
    events = fetch_events(conn, heatmap_range, source, model, project)

    days: Dict[str, Dict[str, Any]] = {}
    for event in events:
        ts = float(event.get("ts") or 0)
        key = local_date(ts).isoformat()
        day = days.get(key)
        if day is None:
            day = {
                "total_tokens": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cache_read_tokens": 0,
                "cache_write_tokens": 0,
                "events": 0,
                "sessions": set(),
                "cost": 0.0,
                "cost_tokens": 0,
            }
            days[key] = day
        for token_key in TOKEN_KEYS:
            day[token_key] += safe_int(event.get(token_key))
        total = _total(event)
        day["total_tokens"] += total
        day["events"] += 1
        day["sessions"].add((safe_str(event.get("source")), safe_str(event.get("session_id"))))
        cost = pricebook.cost(event)
        if cost is not None:
            day["cost"] += cost
            day["cost_tokens"] += total

    days = {key: value for key, value in days.items() if value["total_tokens"] > 0}
    for day in days.values():
        day["sessions"] = len(day["sessions"])
        day["cost_coverage"] = (day["cost_tokens"] / day["total_tokens"]) if day["total_tokens"] else 1.0
        del day["cost_tokens"]

    total_tokens = sum(day["total_tokens"] for day in days.values())
    active_dates = sorted(date.fromisoformat(key) for key in days)
    longest_streak = 0
    running = 0
    previous = None
    for day in active_dates:
        if previous is not None and (day - previous).days == 1:
            running += 1
        else:
            running = 1
        longest_streak = max(longest_streak, running)
        previous = day
    best_key = max(days, key=lambda key: days[key]["total_tokens"]) if days else ""
    return {
        "weeks": weeks,
        "grid_start": grid_start.isoformat(),
        "grid_end": grid_end.isoformat(),
        "today": today.isoformat(),
        "fixed_window": True,
        "days": days,
        "total_tokens": total_tokens,
        "active_days": len(days),
        "average_active": (total_tokens / len(days)) if days else 0.0,
        "longest_streak": longest_streak,
        "max_day": (
            {"date": best_key, "tokens": days[best_key]["total_tokens"]} if best_key else None
        ),
    }


def glance(
    conn,
    pricebook: PriceBook,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Compact payload for the native menu bar / notch client."""
    now_value = now if now is not None else time.time()
    min_ts = db.min_event_ts(conn)
    ranges: Dict[str, Any] = {}
    for key in ("today", "week", "month"):
        range_info = resolve_range(key, min_ts=min_ts, now=now_value)
        events = fetch_events(conn, range_info)
        summary = summarize(events, pricebook)
        previous_summary = None
        if range_info.prev_start_ts is not None and range_info.prev_end_ts is not None:
            previous_range = RangeInfo(
                key="previous",
                label="上一周期",
                start_ts=range_info.prev_start_ts,
                end_ts=range_info.prev_end_ts,
                prev_start_ts=None,
                prev_end_ts=None,
                granularity=range_info.granularity,
            )
            previous_summary = summarize(fetch_events(conn, previous_range), pricebook)
        ranges[key] = {
            "range": range_info.to_dict(),
            "summary": summary,
            "previous": previous_summary,
            "sources": breakdown(events, "source", pricebook, top_n=3),
            "models": breakdown(events, "model", pricebook, top_n=3),
        }

    today = local_date(now_value)
    start_day = today - timedelta(days=13)
    day_range = RangeInfo(
        "14d",
        "近 14 天",
        local_midnight(start_day),
        now_value + 1.0,
        None,
        None,
        "day",
    )
    day_events = fetch_events(conn, day_range)
    days14 = timeseries(day_events, day_range, "day", pricebook)
    heatmap = build_heatmap(conn, pricebook, weeks=12, now=now_value)
    return {
        "ranges": ranges,
        "days14": days14,
        "heatmap": heatmap,
        "last_index": db.get_state(conn, "last_index"),
        "now": now_value,
    }


def dashboard(
    conn,
    range_info: RangeInfo,
    pricebook: PriceBook,
    source: str = "",
    model: str = "",
    project: str = "",
    session_limit: int = 50,
) -> Dict[str, Any]:
    events = fetch_events(conn, range_info, source, model, project)
    summary = summarize(events, pricebook)
    previous = None
    if range_info.prev_start_ts is not None and range_info.prev_end_ts is not None:
        prev_range = RangeInfo(
            key="previous",
            label="上一周期",
            start_ts=range_info.prev_start_ts,
            end_ts=range_info.prev_end_ts,
            prev_start_ts=None,
            prev_end_ts=None,
            granularity=range_info.granularity,
        )
        prev_events = fetch_events(conn, prev_range, source, model, project)
        previous = summarize(prev_events, pricebook)
    summary["previous"] = previous

    series = timeseries(events, range_info, range_info.granularity, pricebook)
    sessions, sessions_total = session_rows(events, pricebook, conn, limit=session_limit)
    heatmap = build_heatmap(conn, pricebook, source, model, project, weeks=52)
    return {
        "range": range_info.to_dict(),
        "summary": summary,
        "timeseries": series,
        "breakdown": {
            "sources": breakdown(events, "source", pricebook),
            "models": breakdown(events, "model", pricebook, top_n=8),
            "projects": breakdown(events, "project", pricebook, top_n=6),
        },
        "sessions": sessions,
        "sessions_total": sessions_total,
        "heatmap": heatmap,
        "generated_at": time.time(),
    }


def sessions_page(
    conn,
    range_info: RangeInfo,
    pricebook: PriceBook,
    source: str = "",
    model: str = "",
    project: str = "",
    sort: str = "end",
    page: int = 1,
    page_size: int = 50,
) -> Dict[str, Any]:
    events = fetch_events(conn, range_info, source, model, project)
    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    rows, total = session_rows(
        events,
        pricebook,
        conn,
        sort=sort,
        limit=page_size,
        offset=(page - 1) * page_size,
    )
    return {
        "rows": rows,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size if page_size else 0,
        "range": range_info.to_dict(),
    }
