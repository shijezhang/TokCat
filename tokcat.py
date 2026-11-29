#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "vendor"))

from tokcat import __version__, config, db  # noqa: E402
from tokcat.pricing import PriceBook  # noqa: E402
from tokcat.server import AppState, serve  # noqa: E402


def _progress_printer():
    seen = {"source": None}

    def callback(status):
        phase = status.get("phase")
        source = status.get("source")
        if phase == "indexing" and source != seen["source"]:
            seen["source"] = source
            total = status.get("total") or 0
            print("  {}: {} 个日志文件".format(status.get("source_label") or source, total))
        elif phase == "done":
            print("  {}".format(status.get("message") or "索引完成"))
        elif phase == "error":
            print("  {}".format(status.get("message") or "索引失败"))

    return callback


def _print_stats(stats, cfg):
    print("")
    print("索引完成：{:.1f}s，本次处理 {} 个文件 / {} 条新记录；索引共 {} 条记录、{} 个会话{}".format(
        stats.get("duration", 0.0),
        stats.get("scanned", 0),
        stats.get("events", 0),
        stats.get("total_events", stats.get("events", 0)),
        stats.get("distinct_sessions", stats.get("sessions", 0)),
        "，{} 个错误".format(stats.get("errors", 0)) if stats.get("errors") else "",
    ))
    sources = stats.get("sources") or {}
    for source in config.SOURCE_ORDER:
        row = sources.get(source)
        if not row:
            continue
        print(
            "  {:<22} {:>3} 个文件  {:>7} 条记录  {:>3} 个会话".format(
                row.get("label") or source,
                row.get("units", 0),
                row.get("total_events", row.get("events", 0)),
                row.get("sessions", 0),
            )
        )
        if row.get("discovery_error"):
            print("    发现失败：{}".format(row["discovery_error"]))
    if stats.get("fatal_error"):
        print("  致命错误：{}".format(stats["fatal_error"]))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="tokcat",
        description="TokCat - 本地 AI 编程 token 用量统计仪表盘",
    )
    parser.add_argument("--host", default="127.0.0.1", help="监听地址，默认 127.0.0.1")
    parser.add_argument("--port", type=int, default=8787, help="监听端口，默认 8787")
    parser.add_argument("--no-open", action="store_true", help="启动后不自动打开浏览器")
    parser.add_argument("--rebuild", action="store_true", help="清空索引并全量重建")
    parser.add_argument("--scan", action="store_true", help="只扫描索引，不启动 Web 服务")
    parser.add_argument("--verbose", action="store_true", help="输出详细请求日志和错误堆栈")
    parser.add_argument("--version", action="version", version="TokCat {}".format(__version__))
    args = parser.parse_args(argv)

    config.ensure_dirs()
    db.init_db()
    PriceBook.load()
    cfg = config.load_config()
    state = AppState(cfg)
    state.verbose = args.verbose

    print("TokCat {} - 本地 AI 编程用量".format(__version__))
    print("正在扫描本地日志…")
    stats = state.index.run(full=args.rebuild, progress=_progress_printer())
    if stats is None:
        print("另一个索引任务正在运行")
        return 1
    _print_stats(stats, cfg)

    if args.scan:
        return 0 if not stats.get("fatal_error") else 1

    serve(
        host=args.host,
        port=args.port,
        open_browser=not args.no_open,
        state=state,
        verbose=args.verbose,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
