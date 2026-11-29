from __future__ import annotations

import io
import json
import os
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple

try:  # Loaded from ./vendor by tokcat.py; plain runs still get a clean error.
    import zstandard  # type: ignore
except Exception:  # pragma: no cover - exercised when the optional package is missing
    zstandard = None

from .. import config
from ..util import clean_title, parse_ts, safe_int, safe_str


@dataclass
class UsageEvent:
    source: str
    event_key: str
    session_id: str
    ts: float
    model: str = "unknown"
    project_path: str = ""
    project_name: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cache_write_long_tokens: int = 0
    reasoning_tokens: int = 0
    source_cost_usd: Optional[float] = None

    @property
    def total_tokens(self) -> int:
        return (
            self.input_tokens
            + self.output_tokens
            + self.cache_read_tokens
            + self.cache_write_tokens
        )

    def to_row(self, origin: str) -> Tuple[Any, ...]:
        return (
            self.source,
            origin,
            self.event_key,
            self.session_id,
            float(self.ts),
            self.model or "unknown",
            self.project_path or "",
            self.project_name or "",
            int(self.input_tokens),
            int(self.output_tokens),
            int(self.cache_read_tokens),
            int(self.cache_write_tokens),
            int(self.cache_write_long_tokens),
            int(self.reasoning_tokens),
            self.source_cost_usd,
        )


@dataclass
class SessionExtra:
    source: str
    session_id: str
    title: str = ""
    source_cost_usd: Optional[float] = None
    source_tokens_json: Optional[str] = None


@dataclass
class ParseResult:
    events: List[UsageEvent] = field(default_factory=list)
    sessions: List[SessionExtra] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    skipped: int = 0


@dataclass
class ScanUnit:
    key: str
    source: str
    display_path: str
    paths: List[Path]
    mtime_ns: int
    size: int
    meta: Dict[str, Any] = field(default_factory=dict)


class Scanner:
    source = "unknown"
    label = "Unknown"

    def discover(self, cfg: Dict[str, Any]) -> List[ScanUnit]:
        raise NotImplementedError

    def parse(self, unit: ScanUnit) -> ParseResult:
        raise NotImplementedError

    def roots(self, cfg: Dict[str, Any]) -> List[Path]:
        return config.source_roots(cfg, self.source)

    def make_unit(self, path: Path, meta: Optional[Dict[str, Any]] = None) -> ScanUnit:
        return file_unit(self.source, path, meta=meta)


def path_stat(path: Path) -> Tuple[int, int]:
    try:
        stat = path.stat()
        return int(stat.st_mtime_ns), int(stat.st_size)
    except OSError:
        return 0, 0


def file_unit(source: str, path: Path, meta: Optional[Dict[str, Any]] = None) -> ScanUnit:
    mtime_ns, size = path_stat(path)
    return ScanUnit(
        key=str(path),
        source=source,
        display_path=config.display_path(path),
        paths=[path],
        mtime_ns=mtime_ns,
        size=size,
        meta=dict(meta or {}),
    )


def multi_unit(
    source: str,
    key: str,
    paths: Iterable[Path],
    display_path: str = "",
    meta: Optional[Dict[str, Any]] = None,
) -> ScanUnit:
    paths = [p for p in paths if p is not None]
    mtimes: List[int] = []
    sizes: List[int] = []
    for path in paths:
        mtime_ns, size = path_stat(path)
        mtimes.append(mtime_ns)
        sizes.append(size)
    return ScanUnit(
        key=key,
        source=source,
        display_path=display_path or config.display_path(key),
        paths=paths,
        mtime_ns=max(mtimes) if mtimes else 0,
        size=sum(sizes),
        meta=dict(meta or {}),
    )


@contextmanager
def open_text(path: Path) -> Iterator[io.TextIOBase]:
    suffix = path.suffix.lower()
    compressed = suffix in (".zst", ".zstd") or path.name.lower().endswith(
        (".jsonl.zst", ".jsonl.zstd", ".json.zst", ".json.zstd")
    )
    if compressed:
        if zstandard is None:
            raise RuntimeError(
                "缺少 zstandard 解压组件（vendor/zstandard）。请运行 python3 -m pip install --target vendor zstandard"
            )
        with path.open("rb") as raw:
            with zstandard.ZstdDecompressor().stream_reader(raw) as reader:
                with io.TextIOWrapper(reader, encoding="utf-8", errors="replace") as text:
                    yield text
    else:
        with path.open("r", encoding="utf-8", errors="replace") as text:
            yield text


