from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote

from . import config

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS source_unit (
    key TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    display_path TEXT NOT NULL DEFAULT '',
    mtime_ns INTEGER NOT NULL DEFAULT 0,
    size INTEGER NOT NULL DEFAULT 0,
    event_count INTEGER NOT NULL DEFAULT 0,
    session_count INTEGER NOT NULL DEFAULT 0,
    indexed_at REAL NOT NULL DEFAULT 0,
    error TEXT
);
CREATE INDEX IF NOT EXISTS idx_source_unit_source ON source_unit(source);

CREATE TABLE IF NOT EXISTS usage_event (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    origin TEXT NOT NULL,
    event_key TEXT NOT NULL,
    session_id TEXT NOT NULL DEFAULT '',
    ts REAL NOT NULL,
    model TEXT NOT NULL DEFAULT 'unknown',
    project_path TEXT NOT NULL DEFAULT '',
    project_name TEXT NOT NULL DEFAULT '',
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cache_read_tokens INTEGER NOT NULL DEFAULT 0,
    cache_write_tokens INTEGER NOT NULL DEFAULT 0,
    cache_write_long_tokens INTEGER NOT NULL DEFAULT 0,
    reasoning_tokens INTEGER NOT NULL DEFAULT 0,
    source_cost_usd REAL,
    UNIQUE(source, event_key)
);
CREATE INDEX IF NOT EXISTS idx_usage_ts ON usage_event(ts);
CREATE INDEX IF NOT EXISTS idx_usage_source_ts ON usage_event(source, ts);
CREATE INDEX IF NOT EXISTS idx_usage_session ON usage_event(source, session_id);
CREATE INDEX IF NOT EXISTS idx_usage_model ON usage_event(model);
CREATE INDEX IF NOT EXISTS idx_usage_project ON usage_event(project_name);
CREATE INDEX IF NOT EXISTS idx_usage_origin ON usage_event(origin);

CREATE TABLE IF NOT EXISTS session_extra (
    source TEXT NOT NULL,
    session_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    source_cost_usd REAL,
    source_tokens_json TEXT,
    PRIMARY KEY (source, session_id)
);

