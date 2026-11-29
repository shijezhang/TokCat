from __future__ import annotations

import bisect
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..util import clean_title, parse_ts, safe_int, safe_str
from .base import (
    ParseResult,
    Scanner,
    UsageEvent,
    clean_model,
    dedupe_events,
    iter_json_lines,
    make_session_extra,
    project_from_cwd,
)


def _usage_values(usage: Dict[str, Any]) -> Optional[Dict[str, int]]:
    if not isinstance(usage, dict) or not usage:
        return None
    input_total = safe_int(usage.get("input_tokens"))
    cached = min(safe_int(usage.get("cached_input_tokens")), input_total)
    cache_write = safe_int(usage.get("cache_write_input_tokens"))
    output = safe_int(usage.get("output_tokens"))
    reasoning = safe_int(usage.get("reasoning_output_tokens"))
    if input_total == 0 and cached == 0 and cache_write == 0 and output == 0:
        return None
    return {
        "input": max(0, input_total - cached),
        "cache_read": cached,
        "cache_write": cache_write,
        "output": output,
        "reasoning": reasoning,
    }


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                text = item.get("text") or item.get("content")
                if isinstance(text, str):
                    parts.append(text)
        return " ".join(parts)
    return ""


def _usable_title(text: str) -> str:
    cleaned = clean_title(text)
    lowered = cleaned.lower()
    if not cleaned:
        return ""
    instruction_markers = (
        "# agents.md",
        "agents.md instructions",
        "<environment_context>",
        "<user_instructions>",
        "<permissions",
        "<collaboration_mode>",
        "you are codex",
        "you are an ai assistant",
    )
    if any(lowered.startswith(marker) or marker in lowered for marker in instruction_markers):
        return ""
    if len(cleaned) > 160:
        return ""
    return cleaned


