from __future__ import annotations

import math
import re
from dataclasses import dataclass, asdict
from datetime import date, datetime, time, timedelta
from typing import Any, Dict, Iterator, List, Optional, Tuple

_NUMERIC_RE = re.compile(r"^-?\d+(?:\.\d+)?$")


def now_ts() -> float:
    return datetime.now().timestamp()


def parse_ts(value: Any) -> Optional[float]:
    """Best-effort conversion of local log timestamps to epoch seconds (UTC)."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return _from_number(float(value))
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.astimezone()
        return value.timestamp()
    if isinstance(value, date):
        return datetime.combine(value, time.min).timestamp()
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if _NUMERIC_RE.match(text):
            try:
                return _from_number(float(text))
            except ValueError:
                return None
        iso = text
        if iso.endswith(("Z", "z")):
            iso = iso[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(iso)
            if dt.tzinfo is None:
                dt = dt.astimezone()
            return dt.timestamp()
        except ValueError:
            pass
        for fmt in (
            "%Y-%m-%d %H:%M:%S",
            "%Y/%m/%d %H:%M:%S",
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%d",
        ):
            try:
                dt = datetime.strptime(text, fmt)
                return dt.astimezone().timestamp()
            except ValueError:
                continue
    return None


def _from_number(value: float) -> Optional[float]:
    if not math.isfinite(value):
        return None
    absolute = abs(value)
    # Windows of common log timestamp units. Session logs are usually ms.
    if absolute >= 1e17:  # nanoseconds
        return value / 1e9
    if absolute >= 1e14:  # microseconds
        return value / 1e6
    if absolute >= 1e11:  # milliseconds
        return value / 1e3
    return value


def safe_int(value: Any, default: int = 0) -> int:
    if value is None or isinstance(value, bool):
        return default
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return default
    return max(0, number)


def safe_float(value: Any, default: Optional[float] = None) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return number


def safe_str(value: Any, default: str = "") -> str:
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip()
    return str(value).strip()


def deep_get(obj: Any, path: List[str], default: Any = None) -> Any:
    cur = obj
    for key in path:
        if isinstance(cur, dict):
            cur = cur.get(key)
        else:
            return default
        if cur is None:
            return default
    return cur


def first_number(obj: Any, keys: Tuple[str, ...], default: int = 0) -> int:
    if not isinstance(obj, dict):
        return default
    lowered = {str(k).lower(): v for k, v in obj.items()}
    for key in keys:
        if key.lower() in lowered:
            value = safe_int(lowered[key.lower()], -1)
            if value >= 0:
                return value
    return default


def iter_dicts(obj: Any) -> Iterator[Dict[str, Any]]:
    if isinstance(obj, dict):
        yield obj
        for value in obj.values():
            yield from iter_dicts(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from iter_dicts(value)


def find_model(obj: Any) -> str:
    """Find a plausible model name in an unknown nested provider payload."""
    if isinstance(obj, dict):
        for key in ("model", "modelId", "model_id", "modelName", "model_name", "slug"):
            value = obj.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
            if isinstance(value, dict):
                nested = find_model(value)
                if nested:
                    return nested
        for key in ("selection", "lastUsed", "selectedModel", "activeModel"):
            if key in obj:
                nested = find_model(obj.get(key))
                if nested:
                    return nested
    return ""


def clean_title(value: Any, max_len: int = 90) -> str:
    text = safe_str(value)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_len:
        text = text[: max_len - 1].rstrip() + "…"
    return text


def local_datetime(ts: float) -> datetime:
    return datetime.fromtimestamp(ts)


def local_date(ts: float) -> date:
    return datetime.fromtimestamp(ts).date()


def local_midnight(day: date) -> float:
    return datetime.combine(day, time.min).timestamp()


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def month_start(day: date) -> date:
    return date(day.year, day.month, 1)


def add_months(day: date, delta: int) -> date:
    total = day.year * 12 + (day.month - 1) + delta
    year, month = divmod(total, 12)
    month += 1
    # Clamp the day (not needed for month starts, kept for completeness).
    import calendar

    last = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last))


def parse_date_str(value: Any) -> Optional[date]:
    text = safe_str(value)
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%m-%d", "%m/%d"):
        try:
            parsed = datetime.strptime(text, fmt)
            if fmt in ("%m-%d", "%m/%d"):
                parsed = parsed.replace(year=date.today().year)
            return parsed.date()
        except ValueError:
            continue
    return None


@dataclass
class RangeInfo:
    key: str
    label: str
    start_ts: float
    end_ts: float
    prev_start_ts: Optional[float]
    prev_end_ts: Optional[float]
    granularity: str

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["start_date"] = local_date(self.start_ts).isoformat()
        data["end_date"] = local_date(max(self.start_ts, self.end_ts - 1)).isoformat()
        return data


RANGE_LABELS = {
    "today": "今天",
    "week": "本周",
    "month": "本月",
    "7d": "最近 7 天",
    "30d": "最近 30 天",
    "all": "全部时间",
}

GRANULARITIES = ("hour", "day", "week", "month")


def _auto_granularity(span_seconds: float, key: str) -> str:
    if key == "today" or span_seconds <= 2 * 86400:
        return "hour"
    days = span_seconds / 86400.0
    if days <= 62:
        return "day"
    if days <= 730:
        return "week"
    return "month"


def _pick_granularity(granularity: Optional[str], auto: str, span_seconds: float) -> str:
    chosen = granularity if granularity in GRANULARITIES else auto
    if chosen == "hour" and span_seconds > 3 * 86400:
        chosen = auto if auto != "hour" else "day"
    if chosen == "day" and span_seconds > 1100 * 86400:
        chosen = "month"
    if chosen == "week" and span_seconds > 9000 * 86400:
        chosen = "month"
    return chosen


def resolve_range(
    range_key: str,
    from_str: Optional[str] = None,
    to_str: Optional[str] = None,
    min_ts: Optional[float] = None,
    now: Optional[float] = None,
    granularity: Optional[str] = None,
) -> RangeInfo:
    key = safe_str(range_key).lower() or "7d"
    aliases = {
        "last7": "7d",
        "last_7": "7d",
        "last30": "30d",
        "last_30": "30d",
        "month_to_date": "month",
        "week_to_date": "week",
        "today": "today",
        "custom": "custom",
        "all": "all",
    }
    key = aliases.get(key, key)
    if key not in ("today", "week", "month", "7d", "30d", "all", "custom"):
        key = "7d"

    now_value = now if now is not None else now_ts()
    now_dt = datetime.fromtimestamp(now_value)
    today = now_dt.date()
    end_ts = now_value + 1.0

    prev_start: Optional[float] = None
    prev_end: Optional[float] = None

    if key == "custom":
        from_day = parse_date_str(from_str)
        to_day = parse_date_str(to_str)
        if from_day is None and to_day is None:
            key = "7d"
        else:
            if from_day is None:
                from_day = (to_day or today) - timedelta(days=6)
            if to_day is None:
                to_day = today
            if from_day > to_day:
                from_day, to_day = to_day, from_day
            start_ts = local_midnight(from_day)
            end_ts = local_midnight(to_day + timedelta(days=1))
            span = end_ts - start_ts
            prev_start = start_ts - span
            prev_end = start_ts
            label = "{} 至 {}".format(from_day.strftime("%Y/%m/%d"), to_day.strftime("%Y/%m/%d"))
            auto = _auto_granularity(span, "custom")
            chosen = _pick_granularity(granularity, auto, span)
            return RangeInfo("custom", label, start_ts, end_ts, prev_start, prev_end, chosen)

    if key == "all":
        if min_ts is not None and math.isfinite(min_ts):
            start_ts = min(local_midnight(local_date(min_ts)), min_ts)
        else:
            start_ts = local_midnight(today)
        span = end_ts - start_ts
        chosen = _pick_granularity(granularity, _auto_granularity(span, "all"), span)
        return RangeInfo("all", RANGE_LABELS["all"], start_ts, end_ts, None, None, chosen)

    if key == "today":
        start_ts = local_midnight(today)
        prev_start = local_midnight(today - timedelta(days=1))
        prev_end = start_ts
    elif key == "week":
        start_day = week_start(today)
        start_ts = local_midnight(start_day)
        prev_start = local_midnight(start_day - timedelta(days=7))
        prev_end = start_ts
    elif key == "month":
        start_day = month_start(today)
        start_ts = local_midnight(start_day)
        prev_day = add_months(start_day, -1)
        prev_start = local_midnight(prev_day)
        prev_end = start_ts
    elif key == "30d":
        start_ts = local_midnight(today - timedelta(days=29))
        prev_start = local_midnight(today - timedelta(days=59))
        prev_end = start_ts
    else:  # 7d
        key = "7d"
        start_ts = local_midnight(today - timedelta(days=6))
        prev_start = local_midnight(today - timedelta(days=13))
        prev_end = start_ts

    span = end_ts - start_ts
    chosen = _pick_granularity(granularity, _auto_granularity(span, key), span)
    return RangeInfo(key, RANGE_LABELS.get(key, key), start_ts, end_ts, prev_start, prev_end, chosen)


@dataclass
class Bucket:
    key: str
    label: str
    full_label: str
    start_ts: float
    end_ts: float


def _floor_hour(ts: float) -> datetime:
    dt = datetime.fromtimestamp(ts).replace(minute=0, second=0, microsecond=0)
    return dt


def bucket_key_for_ts(ts: float, granularity: str) -> str:
    dt = datetime.fromtimestamp(ts)
    if granularity == "hour":
        return dt.strftime("%Y-%m-%dT%H")
    if granularity == "week":
        return week_start(dt.date()).isoformat()
    if granularity == "month":
        return dt.strftime("%Y-%m")
    return dt.date().isoformat()


def _bucket_labels(key: str, granularity: str) -> Tuple[str, str]:
    if granularity == "hour":
        dt = datetime.strptime(key, "%Y-%m-%dT%H")
        return dt.strftime("%H:%M"), dt.strftime("%Y/%m/%d %H:00")
    if granularity == "month":
        dt = datetime.strptime(key, "%Y-%m")
        return key, dt.strftime("%Y 年 %m 月")
    day = date.fromisoformat(key)
    if granularity == "week":
        return "{} 周".format(day.strftime("%m/%d")), "{} 起始周".format(day.strftime("%Y/%m/%d"))
    return day.strftime("%m/%d"), day.strftime("%Y/%m/%d")


def iter_buckets(start_ts: float, end_ts: float, granularity: str, limit: int = 1000) -> Iterator[Bucket]:
    if end_ts <= start_ts:
        return
    if granularity == "hour":
        cursor = _floor_hour(start_ts)
        step = timedelta(hours=1)
        while cursor.timestamp() < end_ts and limit > 0:
            bucket_end = cursor + step
            key = cursor.strftime("%Y-%m-%dT%H")
            label, full = _bucket_labels(key, granularity)
            yield Bucket(key, label, full, cursor.timestamp(), bucket_end.timestamp())
            cursor = bucket_end
            limit -= 1
        return
    if granularity == "week":
        day = week_start(datetime.fromtimestamp(start_ts).date())
        step_days = 7
    elif granularity == "month":
        day = month_start(datetime.fromtimestamp(start_ts).date())
        step_days = 0
    else:
        day = datetime.fromtimestamp(start_ts).date()
        step_days = 1

    while limit > 0:
        bucket_start = local_midnight(day)
        if bucket_start >= end_ts:
            break
        if granularity == "month":
            next_day = add_months(day, 1)
            bucket_end = local_midnight(next_day)
            key = day.strftime("%Y-%m")
        else:
            next_day = day + timedelta(days=step_days)
            bucket_end = local_midnight(next_day)
            key = day.isoformat()
        label, full = _bucket_labels(key, granularity)
        yield Bucket(key, label, full, bucket_start, bucket_end)
        day = next_day
        limit -= 1


def format_int(value: Any) -> str:
    try:
        return "{:,}".format(int(round(float(value))))
    except (TypeError, ValueError):
        return "0"


def format_compact(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "0"
    absolute = abs(number)
    for unit, size in (("B", 1_000_000_000), ("M", 1_000_000), ("K", 1_000)):
        if absolute >= size:
            scaled = number / size
            if abs(scaled) >= 100:
                text = "{:.0f}".format(scaled)
            elif abs(scaled) >= 10:
                text = "{:.1f}".format(scaled)
            else:
                text = "{:.2f}".format(scaled)
            if "." in text:
                text = text.rstrip("0").rstrip(".")
            return text + unit
    return "{:.0f}".format(number)


def format_usd(value: Optional[float]) -> str:
    if value is None:
        return "—"
    number = float(value)
    if number == 0:
        return "$0"
    if abs(number) < 0.01:
        return "${:.4f}".format(number)
    if abs(number) < 1:
        return "${:.3f}".format(number)
    return "${:,.2f}".format(number)
