from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List

APP_NAME = "TokCat"
APP_VERSION = "1.1.0"

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
WEB_DIR = ROOT / "web"
VENDOR_DIR = ROOT / "vendor"

DB_PATH = Path(os.environ.get("TOKCAT_DB", str(DATA_DIR / "tokcat.db")))
PRICES_PATH = Path(os.environ.get("TOKCAT_PRICES", str(CONFIG_DIR / "prices.json")))
CONFIG_PATH = Path(os.environ.get("TOKCAT_CONFIG", str(CONFIG_DIR / "tokcat.json")))

SOURCE_ORDER = [
    "claude_code",
    "codex",
    "deepseek_harness",
    "gemini_cli",
    "copilot_cli",
]

SOURCE_LABELS = {
    "claude_code": "Claude Code",
    "codex": "Codex CLI",
    "deepseek_harness": "DeepSeek Harness",
    "gemini_cli": "Gemini CLI",
    "copilot_cli": "GitHub Copilot CLI",
    "unknown": "未知来源",
}

SOURCE_COLORS = {
    # Fixed identity colors; never assigned by rank.
    "claude_code": "series-1",
    "codex": "series-2",
    "deepseek_harness": "series-3",
    "gemini_cli": "series-4",
    "copilot_cli": "series-5",
    "unknown": "series-8",
}


def _expand(path: Any) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(str(path)))).resolve()


def default_roots() -> Dict[str, List[str]]:
    home = Path.home()
    claude_home = _expand(os.environ.get("CLAUDE_CONFIG_DIR", home / ".claude"))
    codex_home = _expand(os.environ.get("CODEX_HOME", home / ".codex"))
    dsh_home = _expand(os.environ.get("DSH_HOME", home / ".dsh"))
    gemini_home = _expand(os.environ.get("GEMINI_HOME", home / ".gemini"))
    copilot_home = _expand(os.environ.get("COPILOT_HOME", home / ".copilot"))
    return {
        "claude_code": [str(claude_home / "projects")],
        "codex": [str(codex_home / "sessions"), str(codex_home / "archived_sessions")],
        "deepseek_harness": [str(dsh_home)],
        "gemini_cli": [str(gemini_home / "tmp"), str(gemini_home / "sessions")],
        "copilot_cli": [str(copilot_home)],
    }


def default_config() -> Dict[str, Any]:
    return {
        "version": 1,
        "enabled_sources": list(SOURCE_ORDER),
        "roots": default_roots(),
        "auto_refresh_on_open": True,
        "hide_paths": False,
        "max_file_mb": 512,
        "max_events_per_request": 500000,
    }


def _merge_dict(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge_dict(out[key], value)
        else:
            out[key] = value
    return out


def load_config(path: Path = CONFIG_PATH) -> Dict[str, Any]:
    cfg = default_config()
    try:
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                cfg = _merge_dict(cfg, raw)
    except Exception:
        # A broken optional config must not stop the app; defaults still work.
        pass

    roots: Dict[str, List[str]] = {}
    for key in SOURCE_ORDER:
        values = cfg.get("roots", {}).get(key, [])
        if isinstance(values, str):
            values = [values]
        roots[key] = [str(_expand(v)) for v in values if str(v).strip()]
    cfg["roots"] = roots

    enabled = [s for s in cfg.get("enabled_sources", SOURCE_ORDER) if s in SOURCE_ORDER]
    cfg["enabled_sources"] = enabled or list(SOURCE_ORDER)
    return cfg


def source_roots(config: Dict[str, Any], source: str) -> List[Path]:
    return [Path(p) for p in config.get("roots", {}).get(source, [])]


def ensure_dirs() -> None:
    for path in (CONFIG_DIR, DATA_DIR, WEB_DIR):
        path.mkdir(parents=True, exist_ok=True)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)


def display_path(path: Any) -> str:
    if not path:
        return ""
    try:
        p = Path(path)
        home = Path.home()
        try:
            return "~/" + str(p.resolve().relative_to(home))
        except Exception:
            pass
        return str(p)
    except Exception:
        return str(path)


def atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, path)
    finally:
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            pass
