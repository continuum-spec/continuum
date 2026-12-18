"""Local SQLite FTS5 lossless conversation index (Python standard library only).

Read operations (search, get_session, list_sessions, status) strictly open SQLite in URI read-only mode
(?mode=ro) AND immediately set PRAGMA query_only = ON.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import __version__
from .collectors import ParsedSession, parse_timestamp
from .security import (
    MAX_FALLBACK_TERMS,
    MAX_SEARCH_QUERY_CHARS,
    contains_cjk,
    safe_home,
    sanitize_fts_query,
    validate_session_id,
)

DEFAULT_DB_PATH = safe_home() / ".local" / "share" / "continuum" / "index.db"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    source_locator TEXT NOT NULL,
    project TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    content_sha256 TEXT NOT NULL,
    started_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    indexed_at INTEGER NOT NULL,
    message_count INTEGER NOT NULL DEFAULT 0,
    raw_bytes INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    role TEXT NOT NULL,
    timestamp INTEGER,
    content TEXT NOT NULL,
    UNIQUE(session_id, seq)
);

CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
    content,
    content='messages',
    content_rowid='id',
    tokenize='unicode61'
);

CREATE TRIGGER IF NOT EXISTS messages_ai AFTER INSERT ON messages BEGIN
    INSERT INTO messages_fts(rowid, content) VALUES (new.id, new.content);
END;

CREATE TRIGGER IF NOT EXISTS messages_ad AFTER DELETE ON messages BEGIN
    INSERT INTO messages_fts(messages_fts, rowid, content) VALUES ('delete', old.id, old.content);
END;

CREATE TRIGGER IF NOT EXISTS messages_au AFTER UPDATE ON messages BEGIN
    INSERT INTO messages_fts(messages_fts, rowid, content) VALUES ('delete', old.id, old.content);
    INSERT INTO messages_fts(rowid, content) VALUES (new.id, new.content);
END;

CREATE INDEX IF NOT EXISTS idx_sessions_source_updated ON sessions(source, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_sessions_updated ON sessions(updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_messages_session_seq ON messages(session_id, seq);
CREATE INDEX IF NOT EXISTS idx_messages_ts ON messages(timestamp);
"""


def resolve_db_path(db_path: Optional[str] = None) -> Path:
    if db_path:
        return Path(db_path).expanduser().resolve()
    env_path = os.environ.get("CONTINUUM_DB")
    if env_path:
        return Path(env_path).expanduser().resolve()
    return (safe_home() / ".local" / "share" / "continuum" / "index.db").expanduser().resolve()


def make_session_id(source: str, source_locator: str) -> str:
    digest = hashlib.sha256(f"{source}|{source_locator}".encode("utf-8")).hexdigest()[:24]
    return f"ses_{digest}"


