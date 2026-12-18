"""Unified Continuum v0.3 CLI (pure Python stdlib for index/search/show/mcp/status).

Optional client-side encrypted cold backup commands (init/freeze/thaw/nuke/stats/self-test)
lazily delegate to vault/continuum_vault.py so core local memory commands require ZERO external dependencies.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Sequence

from . import __version__
from .collectors import SUPPORTED_SOURCES, collect_all
from .mcp_server import ContinuumMCPServer
from .security import safe_home
from .store import (
    DEFAULT_DB_PATH,
    get_index_status,
    get_session,
    index_sessions,
    resolve_db_path,
    search_history,
)

VAULT_SUBCOMMANDS = ("init", "freeze", "thaw", "nuke", "stats", "self-test")
DEFAULT_VAULT_CONFIG = safe_home() / ".config" / "continuum-vault" / "config.json"


def _fmt_ts(ts: Optional[int]) -> str:
    if not ts:
        return "unknown"
    try:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (OSError, ValueError, OverflowError):
        return str(ts)


def _format_bytes(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def _effective_db_path(args: argparse.Namespace) -> Path:
    sub_db = getattr(args, "sub_db", None)
    return resolve_db_path(sub_db or getattr(args, "db", None))


def _cmd_index(args: argparse.Namespace) -> int:
    db_path = _effective_db_path(args)
    home_dir = Path(args.home).expanduser() if args.home else None
    sessions, cstats = collect_all(
        sources=args.source or None,
        custom_paths=args.path or None,
        import_zips=args.import_zip or None,
        home=home_dir,
        cursor_roots=args.cursor_root or None,
    )
    istats = index_sessions(db_path, sessions)
    summary = {
        **istats,
        "scanned_files": cstats.scanned_files,
        "sessions_found": cstats.sessions_found,
        "skipped_sensitive": cstats.skipped_sensitive,
        "skipped_errors": cstats.skipped_errors,
    }
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    print(
        f"Indexed {summary['sessions_found']} sessions "
        f"(updated={summary['sessions_updated']}, unchanged={summary['sessions_unchanged']}, "
        f"messages_written={summary['messages_written']}, skipped_sensitive={summary['skipped_sensitive']})"
    )
    print(
        f"Local FTS5 index: {summary['db_path']} "
        f"(total_sessions={summary['sessions_total']}, total_messages={summary['messages_total']})"
    )
    return 0


def _cmd_search(args: argparse.Namespace) -> int:
    db_path = _effective_db_path(args)
    res = search_history(
        db_path,
        query=args.query,
        source=args.source,
        project=args.project,
        since=args.since,
        until=args.until,
        limit=args.limit,
    )
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if not res["results"]:
        print(f"No matches for {args.query!r}.")
        return 0

    print(f"Found {res['count']} match(es) for {args.query!r} [{res['mode']}]:\n")
    for idx, hit in enumerate(res["results"], start=1):
        proj = f"/{hit['project']}" if hit["project"] else ""
        print(
            f"{idx}. [{hit['source']}{proj}] {hit['session_id']} "
            f"(msg #{hit['seq']} · {hit['role']} · {_fmt_ts(hit['timestamp'])})"
        )
        print(f"   {hit['snippet']}\n")
    return 0


def _cmd_show(args: argparse.Namespace) -> int:
    db_path = _effective_db_path(args)
    data = get_session(
        db_path,
        session_id=args.session_id,
        offset=args.offset,
        limit=args.limit,
        max_limit=500,
    )
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    proj = f" | project={data['project']}" if data["project"] else ""
    print(
        f"=== {data['session_id']} | {data['source']}{proj} | "
        f"messages={data['total_messages']} | updated={_fmt_ts(data['updated_at'])} ==="
    )
    if data["title"]:
        print(f"Title: {data['title']}")
    print()
    for m in data["messages"]:
        print(f"[{m['seq']}] ({_fmt_ts(m['timestamp'])}) {m['role'].upper()}:")
        print(m["content"])
        print("-" * 60)
    if data["has_more"]:
        print(
            f"... more messages available. Run: continuum show {data['session_id']} "
            f"--offset {data['next_offset']} --limit {data['limit']}"
        )
    return 0


def _cmd_mcp(args: argparse.Namespace) -> int:
    db_path = _effective_db_path(args)
    server = ContinuumMCPServer(db_path=db_path, stderr=sys.stderr)
    return server.serve_stdio()


def _cmd_status(args: argparse.Namespace) -> int:
    db_path = _effective_db_path(args)
    idx = get_index_status(db_path)

    # Check optional client-side encrypted vault metadata WITHOUT ever reading or exposing keys/tokens
    vault_cfg_path = Path(args.vault_config).expanduser()
    vault_info = {"configured": False, "config_path": str(vault_cfg_path)}
    if vault_cfg_path.is_file():
        try:
            raw_cfg = json.loads(vault_cfg_path.read_text(encoding="utf-8"))
            vault_info = {
                "configured": True,
                "config_path": str(vault_cfg_path),
                "vault_id": str(raw_cfg.get("vault_id", "")),
                "mode": "remote" if raw_cfg.get("endpoint") else "local-only",
                "cipher": str(raw_cfg.get("cipher", "aes")),
            }
        except Exception:
            vault_info = {"configured": True, "config_path": str(vault_cfg_path), "mode": "unreadable"}

    payload = {
        "version": __version__,
        "index": idx,
        "encrypted_backup": vault_info,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(f"=== Continuum v{__version__} Status ===")
    if idx["exists"]:
        print(f"  Local FTS5 Index : {idx['db_path']} ({_format_bytes(idx['db_bytes'])})")
        print(f"  Indexed Sessions : {idx['sessions_total']} ({idx['messages_total']} messages)")
        print(f"  Last Indexed     : {_fmt_ts(idx['last_indexed_at'])}")
        if idx["by_source"]:
            print("  Sources          :")
            for src, counts in idx["by_source"].items():
                print(f"    - {src:<16} {counts['sessions']} sessions, {counts['messages']} messages")
    else:
        print(f"  Local FTS5 Index : not created yet ({idx['db_path']})")
        print("  Tip              : run 'continuum index' (or 'python3 -m continuum index')")

    if vault_info["configured"]:
        print(
            f"  Encrypted Backup : configured (mode={vault_info.get('mode')}, "
            f"vault_id={vault_info.get('vault_id', 'n/a')})"
        )
    else:
        print("  Encrypted Backup : not configured (optional; run 'continuum init' to enable)")
    return 0


def _delegate_to_vault(argv: Sequence[str]) -> int:
    vault_script = Path(__file__).resolve().parent.parent / "vault" / "continuum_vault.py"
    if not vault_script.is_file():
        print(f"ERROR: Encrypted backup module not found at {vault_script}", file=sys.stderr)
        return 1
    spec = importlib.util.spec_from_file_location("_continuum_vault_cli", str(vault_script))
    if spec is None or spec.loader is None:
        print("ERROR: Failed to load vault/continuum_vault.py", file=sys.stderr)
        return 1
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    prev_argv = sys.argv
    try:
        sys.argv = ["continuum", *argv]
        mod.main()
        return 0
    finally:
        sys.argv = prev_argv


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="continuum",
        description=(
            f"Continuum v{__version__} — 100% offline lossless AI conversation search (SQLite FTS5), "
            "read-only Stdio MCP server, and optional client-side encrypted backup."
        ),
        epilog=(
            "Optional client-side encrypted backup subcommands (require PyCA 'cryptography'): "
            "init, freeze, thaw, stats, nuke, self-test."
        ),
    )
    p.add_argument("--version", action="version", version=f"continuum {__version__}")
    p.add_argument(
        "--db",
        default=None,
        help=f"Path to local SQLite FTS5 index (default: $CONTINUUM_DB or {DEFAULT_DB_PATH})",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    p_idx = sub.add_parser("index", help="Offline scan & index raw lossless AI conversations into SQLite FTS5")
    p_idx.add_argument("--db", dest="sub_db", default=argparse.SUPPRESS, help="Path to local SQLite FTS5 index")
    p_idx.add_argument(
        "--source",
        "--harness",
        dest="source",
        action="append",
        choices=list(SUPPORTED_SOURCES),
        help="Limit auto-discovery to specific local AI tool(s) (repeatable)",
    )
    p_idx.add_argument("--path", action="append", help="Explicit file or directory to index (repeatable)")
    p_idx.add_argument(
        "--import-zip",
        action="append",
        help="Import official ChatGPT / Claude / Gemini Takeout .zip (repeatable; Zip-Slip & Zip-Bomb hardened)",
    )
    p_idx.add_argument("--home", help="Override home directory for auto-discovery")
    p_idx.add_argument("--cursor-root", action="append", help="Explicit Cursor storage directory or state.vscdb")
    p_idx.add_argument("--json", action="store_true", help="Output JSON summary")
    p_idx.set_defaults(func=_cmd_index)

    p_search = sub.add_parser("search", help="Search indexed lossless conversations via SQLite FTS5 (read-only)")
    p_search.add_argument("query", help="Search query string")
    p_search.add_argument("--db", dest="sub_db", default=argparse.SUPPRESS, help="Path to local SQLite FTS5 index")
    p_search.add_argument("--source", help="Filter by source tool (e.g. claude-code, cursor, codex)")
    p_search.add_argument("--project", help="Filter by project/workspace substring")
    p_search.add_argument("--since", help="Filter messages since ISO-8601 date/time or Unix timestamp")
    p_search.add_argument("--until", help="Filter messages until ISO-8601 date/time or Unix timestamp")
    p_search.add_argument("--limit", type=int, default=10, help="Max results (1-50, default 10)")
    p_search.add_argument("--json", action="store_true", help="Output JSON")
    p_search.set_defaults(func=_cmd_search)

    p_show = sub.add_parser("show", help="Read back verbatim lossless messages for a session_id (read-only)")
    p_show.add_argument("session_id", help="Opaque session_id (ses_...) returned by search or list_sessions")
    p_show.add_argument("--db", dest="sub_db", default=argparse.SUPPRESS, help="Path to local SQLite FTS5 index")
    p_show.add_argument("--offset", type=int, default=0, help="Message offset (default 0)")
    p_show.add_argument("--limit", type=int, default=50, help="Messages per page (1-500, default 50)")
    p_show.add_argument("--json", action="store_true", help="Output JSON")
    p_show.set_defaults(func=_cmd_show)

    p_mcp = sub.add_parser("mcp", help="Run strictly read-only 3-tool MCP JSON-RPC 2.0 server over Stdio")
    p_mcp.add_argument("--db", dest="sub_db", default=argparse.SUPPRESS, help="Path to local SQLite FTS5 index")
    p_mcp.set_defaults(func=_cmd_mcp)

    p_status = sub.add_parser("status", help="Show local FTS5 index stats and optional encrypted backup status")
    p_status.add_argument("--db", dest="sub_db", default=argparse.SUPPRESS, help="Path to local SQLite FTS5 index")
    p_status.add_argument(
        "--vault-config",
        default=str(DEFAULT_VAULT_CONFIG),
        help="Optional vault config path (metadata check only; keys are never printed)",
    )
    p_status.add_argument("--json", action="store_true", help="Output JSON")
    p_status.set_defaults(func=_cmd_status)

    return p


def _find_vault_subcommand(argv: Sequence[str]) -> Optional[str]:
    """Detect if argv targets one of the optional client-side encrypted backup commands."""
    skip_next = False
    for tok in argv:
        if skip_next:
            skip_next = False
            continue
        if tok in ("--config", "--state"):
            skip_next = True
            continue
        if tok.startswith("-"):
            continue
        return tok if tok in VAULT_SUBCOMMANDS else None
    return None


def main(argv: Optional[Sequence[str]] = None) -> None:
    raw_argv: List[str] = list(sys.argv[1:] if argv is None else argv)
    vault_cmd = _find_vault_subcommand(raw_argv)
    if vault_cmd is not None:
        sys.exit(_delegate_to_vault(raw_argv))

    parser = _build_parser()
    args = parser.parse_args(raw_argv)
    try:
        rc = args.func(args)
        sys.exit(rc)
    except (ValueError, KeyError, FileNotFoundError, PermissionError, sqlite3.Error) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
