"""Minimal 3-tool strictly read-only MCP JSON-RPC 2.0 server over Stdio.

Security invariants:
- Pure Python standard library, 0 network calls, 0 file writes, 0 arbitrary filesystem reads.
- Opens local SQLite index strictly read-only (?mode=ro + PRAGMA query_only = ON).
- Exposes ONLY 3 read-only tools: search_history, get_session, list_sessions.
- All diagnostic logs go exclusively to sys.stderr; sys.stdout carries only newline-delimited JSON-RPC 2.0.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, IO, Optional

from . import __version__
from . import store

SUPPORTED_PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18")
DEFAULT_PROTOCOL_VERSION = "2024-11-05"

READONLY_ANNOTATIONS = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}

TOOLS_MANIFEST = [
    {
        "name": "search_history",
        "description": (
            "Search locally indexed lossless AI conversation history via SQLite FTS5. "
            "Strictly read-only. Returns ranked verbatim snippets with session_id for follow-up reads."
        ),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["query"],
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search query keywords or quoted phrase.",
                },
                "source": {
                    "type": "string",
                    "description": (
                        "Optional source tool filter (e.g. claude-code, cursor, codex, openclaw, "
                        "antigravity, chatgpt-export, claude-export, gemini-export, zip-export, custom)."
                    ),
                },
                "project": {
                    "type": "string",
                    "description": "Optional case-insensitive project/workspace name substring filter.",
                },
                "since": {
                    "type": ["string", "integer"],
                    "description": "Optional start time filter (ISO-8601 date/datetime or Unix seconds).",
                },
                "until": {
                    "type": ["string", "integer"],
                    "description": "Optional end time filter (ISO-8601 date/datetime or Unix seconds).",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 50,
                    "default": 10,
                    "description": "Maximum number of matching snippets to return (1-50, default 10).",
                },
            },
        },
        "annotations": READONLY_ANNOTATIONS,
    },
    {
        "name": "get_session",
        "description": (
            "Read verbatim raw lossless messages from a previously indexed session by validated opaque session_id. "
            "Strictly read-only; never reads arbitrary filesystem paths."
        ),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["session_id"],
            "properties": {
                "session_id": {
                    "type": "string",
                    "pattern": "^ses_[a-f0-9]{16,40}$",
                    "description": "Opaque session identifier returned by search_history or list_sessions.",
                },
                "offset": {
                    "type": "integer",
                    "minimum": 0,
                    "default": 0,
                    "description": "Zero-based message offset for pagination (default 0).",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 200,
                    "default": 50,
                    "description": "Maximum number of messages to return per page (1-200, default 50).",
                },
            },
        },
        "annotations": READONLY_ANNOTATIONS,
    },
    {
        "name": "list_sessions",
        "description": (
            "List recently indexed AI conversation sessions with source, project, title, and timestamps. "
            "Strictly read-only."
        ),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "source": {
                    "type": "string",
                    "description": "Optional source tool filter (e.g. claude-code, cursor, codex, openclaw, antigravity).",
                },
                "project": {
                    "type": "string",
                    "description": "Optional case-insensitive project/workspace substring filter.",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 100,
                    "default": 20,
                    "description": "Maximum sessions to return (1-100, default 20).",
                },
                "offset": {
                    "type": "integer",
                    "minimum": 0,
                    "default": 0,
                    "description": "Zero-based pagination offset (default 0).",
                },
            },
        },
        "annotations": READONLY_ANNOTATIONS,
    },
]

TOOL_ALLOWED_KEYS = {
    "search_history": {"query", "source", "project", "since", "until", "limit"},
    "get_session": {"session_id", "offset", "limit"},
    "list_sessions": {"source", "project", "limit", "offset"},
}


def _jsonrpc_result(req_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(req_id: Any, code: int, message: str, data: Optional[Any] = None) -> Dict[str, Any]:
    err: Dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def _tool_text_result(payload: Any, is_error: bool = False) -> Dict[str, Any]:
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, indent=2)
    return {
        "content": [{"type": "text", "text": text}],
        "isError": is_error,
    }


def _require_int(args: Dict[str, Any], key: str, default: int) -> int:
    val = args.get(key, default)
    if val is None:
        return default
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f"Parameter '{key}' must be an integer.")
    return val


def _optional_str(args: Dict[str, Any], key: str) -> Optional[str]:
    val = args.get(key)
    if val is None:
        return None
    if not isinstance(val, str):
        raise ValueError(f"Parameter '{key}' must be a string.")
    return val


class ContinuumMCPServer:
    """Stateless, strictly read-only JSON-RPC 2.0 MCP server backed by a local SQLite FTS5 index."""

    def __init__(self, db_path: Path, stderr: Optional[IO[str]] = None) -> None:
        self.db_path = db_path.expanduser().resolve()
        self.stderr = stderr if stderr is not None else sys.stderr
        self.initialized = False

    def _log(self, msg: str) -> None:
        try:
            self.stderr.write(f"[continuum-mcp] {msg}\n")
            self.stderr.flush()
        except Exception:
            pass

    def _dispatch_tool(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        if name not in TOOL_ALLOWED_KEYS:
            raise KeyError(f"Unknown tool: {name}")

        unexpected = set(arguments.keys()) - TOOL_ALLOWED_KEYS[name]
        if unexpected:
            raise ValueError(f"Unexpected argument(s) for {name}: {', '.join(sorted(unexpected))}")

        if name == "search_history":
            query = arguments.get("query")
            if not isinstance(query, str) or not query.strip():
                raise ValueError("Parameter 'query' is required and must be a non-empty string.")
            source = _optional_str(arguments, "source")
            project = _optional_str(arguments, "project")
            since = arguments.get("since")
            until = arguments.get("until")
            if since is not None and not isinstance(since, (str, int)):
                raise ValueError("Parameter 'since' must be a string or integer.")
            if until is not None and not isinstance(until, (str, int)):
                raise ValueError("Parameter 'until' must be a string or integer.")
            limit = _require_int(arguments, "limit", 10)
            data = store.search_history(
                self.db_path,
                query=query,
                source=source,
                project=project,
                since=since,
                until=until,
                limit=limit,
            )
            return _tool_text_result(data, is_error=False)

        if name == "get_session":
            session_id = arguments.get("session_id")
            if not isinstance(session_id, str) or not session_id.strip():
                raise ValueError("Parameter 'session_id' is required and must be a string.")
            offset = _require_int(arguments, "offset", 0)
            limit = _require_int(arguments, "limit", 50)
            data = store.get_session(
                self.db_path,
                session_id=session_id,
                offset=offset,
                limit=limit,
                max_limit=200,
            )
            return _tool_text_result(data, is_error=False)

        if name == "list_sessions":
            source = _optional_str(arguments, "source")
            project = _optional_str(arguments, "project")
            limit = _require_int(arguments, "limit", 20)
            offset = _require_int(arguments, "offset", 0)
            data = store.list_sessions(
                self.db_path,
                source=source,
                project=project,
                limit=limit,
                offset=offset,
            )
            return _tool_text_result(data, is_error=False)

        raise KeyError(f"Unknown tool: {name}")

    def handle_message(self, msg: Any) -> Optional[Dict[str, Any]]:
        """Process a decoded JSON-RPC 2.0 message and return a response dict (or None for notifications)."""
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
            return _jsonrpc_error(None, -32600, "Invalid Request: expected JSON-RPC 2.0 object.")

        method = msg.get("method")
        has_id = "id" in msg
        req_id = msg.get("id")
        params = msg.get("params")

        if not isinstance(method, str) or not method:
            return _jsonrpc_error(req_id if has_id else None, -32600, "Invalid Request: missing method.")

        # Notifications have no 'id' and MUST NOT receive a response on stdout.
        if not has_id:
            if method == "notifications/initialized":
                self.initialized = True
                self._log("client initialized")
            elif method.startswith("notifications/"):
                self._log(f"ignored notification: {method}")
            return None

        if params is not None and not isinstance(params, dict):
            return _jsonrpc_error(req_id, -32602, "Invalid params: expected JSON object.")
        params_dict: Dict[str, Any] = params or {}

        if method == "initialize":
            client_proto = params_dict.get("protocolVersion")
            negotiated = (
                client_proto
                if isinstance(client_proto, str) and client_proto in SUPPORTED_PROTOCOL_VERSIONS
                else DEFAULT_PROTOCOL_VERSION
            )
            self._log(f"initialize (protocol={negotiated}, db={self.db_path})")
            return _jsonrpc_result(
                req_id,
                {
                    "protocolVersion": negotiated,
                    "capabilities": {
                        "tools": {"listChanged": False},
                    },
                    "serverInfo": {
                        "name": "continuum",
                        "version": __version__,
                    },
                    "instructions": (
                        "Strictly read-only access to the user's locally indexed lossless AI conversation history. "
                        "Use search_history or list_sessions to find relevant session_ids, then call get_session "
                        "to read verbatim messages."
                    ),
                },
            )

        if method == "ping":
            return _jsonrpc_result(req_id, {})

        if method == "tools/list":
            return _jsonrpc_result(req_id, {"tools": TOOLS_MANIFEST})

        if method == "tools/call":
            tool_name = params_dict.get("name")
            arguments = params_dict.get("arguments")
            if not isinstance(tool_name, str) or tool_name not in TOOL_ALLOWED_KEYS:
                return _jsonrpc_error(req_id, -32602, f"Unknown or disallowed tool: {tool_name!r}")
            if arguments is None:
                arguments = {}
            if not isinstance(arguments, dict):
                return _jsonrpc_error(req_id, -32602, "Tool arguments must be a JSON object.")
            try:
                result = self._dispatch_tool(tool_name, arguments)
                return _jsonrpc_result(req_id, result)
            except (ValueError, KeyError, FileNotFoundError) as exc:
                self._log(f"tool error ({tool_name}): {exc}")
                return _jsonrpc_result(req_id, _tool_text_result({"error": str(exc)}, is_error=True))
            except Exception as exc:
                self._log(f"unexpected tool failure ({tool_name}): {exc}")
                return _jsonrpc_result(
                    req_id,
                    _tool_text_result({"error": f"Read-only query failed: {exc}"}, is_error=True),
                )

        return _jsonrpc_error(req_id, -32601, f"Method not found: {method}")

    def serve_stdio(
        self,
        stdin: Optional[IO[str]] = None,
        stdout: Optional[IO[str]] = None,
    ) -> int:
        """Run the newline-delimited JSON-RPC 2.0 Stdio loop until EOF."""
        in_stream = stdin if stdin is not None else sys.stdin
        out_stream = stdout if stdout is not None else sys.stdout
        self._log(f"Continuum read-only MCP server v{__version__} listening on stdio (db={self.db_path})")

        for raw_line in in_stream:
            line = raw_line.strip()
            if not line:
                continue
            try:
                decoded = json.loads(line)
            except json.JSONDecodeError as exc:
                resp = _jsonrpc_error(None, -32700, f"Parse error: {exc.msg}")
                out_stream.write(json.dumps(resp, ensure_ascii=False, separators=(",", ":")) + "\n")
                out_stream.flush()
                continue

            resp = self.handle_message(decoded)
            if resp is not None:
                out_stream.write(json.dumps(resp, ensure_ascii=False, separators=(",", ":")) + "\n")
                out_stream.flush()

        self._log("stdin EOF reached, shutting down cleanly")
        return 0
