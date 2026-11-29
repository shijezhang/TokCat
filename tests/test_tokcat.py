from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "vendor"))

import zstandard  # noqa: E402

from tokcat import config, db  # noqa: E402
from tokcat.aggregate import build_heatmap, glance, summarize, timeseries  # noqa: E402
from tokcat.indexer import IndexManager  # noqa: E402
from tokcat.pricing import DEFAULT_PRICES, PriceBook  # noqa: E402
from tokcat.scanners.base import UsageEvent, file_unit, multi_unit  # noqa: E402
from tokcat.scanners.claude_code import ClaudeCodeScanner  # noqa: E402
from tokcat.scanners.codex import CodexScanner  # noqa: E402
from tokcat.scanners.copilot_cli import CopilotCliScanner  # noqa: E402
from tokcat.scanners.deepseek_harness import DeepSeekHarnessScanner  # noqa: E402
from tokcat.scanners.gemini_cli import GeminiCliScanner  # noqa: E402
from tokcat.util import resolve_range  # noqa: E402


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def write_jsonl(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
        encoding="utf-8",
    )


def write_zstd_jsonl(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n"
    path.write_bytes(zstandard.ZstdCompressor().compress(payload.encode("utf-8")))


class ClaudeCodeParserTests(unittest.TestCase):
    def test_dedupes_stream_snapshots_and_reads_cost_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "projects" / "demo" / "session.jsonl"
            usage = {
                "input_tokens": 100,
                "output_tokens": 20,
                "cache_creation_input_tokens": 30,
                "cache_read_input_tokens": 400,
                "cache_creation": {"ephemeral_5m_input_tokens": 30, "ephemeral_1h_input_tokens": 0},
                "output_tokens_details": {"thinking_tokens": 5},
            }
            rows = [
                {
                    "type": "assistant",
                    "sessionId": "s1",
                    "cwd": "/tmp/demo",
                    "timestamp": "2026-11-28T12:00:00Z",
                    "message": {"id": "m1", "model": "claude-opus-5-5", "usage": usage},
                },
                {
                    "type": "assistant",
                    "sessionId": "s1",
                    "cwd": "/tmp/demo",
                    "timestamp": "2026-11-28T12:00:01Z",
                    "message": {"id": "m1", "model": "claude-opus-5-5", "usage": usage},
                },
                {
                    "type": "assistant",
                    "sessionId": "s1",
                    "cwd": "/tmp/demo",
                    "timestamp": "2026-11-28T12:00:02Z",
                    "message": {
                        "id": "m2",
                        "model": "claude-opus-5-5",
                        "usage": {
                            "input_tokens": 10,
                            "output_tokens": 2,
                            "cache_creation_input_tokens": 0,
                            "cache_read_input_tokens": 20,
                        },
                    },
                },
                {"type": "ai-title", "sessionId": "s1", "aiTitle": "测试会话"},
                {
                    "type": "cost-state",
                    "sessionId": "s1",
                    "totalCostUSD": 0.5,
                    "modelUsage": {"claude-opus-5-5": {"inputTokens": 110}},
                },
            ]
            write_jsonl(path, rows)
            scanner = ClaudeCodeScanner()
            result = scanner.parse(file_unit("claude_code", path))
            self.assertEqual(len(result.events), 2)
            event = {item.event_key: item for item in result.events}["s1:m1"]
            self.assertEqual(event.input_tokens, 100)
            self.assertEqual(event.output_tokens, 20)
            self.assertEqual(event.cache_read_tokens, 400)
            self.assertEqual(event.cache_write_tokens, 30)
            self.assertEqual(event.reasoning_tokens, 5)
            self.assertEqual(event.project_name, "demo")
            self.assertEqual(result.sessions[0].title, "测试会话")
            self.assertAlmostEqual(result.sessions[0].source_cost_usd, 0.5)


class CodexParserTests(unittest.TestCase):
    def test_thread_session_cached_split_and_model_mapping(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sessions" / "2026" / "11" / "28" / "rollout-2026-11-28T12-00-00-abc.jsonl"
            rows = [
                {
                    "timestamp": "2026-11-28T12:00:00Z",
                    "type": "session_meta",
                    "payload": {"session_id": "parent-1", "cwd": "/tmp/proj"},
                },
                {
                    "timestamp": "2026-11-28T12:00:01Z",
                    "type": "turn_context",
                    "payload": {"turn_id": "t1", "model": "gpt-6.2-sol", "cwd": "/tmp/proj"},
                },
                {
                    "timestamp": "2026-11-28T12:00:02Z",
                    "type": "token_usage_record",
                    "payload": {
                        "thread_id": "thread-1",
                        "turn_id": "t1",
                        "response_id": "resp-1",
                        "usage": {
                            "input_tokens": 1000,
                            "cached_input_tokens": 800,
                            "cache_write_input_tokens": 0,
                            "output_tokens": 50,
                            "reasoning_output_tokens": 10,
                        },
                    },
                },
                {
                    "timestamp": "2026-11-28T12:00:03Z",
                    "type": "token_usage_record",
                    "payload": {
                        "thread_id": "thread-1",
                        "turn_id": "t1",
                        "usage": {
                            "input_tokens": 500,
                            "cached_input_tokens": 100,
                            "output_tokens": 5,
                        },
                    },
                },
                {
                    "timestamp": "2026-11-28T12:00:04Z",
                    "type": "response_item",
                    "payload": {
                        "role": "user",
                        "content": [{"text": "# AGENTS.md instructions for /tmp/proj"}],
                    },
                },
            ]
            write_jsonl(path, rows)
            scanner = CodexScanner()
            result = scanner.parse(file_unit("codex", path))
            self.assertEqual(len(result.events), 2)
            first = next(event for event in result.events if event.event_key.endswith("resp-1"))
            self.assertEqual(first.session_id, "thread-1")
            self.assertEqual(first.model, "gpt-6.2-sol")
            self.assertEqual(first.input_tokens, 200)
            self.assertEqual(first.cache_read_tokens, 800)
            self.assertEqual(first.output_tokens, 50)
            self.assertEqual(first.reasoning_tokens, 10)
            self.assertEqual(first.project_name, "proj")
            second = next(event for event in result.events if event.event_key.endswith("line:4"))
            self.assertEqual(second.input_tokens, 400)
            self.assertEqual(second.cache_read_tokens, 100)
            self.assertEqual(second.session_id, "thread-1")
            self.assertEqual(result.sessions[0].session_id, "thread-1")
            self.assertEqual(result.sessions[0].title, "")


class DeepSeekHarnessParserTests(unittest.TestCase):
    def _projcache(self, path: Path, totals=None, last_prompt=None):
        record = {
            "version": 7,
            "record": {
                "identity": {"cwd": "/tmp/dsh-proj", "createdAt": 1795500000000},
                "rows": {
                    "title": {"val": "DSH 测试会话"},
                    "modelSelection": {"val": {"lastUsed": {"model": "deepseek-flash"}}},
                    "tokenUsage": {"val": {"totals": totals or {}}},
                    "sessionListMetadata": {"val": {"lastPromptAt": last_prompt}},
                },
            },
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")

    def test_parses_zstd_events_and_projcache(self):
        with tempfile.TemporaryDirectory() as tmp:
            session_file = Path(tmp) / "sessions" / "proj" / "session-1" / "session.v4.jsonl.zstd"
            cache_file = Path(tmp) / "storages" / "session_projcache" / "sessions" / "session-1.json"
            rows = [
                {
                    "type": "session",
                    "version": 4,
                    "id": "session-1",
                    "createdAt": 1795500000000,
                    "cwd": "/tmp/dsh-proj",
                },
                {
                    "type": "model/selection",
                    "seq": 0,
                    "time": 1795500001000,
                    "data": {"model": "deepseek-flash"},
                },
                {
                    "type": "assistant/message",
                    "seq": 1,
                    "time": 1795500002000,
                    "data": {
                        "turn": 1,
                        "step": 1,
                        "message": {"model": "deepseek-flash"},
                        "usage": {
                            "uncachedInputTokens": 100,
                            "outputTokens": 20,
                            "cacheReadTokens": 300,
                            "cacheWriteTokens": 5,
                        },
                    },
                },
                {
                    "type": "compaction/summary",
                    "seq": 2,
                    "time": 1795500003000,
                    "data": {
                        "model": "deepseek-v4-pro",
                        "usage": {
                            "uncachedInputTokens": 10,
                            "outputTokens": 2,
                            "cacheReadTokens": 0,
                            "cacheWriteTokens": 0,
                        },
                    },
                },
            ]
            write_zstd_jsonl(session_file, rows)
            self._projcache(
                cache_file,
                totals={
                    "uncachedInputTokens": 110,
                    "outputTokens": 22,
                    "cacheReadTokens": 300,
                    "cacheWriteTokens": 5,
                },
                last_prompt=1795500004000,
            )
            unit = multi_unit(
                "deepseek_harness",
                str(session_file),
                [session_file, cache_file],
                meta={"session_name": "session-1", "projcache": str(cache_file)},
            )
            result = DeepSeekHarnessScanner().parse(unit)
            self.assertEqual(len(result.events), 2)
            first = next(event for event in result.events if event.event_key.endswith(":1"))
            self.assertEqual(first.input_tokens, 100)
            self.assertEqual(first.output_tokens, 20)
            self.assertEqual(first.cache_read_tokens, 300)
            self.assertEqual(first.cache_write_tokens, 5)
            self.assertEqual(first.model, "deepseek-flash")
            self.assertEqual(first.project_name, "dsh-proj")
            second = next(event for event in result.events if event.event_key.endswith(":2"))
            self.assertEqual(second.model, "deepseek-v4-pro")
            self.assertEqual(result.sessions[0].title, "DSH 测试会话")

    def test_projcache_only_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_file = Path(tmp) / "session-1.json"
            self._projcache(
                cache_file,
                totals={
                    "uncachedInputTokens": 50,
                    "outputTokens": 5,
                    "cacheReadTokens": 10,
                    "cacheWriteTokens": 0,
                },
                last_prompt=1795500004000,
            )
            unit = multi_unit(
                "deepseek_harness",
                str(cache_file),
                [cache_file],
                meta={"session_name": "session-1", "projcache": str(cache_file)},
            )
            result = DeepSeekHarnessScanner().parse(unit)
            self.assertEqual(len(result.events), 1)
            event = result.events[0]
            self.assertEqual(event.input_tokens, 50)
            self.assertEqual(event.output_tokens, 5)
            self.assertEqual(event.cache_read_tokens, 10)
            self.assertAlmostEqual(event.ts, 1795500004.0)


class GeminiParserTests(unittest.TestCase):
    def test_merges_stream_snapshots_and_counts_thoughts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tmp" / "proj" / "chats" / "session-1.json"
            payload = {
                "sessionId": "g1",
                "cwd": "/tmp/gemini-proj",
                "startTime": "2026-11-28T12:00:00Z",
                "messages": [
                    {"type": "user", "content": "修复登录问题", "timestamp": "2026-11-28T12:00:00Z"},
                    {
                        "type": "gemini",
                        "id": "m1",
                        "model": "gemini-3-pro",
                        "timestamp": "2026-11-28T12:00:01Z",
                        "tokens": {"input": 1000, "output": 100, "cached": 200, "thoughts": 50},
                    },
                    {
                        "type": "gemini",
                        "id": "m1",
                        "model": "gemini-3-pro",
                        "timestamp": "2026-11-28T12:00:02Z",
                        "tokens": {"input": 1200, "output": 120, "cached": 300, "thoughts": 60},
                    },
                    {
                        "type": "gemini",
                        "id": "m2",
                        "model": "gemini-3-pro",
                        "timestamp": "2026-11-28T12:00:03Z",
                        "tokens": {"input": 100, "output": 10, "cached": 0, "thoughts": 0},
                    },
                ],
            }
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            result = GeminiCliScanner().parse(file_unit("gemini_cli", path))
            self.assertEqual(len(result.events), 2)
            first = next(event for event in result.events if event.event_key.endswith(":m1"))
            self.assertEqual(first.input_tokens, 900)
            self.assertEqual(first.cache_read_tokens, 300)
            self.assertEqual(first.output_tokens, 180)
            self.assertEqual(first.reasoning_tokens, 60)
            self.assertEqual(first.project_name, "gemini-proj")
            self.assertEqual(result.sessions[0].title, "修复登录问题")


class CopilotParserTests(unittest.TestCase):
    def test_event_usage_and_shutdown_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            session_dir = Path(tmp) / "session-state" / "session-a"
            events_path = session_dir / "events.jsonl"
            rows = [
                {
                    "type": "session.start",
                    "timestamp": "2026-11-28T12:00:00Z",
                    "data": {"sessionId": "a", "cwd": "/tmp/copilot-proj", "selectedModel": "gpt-5"},
                },
                {
                    "type": "user.message",
                    "timestamp": "2026-11-28T12:00:01Z",
                    "data": {"content": "修复单元测试"},
                },
                {
                    "type": "assistant.usage",
                    "timestamp": "2026-11-28T12:00:02Z",
                    "data": {
                        "model": "gpt-6.2-sol",
                        "usage": {
                            "input_tokens": 1000,
                            "cached_input_tokens": 400,
                            "output_tokens": 50,
                        },
                    },
                },
                {
                    "type": "session.shutdown",
                    "timestamp": "2026-11-28T12:00:03Z",
                    "data": {
                        "modelMetrics": {
                            "gpt-6.2-sol": {"input_tokens": 9999, "output_tokens": 999}
                        }
                    },
                },
            ]
            write_jsonl(events_path, rows)
            result = CopilotCliScanner().parse(file_unit("copilot_cli", events_path))
            self.assertEqual(len(result.events), 1)
            event = result.events[0]
            self.assertEqual(event.input_tokens, 600)
            self.assertEqual(event.cache_read_tokens, 400)
            self.assertEqual(event.output_tokens, 50)
            self.assertEqual(event.model, "gpt-6.2-sol")
            self.assertEqual(result.sessions[0].title, "修复单元测试")

            session_dir_b = Path(tmp) / "session-state" / "session-b"
            events_path_b = session_dir_b / "events.jsonl"
            write_jsonl(
                events_path_b,
                [
                    {
                        "type": "session.start",
                        "timestamp": "2026-11-28T12:00:00Z",
                        "data": {"sessionId": "b", "cwd": "/tmp/copilot-proj", "selectedModel": "gpt-5"},
                    },
                    {
                        "type": "session.shutdown",
                        "timestamp": "2026-11-28T12:00:03Z",
                        "data": {
                            "modelMetrics": {
                                "gpt-6.2-sol": {"input_tokens": 900, "output_tokens": 90}
                            }
                        },
                    },
                ],
            )
            result_b = CopilotCliScanner().parse(file_unit("copilot_cli", events_path_b))
            self.assertEqual(len(result_b.events), 1)
            self.assertEqual(result_b.events[0].input_tokens, 900)
            self.assertEqual(result_b.events[0].output_tokens, 90)


class PricingTests(unittest.TestCase):
    def setUp(self):
        self.book = PriceBook(DEFAULT_PRICES)

    def test_wildcard_and_bracket_suffix(self):
        rule = self.book.find_rule("deepseek-flash[1m]")
        self.assertIsNotNone(rule)
        self.assertEqual(rule["match"], "deepseek-flash*")

    def test_provider_prefix_is_ignored(self):
        rule = self.book.find_rule("openai/gpt-6.2-sol")
        self.assertIsNotNone(rule)
        self.assertEqual(rule["match"], "gpt-6.2-sol")

    def test_deepseek_peak_and_offpeak(self):
        saturday = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc).timestamp()
        monday_peak = datetime(2026, 11, 30, 2, 0, tzinfo=timezone.utc).timestamp()
        event = {
            "model": "deepseek-flash",
            "ts": saturday,
            "input_tokens": 1_000_000,
            "output_tokens": 0,
            "cache_read_tokens": 0,
            "cache_write_tokens": 0,
        }
        self.assertAlmostEqual(self.book.cost(event), 0.15, places=6)
        peak = dict(event, ts=monday_peak)
        self.assertAlmostEqual(self.book.cost(peak), 0.30, places=6)

    def test_anthropic_cache_read_rate(self):
        event = {
            "model": "claude-opus-5-5",
            "ts": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_read_tokens": 1_000_000,
            "cache_write_tokens": 0,
        }
        self.assertAlmostEqual(self.book.cost(event), 0.20, places=6)

    def test_openai_long_context_tier(self):
        event = {
            "model": "gpt-6.2-sol",
            "ts": 0,
            "input_tokens": 300_000,
            "output_tokens": 10_000,
            "cache_read_tokens": 0,
            "cache_write_tokens": 0,
        }
        self.assertAlmostEqual(self.book.cost(event), 1.35, places=6)

    def test_unknown_model_is_unpriced(self):
        event = {
            "model": "some-unknown-model",
            "ts": 0,
            "input_tokens": 1000,
            "output_tokens": 100,
            "cache_read_tokens": 0,
            "cache_write_tokens": 0,
        }
        self.assertIsNone(self.book.cost(event))
        info = self.book.cost_and_coverage([event])
        self.assertEqual(info["coverage"], 0.0)


class AggregateTests(unittest.TestCase):
    def test_summary_and_buckets(self):
        book = PriceBook(DEFAULT_PRICES)
        now = datetime(2026, 11, 29, 12, 0).timestamp()
        range_info = resolve_range("30d", now=now)
        events = [
            {
                "source": "codex",
                "session_id": "s1",
                "ts": datetime(2026, 11, 28, 12, 0).timestamp(),
                "model": "gpt-6.2-sol",
                "input_tokens": 100,
                "output_tokens": 10,
                "cache_read_tokens": 0,
                "cache_write_tokens": 0,
            },
            {
                "source": "claude_code",
                "session_id": "s2",
                "ts": datetime(2026, 11, 29, 12, 0).timestamp(),
                "model": "claude-opus-5-5",
                "input_tokens": 0,
                "output_tokens": 5,
                "cache_read_tokens": 1000,
                "cache_write_tokens": 0,
            },
        ]
        summary = summarize(events, book)
        self.assertEqual(summary["total_tokens"], 1115)
        self.assertEqual(summary["sessions"], 2)
        series = timeseries(events, range_info, "day", book)
        self.assertEqual(series["granularity"], "day")
        self.assertEqual(len(series["buckets"]), 30)
        non_zero = [bucket for bucket in series["buckets"] if bucket["total_tokens"]]
        self.assertEqual(len(non_zero), 2)

    def test_explicit_hour_is_coerced_for_long_ranges(self):
        now = datetime(2026, 11, 29, 12, 0).timestamp()
        range_info = resolve_range("30d", now=now, granularity="hour")
        self.assertEqual(range_info.granularity, "day")
        today = resolve_range("today", now=now, granularity="hour")
        self.assertEqual(today.granularity, "hour")


class HeatmapTests(unittest.TestCase):
    def test_fixed_window_days_streak_and_filters(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "heatmap.db"
            with mock.patch.object(config, "DB_PATH", db_path):
                db.init_db()
                conn = db.connect()
                now = datetime(2026, 11, 29, 12, 0).timestamp()
                rows = [
                    UsageEvent(
                        source="codex",
                        event_key="h1",
                        session_id="s1",
                        ts=datetime(2026, 11, 27, 12, 0).timestamp(),
                        model="gpt-6.2-sol",
                        input_tokens=100,
                        output_tokens=10,
                    ).to_row("heatmap-test"),
                    UsageEvent(
                        source="codex",
                        event_key="h2",
                        session_id="s1",
                        ts=datetime(2026, 11, 28, 12, 0).timestamp(),
                        model="gpt-6.2-sol",
                        input_tokens=200,
                    ).to_row("heatmap-test"),
                    UsageEvent(
                        source="claude_code",
                        event_key="h3",
                        session_id="s2",
                        ts=datetime(2026, 11, 29, 12, 0).timestamp(),
                        model="claude-opus-5-5",
                        input_tokens=300,
                    ).to_row("heatmap-test"),
                ]
                db.insert_events(conn, rows)
                conn.commit()
                book = PriceBook(DEFAULT_PRICES)
                heatmap = build_heatmap(conn, book, now=now)
                self.assertEqual(heatmap["weeks"], 52)
                self.assertEqual(heatmap["grid_end"], "2026-11-29")
                self.assertEqual(heatmap["today"], "2026-11-29")
                self.assertEqual(heatmap["active_days"], 3)
                self.assertEqual(heatmap["total_tokens"], 610)
                self.assertEqual(heatmap["longest_streak"], 3)
                self.assertEqual(heatmap["max_day"]["date"], "2026-11-29")
                self.assertEqual(heatmap["days"]["2026-11-27"]["sessions"], 1)
                self.assertEqual(heatmap["days"]["2026-11-27"]["events"], 1)
                self.assertAlmostEqual(heatmap["days"]["2026-11-27"]["cost_coverage"], 1.0)

                claude = build_heatmap(conn, book, source="claude_code", now=now)
                self.assertEqual(claude["active_days"], 1)
                self.assertEqual(claude["total_tokens"], 300)

                empty = build_heatmap(conn, book, source="gemini_cli", now=now)
                self.assertEqual(empty["active_days"], 0)
                self.assertEqual(empty["total_tokens"], 0)
                self.assertIsNone(empty["max_day"])
                conn.close()


class GlanceTests(unittest.TestCase):
    def test_glance_ranges_and_14_days(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "glance.db"
            with mock.patch.object(config, "DB_PATH", db_path):
                db.init_db()
                conn = db.connect()
                now = datetime(2026, 11, 29, 12, 0).timestamp()
                rows = [
                    UsageEvent(
                        source="codex",
                        event_key="g1",
                        session_id="s1",
                        ts=datetime(2026, 11, 27, 12, 0).timestamp(),
                        model="gpt-6.2-sol",
                        input_tokens=100,
                    ).to_row("glance-test"),
                    UsageEvent(
                        source="codex",
                        event_key="g2",
                        session_id="s1",
                        ts=datetime(2026, 11, 28, 12, 0).timestamp(),
                        model="gpt-6.2-sol",
                        input_tokens=200,
                    ).to_row("glance-test"),
                    UsageEvent(
                        source="claude_code",
                        event_key="g3",
                        session_id="s2",
                        ts=datetime(2026, 11, 29, 12, 0).timestamp(),
                        model="claude-opus-5-5",
                        input_tokens=300,
                    ).to_row("glance-test"),
                ]
                db.insert_events(conn, rows)
                conn.commit()
                data = glance(conn, PriceBook(DEFAULT_PRICES), now=now)
                self.assertEqual(set(data["ranges"].keys()), {"today", "week", "month"})
                self.assertEqual(data["ranges"]["today"]["summary"]["total_tokens"], 300)
                self.assertEqual(data["ranges"]["week"]["summary"]["total_tokens"], 600)
                self.assertIsNotNone(data["ranges"]["week"]["previous"])
                self.assertEqual(len(data["days14"]["buckets"]), 14)
                self.assertEqual(data["heatmap"]["weeks"], 12)
                self.assertGreaterEqual(len(data["ranges"]["week"]["sources"]), 1)
                self.assertGreaterEqual(len(data["ranges"]["week"]["models"]), 1)
                conn.close()


class IndexerTests(unittest.TestCase):
    def test_full_incremental_and_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            projects = root / "projects" / "demo"
            projects.mkdir(parents=True)
            session_path = projects / "session.jsonl"
            base_ts = "2026-11-28T12:00:00Z"

            def assistant(message_id, output):
                return {
                    "type": "assistant",
                    "sessionId": "s1",
                    "cwd": "/tmp/demo",
                    "timestamp": base_ts,
                    "message": {
                        "id": message_id,
                        "model": "claude-opus-5-5",
                        "usage": {
                            "input_tokens": 10,
                            "output_tokens": output,
                            "cache_read_input_tokens": 0,
                        },
                    },
                }

            write_jsonl(session_path, [assistant("m1", 1)])
            cfg = config.default_config()
            cfg["enabled_sources"] = ["claude_code"]
            cfg["roots"] = {
                "claude_code": [str(root / "projects")],
                "codex": [],
                "deepseek_harness": [],
                "gemini_cli": [],
                "copilot_cli": [],
            }
            db_path = root / "test.db"
            with mock.patch.object(config, "DB_PATH", db_path):
                db.init_db()
                manager = IndexManager(cfg)
                stats = manager.run(full=True)
                self.assertEqual(stats["events"], 1)
                conn = db.connect()
                self.assertEqual(db.event_count(conn), 1)
                self.assertEqual(conn.execute("SELECT SUM(event_count) FROM source_unit").fetchone()[0], 1)
                conn.close()

                with open(session_path, "a", encoding="utf-8") as handle:
                    handle.write(json.dumps(assistant("m2", 2)) + "\n")
                stats = manager.run(full=False)
                self.assertEqual(stats["scanned"], 1)
                conn = db.connect()
                self.assertEqual(db.event_count(conn), 2)
                conn.close()

                stats = manager.run(full=False)
                self.assertEqual(stats["skipped"], 1)
                conn = db.connect()
                self.assertEqual(db.event_count(conn), 2)
                conn.close()

                os.unlink(session_path)
                stats = manager.run(full=False)
                conn = db.connect()
                self.assertEqual(db.event_count(conn), 0)
                conn.close()


if __name__ == "__main__":
    unittest.main()
