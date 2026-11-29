from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from ..util import clean_title, find_model, parse_ts, safe_int, safe_str
from .base import (
    ParseResult,
    Scanner,
    UsageEvent,
    clean_model,
    dedupe_events,
    iter_json_lines,
    load_json,
    make_session_extra,
    multi_unit,
    project_from_cwd,
)


def _title_value(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("title", "text", "value", "name"):
            if isinstance(value.get(key), str) and value.get(key).strip():
                return value[key]
    return ""


def _usage_values(usage: Any) -> Optional[Dict[str, int]]:
    if not isinstance(usage, dict):
        return None
    values = {
        "input": safe_int(usage.get("uncachedInputTokens")),
        "output": safe_int(usage.get("outputTokens")),
        "cache_read": safe_int(usage.get("cacheReadTokens")),
        "cache_write": safe_int(usage.get("cacheWriteTokens")),
    }
    if not any(values.values()):
        return None
    return values


def _usage_from_projcache(totals: Any) -> Optional[Dict[str, int]]:
    return _usage_values(totals)


def _event_model(data: Dict[str, Any], fallback: str) -> str:
    model = find_model(data)
    if not model and isinstance(data.get("message"), dict):
        model = find_model(data["message"])
    if not model and isinstance(data.get("data"), dict):
        model = find_model(data["data"])
    return clean_model(model or fallback)


class DeepSeekHarnessScanner(Scanner):
    source = "deepseek_harness"
    label = "DeepSeek Harness"

    def discover(self, cfg: Dict[str, Any]):
        units = []
        seen_sessions = set()
        procache_by_session: Dict[str, Path] = {}

        for root in self.roots(cfg):
            if not root.exists():
                continue
            cache_dir = root / "storages" / "session_projcache" / "sessions"
            if cache_dir.exists():
                for path in cache_dir.glob("*.json"):
                    if not path.is_file():
                        continue
                    session_name = path.stem
                    procache_by_session[session_name] = path

            sessions_dir = root / "sessions"
            if sessions_dir.exists():
                for path in sessions_dir.glob("**/session*.jsonl.z*"):
                    if not path.is_file():
                        continue
                    session_name = path.parent.name
                    if session_name in seen_sessions:
                        continue
                    seen_sessions.add(session_name)
                    cache_path = procache_by_session.get(session_name)
                    paths = [path]
                    if cache_path is not None:
                        paths.append(cache_path)
                    units.append(
                        multi_unit(
                            self.source,
                            str(path),
                            paths,
                            display_path=str(path),
                            meta={"session_name": session_name, "projcache": str(cache_path) if cache_path else ""},
                        )
                    )

            # A cache entry can outlive its session file; keep those totals.
            for session_name, cache_path in procache_by_session.items():
                if session_name in seen_sessions:
                    continue
                seen_sessions.add(session_name)
                units.append(
                    multi_unit(
                        self.source,
                        str(cache_path),
                        [cache_path],
                        display_path=str(cache_path),
                        meta={"session_name": session_name, "projcache": str(cache_path)},
                    )
                )
        return units

    def parse(self, unit) -> ParseResult:
        result = ParseResult()
        path = unit.paths[0]
        projcache_path: Optional[Path] = None
        for candidate in unit.paths[1:]:
            if candidate.name.endswith(".json"):
                projcache_path = candidate
                break
        if not projcache_path and unit.meta.get("projcache"):
            candidate = Path(unit.meta["projcache"])
            if candidate.exists():
                projcache_path = candidate
        if path.name.endswith(".json") and projcache_path is None:
            projcache_path = path

        projcache: Dict[str, Any] = {}
        if projcache_path and projcache_path.exists():
            try:
                loaded = load_json(projcache_path)
                if isinstance(loaded, dict):
                    projcache = loaded
            except Exception as exc:
                result.warnings.append("DeepSeek 缓存无法读取：{}".format(exc))

        record = projcache.get("record") if isinstance(projcache.get("record"), dict) else {}
        identity = record.get("identity") if isinstance(record.get("identity"), dict) else {}
        rows = record.get("rows") if isinstance(record.get("rows"), dict) else {}
        cwd = safe_str(identity.get("cwd"))
        created_at = parse_ts(identity.get("createdAt"))
        title_row = rows.get("title") if isinstance(rows.get("title"), dict) else {}
        title = clean_title(_title_value(title_row.get("val")))
        model_row = rows.get("modelSelection") if isinstance(rows.get("modelSelection"), dict) else {}
        cached_model = clean_model(find_model(model_row.get("val")) or "unknown")
        token_row = rows.get("tokenUsage") if isinstance(rows.get("tokenUsage"), dict) else {}
        totals = token_row.get("val", {}).get("totals") if isinstance(token_row.get("val"), dict) else None
        metadata_row = rows.get("sessionListMetadata") if isinstance(rows.get("sessionListMetadata"), dict) else {}
        metadata_val = metadata_row.get("val") if isinstance(metadata_row.get("val"), dict) else {}
        last_prompt_at = parse_ts(metadata_val.get("lastPromptAt"))

        session_id = unit.meta.get("session_name") or (projcache_path.stem if projcache_path else path.parent.name)
        events: List[UsageEvent] = []
        selected_model = cached_model
        bad_lines = 0

        if path.name.endswith((".zst", ".zstd")):
            try:
                for lineno, event in iter_json_lines(path):
                    if event is None:
                        bad_lines += 1
                        continue
                    event_type = safe_str(event.get("type"))
                    if event_type == "session":
                        header_id = safe_str(event.get("id"))
                        if header_id:
                            session_id = header_id
                        cwd = safe_str(event.get("cwd")) or cwd
                        created_at = parse_ts(event.get("createdAt")) or created_at
                        continue
                    data = event.get("data") if isinstance(event.get("data"), dict) else {}
                    if "model/selection" in event_type:
                        selected_model = clean_model(find_model(data) or selected_model)
                    if event_type == "session/title":
                        title = clean_title(_title_value(data) or title)
                    usage = data.get("usage")
                    values = _usage_values(usage)
                    if values is None:
                        continue
                    ts = parse_ts(event.get("time")) or created_at or 0.0
                    seq = event.get("seq")
                    event_key = "{}:{}".format(session_id, seq if seq is not None else lineno)
                    model = _event_model(data, selected_model)
                    project_path, project_name = project_from_cwd(cwd)
                    events.append(
                        UsageEvent(
                            source=self.source,
                            event_key=event_key,
                            session_id=session_id,
                            ts=ts,
                            model=model,
                            project_path=project_path,
                            project_name=project_name,
                            input_tokens=values["input"],
                            output_tokens=values["output"],
                            cache_read_tokens=values["cache_read"],
                            cache_write_tokens=values["cache_write"],
                        )
                    )
            except Exception as exc:
                result.warnings.append("DeepSeek 会话解压/解析失败：{}".format(exc))

        events = dedupe_events(events, merge="max")

        if not events:
            values = _usage_from_projcache(totals)
            if values:
                ts = last_prompt_at or created_at or 0.0
                project_path, project_name = project_from_cwd(cwd)
                events.append(
                    UsageEvent(
                        source=self.source,
                        event_key="{}:projcache-total".format(session_id),
                        session_id=session_id,
                        ts=ts,
                        model=selected_model,
                        project_path=project_path,
                        project_name=project_name,
                        input_tokens=values["input"],
                        output_tokens=values["output"],
                        cache_read_tokens=values["cache_read"],
                        cache_write_tokens=values["cache_write"],
                    )
                )

        if events:
            result.sessions.append(
                make_session_extra(
                    self.source,
                    session_id,
                    title=title,
                    source_cost_usd=None,
                    source_tokens=totals,
                )
            )
        result.events = events
        result.skipped = bad_lines
        if bad_lines:
            result.warnings.append("DeepSeek 会话中有 {} 行无法解析".format(bad_lines))
        return result
