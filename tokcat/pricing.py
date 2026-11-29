from __future__ import annotations

import fnmatch
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from . import config
from .util import safe_float, safe_int, safe_str

UNIT = 1_000_000.0
_RATE_KEYS = ("input", "output", "cache_read", "cache_write", "cache_write_long")
_BRACKET_SUFFIX = re.compile(r"\[[^\]]*\]\s*$")


def _rule(
    match: str,
    label: str,
    vendor: str,
    input_rate: Optional[float],
    output_rate: Optional[float],
    cache_read: Optional[float],
    cache_write: Optional[float],
    cache_write_long: Optional[float],
    source: str = "",
    notes: str = "",
    long_context: Optional[Dict[str, Any]] = None,
    schedule: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    rule = {
        "match": match,
        "label": label,
        "vendor": vendor,
        "input": input_rate,
        "output": output_rate,
        "cache_read": cache_read,
        "cache_write": cache_write,
        "cache_write_long": cache_write_long,
        "source": source,
        "notes": notes,
    }
    if long_context:
        rule["long_context"] = long_context
    if schedule:
        rule["schedule"] = schedule
    return rule


DEEPSEEK_SCHEDULE = {
    "type": "peak",
    "peak_windows_utc": [[1, 4], [6, 10]],
    "weekdays": [0, 1, 2, 3, 4],
    "multiplier": 2.0,
    "notes": "高峰时段为 UTC 周一至周五 01:00–04:00、06:00–10:00；中国节假日未单独处理。",
}

DEFAULT_PRICES: Dict[str, Any] = {
    "version": 1,
    "currency": "USD",
    "symbol": "$",
    "unit": 1_000_000,
    "updated_at": "2026-11-29",
    "rules": [
        _rule("claude-fable-5-2", "Claude Fable 5.2", "Anthropic", 8.0, 40.0, 0.20, 10.0, 16.0, "Anthropic 公开价格"),
        _rule("claude-mythos-5-2", "Claude Mythos 5.2", "Anthropic", 8.0, 40.0, 0.20, 10.0, 16.0, "Anthropic 公开价格"),
        _rule("claude-fable-5-1", "Claude Fable 5.1", "Anthropic", 10.0, 50.0, 1.0, 12.5, 20.0, "Anthropic 公开价格"),
        _rule("claude-mythos-5-1", "Claude Mythos 5.1", "Anthropic", 10.0, 50.0, 1.0, 12.5, 20.0, "Anthropic 公开价格"),
        _rule("claude-fable-5", "Claude Fable 5", "Anthropic", 10.0, 50.0, 1.0, 12.5, 20.0, "Anthropic 公开价格"),
        _rule("claude-mythos-5", "Claude Mythos 5", "Anthropic", 10.0, 50.0, 1.0, 12.5, 20.0, "Anthropic 公开价格"),
        _rule("claude-opus-5-5", "Claude Opus 5.5", "Anthropic", 4.0, 20.0, 0.20, 5.0, 8.0, "Anthropic 公开价格"),
        _rule("claude-opus-5", "Claude Opus 5", "Anthropic", 5.0, 25.0, 0.50, 6.25, 10.0, "Anthropic 公开价格"),
        _rule("claude-opus-4-8", "Claude Opus 4.8", "Anthropic", 5.0, 25.0, 0.50, 6.25, 10.0, "Anthropic 公开价格"),
        _rule("claude-opus-4-7", "Claude Opus 4.7", "Anthropic", 5.0, 25.0, 0.50, 6.25, 10.0, "Anthropic 公开价格"),
        _rule("claude-opus-4-6", "Claude Opus 4.6", "Anthropic", 5.0, 25.0, 0.50, 6.25, 10.0, "Anthropic 公开价格"),
        _rule("claude-sonnet-5-5", "Claude Sonnet 5.5", "Anthropic", 2.0, 10.0, 0.10, 2.5, 4.0, "Anthropic 公开价格"),
        _rule("claude-sonnet-5", "Claude Sonnet 5", "Anthropic", 2.0, 10.0, 0.20, 2.5, 4.0, "Anthropic 公开价格"),
        _rule("claude-sonnet-4-6", "Claude Sonnet 4.6", "Anthropic", 3.0, 15.0, 0.30, 3.75, 6.0, "Anthropic 公开价格"),
        _rule("claude-haiku-5-5", "Claude Haiku 5.5", "Anthropic", 0.10, 0.50, 0.01, 0.125, 0.20, "Anthropic 公开价格"),
        _rule("claude-haiku-4-5", "Claude Haiku 4.5", "Anthropic", 1.0, 5.0, 0.10, 1.25, 2.0, "Anthropic 公开价格"),
        _rule(
            "gpt-6.2-sol",
            "GPT-6.2 Sol",
            "OpenAI",
            2.0,
            10.0,
            0.10,
            2.5,
            5.0,
            "OpenAI 公开价格（标准档）",
            "超过 272K 输入 token 时使用长上下文价格；订阅套餐的实际扣费可能不同。",
            long_context={
                "threshold": 272000,
                "input": 4.0,
                "output": 15.0,
                "cache_read": 0.20,
                "cache_write": 5.0,
                "cache_write_long": 10.0,
            },
        ),
        _rule(
            "gpt-6.2-astra",
            "GPT-6.2 Astra",
            "OpenAI",
            8.0,
            40.0,
            0.40,
            10.0,
            20.0,
            "OpenAI 公开价格（标准档）",
            "超过 272K 输入 token 时使用长上下文价格；订阅套餐的实际扣费可能不同。",
            long_context={
                "threshold": 272000,
                "input": 16.0,
                "output": 60.0,
                "cache_read": 0.80,
                "cache_write": 20.0,
                "cache_write_long": 40.0,
            },
        ),
        _rule(
            "gpt-6.1-sol",
            "GPT-6.1 Sol",
            "OpenAI",
            2.0,
            10.0,
            0.10,
            2.5,
            5.0,
            "OpenAI 公开价格（标准档）",
            "超过 272K 输入 token 时使用长上下文价格；订阅套餐的实际扣费可能不同。",
            long_context={
                "threshold": 272000,
                "input": 4.0,
                "output": 15.0,
                "cache_read": 0.20,
                "cache_write": 5.0,
                "cache_write_long": 10.0,
            },
        ),
        _rule(
            "gpt-6.1-terra",
            "GPT-6.1 Terra",
            "OpenAI",
            1.0,
            5.0,
            0.05,
            1.25,
            2.50,
            "OpenAI 公开价格（标准档）",
            "超过 272K 输入 token 时使用长上下文价格；订阅套餐的实际扣费可能不同。",
            long_context={
                "threshold": 272000,
                "input": 2.0,
                "output": 7.5,
                "cache_read": 0.10,
                "cache_write": 2.5,
                "cache_write_long": 5.0,
            },
        ),
        _rule(
            "codex-auto-review",
            "Codex Auto Review",
            "OpenAI",
            0.20,
            1.20,
            0.02,
            0.20,
            0.20,
            "按 GPT-5.6 Luna 近似",
            "Codex 自动审查的内部模型，没有公开标准价；ChatGPT 登录用户的自动审查可能免费。",
        ),
        _rule(
            "deepseek-flash*",
            "DeepSeek Flash",
            "DeepSeek",
            0.15,
            0.60,
            0.003,
            0.15,
            0.15,
            "DeepSeek 公开价格（低谷价，高峰自动 ×2）",
            "高峰时段按 2 倍计价；中国节假日未单独处理。",
            schedule=DEEPSEEK_SCHEDULE,
        ),
        _rule(
            "deepseek-v4-pro*",
            "DeepSeek V4 Pro",
            "DeepSeek",
            0.66,
            1.98,
            0.022,
            0.66,
            0.66,
            "DeepSeek 公开价格（低谷价，高峰自动 ×2）",
            "高峰时段按 2 倍计价；中国节假日未单独处理。",
            schedule=DEEPSEEK_SCHEDULE,
        ),
        _rule("deepseek-chat*", "DeepSeek Chat", "DeepSeek", 0.27, 1.10, 0.07, 0.27, 0.27, "DeepSeek 公开价格"),
        _rule("deepseek-reasoner*", "DeepSeek Reasoner", "DeepSeek", 0.55, 2.19, 0.14, 0.55, 0.55, "DeepSeek 公开价格"),
        _rule("gemini-2.5-pro*", "Gemini 2.5 Pro", "Google", 1.25, 10.0, 0.31, 1.25, 1.25, "Google 公开价格，需按实际套餐核对"),
        _rule("gemini-2.5-flash*", "Gemini 2.5 Flash", "Google", 0.30, 2.50, 0.075, 0.30, 0.30, "Google 公开价格，需按实际套餐核对"),
    ],
}


def normalize_model(model: Any) -> str:
    text = safe_str(model).lower()
    text = _BRACKET_SUFFIX.sub("", text)
    return text.strip()


def _is_peak(ts: float, schedule: Any) -> bool:
    if not isinstance(schedule, dict):
        return False
    windows = schedule.get("peak_windows_utc")
    if not isinstance(windows, list):
        return False
    weekdays = schedule.get("weekdays")
    dt = datetime.utcfromtimestamp(ts)
    if isinstance(weekdays, list) and weekdays and dt.weekday() not in weekdays:
        return False
    hour = dt.hour + dt.minute / 60.0 + dt.second / 3600.0
    for window in windows:
        if not isinstance(window, (list, tuple)) or len(window) != 2:
            continue
        try:
            start, end = float(window[0]), float(window[1])
        except (TypeError, ValueError):
            continue
        if start <= hour < end:
            return True
    return False


class PriceBook:
    def __init__(self, data: Optional[Dict[str, Any]] = None, path: Optional[Path] = None, load_error: str = ""):
        self.path = Path(path or config.PRICES_PATH)
        self.data = self._normalize(data if data is not None else DEFAULT_PRICES)
        self.load_error = load_error
        self._rules: List[Dict[str, Any]] = [
            rule for rule in self.data.get("rules", []) if isinstance(rule, dict)
        ]
        self._cache: Dict[str, Optional[Dict[str, Any]]] = {}

    @staticmethod
    def _normalize(data: Dict[str, Any]) -> Dict[str, Any]:
        base = {
            "version": 1,
            "currency": "USD",
            "symbol": "$",
            "unit": 1_000_000,
            "updated_at": "2026-11-29",
            "rules": [],
        }
        if isinstance(data, dict):
            base.update(data)
        if not isinstance(base.get("rules"), list):
            base["rules"] = []
        return base

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "PriceBook":
        target = Path(path or config.PRICES_PATH)
        if not target.exists():
            try:
                config.atomic_write_json(target, DEFAULT_PRICES)
            except Exception:
                pass
            return cls(DEFAULT_PRICES, target)
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            return cls(raw if isinstance(raw, dict) else DEFAULT_PRICES, target)
        except Exception as exc:
            return cls(DEFAULT_PRICES, target, load_error=str(exc))

    def to_public(self) -> Dict[str, Any]:
        return {
            "currency": self.data.get("currency", "USD"),
            "symbol": self.data.get("symbol", "$"),
            "unit": self.data.get("unit", 1_000_000),
            "updated_at": self.data.get("updated_at", ""),
            "rules": self._rules,
            "path": str(self.path),
            "load_error": self.load_error,
        }

    def find_rule(self, model: Any) -> Optional[Dict[str, Any]]:
        normalized = normalize_model(model)
        if normalized in self._cache:
            return self._cache[normalized]
        candidates = [normalized]
        if "/" in normalized:
            candidates.append(normalized.rsplit("/", 1)[-1])
        result = None
        for candidate in candidates:
            exact = None
            wildcard: List[Tuple[int, int, Dict[str, Any]]] = []
            for rule in self._rules:
                pattern = normalize_model(rule.get("match"))
                if not pattern:
                    continue
                if pattern == candidate:
                    exact = rule
                    break
                if any(char in pattern for char in "*?["):
                    if fnmatch.fnmatchcase(candidate, pattern):
                        wildcard.append(
                            (len(pattern), len(pattern.replace("*", "").replace("?", "")), rule)
                        )
            result = exact
            if result is None and wildcard:
                wildcard.sort(key=lambda item: (item[1], item[0]), reverse=True)
                result = wildcard[0][2]
            if result is not None:
                break
        self._cache[normalized] = result
        return result

    def _rates_for(self, rule: Dict[str, Any], event: Dict[str, Any]) -> Optional[Dict[str, Optional[float]]]:
        rates: Dict[str, Optional[float]] = {
            key: safe_float(rule.get(key)) for key in _RATE_KEYS
        }
        long_context = rule.get("long_context")
        prompt_tokens = (
            safe_int(event.get("input_tokens"))
            + safe_int(event.get("cache_read_tokens"))
            + safe_int(event.get("cache_write_tokens"))
        )
        if isinstance(long_context, dict):
            threshold = safe_int(long_context.get("threshold"), 0)
            if threshold and prompt_tokens >= threshold:
                for key in _RATE_KEYS:
                    if key in long_context:
                        rates[key] = safe_float(long_context.get(key), rates[key])
        schedule = rule.get("schedule")
        if isinstance(schedule, dict) and _is_peak(float(event.get("ts") or 0), schedule):
            multiplier = safe_float(schedule.get("multiplier"), 1.0) or 1.0
            rates = {
                key: (value * multiplier if value is not None else None)
                for key, value in rates.items()
            }
        return rates

    def cost(self, event: Dict[str, Any]) -> Optional[float]:
        rule = self.find_rule(event.get("model"))
        if rule is None:
            return None
        rates = self._rates_for(rule, event)
        if rates is None:
            return None
        input_tokens = safe_int(event.get("input_tokens"))
        output_tokens = safe_int(event.get("output_tokens"))
        cache_read = safe_int(event.get("cache_read_tokens"))
        cache_write = safe_int(event.get("cache_write_tokens"))
        cache_write_long = min(safe_int(event.get("cache_write_long_tokens")), cache_write)
        usage = (
            (input_tokens, rates.get("input")),
            (output_tokens, rates.get("output")),
            (cache_read, rates.get("cache_read")),
            (cache_write - cache_write_long, rates.get("cache_write")),
            (cache_write_long, rates.get("cache_write_long")),
        )
        total = 0.0
        for tokens, rate in usage:
            if tokens <= 0:
                continue
            if rate is None:
                return None
            total += tokens * rate
        return total / UNIT

    def cost_and_coverage(self, events: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
        total_cost = 0.0
        known_tokens = 0
        total_tokens = 0
        unknown_models: Set[str] = set()
        known_models: Set[str] = set()
        for event in events:
            tokens = (
                safe_int(event.get("input_tokens"))
                + safe_int(event.get("output_tokens"))
                + safe_int(event.get("cache_read_tokens"))
                + safe_int(event.get("cache_write_tokens"))
            )
            total_tokens += tokens
            cost = self.cost(event)
            if cost is None:
                model = safe_str(event.get("model")) or "unknown"
                if self.find_rule(model) is None:
                    unknown_models.add(model)
                continue
            total_cost += cost
            known_tokens += tokens
            known_models.add(safe_str(event.get("model")) or "unknown")
        return {
            "cost": total_cost,
            "known_tokens": known_tokens,
            "total_tokens": total_tokens,
            "coverage": (known_tokens / total_tokens) if total_tokens else 1.0,
            "unknown_models": sorted(unknown_models),
            "known_models": sorted(known_models),
        }

    def unknown_models(self, models: Iterable[str]) -> List[str]:
        return sorted({safe_str(model) or "unknown" for model in models if self.find_rule(model) is None})

    def save(self, data: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(data, dict):
            raise ValueError("价格表必须是 JSON 对象")
        rules = data.get("rules")
        if not isinstance(rules, list) or not rules:
            raise ValueError("价格表至少需要一条规则")
        normalized_rules: List[Dict[str, Any]] = []
        seen: Set[str] = set()
        for index, rule in enumerate(rules):
            if not isinstance(rule, dict):
                raise ValueError("第 {} 条规则不是对象".format(index + 1))
            match = safe_str(rule.get("match"))
            if not match:
                raise ValueError("第 {} 条规则缺少 match".format(index + 1))
            key = normalize_model(match)
            if key in seen:
                raise ValueError("规则 match 重复：{}".format(match))
            seen.add(key)
            clean: Dict[str, Any] = {
                "match": match,
                "label": safe_str(rule.get("label")) or match,
                "vendor": safe_str(rule.get("vendor")),
                "input": safe_float(rule.get("input")),
                "output": safe_float(rule.get("output")),
                "cache_read": safe_float(rule.get("cache_read")),
                "cache_write": safe_float(rule.get("cache_write")),
                "cache_write_long": safe_float(rule.get("cache_write_long")),
                "source": safe_str(rule.get("source")),
                "notes": safe_str(rule.get("notes")),
            }
            if not any(clean[k] is not None for k in _RATE_KEYS):
                raise ValueError("规则 {} 没有任何有效价格".format(match))
            long_context = rule.get("long_context")
            if isinstance(long_context, dict):
                lc = {"threshold": safe_int(long_context.get("threshold"), 0)}
                for rate_key in _RATE_KEYS:
                    if rate_key in long_context:
                        lc[rate_key] = safe_float(long_context.get(rate_key))
                clean["long_context"] = lc
            schedule = rule.get("schedule")
            if isinstance(schedule, dict):
                clean["schedule"] = schedule
            normalized_rules.append(clean)
        payload = {
            "version": 1,
            "currency": safe_str(data.get("currency")) or "USD",
            "symbol": safe_str(data.get("symbol")) or "$",
            "unit": 1_000_000,
            "updated_at": datetime.now().strftime("%Y-%m-%d"),
            "rules": normalized_rules,
        }
        config.atomic_write_json(self.path, payload)
        self.data = payload
        self._rules = normalized_rules
        self._cache.clear()
        return self.to_public()