def iter_json_lines(path: Path) -> Iterator[Tuple[int, Optional[Dict[str, Any]]]]:
    with open_text(path) as text:
        for lineno, line in enumerate(text, 1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except (json.JSONDecodeError, ValueError):
                yield lineno, None
                continue
            if isinstance(obj, dict):
                yield lineno, obj
            else:
                yield lineno, None


def load_json(path: Path) -> Any:
    with open_text(path) as text:
        return json.load(text)


def _merge_event(base: UsageEvent, other: UsageEvent) -> UsageEvent:
    base.input_tokens = max(base.input_tokens, other.input_tokens)
    base.output_tokens = max(base.output_tokens, other.output_tokens)
    base.cache_read_tokens = max(base.cache_read_tokens, other.cache_read_tokens)
    base.cache_write_tokens = max(base.cache_write_tokens, other.cache_write_tokens)
    base.cache_write_long_tokens = max(
        base.cache_write_long_tokens, other.cache_write_long_tokens
    )
    base.reasoning_tokens = max(base.reasoning_tokens, other.reasoning_tokens)
    base.ts = max(base.ts, other.ts)
    if other.model and other.model != "unknown":
        base.model = other.model
    if other.project_path:
        base.project_path = other.project_path
        base.project_name = other.project_name
    if other.source_cost_usd is not None:
        base.source_cost_usd = other.source_cost_usd
    return base


def dedupe_events(events: Iterable[UsageEvent], merge: str = "max") -> List[UsageEvent]:
    """Dedupe by event_key.

    Claude Code and Gemini CLI re-serialize streamed messages, so the same
    message id can appear more than once. `merge="max"` is safe for those;
    `merge="last"` suits records that are unique per response.
    """
    out: Dict[str, UsageEvent] = {}
    for event in events:
        if not event.event_key:
            continue
        if event.event_key not in out:
            out[event.event_key] = event
        elif merge == "max":
            out[event.event_key] = _merge_event(out[event.event_key], event)
        else:
            out[event.event_key] = event
    return list(out.values())


def project_from_cwd(cwd: Any) -> Tuple[str, str]:
    path = safe_str(cwd)
    if not path:
        return "", ""
    normalized = path.rstrip("/\\")
    name = os.path.basename(normalized) or normalized
    return normalized, name


def project_from_path(path: Path) -> Tuple[str, str]:
    return project_from_cwd(str(path.parent if path.is_file() else path))


def clean_model(value: Any, fallback: str = "unknown") -> str:
    model = safe_str(value)
    if not model:
        return fallback
    return model[:120]


def make_session_extra(
    source: str,
    session_id: str,
    title: Any = "",
    source_cost_usd: Optional[float] = None,
    source_tokens: Any = None,
) -> SessionExtra:
    tokens_json = None
    if source_tokens is not None:
        try:
            tokens_json = json.dumps(source_tokens, ensure_ascii=False)
        except Exception:
            tokens_json = None
    return SessionExtra(
        source=source,
        session_id=session_id,
        title=clean_title(title),
        source_cost_usd=source_cost_usd,
        source_tokens_json=tokens_json,
    )


def event_ts(value: Any, fallback: Optional[float] = None) -> float:
    parsed = parse_ts(value)
    if parsed is not None:
        return parsed
    return fallback if fallback is not None else 0.0


def first_present(mapping: Dict[str, Any], keys: Tuple[str, ...]) -> Any:
    lowered = {str(k).lower(): v for k, v in mapping.items()}
    for key in keys:
        if key.lower() in lowered and lowered[key.lower()] not in (None, ""):
            return lowered[key.lower()]
    return None


def tokens_from_mapping(mapping: Any) -> Dict[str, int]:
    """Normalize common provider usage field names."""
    if not isinstance(mapping, dict):
        return {}
    input_total = safe_int(
        first_present(mapping, ("input_tokens", "inputTokens", "prompt_tokens", "promptTokenCount"))
    )
    output = safe_int(
        first_present(mapping, ("output_tokens", "outputTokens", "completion_tokens", "candidatesTokenCount"))
    )
    cached = safe_int(
        first_present(
            mapping,
            (
                "cached_input_tokens",
                "cachedInputTokens",
                "cache_read_tokens",
                "cacheReadTokens",
                "cached_tokens",
                "cachedContentTokenCount",
                "cached",
            ),
        )
    )
    cache_write = safe_int(
        first_present(mapping, ("cache_write_tokens", "cacheWriteTokens", "cache_creation_input_tokens"))
    )
    cache_write_long = safe_int(
        first_present(mapping, ("cache_write_long_tokens", "ephemeral_1h_input_tokens"))
    )
    reasoning = safe_int(
        first_present(
            mapping,
            ("reasoning_tokens", "reasoningTokens", "reasoning_output_tokens", "thoughtsTokenCount", "thoughts"),
        )
    )
    if cached > input_total:
        cached = input_total
    return {
        "input": max(0, input_total - cached),
        "cache_read": cached,
        "cache_write": cache_write,
        "cache_write_long": min(cache_write_long, cache_write) if cache_write else cache_write_long,
        "output": output,
        "reasoning": reasoning,
    }
