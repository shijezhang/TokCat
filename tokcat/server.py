from __future__ import annotations

import json
import mimetypes
import secrets
import threading
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, unquote, urlparse

from . import __version__, aggregate, config, db
from .indexer import IndexManager
from .pricing import PriceBook
from .util import RangeInfo, now_ts, resolve_range, safe_int, safe_str


class AppState:
    def __init__(self, cfg: Optional[Dict[str, Any]] = None):
        self.cfg = cfg or config.load_config()
        self.pricebook = PriceBook.load()
        self.index = IndexManager(self.cfg)
        self.csrf_token = secrets.token_urlsafe(24)
        self.port = 0
        self.host = "127.0.0.1"
        self.verbose = False
        self._refresh_thread: Optional[threading.Thread] = None

    def start_refresh(self, full: bool = False) -> bool:
        if self.index.running():
            return False
        self._refresh_thread = threading.Thread(
            target=self._refresh_worker,
            args=(full,),
            name="tokcat-index",
            daemon=True,
        )
        self._refresh_thread.start()
        return True

    def _refresh_worker(self, full: bool) -> None:
        self.index.run(full=full)

    def save_prices(self, data: Dict[str, Any]) -> Dict[str, Any]:
        fresh = PriceBook.load()
        public = fresh.save(data)
        self.pricebook = fresh
        return public


def _range_from_query(conn, params: Dict[str, str]) -> RangeInfo:
    min_ts = db.min_event_ts(conn)
    return resolve_range(
        params.get("range", "7d"),
        from_str=params.get("from"),
        to_str=params.get("to"),
        min_ts=min_ts,
        granularity=params.get("granularity") or None,
    )


