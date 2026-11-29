from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, List, Optional

from . import config, db
from .scanners import all_scanners

ProgressCallback = Callable[[Dict[str, Any]], None]


class IndexManager:
    def __init__(self, cfg: Optional[Dict[str, Any]] = None):
        self.cfg = cfg or config.load_config()
        self._lock = threading.Lock()
        self._status: Dict[str, Any] = {
            "running": False,
            "started_at": None,
            "finished_at": None,
            "phase": "idle",
            "source": "",
            "source_label": "",
            "current": 0,
            "total": 0,
            "events": 0,
            "message": "",
        }
        self._last_stats: Dict[str, Any] = {}

    def status(self) -> Dict[str, Any]:
        return dict(self._status)

    def running(self) -> bool:
        return bool(self._status.get("running"))

    def last_stats(self) -> Dict[str, Any]:
        return dict(self._last_stats)

    def _update(self, progress: Optional[ProgressCallback] = None, **values: Any) -> None:
        self._status.update(values)
        if progress is not None:
            try:
                progress(self.status())
            except Exception:
                pass

    def run(self, full: bool = False, progress: Optional[ProgressCallback] = None) -> Optional[Dict[str, Any]]:
        if not self._lock.acquire(blocking=False):
            return None
        started = time.time()
        self._update(
            progress,
            running=True,
            started_at=started,
            finished_at=None,
            phase="discovering",
            source="",
            source_label="",
            current=0,
            total=0,
            events=0,
            message="正在扫描数据源…",
        )
        conn = None
        stats: Dict[str, Any] = {
            "full": bool(full),
            "started_at": started,
            "finished_at": None,
            "duration": 0.0,
            "units": 0,
            "scanned": 0,
            "skipped": 0,
            "events": 0,
            "sessions": 0,
            "errors": 0,
            "warnings": 0,
            "sources": {},
        }
        try:
            db.init_db()
            conn = db.connect()
            if full:
                db.reset_index(conn)
                conn.commit()

            existing_by_source: Dict[str, Dict[str, Dict[str, Any]]] = {}
            for row in conn.execute(
                "SELECT key, source, mtime_ns, size, event_count, session_count, indexed_at, error FROM source_unit"
            ).fetchall():
                existing_by_source.setdefault(row["source"], {})[row["key"]] = dict(row)

            source_scan: Dict[str, Any] = {}
            enabled = self.cfg.get("enabled_sources") or config.SOURCE_ORDER
            scanner_classes = [scanner for scanner in all_scanners() if scanner.source in enabled]

            for scanner_class in scanner_classes:
                scanner = scanner_class()
                source = scanner.source
                label = scanner.label
                self._update(
                    progress,
                    phase="scanning",
                    source=source,
                    source_label=label,
                    current=0,
                    total=0,
                    message="正在查找 {} 日志…".format(label),
                )
                source_stats = {
                    "label": label,
                    "units": 0,
                    "scanned": 0,
                    "skipped": 0,
                    "events": 0,
                    "sessions": 0,
                    "errors": 0,
                }
                try:
                    units = scanner.discover(self.cfg)
                except Exception as exc:
                    source_stats["errors"] += 1
                    source_stats["discovery_error"] = str(exc)
                    source_scan[source] = source_stats
                    stats["errors"] += 1
                    stats["sources"][source] = source_stats
                    continue

                total = len(units)
                source_stats["units"] = total
                stats["units"] += total
                self._update(
                    progress,
                    phase="indexing",
                    source=source,
                    source_label=label,
                    current=0,
                    total=total,
                    message="正在解析 {}（0/{}）…".format(label, total),
                )
                existing = existing_by_source.get(source, {})
                seen_keys = set()

                for position, unit in enumerate(units, 1):
                    if unit.key in seen_keys:
                        continue
                    seen_keys.add(unit.key)
                    previous = existing.get(unit.key)
                    unchanged = (
                        not full
                        and previous is not None
                        and int(previous.get("mtime_ns") or 0) == int(unit.mtime_ns)
                        and int(previous.get("size") or 0) == int(unit.size)
                    )
                    if unchanged:
                        source_stats["skipped"] += 1
                        stats["skipped"] += 1
                        self._update(
                            progress,
                            current=position,
                            total=total,
                            message="正在解析 {}（{}/{}）…".format(label, position, total),
                        )
                        continue

                    try:
                        result = scanner.parse(unit)
                    except Exception as exc:
                        source_stats["errors"] += 1
                        stats["errors"] += 1
                        error_text = "{}: {}".format(type(exc).__name__, exc)
                        event_count = int(previous.get("event_count") or 0) if previous else 0
                        session_count = int(previous.get("session_count") or 0) if previous else 0
                        with conn:
                            db.upsert_source_unit(
                                conn,
                                unit.key,
                                source,
                                unit.display_path,
                                unit.mtime_ns,
                                unit.size,
                                event_count,
                                session_count,
                                time.time(),
                                error_text[:500],
                            )
                        self._update(progress, current=position, total=total)
                        continue

                    events = result.events
                    session_ids = {event.session_id for event in events if event.session_id}
                    rows = [event.to_row(unit.key) for event in events]
                    with conn:
                        conn.execute("DELETE FROM usage_event WHERE origin = ?", (unit.key,))
                        db.insert_events(conn, rows)
                        for session in result.sessions:
                            db.upsert_session_extra(
                                conn,
                                session.source,
                                session.session_id,
                                session.title,
                                session.source_cost_usd,
                                session.source_tokens_json,
                            )
                        db.upsert_source_unit(
                            conn,
                            unit.key,
                            source,
                            unit.display_path,
                            unit.mtime_ns,
                            unit.size,
                            len(rows),
                            len(session_ids),
                            time.time(),
                            None,
                        )
                    source_stats["scanned"] += 1
                    source_stats["events"] += len(rows)
                    source_stats["sessions"] += len(session_ids)
                    stats["scanned"] += 1
                    stats["events"] += len(rows)
                    stats["sessions"] += len(session_ids)
                    if result.warnings:
                        stats["warnings"] += len(result.warnings)
                    self._update(
                        progress,
                        current=position,
                        total=total,
                        events=stats["events"],
                        message="正在解析 {}（{}/{}）…".format(label, position, total),
                    )

                # Files that disappeared since the previous run.
                stale = [key for key in existing.keys() if key not in seen_keys]
                if stale:
                    with conn:
                        for key in stale:
                            db.delete_origin(conn, key)
                    source_stats["removed"] = len(stale)

                source_scan[source] = source_stats
                stats["sources"][source] = source_stats

            with conn:
                db.cleanup_orphan_session_extra(conn)
                session_counts = {
                    row["source"]: int(row["n"])
                    for row in conn.execute(
                        "SELECT source, COUNT(DISTINCT session_id) AS n FROM usage_event GROUP BY source"
                    ).fetchall()
                }
            stats["distinct_sessions"] = sum(session_counts.values())
            stats["total_events"] = db.event_count(conn)
            stats["total_sessions"] = stats["distinct_sessions"]
            event_counts = {
                row["source"]: int(row["n"])
                for row in conn.execute(
                    "SELECT source, COUNT(*) AS n FROM usage_event GROUP BY source"
                ).fetchall()
            }
            for source, count in session_counts.items():
                if source in stats["sources"]:
                    stats["sources"][source]["sessions"] = count
            for source, count in event_counts.items():
                if source in stats["sources"]:
                    stats["sources"][source]["total_events"] = count
            finished = time.time()
            stats["finished_at"] = finished
            stats["duration"] = finished - started
            with conn:
                db.set_state(conn, "last_index", finished)
                db.set_state(conn, "last_index_stats", stats)
                db.set_state(conn, "source_scan", source_scan)
            self._last_stats = stats
            self._update(
                progress,
                running=False,
                finished_at=finished,
                phase="done",
                current=stats["units"],
                total=stats["units"],
                events=stats["events"],
                message="索引完成，本次处理 {} 个文件 / {} 条记录".format(
                    stats["scanned"], stats["events"]
                ),
            )
            return stats
        except Exception as exc:
            finished = time.time()
            stats["finished_at"] = finished
            stats["duration"] = finished - started
            stats["fatal_error"] = "{}: {}".format(type(exc).__name__, exc)
            self._last_stats = stats
            self._update(
                progress,
                running=False,
                finished_at=finished,
                phase="error",
                message="索引失败：{}".format(exc),
            )
            return stats
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
            self._lock.release()


def stats_from_db(conn) -> Dict[str, Any]:
    return {
        "last_index": db.get_state(conn, "last_index"),
        "last_stats": db.get_state(conn, "last_index_stats", {}),
        "source_scan": db.get_state(conn, "source_scan", {}),
    }
