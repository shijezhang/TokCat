from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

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
)


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                text = item.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return " ".join(parts)
    return ""


def _token_values(tokens: Any) -> Optional[Dict[str, int]]:
    if not isinstance(tokens, dict):
        return None
    input_total = safe_int(
        tokens.get("input") if "input" in tokens else tokens.get("promptTokenCount")
    )
    cached = safe_int(
        tokens.get("cached") if "cached" in tokens else tokens.get("cachedContentTokenCount")
    )
    output = safe_int(
        tokens.get("output") if "output" in tokens else tokens.get("candidatesTokenCount")
    )
    thoughts = safe_int(
        tokens.get("thoughts") if "thoughts" in tokens else tokens.get("thoughtsTokenCount")
    )
    if cached > input_total:
        cached = input_total
    if input_total == 0 and output == 0 and thoughts == 0 and cached == 0:
        return None
    return {
        "input": max(0, input_total - cached),
        "cache_read": cached,
        "output": output + thoughts,
        "reasoning": thoughts,
    }


class GeminiCliScanner(Scanner):
    source = "gemini_cli"
    label = "Gemini CLI"

    def discover(self, cfg: Dict[str, Any]):
        units = []
        seen = set()
        for root in self.roots(cfg):
            if not root.exists():
                continue
            candidates = list(root.glob("**/chats/session-*.json*"))
            if root.name.lower() == "sessions":
                candidates += list(root.glob("**/session-*.json*"))
            for path in candidates:
                if not path.is_file():
                    continue
                lower = str(path).lower()
                if "/node_modules/" in lower or "/antigravity" in lower or "/config/" in lower:
                    continue
                if not path.name.lower().endswith((".json", ".jsonl")):
                    continue
                if str(path) in seen:
                    continue
                seen.add(str(path))
                units.append(self.make_unit(path))
        return units

    def parse(self, unit) -> ParseResult:
        path = unit.paths[0]
        result = ParseResult()
        session: Dict[str, Any] = {}
        messages: List[Dict[str, Any]] = []
        bad_lines = 0

        try:
            if path.name.lower().endswith(".jsonl"):
                for lineno, obj in iter_json_lines(path):
                    if obj is None:
                        bad_lines += 1
                        continue
                    if isinstance(obj.get("messages"), list):
                        session = dict(obj)
                        messages = list(obj.get("messages") or [])
                    elif isinstance(obj.get("message"), dict):
                        messages.append(obj["message"])
                    elif obj.get("tokens") or obj.get("usageMetadata"):
                        messages.append(obj)
            else:
                with open_text(path) as handle:
                    loaded = json.load(handle)
                if isinstance(loaded, dict):
                    session = loaded
                    messages = list(loaded.get("messages") or [])
                elif isinstance(loaded, list):
                    messages = [item for item in loaded if isinstance(item, dict)]
        except Exception as exc:
            result.warnings.append("Gemini 会话无法读取：{}".format(exc))
            return result

        session_id = safe_str(session.get("sessionId") or session.get("id") or path.stem)
        cwd = safe_str(
            session.get("cwd")
            or session.get("workspace")
            or session.get("projectRoot")
            or session.get("projectPath")
        )
        project_hash = safe_str(session.get("projectHash") or session.get("project"))
        start_ts = parse_ts(session.get("startTime")) or parse_ts(unit.mtime_ns / 1_000_000_000.0)
        session_model = clean_model(session.get("model") or "gemini")
        title = clean_title(session.get("title") or session.get("summary") or "")

        if not cwd and project_hash:
            cwd = project_hash
        project_path, project_name = project_from_cwd(cwd)

        events: List[UsageEvent] = []
        for index, message in enumerate(messages):
            role = safe_str(message.get("type") or message.get("role")).lower()
            if role not in ("gemini", "model", "assistant", ""):
                if role in ("user", "info", "error"):
                    if role == "user" and not title:
                        title = clean_title(_content_text(message.get("content")))
                    continue
            tokens = message.get("tokens") or message.get("usageMetadata") or message.get("usage")
            values = _token_values(tokens)
            if values is None:
                continue
            message_id = safe_str(message.get("id"))
            event_key = "{}:{}".format(session_id, message_id or index)
            ts = (
                parse_ts(message.get("timestamp"))
                or parse_ts(message.get("createTime"))
                or start_ts
                or 0.0
            )
            model = clean_model(message.get("model") or session_model)
            events.append(
                UsageEvent(
                    source=self.source,
                    event_key=event_key,
                    session_id=session_id,
                    ts=ts,
                    model=model,
                    project_path=project_path or project_hash,
                    project_name=project_name or ("项目 " + project_hash[:8] if project_hash else ""),
                    input_tokens=values["input"],
                    output_tokens=values["output"],
                    cache_read_tokens=values["cache_read"],
                    reasoning_tokens=values["reasoning"],
                )
            )

        events = dedupe_events(events, merge="max")

        # Some builds keep one usage block on the session itself.
        if not events:
            values = _token_values(session.get("usageMetadata") or session.get("tokens"))
            if values:
                events.append(
                    UsageEvent(
                        source=self.source,
                        event_key="{}:session-usage".format(session_id),
                        session_id=session_id,
                        ts=parse_ts(session.get("lastUpdated")) or start_ts or 0.0,
                        model=session_model,
                        project_path=project_path or project_hash,
                        project_name=project_name,
                        input_tokens=values["input"],
                        output_tokens=values["output"],
                        cache_read_tokens=values["cache_read"],
                        reasoning_tokens=values["reasoning"],
                    )
                )

        if events:
            result.sessions.append(
                make_session_extra(self.source, session_id, title=title, source_cost_usd=None)
            )
        result.events = events
        result.skipped = bad_lines
        if bad_lines:
            result.warnings.append("Gemini 会话中有 {} 行无法解析".format(bad_lines))
        return result