CREATE TABLE IF NOT EXISTS state (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""

EVENT_COLUMNS = (
    "source",
    "origin",
    "event_key",
    "session_id",
    "ts",
    "model",
    "project_path",
    "project_name",
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "cache_write_long_tokens",
    "reasoning_tokens",
    "source_cost_usd",
)


def connect(path: Optional[Path] = None, readonly: bool = False) -> sqlite3.Connection:
    db_path = Path(path or config.DB_PATH)
    if readonly:
        uri = "file:{}?mode=ro".format(quote(str(db_path), safe="/:"))
        conn = sqlite3.connect(uri, uri=True, timeout=15, check_same_thread=False)
    else:
        conn = sqlite3.connect(str(db_path), timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 15000")
    if not readonly:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
    else:
        conn.execute("PRAGMA query_only = ON")
    return conn


def init_db(path: Optional[Path] = None) -> None:
    db_path = Path(path or config.DB_PATH)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(db_path)
    try:
        conn.executescript(SCHEMA)
        conn.execute(
            "INSERT OR IGNORE INTO state(key, value) VALUES ('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )
        conn.commit()
    finally:
        conn.close()


def get_state(conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
    row = conn.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
    if row is None:
        return default
    try:
        return json.loads(row["value"])
    except Exception:
        return row["value"]


def set_state(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO state(key, value) VALUES (?, ?)",
        (key, json.dumps(value, ensure_ascii=False)),
    )


def min_event_ts(conn: sqlite3.Connection) -> Optional[float]:
    row = conn.execute("SELECT MIN(ts) AS value FROM usage_event").fetchone()
    return float(row["value"]) if row and row["value"] is not None else None


def max_event_ts(conn: sqlite3.Connection) -> Optional[float]:
    row = conn.execute("SELECT MAX(ts) AS value FROM usage_event").fetchone()
    return float(row["value"]) if row and row["value"] is not None else None


def event_count(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COUNT(*) AS value FROM usage_event").fetchone()
    return int(row["value"]) if row else 0


def distinct_models(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT model, COUNT(*) AS events, SUM(
            input_tokens + output_tokens + cache_read_tokens + cache_write_tokens
        ) AS tokens
        FROM usage_event
        GROUP BY model
        ORDER BY tokens DESC
        """
    ).fetchall()
    return [dict(row) for row in rows]


def distinct_projects(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT project_path, project_name, COUNT(*) AS events, MAX(ts) AS last_ts
        FROM usage_event
        GROUP BY project_path
        ORDER BY last_ts DESC
        """
    ).fetchall()
    return [dict(row) for row in rows]


def source_status(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT source,
               COUNT(*) AS units,
               COALESCE(SUM(event_count), 0) AS events,
               COALESCE(SUM(session_count), 0) AS sessions,
               MAX(indexed_at) AS last_indexed,
               SUM(CASE WHEN error IS NOT NULL AND error != '' THEN 1 ELSE 0 END) AS errors
        FROM source_unit
        GROUP BY source
        ORDER BY source
        """
    ).fetchall()
    return [dict(row) for row in rows]


def unit_errors(conn: sqlite3.Connection, limit: int = 20) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT source, key, display_path, error, indexed_at
        FROM source_unit
        WHERE error IS NOT NULL AND error != ''
        ORDER BY indexed_at DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [dict(row) for row in rows]


def db_file_size() -> int:
    try:
        return config.DB_PATH.stat().st_size
    except OSError:
        return 0


def reset_index(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM usage_event")
    conn.execute("DELETE FROM session_extra")
    conn.execute("DELETE FROM source_unit")
    conn.execute("DELETE FROM state WHERE key IN ('last_index', 'last_index_stats', 'source_scan')")


def delete_origin(conn: sqlite3.Connection, origin: str) -> None:
    conn.execute("DELETE FROM usage_event WHERE origin = ?", (origin,))
    conn.execute("DELETE FROM source_unit WHERE key = ?", (origin,))


def upsert_source_unit(
    conn: sqlite3.Connection,
    key: str,
    source: str,
    display_path: str,
    mtime_ns: int,
    size: int,
    event_count: int,
    session_count: int,
    indexed_at: float,
    error: Optional[str] = None,
) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO source_unit
            (key, source, display_path, mtime_ns, size, event_count, session_count, indexed_at, error)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            key,
            source,
            display_path,
            int(mtime_ns),
            int(size),
            int(event_count),
            int(session_count),
            float(indexed_at),
            error,
        ),
    )


def upsert_session_extra(
    conn: sqlite3.Connection,
    source: str,
    session_id: str,
    title: str = "",
    source_cost_usd: Optional[float] = None,
    source_tokens_json: Optional[str] = None,
) -> None:
    conn.execute(
        """
        INSERT INTO session_extra(source, session_id, title, source_cost_usd, source_tokens_json)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(source, session_id) DO UPDATE SET
            title = CASE WHEN excluded.title != '' THEN excluded.title ELSE session_extra.title END,
            source_cost_usd = COALESCE(excluded.source_cost_usd, session_extra.source_cost_usd),
            source_tokens_json = COALESCE(excluded.source_tokens_json, session_extra.source_tokens_json)
        """,
        (source, session_id, title or "", source_cost_usd, source_tokens_json),
    )


def insert_events(conn: sqlite3.Connection, rows: Iterable[Tuple[Any, ...]]) -> int:
    sql = """
        INSERT OR REPLACE INTO usage_event ({})
        VALUES ({})
    """.format(", ".join(EVENT_COLUMNS), ", ".join(["?"] * len(EVENT_COLUMNS)))
    rows = list(rows)
    if not rows:
        return 0
    conn.executemany(sql, rows)
    return len(rows)


def cleanup_orphan_session_extra(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        DELETE FROM session_extra
        WHERE NOT EXISTS (
            SELECT 1 FROM usage_event u
            WHERE u.source = session_extra.source
              AND u.session_id = session_extra.session_id
        )
        """
    )


def fetch_events(conn: sqlite3.Connection, where_sql: str, params: Iterable[Any]) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT source, session_id, ts, model, project_path, project_name,
               input_tokens, output_tokens, cache_read_tokens, cache_write_tokens,
               cache_write_long_tokens, reasoning_tokens, source_cost_usd
        FROM usage_event
        WHERE {}
        ORDER BY ts ASC
        """.format(where_sql),
        tuple(params),
    ).fetchall()
    return [dict(row) for row in rows]