def _meta(conn, state: AppState) -> Dict[str, Any]:
    last_index = db.get_state(conn, "last_index")
    last_stats = db.get_state(conn, "last_index_stats", {})
    source_scan = db.get_state(conn, "source_scan", {})
    status_rows = {row["source"]: row for row in db.source_status(conn)}
    unit_errors = db.unit_errors(conn)
    errors_by_source: Dict[str, list] = {}
    for row in unit_errors:
        errors_by_source.setdefault(row["source"], []).append(
            {"path": row.get("display_path"), "error": row.get("error")}
        )
    models = db.distinct_models(conn)
    projects = db.distinct_projects(conn)
    session_counts = {
        row["source"]: int(row["n"])
        for row in conn.execute(
            "SELECT source, COUNT(DISTINCT session_id) AS n FROM usage_event GROUP BY source"
        ).fetchall()
    }
    event_counts = {
        row["source"]: int(row["n"])
        for row in conn.execute(
            "SELECT source, COUNT(*) AS n FROM usage_event GROUP BY source"
        ).fetchall()
    }
    unknown_models = state.pricebook.unknown_models([row["model"] for row in models])

    sources = []
    for source in config.SOURCE_ORDER:
        status = status_rows.get(source, {})
        scan = source_scan.get(source, {}) if isinstance(source_scan, dict) else {}
        roots = config.source_roots(state.cfg, source)
        sources.append(
            {
                "key": source,
                "label": config.SOURCE_LABELS.get(source, source),
                "color": config.SOURCE_COLORS.get(source, "series-8"),
                "enabled": source in state.cfg.get("enabled_sources", []),
                "paths": [config.display_path(path) for path in roots],
                "units": int(status.get("units") or 0),
                "events": event_counts.get(source, 0),
                "sessions": session_counts.get(source, 0),
                "errors": int(status.get("errors") or 0) + int(scan.get("errors") or 0),
                "last_indexed": status.get("last_indexed"),
                "present": int(status.get("units") or 0) > 0 or int(scan.get("units") or 0) > 0,
                "scan_units": int(scan.get("units") or 0),
                "scan_skipped": int(scan.get("skipped") or 0),
                "discovery_error": safe_str(scan.get("discovery_error")),
                "unit_errors": errors_by_source.get(source, [])[:3],
            }
        )

    total_events = sum(event_counts.values())
    total_sessions = sum(session_counts.values())
    tz = datetime.now().astimezone()
    return {
        "version": __version__,
        "now": now_ts(),
        "csrf_token": state.csrf_token,
        "server": {"host": state.host, "port": state.port},
        "timezone": {
            "name": tz.tzname() or "",
            "offset_minutes": int(tz.utcoffset().total_seconds() // 60) if tz.utcoffset() else 0,
            "label": tz.strftime("%Z"),
        },
        "last_index": last_index,
        "last_index_stats": last_stats,
        "index_status": state.index.status(),
        "auto_refresh_on_open": bool(state.cfg.get("auto_refresh_on_open", True)),
        "counts": {
            "events": total_events,
            "sessions": total_sessions,
            "models": len(models),
            "projects": len(projects),
            "db_size": db.db_file_size(),
        },
        "sources": sources,
        "source_order": list(config.SOURCE_ORDER),
        "models": models,
        "projects": projects[:300],
        "prices": {
            "path": str(state.pricebook.path),
            "currency": state.pricebook.data.get("currency", "USD"),
            "symbol": state.pricebook.data.get("symbol", "$"),
            "updated_at": state.pricebook.data.get("updated_at", ""),
            "unknown_models": unknown_models,
            "load_error": state.pricebook.load_error,
        },
        "min_ts": db.min_event_ts(conn),
        "max_ts": db.max_event_ts(conn),
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "TokCat/{}".format(__version__)
    protocol_version = "HTTP/1.1"

    @property
    def state(self) -> AppState:
        return self.server.state  # type: ignore[attr-defined]

    def log_message(self, format: str, *args: Any) -> None:
        if getattr(self.state, "verbose", False):
            super().log_message(format, *args)

    def _read_json(self) -> Dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        if length > 2_000_000:
            raise ValueError("请求体过大")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("JSON 无法解析：{}".format(exc))
        if not isinstance(data, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return data

    def _send_json(self, data: Any, status: int = 200) -> None:
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _error(self, message: str, status: int = 400) -> None:
        self._send_json({"error": message}, status=status)

    def _check_mutation(self) -> bool:
        origin = self.headers.get("Origin", "")
        if origin:
            allowed = {
                "http://127.0.0.1:{}".format(self.state.port),
                "http://localhost:{}".format(self.state.port),
                "http://[::1]:{}".format(self.state.port),
            }
            if origin not in allowed:
                self._error("来源不被允许", 403)
                return False
        token = self.headers.get("X-TokCat-Token", "")
        if not secrets.compare_digest(token, self.state.csrf_token):
            self._error("缺少或无效的本地令牌", 403)
            return False
        return True

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if path.startswith("/api/"):
            self._handle_api_get(path, parse_qs(parsed.query))
            return
        self._serve_static(path)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/refresh":
            if not self._check_mutation():
                return
            try:
                body = self._read_json()
            except ValueError as exc:
                self._error(str(exc))
                return
            full = bool(body.get("rebuild"))
            started = self.state.start_refresh(full=full)
            self._send_json(
                {"started": started, "status": self.state.index.status()},
                status=202 if started else 200,
            )
            return
        self._error("Not found", 404)

    def do_PUT(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/prices":
            if not self._check_mutation():
                return
            try:
                body = self._read_json()
                public = self.state.save_prices(body)
            except ValueError as exc:
                self._error(str(exc))
                return
            except Exception as exc:
                self._error("价格表保存失败：{}".format(exc), 500)
                return
            self._send_json({"ok": True, "prices": public})
            return
        self._error("Not found", 404)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Allow", "GET, POST, PUT, OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _handle_api_get(self, path: str, query: Dict[str, list]) -> None:
        params = {key: values[-1] for key, values in query.items() if values}
        try:
            if path == "/api/health":
                self._send_json({"ok": True, "version": __version__, "now": now_ts()})
                return
            conn = db.connect(readonly=True)
            try:
                if path == "/api/meta":
                    self._send_json(_meta(conn, self.state))
                    return
                if path == "/api/glance":
                    self._send_json(aggregate.glance(conn, self.state.pricebook))
                    return
                if path == "/api/dashboard":
                    range_info = _range_from_query(conn, params)
                    data = aggregate.dashboard(
                        conn,
                        range_info,
                        self.state.pricebook,
                        source=safe_str(params.get("source")),
                        model=safe_str(params.get("model")),
                        project=safe_str(params.get("project")),
                        session_limit=max(1, min(safe_int(params.get("session_limit"), 50), 200)),
                    )
                    data["price"] = {
                        "currency": self.state.pricebook.data.get("currency", "USD"),
                        "symbol": self.state.pricebook.data.get("symbol", "$"),
                        "unknown_models": self.state.pricebook.unknown_models(
                            [row["model"] for row in db.distinct_models(conn)]
                        ),
                    }
                    self._send_json(data)
                    return
                if path == "/api/sessions":
                    range_info = _range_from_query(conn, params)
                    data = aggregate.sessions_page(
                        conn,
                        range_info,
                        self.state.pricebook,
                        source=safe_str(params.get("source")),
                        model=safe_str(params.get("model")),
                        project=safe_str(params.get("project")),
                        sort=safe_str(params.get("sort")) or "end",
                        page=safe_int(params.get("page"), 1),
                        page_size=safe_int(params.get("page_size"), 50),
                    )
                    self._send_json(data)
                    return
                if path == "/api/prices":
                    public = self.state.pricebook.to_public()
                    public["unknown_models"] = self.state.pricebook.unknown_models(
                        [row["model"] for row in db.distinct_models(conn)]
                    )
                    self._send_json(public)
                    return
            finally:
                conn.close()
            self._error("Not found", 404)
        except ValueError as exc:
            self._error(str(exc))
        except Exception as exc:
            if getattr(self.state, "verbose", False):
                import traceback

                traceback.print_exc()
            self._error("服务端错误：{}".format(exc), 500)

    def _serve_static(self, path: str) -> None:
        if path in ("", "/"):
            relative = "index.html"
        else:
            relative = unquote(path).lstrip("/")
        web_root = config.WEB_DIR.resolve()
        target = (web_root / relative).resolve()
        try:
            target.relative_to(web_root)
        except ValueError:
            self._error("Not found", 404)
            return
        if target.is_dir():
            target = target / "index.html"
        if not target.exists() or not target.is_file():
            self._error("Not found", 404)
            return
        content_type, _ = mimetypes.guess_type(str(target))
        if target.suffix == ".js":
            content_type = "text/javascript; charset=utf-8"
        elif target.suffix == ".css":
            content_type = "text/css; charset=utf-8"
        elif target.suffix == ".html":
            content_type = "text/html; charset=utf-8"
        elif target.suffix == ".svg":
            content_type = "image/svg+xml"
        elif target.suffix == ".md":
            content_type = "text/markdown; charset=utf-8"
        content_type = content_type or "application/octet-stream"
        try:
            payload = target.read_bytes()
        except OSError:
            self._error("Not found", 404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; font-src 'self'; connect-src 'self'",
        )
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass


class TokCatServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, handler, state: AppState):
        self.state = state
        super().__init__(address, handler)


def create_server(host: str = "127.0.0.1", port: int = 8787, state: Optional[AppState] = None) -> TokCatServer:
    state = state or AppState()
    state.host = host
    last_error: Optional[Exception] = None
    for offset in range(0, 20):
        candidate = port + offset
        try:
            server = TokCatServer((host, candidate), Handler, state)
        except OSError as exc:
            last_error = exc
            continue
        state.port = candidate
        return server
    raise RuntimeError("无法绑定端口 {}：{}".format(port, last_error))


def serve(
    host: str = "127.0.0.1",
    port: int = 8787,
    open_browser: bool = True,
    state: Optional[AppState] = None,
    verbose: bool = False,
) -> None:
    state = state or AppState()
    state.verbose = verbose
    db.init_db()
    server = create_server(host, port, state)
    url = "http://{}:{}/".format(host, state.port)
    print("TokCat 正在运行：{}".format(url))
    print("数据目录：{}".format(config.DATA_DIR))
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在停止 TokCat…")
    finally:
        server.server_close()
