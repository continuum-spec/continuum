"""Offline lossless conversation collectors and parsers (Python standard library only).

Supported sources:
- Claude Code   (~/.claude/projects/**/*.jsonl)
- Cursor        (strict read-only snapshot copy of state.vscdb opened with ?mode=ro + PRAGMA query_only=ON)
- Codex CLI     (~/.codex/sessions/**/*.jsonl)
- OpenClaw      (~/.openclaw/workspace/**/*.{jsonl,md} & ~/.openclaw/agents/**/sessions/*.jsonl)
- Antigravity   (~/.gemini/antigravity/brain/*/.system_generated/logs/transcript.jsonl)
- Export ZIPs   (--import-zip: ChatGPT, Claude, Gemini Takeout, generic ZIPs; Zip-Slip & Zip-Bomb hardened)
- Custom paths  (--path: explicit files/directories, subject to strict sensitive-path exclusions)
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import urllib.parse
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .security import (
    ALLOWED_TEXT_EXTENSIONS,
    MAX_SINGLE_FILE_BYTES,
    MAX_ZIP_ENTRIES,
    MAX_ZIP_ENTRY_BYTES,
    MAX_ZIP_TOTAL_BYTES,
    is_path_within_base,
    is_sensitive_path,
    read_zip_member_bounded,
    safe_home,
    validate_zip_member,
)

SUPPORTED_SOURCES = ("claude-code", "cursor", "codex", "openclaw", "antigravity")


@dataclass
class ParsedMessage:
    role: str
    content: str
    timestamp: Optional[int] = None


@dataclass
class ParsedSession:
    source: str
    source_locator: str
    project: str
    title: str
    content_sha256: str
    started_at: int
    updated_at: int
    raw_bytes: int
    messages: List[ParsedMessage] = field(default_factory=list)


@dataclass
class CollectStats:
    scanned_files: int = 0
    sessions_found: int = 0
    skipped_sensitive: int = 0
    skipped_errors: int = 0
    warnings: List[str] = field(default_factory=list)


class _TextHTMLParser(HTMLParser):
    """Minimal stdlib HTML-to-text extractor for Gemini Takeout HTML archives."""

    def __init__(self) -> None:
        super().__init__()
        self._parts: List[str] = []
        self._skip = False

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in ("script", "style"):
            self._skip = True
        elif t in ("p", "div", "br", "li", "h1", "h2", "h3", "h4", "tr"):
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style"):
            self._skip = False

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self._parts.append(data)

    def get_text(self) -> str:
        text = html.unescape("".join(self._parts))
        lines = [ln.rstrip() for ln in text.splitlines()]
        return "\n".join(ln for ln in lines if ln.strip()).strip()


def parse_timestamp(value: Any) -> Optional[int]:
    """Parse Unix seconds/milliseconds or ISO-8601 strings into Unix integer seconds."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        num = float(value)
        if num <= 0:
            return None
        if num > 1e11:  # milliseconds
            num /= 1000.0
        return int(num)
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        if re.fullmatch(r"\d+(\.\d+)?", s):
            return parse_timestamp(float(s))
        iso = s[:-1] + "+00:00" if s.endswith("Z") else s
        try:
            dt = datetime.fromisoformat(iso)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return int(dt.timestamp())
        except ValueError:
            pass
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
                return int(dt.timestamp())
            except ValueError:
                continue
    return None


def _normalize_role(role: Any) -> str:
    if not isinstance(role, str):
        return "raw"
    r = role.strip().lower()
    if r in ("user", "human", "prompt", "me"):
        return "user"
    if r in ("assistant", "ai", "model", "bot", "agent", "claude", "gpt", "gemini"):
        return "assistant"
    if r in ("system", "developer"):
        return "system"
    if r in ("tool", "function", "tool_result", "tool_use"):
        return "tool"
    return r[:24] if r else "raw"


