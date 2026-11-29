from __future__ import annotations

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
    project_from_cwd,
)


class ClaudeCodeScanner(Scanner):
    source = "claude_code"
    label = "Claude Code"

    def discover(self, cfg: Dict[str, Any]):
        units = []
        seen = set()
        for root in self.roots(cfg):
            if not root.exists():
                continue
            for path in root.glob("**/*.jsonl"):
                if not path.is_file() or str(path) in seen:
                    continue
                seen.add(str(path))
                units.append(self.make_unit(path))
        return units

    def parse(self, unit) -> ParseResult:
        path = unit.paths[0]
        result = ParseResult()
        session_id = path.stem
        cwd = ""
        title = ""
        cost_state: Optional[Dict[str, Any]] = None
        events: List[UsageEvent] = []
        bad_lines = 0
        fallback_ts = unit.mtime_ns / 1_000_000_000.0 if unit.mtime_ns else 0.0

        for lineno, obj in iter_json_lines(path):
            if obj is None:
                bad_lines += 1
                continue
            sid = safe_str(obj.get("sessionId") or obj.get("session_id"))
            if sid:
                session_id = sid
            if obj.get("cwd"):
                cwd = safe_str(obj.get("cwd"))
            entry_type = safe_str(obj.get("type"))
            if entry_type == "ai-title":
                title = clean_title(obj.get("aiTitle") or obj.get("title") or title)
            elif entry_type == "summary":
                title = clean_title(obj.get("summary") or obj.get("title") or title)
            elif entry_type == "cost-state":
                cost_state = obj
            elif entry_type == "assistant":
                message = obj.get("message")
                usage = message.get("usage") if isinstance(message, dict) else None
                if not isinstance(usage, dict):
                    continue
                message_id = safe_str(message.get("id")) or safe_str(obj.get("uuid")) or "line-{}".format(lineno)
                model = clean_model(message.get("model") or "unknown")
                ts = parse_ts(obj.get("timestamp"))
                if ts is None:
                    ts = fallback_ts
                input_tokens = safe_int(usage.get("input_tokens"))
                output_tokens = safe_int(usage.get("output_tokens"))
                cache_read = safe_int(usage.get("cache_read_input_tokens"))
                cache_write = safe_int(usage.get("cache_creation_input_tokens"))
                cache_creation = usage.get("cache_creation")
                if not isinstance(cache_creation, dict):
                    cache_creation = {}
                cache_write_long = safe_int(cache_creation.get("ephemeral_1h_input_tokens"))
                cache_write_5m = safe_int(cache_creation.get("ephemeral_5m_input_tokens"))
                if cache_write == 0 and cache_write_long + cache_write_5m > 0:
                    cache_write = cache_write_long + cache_write_5m
                cache_write_long = min(cache_write_long, cache_write)
                output_details = usage.get("output_tokens_details")
                reasoning = safe_int(
                    output_details.get("thinking_tokens") if isinstance(output_details, dict) else 0
                )
                project_path, project_name = project_from_cwd(cwd)
                events.append(
                    UsageEvent(
                        source=self.source,
                        event_key="{}:{}".format(session_id, message_id),
                        session_id=session_id,
                        ts=ts,
                        model=model,
                        project_path=project_path,
                        project_name=project_name,
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                        cache_read_tokens=cache_read,
                        cache_write_tokens=cache_write,
                        cache_write_long_tokens=cache_write_long,
                        reasoning_tokens=reasoning,
                    )
                )

        events = dedupe_events(events, merge="max")

        # Very old/aborted transcripts can have a cost-state but no assistant
        # rows. The session totals are still useful, so synthesize one event per
        # model only when there is nothing else to count.
        if not events and isinstance(cost_state, dict):
            model_usage = cost_state.get("modelUsage")
            if isinstance(model_usage, dict):
                synthetic_ts = parse_ts(cost_state.get("startTime")) or fallback_ts
                project_path, project_name = project_from_cwd(cwd)
                for model_name, usage in model_usage.items():
                    if not isinstance(usage, dict):
                        continue
                    cache_write = safe_int(usage.get("cacheCreationInputTokens"))
                    cache_write_long = min(
                        safe_int(usage.get("cacheCreationEphemeral1hInputTokens")), cache_write
                    )
                    events.append(
                        UsageEvent(
                            source=self.source,
                            event_key="{}:cost-state:{}".format(session_id, model_name),
                            session_id=session_id,
                            ts=synthetic_ts,
                            model=clean_model(model_name),
                            project_path=project_path,
                            project_name=project_name,
                            input_tokens=safe_int(usage.get("inputTokens")),
                            output_tokens=safe_int(usage.get("outputTokens")),
                            cache_read_tokens=safe_int(usage.get("cacheReadInputTokens")),
                            cache_write_tokens=cache_write,
                            cache_write_long_tokens=cache_write_long,
                            reasoning_tokens=safe_int(usage.get("thinkingTokens")),
                        )
                    )
                events = dedupe_events(events, merge="max")

        if not title and isinstance(cost_state, dict):
            title = ""

        source_cost = None
        source_tokens = None
        if isinstance(cost_state, dict):
            try:
                source_cost = float(cost_state.get("totalCostUSD"))
            except (TypeError, ValueError):
                source_cost = None
            source_tokens = cost_state.get("modelUsage")

        if events or source_cost is not None:
            result.sessions.append(
                make_session_extra(
                    self.source,
                    session_id,
                    title=title,
                    source_cost_usd=source_cost,
                    source_tokens=source_tokens,
                )
            )
        result.events = events
        result.skipped = bad_lines
        if bad_lines:
            result.warnings.append("Claude Code 日志中有 {} 行无法解析".format(bad_lines))
        return result