class CodexScanner(Scanner):
    source = "codex"
    label = "Codex CLI"

    def discover(self, cfg: Dict[str, Any]):
        units = []
        seen = set()
        for root in self.roots(cfg):
            if not root.exists():
                continue
            if root.name == "sessions":
                candidates = root.glob("**/rollout-*.jsonl*")
            else:
                candidates = root.glob("rollout-*.jsonl*")
            for path in candidates:
                if not path.is_file():
                    continue
                lower = path.name.lower()
                if not lower.endswith((".jsonl", ".zst", ".zstd")):
                    continue
                if str(path) in seen:
                    continue
                seen.add(str(path))
                units.append(self.make_unit(path))
        return units

    def parse(self, unit) -> ParseResult:
        path = unit.paths[0]
        result = ParseResult()
        fallback_ts = unit.mtime_ns / 1_000_000_000.0 if unit.mtime_ns else 0.0
        session_id = path.name
        # rollout-<timestamp>-<uuid>.jsonl[.zst]
        stem = path.name
        for suffix in (".jsonl.zst", ".jsonl.zstd", ".jsonl", ".zst", ".zstd"):
            if stem.endswith(suffix):
                stem = stem[: -len(suffix)]
                break
        parts = stem.split("-")
        if len(parts) >= 3:
            # UUID is the last five dash-separated groups.
            session_id = "-".join(parts[-5:]) if len(parts[-5]) else stem

        cwd = ""
        title = ""
        contexts: List[Dict[str, Any]] = []
        records: List[Tuple[int, Dict[str, Any]]] = []
        bad_lines = 0
        last_thread_usage: Any = None

        for lineno, obj in iter_json_lines(path):
            if obj is None:
                bad_lines += 1
                continue
            entry_type = safe_str(obj.get("type"))
            payload = obj.get("payload")
            if not isinstance(payload, dict):
                payload = {}
            if entry_type == "session_meta":
                meta_id = safe_str(payload.get("session_id") or payload.get("id"))
                if meta_id:
                    session_id = meta_id
                cwd = safe_str(payload.get("cwd")) or cwd
            elif entry_type == "turn_context":
                context = {
                    "ts": parse_ts(obj.get("timestamp")) or fallback_ts,
                    "turn_id": safe_str(payload.get("turn_id")),
                    "model": clean_model(payload.get("model") or "unknown"),
                    "cwd": safe_str(payload.get("cwd")),
                }
                contexts.append(context)
                cwd = context["cwd"] or cwd
            elif entry_type == "token_usage_record":
                usage = payload.get("usage")
                if isinstance(usage, dict):
                    records.append((lineno, obj))
                if isinstance(payload.get("thread_token_usage"), dict):
                    last_thread_usage = payload.get("thread_token_usage")
            elif entry_type == "event_msg":
                event_type = safe_str(payload.get("type"))
                if event_type == "token_count":
                    info = payload.get("info")
                    if isinstance(info, dict):
                        usage = info.get("last_token_usage") or payload.get("last_token_usage")
                        if isinstance(usage, dict):
                            adapted = dict(obj)
                            adapted_payload = dict(payload)
                            adapted_payload["usage"] = usage
                            adapted["payload"] = adapted_payload
                            records.append((lineno, adapted))
                        total = info.get("total_token_usage")
                        if isinstance(total, dict):
                            last_thread_usage = total
                elif event_type in ("user_message", "user_message_delta"):
                    text = payload.get("message") or payload.get("text")
                    if not title:
                        title = _usable_title(_content_text(text))
            elif entry_type == "response_item":
                if not title:
                    role = safe_str(payload.get("role"))
                    if role == "user":
                        title = _usable_title(_content_text(payload.get("content")))

        contexts.sort(key=lambda item: item.get("ts") or 0.0)
        context_ts = [item.get("ts") or 0.0 for item in contexts]
        turn_models = {}
        for context in contexts:
            turn_id = context.get("turn_id")
            if turn_id:
                turn_models[turn_id] = context.get("model")
        model_counts: Dict[str, int] = {}
        for context in contexts:
            model = context.get("model") or "unknown"
            model_counts[model] = model_counts.get(model, 0) + 1
        dominant_model = max(model_counts, key=model_counts.get) if model_counts else "unknown"

        def pick_context(ts: float, turn_id: str) -> Dict[str, Any]:
            if turn_id and turn_id in turn_models:
                for context in contexts:
                    if context.get("turn_id") == turn_id:
                        return context
            if contexts:
                index = bisect.bisect_right(context_ts, ts) - 1
                if index < 0:
                    index = 0
                return contexts[index]
            return {}

        events: List[UsageEvent] = []
        for lineno, record in records:
            payload = record.get("payload") or {}
            usage = payload.get("usage")
            values = _usage_values(usage)
            if values is None:
                continue
            ts = parse_ts(record.get("timestamp")) or fallback_ts
            turn_id = safe_str(payload.get("turn_id"))
            context = pick_context(ts, turn_id)
            # A Codex rollout file is one thread. thread_id keeps separate
            # conversations separate even when they share a parent session_id.
            event_session = safe_str(
                payload.get("thread_id") or payload.get("session_id") or session_id
            )
            model = turn_models.get(turn_id) or context.get("model") or dominant_model
            event_cwd = context.get("cwd") or cwd
            project_path, project_name = project_from_cwd(event_cwd)
            response_id = safe_str(payload.get("response_id"))
            # Fallback keys must be unique per rollout file: older records have
            # no response_id and session ids repeat across many files.
            event_key = "{}:{}".format(
                path.name, response_id or "line:{}".format(lineno)
            )
            events.append(
                UsageEvent(
                    source=self.source,
                    event_key=event_key,
                    session_id=event_session,
                    ts=ts,
                    model=clean_model(model),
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
        primary_session = session_id
        if events:
            counts: Dict[str, int] = {}
            for event in events:
                counts[event.session_id] = counts.get(event.session_id, 0) + 1
            primary_session = max(counts, key=counts.get)

        if not events and isinstance(last_thread_usage, dict):
            values = _usage_values(last_thread_usage)
            if values:
                project_path, project_name = project_from_cwd(cwd)
                events.append(
                    UsageEvent(
                        source=self.source,
                        event_key="{}:thread-total".format(path.name),
                        session_id=primary_session,
                        ts=fallback_ts,
                        model=dominant_model,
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
            result.sessions.append(
                make_session_extra(
                    self.source,
                    primary_session,
                    title=title,
                    source_cost_usd=None,
                    source_tokens=last_thread_usage,
                )
            )
        result.events = events
        result.skipped = bad_lines
        if bad_lines:
            result.warnings.append("Codex 日志中有 {} 行无法解析".format(bad_lines))
        return result
