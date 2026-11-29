from __future__ import annotations

from typing import Dict, List, Type

from .base import Scanner
from .claude_code import ClaudeCodeScanner
from .codex import CodexScanner
from .copilot_cli import CopilotCliScanner
from .deepseek_harness import DeepSeekHarnessScanner
from .gemini_cli import GeminiCliScanner


def all_scanners() -> List[Type[Scanner]]:
    return [
        ClaudeCodeScanner,
        CodexScanner,
        DeepSeekHarnessScanner,
        GeminiCliScanner,
        CopilotCliScanner,
    ]


def scanner_map() -> Dict[str, Type[Scanner]]:
    return {scanner.source: scanner for scanner in all_scanners()}