def _flatten_content(content: Any) -> str:
    """Losslessly convert string/list/dict LLM message payloads into verbatim text."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, (int, float, bool)):
        return str(content)
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, str):
                if item:
                    parts.append(item)
            elif isinstance(item, dict):
                itype = str(item.get("type", "")).lower()
                if itype in ("text", "input_text", "output_text", "markdown"):
                    txt = item.get("text") or item.get("content") or ""
                    if isinstance(txt, str) and txt:
                        parts.append(txt)
                elif itype == "thinking":
                    txt = item.get("thinking") or item.get("text") or ""
                    if isinstance(txt, str) and txt:
                        parts.append(f"[thinking]\n{txt}")
                elif itype == "tool_use":
                    name = item.get("name", "tool")
                    inp = item.get("input", {})
                    parts.append(f"[tool_use: {name}] {json.dumps(inp, ensure_ascii=False)}")
                elif itype == "tool_result":
                    inner = _flatten_content(item.get("content") or item.get("output") or "")
                    if inner:
                        parts.append(f"[tool_result] {inner}")
                else:
                    for key in ("text", "content", "message", "value"):
                        if key in item and item[key]:
                            sub = _flatten_content(item[key])
                            if sub:
                                parts.append(sub)
                                break
                    else:
                        parts.append(json.dumps(item, ensure_ascii=False))
            else:
                parts.append(str(item))
        return "\n".join(p for p in parts if p)
    if isinstance(content, dict):
        if "parts" in content and isinstance(content["parts"], list):
            return _flatten_content(content["parts"])
        for key in ("text", "content", "message"):
            if key in content and content[key]:
                return _flatten_content(content[key])
        return json.dumps(content, ensure_ascii=False)
    return str(content)


def _derive_title(messages: Sequence[ParsedMessage], fallback: str) -> str:
    for m in messages:
        if m.role == "user" and m.content.strip():
            first_line = m.content.strip().splitlines()[0].strip()
            return first_line[:120]
    for m in messages:
        if m.content.strip():
            first_line = m.content.strip().splitlines()[0].strip()
            return first_line[:120]
    return fallback[:120]


def _bounds_timestamps(messages: Sequence[ParsedMessage], default_ts: int) -> Tuple[int, int]:
    ts_list = [m.timestamp for m in messages if isinstance(m.timestamp, int) and m.timestamp > 0]
    if ts_list:
        return min(ts_list), max(ts_list)
    return default_ts, default_ts


def _read_file_bounded(path: Path) -> Optional[bytes]:
    try:
        st = path.stat()
        if st.st_size > MAX_SINGLE_FILE_BYTES:
            return None
        return path.read_bytes()
    except OSError:
        return None


def parse_jsonl_session(
    source: str,
    source_locator: str,
    project: str,
    raw_bytes: bytes,
    mtime: int,
) -> Optional[ParsedSession]:
    """Parse Claude Code, Codex CLI, OpenClaw, Antigravity, or generic JSONL conversation logs."""
    text = raw_bytes.decode("utf-8", errors="replace")
    messages: List[ParsedMessage] = []
    detected_project = project
    detected_title = ""
    raw_fallback_lines: List[str] = []

    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except json.JSONDecodeError:
            raw_fallback_lines.append(s)
            continue

        if not isinstance(obj, dict):
            raw_fallback_lines.append(s)
            continue

        ts = (
            parse_timestamp(obj.get("timestamp"))
            or parse_timestamp(obj.get("created_at"))
            or parse_timestamp(obj.get("time"))
            or parse_timestamp(obj.get("ts"))
        )

        # Capture project/cwd hints when present
        cwd = obj.get("cwd")
        if isinstance(cwd, str) and cwd.strip() and not detected_project:
            detected_project = Path(cwd.strip()).name
        if isinstance(obj.get("title"), str) and obj["title"].strip() and not detected_title:
            detected_title = obj["title"].strip()

        rec_type = str(obj.get("type", "")).lower()

        # Codex CLI session_meta
        if rec_type == "session_meta" and isinstance(obj.get("payload"), dict):
            pcwd = obj["payload"].get("cwd")
            if isinstance(pcwd, str) and pcwd.strip():
                detected_project = Path(pcwd.strip()).name
            continue

        # Codex CLI response_item / event_msg
        if rec_type == "response_item" and isinstance(obj.get("payload"), dict):
            payload = obj["payload"]
            pts = parse_timestamp(payload.get("timestamp")) or ts
            role = _normalize_role(payload.get("role") or payload.get("type"))
            body = _flatten_content(payload.get("content") or payload.get("text") or payload.get("output") or "")
            if body.strip():
                messages.append(ParsedMessage(role=role, content=body, timestamp=pts))
            continue

        if rec_type == "event_msg" and isinstance(obj.get("payload"), dict):
            payload = obj["payload"]
            ptype = str(payload.get("type", "")).lower()
            if ptype in ("user_message", "agent_message", "assistant_message"):
                role = "user" if "user" in ptype else "assistant"
                body = _flatten_content(payload.get("message") or payload.get("text") or "")
                if body.strip():
                    messages.append(ParsedMessage(role=role, content=body, timestamp=ts))
                continue

        # Claude Code / OpenClaw nested message object: {"type": "user"|"assistant", "message": {"role": ..., "content": ...}}
        if isinstance(obj.get("message"), dict):
            msg_obj = obj["message"]
            role = _normalize_role(msg_obj.get("role") or obj.get("role") or rec_type)
            body = _flatten_content(msg_obj.get("content") or msg_obj.get("text") or "")
            if body.strip():
                messages.append(ParsedMessage(role=role, content=body, timestamp=ts))
            continue

        # Flat message formats (Antigravity transcript, generic JSONL, OpenClaw)
        role_raw = obj.get("role") or obj.get("sender") or obj.get("author") or (rec_type if rec_type in ("user", "assistant", "human", "model", "system", "tool") else None)
        body_raw = None
        for field_name in ("content", "text", "message", "parts", "prompt", "response"):
            if field_name in obj and obj[field_name] is not None:
                body_raw = obj[field_name]
                break
        if role_raw is not None and body_raw is not None:
            body = _flatten_content(body_raw)
            if body.strip():
                messages.append(ParsedMessage(role=_normalize_role(role_raw), content=body, timestamp=ts))
                continue

        # Preserve unknown structured records losslessly if nothing matched later
        raw_fallback_lines.append(s)

    if not messages and raw_fallback_lines:
        messages.append(
            ParsedMessage(
                role="raw",
                content="\n".join(raw_fallback_lines),
                timestamp=mtime,
            )
        )

    if not messages:
        return None

    started_at, updated_at = _bounds_timestamps(messages, mtime)
    title = detected_title or _derive_title(messages, Path(source_locator).stem)
    return ParsedSession(
        source=source,
        source_locator=source_locator,
        project=detected_project,
        title=title,
        content_sha256=hashlib.sha256(raw_bytes).hexdigest(),
        started_at=started_at,
        updated_at=updated_at,
        raw_bytes=len(raw_bytes),
        messages=messages,
    )


def parse_plain_text_session(
    source: str,
    source_locator: str,
    project: str,
    raw_bytes: bytes,
    mtime: int,
    is_html: bool = False,
) -> Optional[ParsedSession]:
    """Parse Markdown, plain text, or HTML export documents losslessly."""
    decoded = raw_bytes.decode("utf-8", errors="replace").strip()
    if not decoded:
        return None
    if is_html:
        parser = _TextHTMLParser()
        parser.feed(decoded)
        content = parser.get_text() or decoded
    else:
        content = decoded

    title = Path(source_locator).stem
    for line in content.splitlines():
        s = line.strip().lstrip("#").strip()
        if s:
            title = s[:120]
            break

    return ParsedSession(
        source=source,
        source_locator=source_locator,
        project=project,
        title=title,
        content_sha256=hashlib.sha256(raw_bytes).hexdigest(),
        started_at=mtime,
        updated_at=mtime,
        raw_bytes=len(raw_bytes),
        messages=[ParsedMessage(role="raw", content=content, timestamp=mtime)],
    )


def _parse_chatgpt_conversations(
    data: List[dict],
    source: str,
    base_locator: str,
    project: str,
    mtime: int,
) -> List[ParsedSession]:
    sessions: List[ParsedSession] = []
    for idx, conv in enumerate(data):
        if not isinstance(conv, dict):
            continue
        mapping = conv.get("mapping")
        if not isinstance(mapping, dict):
            continue
        conv_id = str(conv.get("id") or f"conv_{idx}")
        title = str(conv.get("title") or "").strip()

        # Walk nodes sorted by create_time while preserving insertion order for ties
        extracted: List[Tuple[float, int, ParsedMessage]] = []
        order = 0
        for node in mapping.values():
            order += 1
            if not isinstance(node, dict):
                continue
            msg = node.get("message")
            if not isinstance(msg, dict):
                continue
            author = msg.get("author") or {}
            role = _normalize_role(author.get("role") if isinstance(author, dict) else None)
            content_obj = msg.get("content")
            body = _flatten_content(content_obj)
            if not body.strip():
                continue
            ts = parse_timestamp(msg.get("create_time")) or parse_timestamp(conv.get("create_time")) or mtime
            extracted.append((float(ts), order, ParsedMessage(role=role, content=body, timestamp=ts)))

        if not extracted:
            continue
        extracted.sort(key=lambda item: (item[0], item[1]))
        msgs = [item[2] for item in extracted]
        raw_json = json.dumps(conv, ensure_ascii=False, sort_keys=True).encode("utf-8")
        started_at = parse_timestamp(conv.get("create_time")) or _bounds_timestamps(msgs, mtime)[0]
        updated_at = parse_timestamp(conv.get("update_time")) or _bounds_timestamps(msgs, mtime)[1]
        sessions.append(
            ParsedSession(
                source=source,
                source_locator=f"{base_locator}#{conv_id}",
                project=project,
                title=title or _derive_title(msgs, conv_id),
                content_sha256=hashlib.sha256(raw_json).hexdigest(),
                started_at=started_at,
                updated_at=updated_at,
                raw_bytes=len(raw_json),
                messages=msgs,
            )
        )
    return sessions


def _parse_claude_export_conversations(
    data: List[dict],
    source: str,
    base_locator: str,
    project: str,
    mtime: int,
) -> List[ParsedSession]:
    sessions: List[ParsedSession] = []
    for idx, conv in enumerate(data):
        if not isinstance(conv, dict):
            continue
        chat_msgs = conv.get("chat_messages")
        if not isinstance(chat_msgs, list):
            continue
        conv_id = str(conv.get("uuid") or conv.get("id") or f"conv_{idx}")
        title = str(conv.get("name") or conv.get("title") or "").strip()
        msgs: List[ParsedMessage] = []
        for m in chat_msgs:
            if not isinstance(m, dict):
                continue
            role = _normalize_role(m.get("sender") or m.get("role"))
            body = _flatten_content(m.get("text") or m.get("content") or "")
            if not body.strip():
                continue
            ts = parse_timestamp(m.get("created_at")) or mtime
            msgs.append(ParsedMessage(role=role, content=body, timestamp=ts))
        if not msgs:
            continue
        raw_json = json.dumps(conv, ensure_ascii=False, sort_keys=True).encode("utf-8")
        started_at = parse_timestamp(conv.get("created_at")) or _bounds_timestamps(msgs, mtime)[0]
        updated_at = parse_timestamp(conv.get("updated_at")) or _bounds_timestamps(msgs, mtime)[1]
        sessions.append(
            ParsedSession(
                source=source,
                source_locator=f"{base_locator}#{conv_id}",
                project=project,
                title=title or _derive_title(msgs, conv_id),
                content_sha256=hashlib.sha256(raw_json).hexdigest(),
                started_at=started_at,
                updated_at=updated_at,
                raw_bytes=len(raw_json),
                messages=msgs,
            )
        )
    return sessions


def parse_json_payload(
    source: str,
    source_locator: str,
    project: str,
    raw_bytes: bytes,
    mtime: int,
) -> List[ParsedSession]:
    """Parse structured JSON chat exports (ChatGPT, Claude, Gemini, or generic message arrays)."""
    try:
        data = json.loads(raw_bytes.decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        sess = parse_plain_text_session(source, source_locator, project, raw_bytes, mtime)
        return [sess] if sess else []

    if isinstance(data, list) and data:
        if any(isinstance(x, dict) and isinstance(x.get("mapping"), dict) for x in data):
            res = _parse_chatgpt_conversations(data, source, source_locator, project, mtime)
            if res:
                return res
        if any(isinstance(x, dict) and isinstance(x.get("chat_messages"), list) for x in data):
            res = _parse_claude_export_conversations(data, source, source_locator, project, mtime)
            if res:
                return res
        # Generic list of messages or conversation items
        msgs: List[ParsedMessage] = []
        for item in data:
            if isinstance(item, dict):
                role = _normalize_role(item.get("role") or item.get("sender") or item.get("author"))
                body = _flatten_content(
                    item.get("content")
                    or item.get("text")
                    or item.get("message")
                    or item.get("parts")
                    or item.get("prompt")
                    or item.get("title")
                )
                ts = parse_timestamp(item.get("timestamp") or item.get("time") or item.get("created_at")) or mtime
                if body.strip():
                    msgs.append(ParsedMessage(role=role, content=body, timestamp=ts))
        if msgs:
            started_at, updated_at = _bounds_timestamps(msgs, mtime)
            return [
                ParsedSession(
                    source=source,
                    source_locator=source_locator,
                    project=project,
                    title=_derive_title(msgs, Path(source_locator).stem),
                    content_sha256=hashlib.sha256(raw_bytes).hexdigest(),
                    started_at=started_at,
                    updated_at=updated_at,
                    raw_bytes=len(raw_bytes),
                    messages=msgs,
                )
            ]

    if isinstance(data, dict):
        # Single conversation dict with messages array
        for list_key in ("messages", "chat_messages", "conversation", "turns"):
            if isinstance(data.get(list_key), list):
                msgs = []
                for item in data[list_key]:
                    if isinstance(item, dict):
                        role = _normalize_role(item.get("role") or item.get("sender") or item.get("type"))
                        body = _flatten_content(item.get("content") or item.get("text") or item.get("message") or "")
                        ts = parse_timestamp(item.get("timestamp") or item.get("created_at")) or mtime
                        if body.strip():
                            msgs.append(ParsedMessage(role=role, content=body, timestamp=ts))
                if msgs:
                    started_at, updated_at = _bounds_timestamps(msgs, mtime)
                    title = str(data.get("title") or data.get("name") or "").strip() or _derive_title(
                        msgs, Path(source_locator).stem
                    )
                    return [
                        ParsedSession(
                            source=source,
                            source_locator=source_locator,
                            project=project,
                            title=title,
                            content_sha256=hashlib.sha256(raw_bytes).hexdigest(),
                            started_at=started_at,
                            updated_at=updated_at,
                            raw_bytes=len(raw_bytes),
                            messages=msgs,
                        )
                    ]

    # Lossless fallback: store serialized JSON verbatim
    sess = parse_plain_text_session(source, source_locator, project, raw_bytes, mtime)
    return [sess] if sess else []


def _extract_cursor_project_name(db_path: Path) -> str:
    ws_json = db_path.parent / "workspace.json"
    if ws_json.is_file():
        try:
            obj = json.loads(ws_json.read_text(encoding="utf-8", errors="replace"))
            folder = obj.get("folder") or obj.get("workspace")
            if isinstance(folder, str) and folder.strip():
                parsed = urllib.parse.urlparse(folder.strip())
                path_part = urllib.parse.unquote(parsed.path) if parsed.scheme == "file" else folder.strip()
                name = Path(path_part).name
                if name:
                    return name
        except Exception:
            pass
    return db_path.parent.name


def _cursor_bubble_role(bubble: dict) -> str:
    btype = bubble.get("type")
    if btype == 1 or str(btype).lower() in ("user", "human"):
        return "user"
    if btype == 2 or str(btype).lower() in ("ai", "assistant", "model"):
        return "assistant"
    return _normalize_role(bubble.get("role") or btype)


def _cursor_bubble_text(bubble: dict) -> str:
    for key in ("rawText", "text", "content", "message"):
        val = bubble.get(key)
        if val:
            txt = _flatten_content(val)
            if txt.strip():
                return txt
    return ""


def collect_cursor_db(
    db_path: Path,
    home: Optional[Path] = None,
    stats: Optional[CollectStats] = None,
) -> List[ParsedSession]:
    """Safely snapshot Cursor state.vscdb to a temp directory and read strictly with ?mode=ro + PRAGMA query_only=ON.

    NEVER opens the original Cursor database directly and NEVER writes or locks the running IDE database.
    """
    blocked, reason = is_sensitive_path(db_path, home=home)
    if blocked:
        if stats is not None:
            stats.skipped_sensitive += 1
            stats.warnings.append(f"Skipped sensitive path {db_path}: {reason}")
        return []

    if not db_path.is_file():
        return []

    if stats is not None:
        stats.scanned_files += 1

    mtime = int(db_path.stat().st_mtime)
    workspace_id = db_path.parent.name
    project = _extract_cursor_project_name(db_path)
    rows: List[Tuple[str, str, str]] = []

    with tempfile.TemporaryDirectory(prefix="continuum_cursor_ro_") as td:
        tmp_dir = Path(td)
        tmp_db = tmp_dir / db_path.name
        try:
            shutil.copy2(db_path, tmp_db)
            for wal_suffix in ("-wal", "-shm"):
                sidecar = Path(str(db_path) + wal_suffix)
                if sidecar.is_file():
                    shutil.copy2(sidecar, tmp_dir / sidecar.name)
        except OSError as exc:
            if stats is not None:
                stats.skipped_errors += 1
                stats.warnings.append(f"Cursor snapshot copy failed ({db_path.name}): {exc}")
            return []

        quoted = urllib.parse.quote(str(tmp_db.resolve()), safe="/:")
        conn: Optional[sqlite3.Connection] = None
        for uri in (f"file:{quoted}?mode=ro", f"file:{quoted}?mode=ro&immutable=1"):
            try:
                conn = sqlite3.connect(uri, uri=True, timeout=3.0)
                conn.execute("PRAGMA query_only = ON;")
                conn.execute("SELECT name FROM sqlite_master LIMIT 1;").fetchall()
                break
            except sqlite3.Error:
                if conn is not None:
                    conn.close()
                    conn = None
        if conn is None:
            if stats is not None:
                stats.skipped_errors += 1
            return []

        try:
            cur = conn.cursor()
            for table in ("ItemTable", "cursorDiskKV"):
                try:
                    cur.execute(
                        f"SELECT key, value FROM {table} "
                        "WHERE key LIKE '%aichat%' OR key LIKE '%composer%' "
                        "OR key LIKE '%chatdata%' OR key LIKE 'bubbleId:%'"
                    )
                    for k, v in cur.fetchall():
                        if not isinstance(k, str):
                            continue
                        val = v.decode("utf-8", errors="replace") if isinstance(v, bytes) else ("" if v is None else str(v))
                        rows.append((table, k, val))
                except sqlite3.OperationalError:
                    continue
        finally:
            conn.close()

    if not rows:
        return []

    sessions: List[ParsedSession] = []
    # Group standalone bubbleId:<composerId>:<bubbleId> entries from cursorDiskKV
    bubbles_by_composer: Dict[str, List[Tuple[int, ParsedMessage]]] = {}
    composer_records: Dict[str, dict] = {}
    other_rows: List[Tuple[str, str, str]] = []

    for table, key, val in rows:
        if key.startswith("bubbleId:"):
            parts = key.split(":")
            if len(parts) >= 3:
                comp_id = parts[1]
                try:
                    bobj = json.loads(val)
                except json.JSONDecodeError:
                    continue
                if isinstance(bobj, dict):
                    txt = _cursor_bubble_text(bobj)
                    if txt.strip():
                        ts = parse_timestamp(bobj.get("createdAt") or bobj.get("timestamp")) or mtime
                        bubbles_by_composer.setdefault(comp_id, []).append(
                            (ts, ParsedMessage(role=_cursor_bubble_role(bobj), content=txt, timestamp=ts))
                        )
            continue

        if key.startswith("composerData:"):
            comp_id = key.split(":", 1)[1]
            try:
                cobj = json.loads(val)
                if isinstance(cobj, dict):
                    composer_records[comp_id] = cobj
                    continue
            except json.JSONDecodeError:
                pass

        other_rows.append((table, key, val))

    # Materialize composerData:<id> records (joining inline conversation or bubbleId:* records)
    for comp_id, cobj in sorted(composer_records.items()):
        msgs: List[ParsedMessage] = []
        conv = cobj.get("conversation")
        if isinstance(conv, list):
            for b in conv:
                if isinstance(b, dict):
                    txt = _cursor_bubble_text(b)
                    if txt.strip():
                        ts = parse_timestamp(b.get("createdAt") or b.get("timestamp")) or mtime
                        msgs.append(ParsedMessage(role=_cursor_bubble_role(b), content=txt, timestamp=ts))
        if not msgs and comp_id in bubbles_by_composer:
            ordered = sorted(bubbles_by_composer[comp_id], key=lambda x: x[0])
            msgs = [m for _, m in ordered]
        if not msgs:
            continue
        raw_bytes = json.dumps({"composer": cobj, "messages": [m.__dict__ for m in msgs]}, ensure_ascii=False, sort_keys=True).encode("utf-8")
        started_at, updated_at = _bounds_timestamps(msgs, mtime)
        title = str(cobj.get("name") or cobj.get("title") or "").strip() or _derive_title(msgs, comp_id)
        sessions.append(
            ParsedSession(
                source="cursor",
                source_locator=f"{workspace_id}/composer/{comp_id}",
                project=project,
                title=title,
                content_sha256=hashlib.sha256(raw_bytes).hexdigest(),
                started_at=started_at,
                updated_at=updated_at,
                raw_bytes=len(raw_bytes),
                messages=msgs,
            )
        )

    # Materialize orphan bubble groups without composerData header
    for comp_id, blist in sorted(bubbles_by_composer.items()):
        if comp_id in composer_records:
            continue
        msgs = [m for _, m in sorted(blist, key=lambda x: x[0])]
        if not msgs:
            continue
        raw_bytes = json.dumps([m.__dict__ for m in msgs], ensure_ascii=False, sort_keys=True).encode("utf-8")
        started_at, updated_at = _bounds_timestamps(msgs, mtime)
        sessions.append(
            ParsedSession(
                source="cursor",
                source_locator=f"{workspace_id}/bubbles/{comp_id}",
                project=project,
                title=_derive_title(msgs, comp_id),
                content_sha256=hashlib.sha256(raw_bytes).hexdigest(),
                started_at=started_at,
                updated_at=updated_at,
                raw_bytes=len(raw_bytes),
                messages=msgs,
            )
        )

    # Parse ItemTable chatdata / composerData blobs
    for table, key, val in other_rows:
        parsed_any = False
        try:
            obj = json.loads(val)
        except json.JSONDecodeError:
            obj = None

        if isinstance(obj, dict):
            # aichat.chatdata -> tabs[]
            tabs = obj.get("tabs")
            if isinstance(tabs, list):
                for idx, tab in enumerate(tabs):
                    if not isinstance(tab, dict):
                        continue
                    bubbles = tab.get("bubbles")
                    if not isinstance(bubbles, list):
                        continue
                    msgs = []
                    for b in bubbles:
                        if isinstance(b, dict):
                            txt = _cursor_bubble_text(b)
                            if txt.strip():
                                ts = parse_timestamp(b.get("timestamp") or b.get("createdAt")) or mtime
                                msgs.append(ParsedMessage(role=_cursor_bubble_role(b), content=txt, timestamp=ts))
                    if msgs:
                        parsed_any = True
                        tab_id = str(tab.get("tabId") or f"tab_{idx}")
                        raw_bytes = json.dumps(tab, ensure_ascii=False, sort_keys=True).encode("utf-8")
                        started_at, updated_at = _bounds_timestamps(msgs, mtime)
                        title = str(tab.get("chatTitle") or "").strip() or _derive_title(msgs, tab_id)
                        sessions.append(
                            ParsedSession(
                                source="cursor",
                                source_locator=f"{workspace_id}/{key}#{tab_id}",
                                project=project,
                                title=title,
                                content_sha256=hashlib.sha256(raw_bytes).hexdigest(),
                                started_at=started_at,
                                updated_at=updated_at,
                                raw_bytes=len(raw_bytes),
                                messages=msgs,
                            )
                        )

            # composer.composerData -> allComposers[]
            composers = obj.get("allComposers")
            if isinstance(composers, list):
                for idx, comp in enumerate(composers):
                    if not isinstance(comp, dict):
                        continue
                    conv = comp.get("conversation")
                    if not isinstance(conv, list):
                        continue
                    msgs = []
                    for b in conv:
                        if isinstance(b, dict):
                            txt = _cursor_bubble_text(b)
                            if txt.strip():
                                ts = parse_timestamp(b.get("timestamp") or b.get("createdAt")) or mtime
                                msgs.append(ParsedMessage(role=_cursor_bubble_role(b), content=txt, timestamp=ts))
                    if msgs:
                        parsed_any = True
                        cid = str(comp.get("composerId") or f"comp_{idx}")
                        raw_bytes = json.dumps(comp, ensure_ascii=False, sort_keys=True).encode("utf-8")
                        started_at, updated_at = _bounds_timestamps(msgs, mtime)
                        title = str(comp.get("name") or "").strip() or _derive_title(msgs, cid)
                        sessions.append(
                            ParsedSession(
                                source="cursor",
                                source_locator=f"{workspace_id}/{key}#{cid}",
                                project=project,
                                title=title,
                                content_sha256=hashlib.sha256(raw_bytes).hexdigest(),
                                started_at=started_at,
                                updated_at=updated_at,
                                raw_bytes=len(raw_bytes),
                                messages=msgs,
                            )
                        )

        if not parsed_any and val.strip():
            raw_bytes = val.encode("utf-8")
            sessions.append(
                ParsedSession(
                    source="cursor",
                    source_locator=f"{workspace_id}/{table}/{key}",
                    project=project,
                    title=f"Cursor {key}"[:120],
                    content_sha256=hashlib.sha256(raw_bytes).hexdigest(),
                    started_at=mtime,
                    updated_at=mtime,
                    raw_bytes=len(raw_bytes),
                    messages=[ParsedMessage(role="raw", content=val, timestamp=mtime)],
                )
            )

    return sessions


def collect_zip_archive(
    zip_path: Path,
    home: Optional[Path] = None,
    stats: Optional[CollectStats] = None,
    max_entry_bytes: int = MAX_ZIP_ENTRY_BYTES,
    max_total_bytes: int = MAX_ZIP_TOTAL_BYTES,
) -> List[ParsedSession]:
    """Import conversations from ChatGPT, Claude, Gemini Takeout, or generic ZIP archives.

    Strictly hardened against Zip-Slip path traversal, symlinks, sensitive files, and Zip-Bomb decompression.
    """
    blocked, reason = is_sensitive_path(zip_path, home=home)
    if blocked:
        raise PermissionError(f"Refusing to read sensitive path '{zip_path}': {reason}")

    zp = Path(os.path.realpath(str(zip_path.expanduser())))
    if not zp.is_file():
        raise FileNotFoundError(f"ZIP archive not found: {zp}")

    sessions: List[ParsedSession] = []
    total_read = 0
    file_entries = 0

    with zipfile.ZipFile(zp, "r") as zf:
        infolist = zf.infolist()
        if len(infolist) > MAX_ZIP_ENTRIES:
            raise ValueError(f"ZIP archive '{zp.name}' has {len(infolist)} entries (cap={MAX_ZIP_ENTRIES}).")

        names_lower = [i.filename.lower() for i in infolist if not i.is_dir()]
        if any("takeout" in n or "gemini" in n for n in names_lower):
            source = "gemini-export"
        elif any("projects.json" in n or "users.json" in n for n in names_lower) and any(
            "conversations.json" in n for n in names_lower
        ):
            source = "claude-export"
        elif any("conversations.json" in n for n in names_lower):
            source = "chatgpt-export"
        else:
            source = "zip-export"

        for info in infolist:
            norm_path, err = validate_zip_member(info)
            if norm_path is None:
                if stats is not None and err not in ("directory",) and not err.startswith("unsupported extension"):
                    stats.skipped_sensitive += 1
                    stats.warnings.append(f"ZIP blocked '{info.filename}': {err}")
                continue

            remaining = max_total_bytes - total_read
            if remaining <= 0:
                raise ValueError(
                    f"ZIP archive '{zp.name}' exceeded total decompressed cap ({max_total_bytes}B)."
                )

            raw = read_zip_member_bounded(
                zf,
                info,
                remaining_total_bytes=remaining,
                max_entry_bytes=max_entry_bytes,
            )
            total_read += len(raw)
            file_entries += 1
            if stats is not None:
                stats.scanned_files += 1

            mtime = (
                int(time.mktime(info.date_time + (0, 0, -1)))
                if info.date_time[0] >= 1980
                else int(time.time())
            )
            logical = f"{zp.stem}/{norm_path}"
            suffix = Path(norm_path).suffix.lower()

            if suffix == ".jsonl":
                sess = parse_jsonl_session(source, logical, zp.stem, raw, mtime)
                if sess:
                    sessions.append(sess)
            elif suffix == ".json":
                sessions.extend(parse_json_payload(source, logical, zp.stem, raw, mtime))
            elif suffix in (".md", ".txt", ".html"):
                sess = parse_plain_text_session(source, logical, zp.stem, raw, mtime, is_html=(suffix == ".html"))
                if sess:
                    sessions.append(sess)

    return sessions


def _collect_single_file(
    file_path: Path,
    source: str,
    rel_locator: str,
    project: str,
    home: Optional[Path],
    stats: CollectStats,
    base_dir: Optional[Path] = None,
) -> List[ParsedSession]:
    blocked, reason = is_sensitive_path(file_path, home=home)
    if blocked:
        stats.skipped_sensitive += 1
        stats.warnings.append(f"Excluded sensitive file {file_path.name}: {reason}")
        return []

    if base_dir is not None and not is_path_within_base(file_path, base_dir):
        stats.skipped_sensitive += 1
        stats.warnings.append(f"Blocked symlink escaping base directory: {file_path.name}")
        return []

    if not file_path.is_file():
        return []

    suffix = file_path.suffix.lower()
    if suffix == ".vscdb":
        return collect_cursor_db(file_path, home=home, stats=stats)
    if suffix not in ALLOWED_TEXT_EXTENSIONS:
        return []

    raw = _read_file_bounded(file_path)
    if raw is None:
        stats.skipped_errors += 1
        return []

    stats.scanned_files += 1
    mtime = int(file_path.stat().st_mtime)

    if suffix == ".jsonl":
        sess = parse_jsonl_session(source, rel_locator, project, raw, mtime)
        return [sess] if sess else []
    if suffix == ".json":
        return parse_json_payload(source, rel_locator, project, raw, mtime)
    sess = parse_plain_text_session(source, rel_locator, project, raw, mtime, is_html=(suffix == ".html"))
    return [sess] if sess else []


def _walk_safe_dir(root: Path, home: Optional[Path], stats: CollectStats) -> Iterable[Path]:
    """Recursively yield files under root while pruning sensitive directories and escaping symlinks."""
    real_root = Path(os.path.realpath(str(root)))
    for dirpath, dirnames, filenames in os.walk(str(root), followlinks=False):
        current_dir = Path(dirpath)
        # Prune sensitive subdirectories in-place so os.walk never enters ~/.ssh, ~/.aws, .git, etc.
        kept_dirs: List[str] = []
        for d in sorted(dirnames):
            cand = current_dir / d
            blocked, reason = is_sensitive_path(cand, home=home)
            if blocked:
                stats.skipped_sensitive += 1
                stats.warnings.append(f"Excluded sensitive directory {d}: {reason}")
                continue
            if cand.is_symlink() and not is_path_within_base(cand, real_root):
                stats.skipped_sensitive += 1
                stats.warnings.append(f"Blocked symlinked directory escaping root: {d}")
                continue
            kept_dirs.append(d)
        dirnames[:] = kept_dirs

        for fn in sorted(filenames):
            yield current_dir / fn


def collect_all(
    sources: Optional[Sequence[str]] = None,
    custom_paths: Optional[Sequence[str]] = None,
    import_zips: Optional[Sequence[str]] = None,
    home: Optional[Path] = None,
    cursor_roots: Optional[Sequence[str]] = None,
) -> Tuple[List[ParsedSession], CollectStats]:
    """Collect lossless conversation sessions offline from requested sources, paths, or export ZIPs."""
    stats = CollectStats()
    collected: List[ParsedSession] = []
    home_dir = (home or safe_home()).expanduser()

    if import_zips:
        for raw_zp in import_zips:
            collected.extend(collect_zip_archive(Path(raw_zp), home=home_dir, stats=stats))

    if custom_paths:
        for raw_p in custom_paths:
            p = Path(raw_p).expanduser()
            blocked, reason = is_sensitive_path(p, home=home_dir)
            if blocked:
                stats.skipped_sensitive += 1
                stats.warnings.append(f"Excluded sensitive path {raw_p}: {reason}")
                continue
            if p.is_file():
                collected.extend(
                    _collect_single_file(p, "custom", p.name, p.parent.name, home_dir, stats)
                )
            elif p.is_dir():
                for f in _walk_safe_dir(p, home_dir, stats):
                    rel = str(f.relative_to(p))
                    collected.extend(
                        _collect_single_file(f, "custom", rel, p.name, home_dir, stats, base_dir=p)
                    )
            else:
                raise FileNotFoundError(f"Path not found: {p}")

    # If user explicitly passed only --path or --import-zip without --source, stop here.
    if (custom_paths or import_zips) and not sources:
        stats.sessions_found = len(collected)
        return collected, stats

    enabled = set(sources) if sources else set(SUPPORTED_SOURCES)

    if "claude-code" in enabled:
        base = home_dir / ".claude" / "projects"
        if base.is_dir():
            for f in _walk_safe_dir(base, home_dir, stats):
                if f.suffix.lower() == ".jsonl":
                    rel = str(f.relative_to(base))
                    proj = f.parent.name if f.parent != base else "claude-code"
                    collected.extend(
                        _collect_single_file(f, "claude-code", rel, proj, home_dir, stats, base_dir=base)
                    )

    if "codex" in enabled:
        base = home_dir / ".codex" / "sessions"
        if base.is_dir():
            for f in _walk_safe_dir(base, home_dir, stats):
                if f.suffix.lower() == ".jsonl":
                    rel = str(f.relative_to(base))
                    collected.extend(
                        _collect_single_file(f, "codex", rel, "codex", home_dir, stats, base_dir=base)
                    )

    if "openclaw" in enabled:
        for base in (home_dir / ".openclaw" / "workspace", home_dir / ".openclaw" / "agents"):
            if base.is_dir():
                for f in _walk_safe_dir(base, home_dir, stats):
                    if f.suffix.lower() in (".jsonl", ".md"):
                        rel = str(f.relative_to(base))
                        collected.extend(
                            _collect_single_file(f, "openclaw", rel, "openclaw", home_dir, stats, base_dir=base)
                        )

    if "antigravity" in enabled:
        base = home_dir / ".gemini" / "antigravity" / "brain"
        if base.is_dir():
            for f in sorted(base.glob("*/.system_generated/logs/transcript.jsonl")):
                rel = str(f.relative_to(base))
                conv_id = rel.split(os.sep)[0] if os.sep in rel else "antigravity"
                collected.extend(
                    _collect_single_file(f, "antigravity", rel, conv_id, home_dir, stats, base_dir=base)
                )

    if "cursor" in enabled:
        roots: List[Path] = []
        if cursor_roots:
            roots.extend(Path(r).expanduser() for r in cursor_roots)
        else:
            roots.extend(
                [
                    home_dir / "Library" / "Application Support" / "Cursor" / "User" / "workspaceStorage",
                    home_dir / "Library" / "Application Support" / "Cursor" / "User" / "globalStorage",
                    home_dir / ".config" / "Cursor" / "User" / "workspaceStorage",
                    home_dir / ".config" / "Cursor" / "User" / "globalStorage",
                ]
            )
            appdata = os.environ.get("APPDATA")
            if appdata:
                roots.append(Path(appdata) / "Cursor" / "User" / "workspaceStorage")
                roots.append(Path(appdata) / "Cursor" / "User" / "globalStorage")

        seen_dbs = set()
        for croot in roots:
            if not croot.exists():
                continue
            candidates: List[Path] = []
            if croot.is_file() and croot.suffix.lower() == ".vscdb":
                candidates.append(croot)
            elif croot.is_dir():
                direct = croot / "state.vscdb"
                if direct.is_file():
                    candidates.append(direct)
                candidates.extend(sorted(croot.glob("*/state.vscdb")))
            for db in candidates:
                real_db = os.path.realpath(str(db))
                if real_db in seen_dbs:
                    continue
                seen_dbs.add(real_db)
                collected.extend(collect_cursor_db(db, home=home_dir, stats=stats))

    stats.sessions_found = len(collected)
    return collected, stats
