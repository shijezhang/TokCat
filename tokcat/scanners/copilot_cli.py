from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from .. import db
from ..util import clean_title, parse_ts, safe_int, safe_str
from .base import (
    ParseResult,
    Scanner,
    UsageEvent,
    clean_model,
    dedupe_events,
    iter_json_lines,
    make_session_extra,
    open_text,
    project_from_cwd,
    tokens_from_mapping,
)


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return " ".join(parts)
    return ""


def _tokens(values: Dict[str, int]) -> Dict[str, int]:
    return {
        "input": values.get("input", 0),
        "output": values.get("output", 0),
        "cache_read": values.get("cache_read", 0),
        "cache_write": values.get("cache_write", 0),
        "reasoning": values.get("reasoning", 0),
    }


class CopilotCliScanner(Scanner):
    source = "copilot_cli"
    label = "GitHub Copilot CLI"

    def discover(self, cfg: Dict[str, Any]):
        units = []
        seen = set()
        for root in self.roots(cfg):
            if not root.exists():
                continue
            candidates = []
            session_state = root / "session-state"
            if session_state.exists():
                candidates += list(session_state.glob("*/events.jsonl"))
                candidates += list(session_state.glob("*.jsonl"))
                candidates += list(session_state.glob("*/session.json"))
            chats = root / "chats"
            if chats.exists():
                candidates += list(chats.glob("**/*.json"))
                candidates += list(chats.glob("**/*.jsonl"))
            history = root / "history-session-state"
            if history.exists():
                candidates += list(history.glob("*.json"))
            store = root / "session-store.db"
            if store.exists():
                candidates.append(store)
            for path in candidates:
                if not path.is_file():
                    continue
                lower = path.name.lower()
                if not lower.endswith((".json", ".jsonl", ".db")):
                    continue
                if str(path) in seen:
                    continue
                seen.add(str(path))
                units.append(self.make_unit(path))
        return units

    def parse(self, unit) -> ParseResult:
        path = unit.paths[0]
        if path.name.lower().endswith(".db"):
            return self._parse_sqlite(unit)
        if path.name.lower().endswith(".jsonl"):
            return self._parse_events(unit)
        return self._parse_json(unit)

    def _parse_events(self, unit) -> ParseResult:
        path = unit.paths[0]
        result = ParseResult()
        fallback_ts = unit.mtime_ns / 1_000_000_000.0 if unit.mtime_ns else 0.0
        session_id = path.parent.name if path.parent.name else path.stem
        cwd = ""
        title = ""
        selected_model = "copilot"
        events: List[UsageEvent] = []
        seen_models = set()
        shutdown_metrics: Dict[str, Dict[str, Any]] = {}
        shutdown_ts = fallback_ts
        bad_lines = 0

        for index, (lineno, event) in enumerate(iter_json_lines(path)):
            if event is None:
                bad_lines += 1
                continue
            event_type = safe_str(event.get("type"))
            data = event.get("data") if isinstance(event.get("data"), dict) else {}
            sid = safe_str(data.get("sessionId") or data.get("session_id"))
            if sid:
                session_id = sid
            if data.get("cwd") or data.get("workspace"):
                cwd = safe_str(data.get("cwd") or data.get("workspace"))
            if data.get("selectedModel"):
                selected_model = clean_model(data.get("selectedModel"))
            if event_type in ("session.model_change", "session.modelChange"):
                selected_model = clean_model(data.get("model") or selected_model)
            if event_type == "user.message" and not title:
                title = clean_title(_content_text(data.get("content") or data.get("message")))
            ts = parse_ts(event.get("timestamp")) or parse_ts(data.get("timestamp")) or fallback_ts

            usage = data.get("usage") if isinstance(data.get("usage"), dict) else event.get("usage")
            if isinstance(usage, dict) and usage:
                values = _tokens(tokens_from_mapping(usage))
                if any(values.values()):
                    model = clean_model(data.get("model") or data.get("modelName") or selected_model)
                    seen_models.add(model)
                    project_path, project_name = project_from_cwd(cwd)
                    event_key = safe_str(event.get("id")) or "{}:{}".format(
                        path.parent.name or path.name, index
                    )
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
                            reasoning_tokens=values["reasoning"],
                        )
                    )

            if event_type == "session.shutdown":
                shutdown_ts = ts
                metrics = data.get("modelMetrics")
                if isinstance(metrics, dict):
                    for model_name, model_usage in metrics.items():
                        if isinstance(model_usage, dict):
                            shutdown_metrics[clean_model(model_name)] = model_usage

        events = dedupe_events(events, merge="max")
        if not events and shutdown_metrics:
            project_path, project_name = project_from_cwd(cwd)
            for model_name, metrics in shutdown_metrics.items():
                values = _tokens(tokens_from_mapping(metrics))
                if not any(values.values()):
                    continue
                events.append(
                    UsageEvent(
                        source=self.source,
                        event_key="{}:{}:shutdown:{}".format(
                            path.parent.name or path.name, session_id, model_name
                        ),
                        session_id=session_id,
                        ts=shutdown_ts,
                        model=model_name,
                        project_path=project_path,
                        project_name=project_name,
                        input_tokens=values["input"],
                        output_tokens=values["output"],
                        cache_read_tokens=values["cache_read"],
                        cache_write_tokens=values["cache_write"],
                        reasoning_tokens=values["reasoning"],
                    )
                )

        if events:
            result.sessions.append(make_session_extra(self.source, session_id, title=title))
        result.events = events
        result.skipped = bad_lines
        if bad_lines:
            result.warnings.append("Copilot 事件日志中有 {} 行无法解析".format(bad_lines))
        return result

    def _parse_json(self, unit) -> ParseResult:
        path = unit.paths[0]
        result = ParseResult()
        try:
            with open_text(path) as handle:
                loaded = json.load(handle)
        except Exception as exc:
            result.warnings.append("Copilot 会话无法读取：{}".format(exc))
            return result
        if not isinstance(loaded, dict):
            return result
        session_id = safe_str(loaded.get("sessionId") or loaded.get("id") or path.stem)
        cwd = safe_str(loaded.get("cwd") or loaded.get("workspace"))
        project_path, project_name = project_from_cwd(cwd)
        title = clean_title(loaded.get("title") or "")
        fallback_ts = parse_ts(loaded.get("timestamp")) or (unit.mtime_ns / 1_000_000_000.0)
        messages = loaded.get("messages")
        events: List[UsageEvent] = []
        if isinstance(messages, list):
            for index, message in enumerate(messages):
                if not isinstance(message, dict):
                    continue
                usage = message.get("usage") or message.get("tokens")
                if not isinstance(usage, dict):
                    continue
                values = _tokens(tokens_from_mapping(usage))
                if not any(values.values()):
                    continue
                if not title and safe_str(message.get("role") or message.get("type")) == "user":
                    title = clean_title(_content_text(message.get("content")))
                events.append(
                    UsageEvent(
                        source=self.source,
                        event_key="{}:{}".format(session_id, message.get("id") or index),
                        session_id=session_id,
                        ts=parse_ts(message.get("timestamp")) or fallback_ts,
                        model=clean_model(message.get("model") or loaded.get("model") or "copilot"),
                        project_path=project_path,
                        project_name=project_name,
                        input_tokens=values["input"],
                        output_tokens=values["output"],
                        cache_read_tokens=values["cache_read"],
                        cache_write_tokens=values["cache_write"],
                        reasoning_tokens=values["reasoning"],
                    )
                )
        if not events:
            usage = loaded.get("usage") or loaded.get("tokens")
            if isinstance(usage, dict):
                values = _tokens(tokens_from_mapping(usage))
                if any(values.values()):
                    events.append(
                        UsageEvent(
                            source=self.source,
                            event_key="{}:session-usage".format(session_id),
                            session_id=session_id,
                            ts=fallback_ts,
                            model=clean_model(loaded.get("model") or "copilot"),
                            project_path=project_path,
                            project_name=project_name,
                            input_tokens=values["input"],
                            output_tokens=values["output"],
                            cache_read_tokens=values["cache_read"],
                            cache_write_tokens=values["cache_write"],
                            reasoning_tokens=values["reasoning"],
                        )
                    )
        events = dedupe_events(events, merge="max")
        if events:
            result.sessions.append(make_session_extra(self.source, session_id, title=title))
        result.events = events
        return result

    def _parse_sqlite(self, unit) -> ParseResult:
        path = unit.paths[0]
        result = ParseResult()
        fallback_ts = unit.mtime_ns / 1_000_000_000.0 if unit.mtime_ns else 0.0
        try:
            conn = db.connect(path, readonly=True)
        except sqlite3.Error as exc:
            result.warnings.append("Copilot 数据库无法打开：{}".format(exc))
            return result
        try:
            tables = [
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            ]
            candidates = []
            for table in tables:
                try:
                    columns = [row[1] for row in conn.execute('PRAGMA table_info("{}")'.format(table))]
                except sqlite3.Error:
                    continue
                lowered = {column.lower(): column for column in columns}
                has_tokens = any(
                    name in lowered
                    for name in (
                        "input_tokens",
                        "inputtokens",
                        "prompt_tokens",
                        "output_tokens",
                        "outputtokens",
                    )
                )
                if not has_tokens:
                    continue
                lowered_name = table.lower()
                score = 0
                if "assistant_usage" in lowered_name:
                    score = 100
                elif "usage" in lowered_name:
                    score = 80
                elif "event" in lowered_name:
                    score = 60
                elif "token" in lowered_name:
                    score = 40
                if score:
                    candidates.append((score, table, lowered))
            if not candidates:
                return result
            candidates.sort(reverse=True, key=lambda item: item[0])
            _, table, lowered = candidates[0]

            def pick(*names: str) -> Optional[str]:
                for name in names:
                    if name in lowered:
                        return lowered[name]
                return None

            input_col = pick("input_tokens", "inputtokens", "prompt_tokens", "prompttokens")
            output_col = pick("output_tokens", "outputtokens", "completion_tokens")
            cached_col = pick("cache_read_tokens", "cached_input_tokens", "cached_tokens", "cachedtokens")
            cache_write_col = pick("cache_write_tokens", "cachecreationinputtokens")
            reasoning_col = pick("reasoning_tokens", "reasoningtokens")
            model_col = pick("model", "model_name", "modelname")
            ts_col = pick("timestamp", "created_at", "createdat", "ts", "time")
            session_col = pick("session_id", "sessionid", "thread_id", "threadid")
            id_col = pick("event_id", "eventid", "id")

            select_cols = [
                col
                for col in (
                    input_col,
                    output_col,
                    cached_col,
                    cache_write_col,
                    reasoning_col,
                    model_col,
                    ts_col,
                    session_col,
                    id_col,
                )
                if col
            ]
            if not select_cols:
                return result
            sql = 'SELECT {} FROM "{}"'.format(", ".join('"{}"'.format(c) for c in select_cols), table)
            rows = conn.execute(sql).fetchall()
            events: List[UsageEvent] = []
            for index, row in enumerate(rows):
                values = {col: row[i] for i, col in enumerate(select_cols)}
                input_total = safe_int(values.get(input_col)) if input_col else 0
                cached = safe_int(values.get(cached_col)) if cached_col else 0
                if cached > input_total:
                    cached = input_total
                output = safe_int(values.get(output_col)) if output_col else 0
                cache_write = safe_int(values.get(cache_write_col)) if cache_write_col else 0
                reasoning = safe_int(values.get(reasoning_col)) if reasoning_col else 0
                if input_total == cached == output == cache_write == 0:
                    continue
                session_id = safe_str(values.get(session_col)) if session_col else "copilot-sqlite"
                if not session_id:
                    session_id = "copilot-sqlite"
                ts = parse_ts(values.get(ts_col)) if ts_col else fallback_ts
                if ts is None:
                    ts = fallback_ts
                event_id = safe_str(values.get(id_col)) if id_col else ""
                events.append(
                    UsageEvent(
                        source=self.source,
                        event_key="{}:{}".format(session_id, event_id or "{}:{}".format(table, index)),
                        session_id=session_id,
                        ts=ts,
                        model=clean_model(values.get(model_col) if model_col else "copilot"),
                        input_tokens=max(0, input_total - cached),
                        output_tokens=output,
                        cache_read_tokens=cached,
                        cache_write_tokens=cache_write,
                        reasoning_tokens=reasoning,
                    )
                )
            events = dedupe_events(events, merge="max")
            result.events = events
            if events:
                result.sessions.append(
                    make_session_extra(self.source, "copilot-sqlite", title="Copilot 本地用量数据库")
                )
        except sqlite3.Error as exc:
            result.warnings.append("Copilot 数据库读取失败：{}".format(exc))
        finally:
            conn.close()
        return result