def open_readwrite(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(db_path.parent, 0o700)
    except OSError:
        pass
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.executescript(SCHEMA_SQL)
    conn.execute(
        "INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', '1')"
    )
    conn.execute(
        "INSERT OR REPLACE INTO meta (key, value) VALUES ('continuum_version', ?)",
        (__version__,),
    )
    conn.commit()
    try:
        os.chmod(db_path, 0o600)
    except OSError:
        pass
    return conn


def open_readonly(db_path: Path) -> sqlite3.Connection:
    """Open the SQLite index STRICTLY in read-only URI mode + PRAGMA query_only = ON."""
    resolved = db_path.expanduser().resolve()
    if not resolved.is_file():
        raise FileNotFoundError(
            f"Continuum index not found at {resolved}. Run 'continuum index' (or 'python3 -m continuum index') first."
        )
    quoted = urllib.parse.quote(str(resolved), safe="/:")
    last_err: Optional[sqlite3.Error] = None
    for uri in (f"file:{quoted}?mode=ro", f"file:{quoted}?mode=ro&immutable=1"):
        conn: Optional[sqlite3.Connection] = None
        try:
            conn = sqlite3.connect(uri, uri=True, timeout=5.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only = ON;")
            conn.execute("PRAGMA busy_timeout = 3000;")
            conn.execute("SELECT 1 FROM sqlite_master LIMIT 1;").fetchall()
            return conn
        except sqlite3.OperationalError as exc:
            last_err = exc
            if conn is not None:
                conn.close()
    assert last_err is not None
    raise last_err


def index_sessions(db_path: Path, sessions: Sequence[ParsedSession]) -> Dict[str, Any]:
    """Incrementally index parsed sessions into SQLite + FTS5. Unchanged sessions (same SHA-256) are skipped."""
    conn = open_readwrite(db_path)
    now = int(time.time())
    updated_count = 0
    unchanged_count = 0
    messages_written = 0
    session_ids: List[str] = []

    try:
        cur = conn.cursor()
        for sess in sessions:
            sid = make_session_id(sess.source, sess.source_locator)
            session_ids.append(sid)
            existing = cur.execute(
                "SELECT content_sha256 FROM sessions WHERE session_id = ?",
                (sid,),
            ).fetchone()
            if existing is not None and existing["content_sha256"] == sess.content_sha256:
                unchanged_count += 1
                continue

            with conn:
                # Explicitly delete old messages first so FTS5 delete triggers always fire cleanly.
                cur.execute("DELETE FROM messages WHERE session_id = ?", (sid,))
                cur.execute(
                    """
                    INSERT INTO sessions (
                        session_id, source, source_locator, project, title,
                        content_sha256, started_at, updated_at, indexed_at,
                        message_count, raw_bytes
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(session_id) DO UPDATE SET
                        source = excluded.source,
                        source_locator = excluded.source_locator,
                        project = excluded.project,
                        title = excluded.title,
                        content_sha256 = excluded.content_sha256,
                        started_at = excluded.started_at,
                        updated_at = excluded.updated_at,
                        indexed_at = excluded.indexed_at,
                        message_count = excluded.message_count,
                        raw_bytes = excluded.raw_bytes
                    """,
                    (
                        sid,
                        sess.source,
                        sess.source_locator,
                        sess.project,
                        sess.title,
                        sess.content_sha256,
                        sess.started_at,
                        sess.updated_at,
                        now,
                        len(sess.messages),
                        sess.raw_bytes,
                    ),
                )
                msg_rows = [
                    (
                        sid,
                        idx,
                        m.role,
                        m.timestamp if m.timestamp is not None else sess.started_at,
                        m.content,
                    )
                    for idx, m in enumerate(sess.messages)
                ]
                cur.executemany(
                    "INSERT INTO messages (session_id, seq, role, timestamp, content) VALUES (?, ?, ?, ?, ?)",
                    msg_rows,
                )
            updated_count += 1
            messages_written += len(msg_rows)

        cur.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('last_indexed_at', ?)",
            (str(now),),
        )
        conn.commit()
        totals = cur.execute(
            "SELECT COUNT(*) AS sessions_total, COALESCE(SUM(message_count), 0) AS messages_total FROM sessions"
        ).fetchone()
    finally:
        conn.close()

    return {
        "db_path": str(db_path),
        "sessions_updated": updated_count,
        "sessions_unchanged": unchanged_count,
        "messages_written": messages_written,
        "sessions_total": int(totals["sessions_total"]),
        "messages_total": int(totals["messages_total"]),
    }


def _extract_substring_snippet(text: str, needle: str, radius: int = 90) -> str:
    lower_text = text.lower()
    lower_needle = needle.lower()
    idx = lower_text.find(lower_needle)
    if idx < 0:
        return text[: radius * 2].replace("\n", " ")
    start = max(0, idx - radius)
    end = min(len(text), idx + len(needle) + radius)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(text) else ""
    matched = text[idx : idx + len(needle)]
    snippet = text[start:idx] + "[" + matched + "]" + text[idx + len(needle) : end]
    return prefix + snippet.replace("\n", " ") + suffix


def _build_time_filter(
    since: Optional[Any],
    until: Optional[Any],
) -> Tuple[Optional[int], Optional[int]]:
    since_ts = parse_timestamp(since) if since is not None and str(since).strip() != "" else None
    until_ts = parse_timestamp(until) if until is not None and str(until).strip() != "" else None
    if since is not None and str(since).strip() != "" and since_ts is None:
        raise ValueError(f"Invalid 'since' timestamp: {since!r}. Use ISO-8601 (e.g. 2026-12-01) or Unix seconds.")
    if until is not None and str(until).strip() != "" and until_ts is None:
        raise ValueError(f"Invalid 'until' timestamp: {until!r}. Use ISO-8601 (e.g. 2026-12-31) or Unix seconds.")
    return since_ts, until_ts


def search_history(
    db_path: Path,
    query: str,
    source: Optional[str] = None,
    project: Optional[str] = None,
    since: Optional[Any] = None,
    until: Optional[Any] = None,
    limit: int = 10,
) -> Dict[str, Any]:
    """Search lossless indexed messages using SQLite FTS5 (strictly read-only)."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must be a non-empty string.")
    clamped_limit = max(1, min(int(limit), 50))
    since_ts, until_ts = _build_time_filter(since, until)

    fts_expr = sanitize_fts_query(query)
    conn = open_readonly(db_path)
    try:
        where_clauses: List[str] = []
        filter_params: List[Any] = []
        if source and source.strip():
            where_clauses.append("s.source = ?")
            filter_params.append(source.strip())
        if project and project.strip():
            where_clauses.append("INSTR(lower(s.project), lower(?)) > 0")
            filter_params.append(project.strip())
        if since_ts is not None:
            where_clauses.append("COALESCE(m.timestamp, s.updated_at) >= ?")
            filter_params.append(since_ts)
        if until_ts is not None:
            where_clauses.append("COALESCE(m.timestamp, s.updated_at) <= ?")
            filter_params.append(until_ts)

        extra_where = (" AND " + " AND ".join(where_clauses)) if where_clauses else ""
        results: List[Dict[str, Any]] = []
        mode = "fts5"

        if fts_expr:
            sql = f"""
                SELECT
                    m.session_id,
                    s.source,
                    s.project,
                    s.title,
                    m.seq,
                    m.role,
                    COALESCE(m.timestamp, s.updated_at) AS timestamp,
                    snippet(messages_fts, 0, '[', ']', '...', 24) AS snippet,
                    bm25(messages_fts) AS rank
                FROM messages_fts
                JOIN messages m ON m.id = messages_fts.rowid
                JOIN sessions s ON s.session_id = m.session_id
                WHERE messages_fts MATCH ?{extra_where}
                ORDER BY rank ASC, timestamp DESC
                LIMIT ?
            """
            rows = conn.execute(sql, [fts_expr, *filter_params, clamped_limit]).fetchall()
            for r in rows:
                results.append(
                    {
                        "session_id": r["session_id"],
                        "source": r["source"],
                        "project": r["project"],
                        "title": r["title"],
                        "seq": int(r["seq"]),
                        "role": r["role"],
                        "timestamp": int(r["timestamp"]),
                        "snippet": r["snippet"],
                        "score": round(-float(r["rank"]), 4),
                    }
                )

        # Safe parameterized substring fallback for CJK phrases or punctuation-dense code tokens when FTS5 returns 0 hits
        if not results and (contains_cjk(query) or not fts_expr):
            mode = "substring_fallback"
            bounded_query = query.replace("\x00", " ").strip()[:MAX_SEARCH_QUERY_CHARS]
            raw_terms: List[str] = []
            seen_terms = set()
            for tok in bounded_query.split():
                t = tok.strip()
                if not t:
                    continue
                tl = t.lower()
                if tl in seen_terms:
                    continue
                seen_terms.add(tl)
                raw_terms.append(t)
                if len(raw_terms) >= MAX_FALLBACK_TERMS:
                    break
            if raw_terms:
                term_clauses = ["INSTR(lower(m.content), lower(?)) > 0" for _ in raw_terms]
                sql_fb = f"""
                    SELECT
                        m.session_id,
                        s.source,
                        s.project,
                        s.title,
                        m.seq,
                        m.role,
                        COALESCE(m.timestamp, s.updated_at) AS timestamp,
                        m.content
                    FROM messages m
                    JOIN sessions s ON s.session_id = m.session_id
                    WHERE {' AND '.join(term_clauses)}{extra_where}
                    ORDER BY timestamp DESC, m.seq ASC
                    LIMIT ?
                """
                rows = conn.execute(sql_fb, [*raw_terms, *filter_params, clamped_limit]).fetchall()
                first_term = raw_terms[0]
                for r in rows:
                    results.append(
                        {
                            "session_id": r["session_id"],
                            "source": r["source"],
                            "project": r["project"],
                            "title": r["title"],
                            "seq": int(r["seq"]),
                            "role": r["role"],
                            "timestamp": int(r["timestamp"]),
                            "snippet": _extract_substring_snippet(r["content"], first_term),
                            "score": 1.0,
                        }
                    )
    finally:
        conn.close()

    return {
        "query": query,
        "mode": mode,
        "count": len(results),
        "results": results,
    }


def get_session(
    db_path: Path,
    session_id: str,
    offset: int = 0,
    limit: int = 50,
    max_limit: int = 200,
) -> Dict[str, Any]:
    """Read back raw lossless messages for a validated session_id (strictly read-only, zero disk path reads)."""
    sid = validate_session_id(session_id)
    safe_offset = max(0, int(offset))
    safe_limit = max(1, min(int(limit), max_limit))

    conn = open_readonly(db_path)
    try:
        sess = conn.execute(
            """
            SELECT session_id, source, source_locator, project, title,
                   started_at, updated_at, indexed_at, message_count, raw_bytes
            FROM sessions
            WHERE session_id = ?
            """,
            (sid,),
        ).fetchone()
        if sess is None:
            raise KeyError(f"Session not found: {sid}")

        rows = conn.execute(
            """
            SELECT seq, role, timestamp, content
            FROM messages
            WHERE session_id = ?
            ORDER BY seq ASC
            LIMIT ? OFFSET ?
            """,
            (sid, safe_limit, safe_offset),
        ).fetchall()
    finally:
        conn.close()

    total_messages = int(sess["message_count"])
    messages = [
        {
            "seq": int(r["seq"]),
            "role": r["role"],
            "timestamp": int(r["timestamp"]) if r["timestamp"] is not None else int(sess["started_at"]),
            "content": r["content"],
        }
        for r in rows
    ]
    has_more = (safe_offset + len(messages)) < total_messages
    return {
        "session_id": sess["session_id"],
        "source": sess["source"],
        "project": sess["project"],
        "title": sess["title"],
        "started_at": int(sess["started_at"]),
        "updated_at": int(sess["updated_at"]),
        "total_messages": total_messages,
        "offset": safe_offset,
        "limit": safe_limit,
        "has_more": has_more,
        "next_offset": (safe_offset + len(messages)) if has_more else None,
        "messages": messages,
    }


def list_sessions(
    db_path: Path,
    source: Optional[str] = None,
    project: Optional[str] = None,
    limit: int = 20,
    offset: int = 0,
) -> Dict[str, Any]:
    """List recently indexed sessions with optional source/project filters and pagination (read-only)."""
    safe_limit = max(1, min(int(limit), 100))
    safe_offset = max(0, int(offset))

    conn = open_readonly(db_path)
    try:
        clauses: List[str] = []
        params: List[Any] = []
        if source and source.strip():
            clauses.append("source = ?")
            params.append(source.strip())
        if project and project.strip():
            clauses.append("INSTR(lower(project), lower(?)) > 0")
            params.append(project.strip())

        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        total_row = conn.execute(f"SELECT COUNT(*) AS cnt FROM sessions {where_sql}", params).fetchone()
        total = int(total_row["cnt"])

        rows = conn.execute(
            f"""
            SELECT session_id, source, project, title, message_count, started_at, updated_at
            FROM sessions
            {where_sql}
            ORDER BY updated_at DESC, session_id ASC
            LIMIT ? OFFSET ?
            """,
            [*params, safe_limit, safe_offset],
        ).fetchall()
    finally:
        conn.close()

    items = [
        {
            "session_id": r["session_id"],
            "source": r["source"],
            "project": r["project"],
            "title": r["title"],
            "message_count": int(r["message_count"]),
            "started_at": int(r["started_at"]),
            "updated_at": int(r["updated_at"]),
        }
        for r in rows
    ]
    has_more = (safe_offset + len(items)) < total
    return {
        "total": total,
        "offset": safe_offset,
        "limit": safe_limit,
        "has_more": has_more,
        "next_offset": (safe_offset + len(items)) if has_more else None,
        "sessions": items,
    }


def get_index_status(db_path: Path) -> Dict[str, Any]:
    """Return local index health and per-source counts (strictly read-only)."""
    resolved = db_path.expanduser().resolve()
    if not resolved.is_file():
        return {
            "exists": False,
            "db_path": str(resolved),
            "sessions_total": 0,
            "messages_total": 0,
            "db_bytes": 0,
            "by_source": {},
            "last_indexed_at": None,
        }

    conn = open_readonly(resolved)
    try:
        totals = conn.execute(
            "SELECT COUNT(*) AS sessions_total, COALESCE(SUM(message_count), 0) AS messages_total FROM sessions"
        ).fetchone()
        by_src_rows = conn.execute(
            "SELECT source, COUNT(*) AS sessions, COALESCE(SUM(message_count), 0) AS messages "
            "FROM sessions GROUP BY source ORDER BY sessions DESC, source ASC"
        ).fetchall()
        meta_row = conn.execute("SELECT value FROM meta WHERE key = 'last_indexed_at'").fetchone()
    finally:
        conn.close()

    return {
        "exists": True,
        "db_path": str(resolved),
        "sessions_total": int(totals["sessions_total"]),
        "messages_total": int(totals["messages_total"]),
        "db_bytes": resolved.stat().st_size,
        "by_source": {
            r["source"]: {"sessions": int(r["sessions"]), "messages": int(r["messages"])}
            for r in by_src_rows
        },
        "last_indexed_at": int(meta_row["value"]) if meta_row and meta_row["value"].isdigit() else None,
    }
