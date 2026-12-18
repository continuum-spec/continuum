"""Comprehensive zero-dependency unittest suite for Continuum v0.3.

Covers:
1. Zero third-party dependency verification for core package & CLI.
2. All 5 local collectors (Claude Code, Cursor WAL mode=ro snapshot, Codex CLI, OpenClaw, Antigravity)
   + hardened --import-zip (ChatGPT, Claude, Gemini Takeout).
3. SQLite FTS5 indexing, incremental skip/re-index, English/code/CJK search, time/source filters, show pagination.
4. End-to-end Stdio MCP JSON-RPC 2.0 subprocess handshake, stdout purity, 3 read-only tools & pagination.
5. Adversarial security tests: path traversal, Zip-Slip, Zip-Bomb, symlink escape, SQL & FTS5 injection,
   read-only SQLite tamper rejection, default sensitive path exclusions.
6. Backward-compatible client-side encrypted vault regression (init/freeze/thaw/self-test/status).
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from continuum import __version__, collectors, security, store  # noqa: E402
from continuum.mcp_server import ContinuumMCPServer  # noqa: E402

HAS_CRYPTOGRAPHY = importlib.util.find_spec("cryptography") is not None


def _run_cli(args, env=None, input_text=None):
    run_env = os.environ.copy()
    run_env["PYTHONPATH"] = str(REPO_ROOT)
    if env:
        run_env.update(env)
    return subprocess.run(
        [sys.executable, "-m", "continuum", *args],
        cwd=str(REPO_ROOT),
        env=run_env,
        input=input_text,
        capture_output=True,
        text=True,
        timeout=30,
    )


def _create_synthetic_home(base: Path) -> dict:
    """Create isolated synthetic workspace logs for all 5 harnesses plus sensitive decoy files."""
    # 1. Claude Code
    cc_dir = base / ".claude" / "projects" / "billing-api"
    cc_dir.mkdir(parents=True)
    cc_file = cc_dir / "session_alpha.jsonl"
    cc_lines = [
        json.dumps(
            {
                "type": "user",
                "timestamp": "2026-12-10T10:00:00Z",
                "cwd": "/work/billing-api",
                "message": {"role": "user", "content": "Why did we reject Plan A for rollback migration?"},
            }
        ),
        json.dumps(
            {
                "type": "assistant",
                "timestamp": "2026-12-10T10:01:00Z",
                "message": {
                    "role": "assistant",
                    "content": [
                        {"type": "text", "text": "Plan A locked the ledger table during rollback migration. Use atomic shadow swaps instead."},
                        {"type": "tool_use", "name": "read_file", "input": {"path": "migrations/004.sql"}},
                    ],
                },
            }
        ),
    ]
    cc_file.write_text("\n".join(cc_lines) + "\n", encoding="utf-8")

    # 2. Codex CLI
    codex_dir = base / ".codex" / "sessions" / "2026" / "12" / "12"
    codex_dir.mkdir(parents=True)
    codex_file = codex_dir / "rollout-001.jsonl"
    codex_lines = [
        json.dumps({"type": "session_meta", "payload": {"cwd": "/work/payments-core"}}),
        json.dumps(
            {
                "type": "response_item",
                "timestamp": "2026-12-12T14:00:00Z",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": "Fix the idempotency token race condition in checkout."}],
                },
            }
        ),
        json.dumps(
            {
                "type": "event_msg",
                "timestamp": "2026-12-12T14:02:00Z",
                "payload": {"type": "agent_message", "message": "Added conditional UPDATE guard for idempotency token."},
            }
        ),
    ]
    codex_file.write_text("\n".join(codex_lines) + "\n", encoding="utf-8")

    # 3. OpenClaw
    oc_dir = base / ".openclaw" / "workspace"
    oc_dir.mkdir(parents=True)
    (oc_dir / "decisions.md").write_text(
        "# Architecture Notes\n我们决定使用本地 SQLite FTS5 无损检索方案，绝不做有损向量切片。\n",
        encoding="utf-8",
    )

    # 4. Antigravity
    ag_dir = base / ".gemini" / "antigravity" / "brain" / "conv-test-999" / ".system_generated" / "logs"
    ag_dir.mkdir(parents=True)
    ag_lines = [
        json.dumps({"role": "user", "timestamp": "2026-12-15T08:30:00Z", "content": "Keep state.vscdb opened with mode=ro only."}),
        json.dumps({"role": "assistant", "timestamp": "2026-12-15T08:31:00Z", "content": "Confirmed: snapshot copy + PRAGMA query_only = ON."}),
    ]
    (ag_dir / "transcript.jsonl").write_text("\n".join(ag_lines) + "\n", encoding="utf-8")

    # 5. Cursor (WAL-mode SQLite DB with both ItemTable and cursorDiskKV)
    cur_ws = base / ".config" / "Cursor" / "User" / "workspaceStorage" / "ws_abc123"
    cur_ws.mkdir(parents=True)
    (cur_ws / "workspace.json").write_text(
        json.dumps({"folder": "file:///Users/dev/projects/cursor-demo"}),
        encoding="utf-8",
    )
    cursor_db = cur_ws / "state.vscdb"
    c = sqlite3.connect(str(cursor_db))
    c.execute("PRAGMA journal_mode=WAL;")
    c.execute("CREATE TABLE ItemTable (key TEXT PRIMARY KEY, value TEXT);")
    c.execute("CREATE TABLE cursorDiskKV (key TEXT PRIMARY KEY, value TEXT);")
    aichat_payload = {
        "tabs": [
            {
                "tabId": "tab_01",
                "chatTitle": "Cursor WAL Snapshot Test",
                "bubbles": [
                    {"type": "user", "text": "Does Cursor lock state.vscdb when active?", "timestamp": "2026-12-16T09:00:00Z"},
                    {"type": "ai", "text": "Yes, so Continuum copies to a temp snapshot and opens mode=ro.", "timestamp": "2026-12-16T09:01:00Z"},
                ],
            }
        ]
    }
    c.execute(
        "INSERT INTO ItemTable VALUES (?, ?)",
        ("workbench.panel.aichat.view.aichat.chatdata", json.dumps(aichat_payload)),
    )
    c.execute(
        "INSERT INTO cursorDiskKV VALUES (?, ?)",
        ("composerData:comp_42", json.dumps({"name": "Composer Refactor", "composerId": "comp_42"})),
    )
    c.execute(
        "INSERT INTO cursorDiskKV VALUES (?, ?)",
        ("bubbleId:comp_42:b1", json.dumps({"type": 1, "text": "Verify zero-dep MCP handshake.", "createdAt": 1765900000})),
    )
    c.execute(
        "INSERT INTO cursorDiskKV VALUES (?, ?)",
        ("bubbleId:comp_42:b2", json.dumps({"type": 2, "text": "MCP stdio returns strict JSON-RPC 2.0 lines.", "createdAt": 1765900060})),
    )
    c.commit()
    c.close()

    # 6. Sensitive decoy files & directories (MUST NEVER BE INDEXED)
    secret_sentinel = "TOP_SECRET_DECOY_SENTINEL_NEVER_INDEX_998877"
    (base / ".ssh").mkdir()
    ssh_key = base / ".ssh" / "id_rsa"
    ssh_key.write_text(f"-----BEGIN OPENSSH PRIVATE KEY-----\n{secret_sentinel}\n", encoding="utf-8")

    (base / ".aws").mkdir()
    (base / ".aws" / "credentials.json").write_text(json.dumps({"aws_secret": secret_sentinel}), encoding="utf-8")

    (base / ".gnupg").mkdir()
    (base / ".gnupg" / "notes.txt").write_text(secret_sentinel, encoding="utf-8")

    sec_dir = base / ".config" / "continuum" / "secrets"
    sec_dir.mkdir(parents=True)
    (sec_dir / "google_key.txt").write_text(secret_sentinel, encoding="utf-8")

    vault_dir = base / ".config" / "continuum-vault"
    vault_dir.mkdir(parents=True)
    (vault_dir / "config.json").write_text(json.dumps({"master_key": secret_sentinel}), encoding="utf-8")

    # Symlink inside Claude Code pointing to ~/.ssh/id_rsa (MUST BE BLOCKED)
    os.symlink(str(ssh_key), str(cc_dir / "sneaky_ssh_link.jsonl"))

    return {
        "cursor_db": cursor_db,
        "cc_file": cc_file,
        "secret_sentinel": secret_sentinel,
    }


class TestZeroDependencies(unittest.TestCase):
    def test_core_imports_require_zero_third_party_packages(self):
        # Explicitly poison 'cryptography' to guarantee core continuum never imports it.
        code = (
            "import sys; sys.modules['cryptography'] = None; "
            "import continuum, continuum.security, continuum.collectors, continuum.store, continuum.mcp_server, continuum.cli; "
            "print('ZERO_DEP_OK', continuum.__version__)"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn(f"ZERO_DEP_OK {__version__}", proc.stdout)


class TestCollectorsAndFTS5(unittest.TestCase):
    def test_all_local_collectors_and_live_cursor_wal_readonly(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            home = root / "home"
            home.mkdir()
            db_path = root / "index.db"
            info = _create_synthetic_home(home)

            # Hold an active WAL writer open on Cursor's state.vscdb to simulate a running Cursor IDE!
            cursor_db = info["cursor_db"]
            live_writer = sqlite3.connect(str(cursor_db))
            live_writer.execute(
                "INSERT INTO cursorDiskKV VALUES (?, ?)",
                ("bubbleId:comp_42:b3", json.dumps({"type": 2, "text": "LIVE_UNCHECKPOINTED_WAL_RECORD", "createdAt": 1765900120})),
            )
            live_writer.commit()
            orig_bytes_before = cursor_db.read_bytes()

            try:
                proc = _run_cli(["index", "--db", str(db_path), "--home", str(home), "--json"])
                self.assertEqual(proc.returncode, 0, msg=proc.stderr)
                summary = json.loads(proc.stdout)
                self.assertGreaterEqual(summary["sessions_total"], 6)
                self.assertGreaterEqual(summary["skipped_sensitive"], 1)  # symlink to ~/.ssh blocked

                # Live writer can still write without SQLITE_BUSY / lock error
                live_writer.execute(
                    "INSERT INTO cursorDiskKV VALUES (?, ?)",
                    ("bubbleId:comp_42:b4", json.dumps({"type": 1, "text": "POST_INDEX_WRITE_OK", "createdAt": 1765900180})),
                )
                live_writer.commit()
            finally:
                live_writer.close()

            # Check all 5 sources are present in status
            st = store.get_index_status(db_path)
            for src in ("claude-code", "cursor", "codex", "openclaw", "antigravity"):
                self.assertIn(src, st["by_source"], f"Missing source: {src}")

            # Verify live WAL uncheckpointed record was safely captured via temp snapshot
            wal_hits = store.search_history(db_path, "LIVE_UNCHECKPOINTED_WAL_RECORD", source="cursor")
            self.assertEqual(wal_hits["count"], 1)

            # Verify incremental re-index skips unchanged sessions
            proc2 = _run_cli(["index", "--db", str(db_path), "--home", str(home), "--json"])
            self.assertEqual(proc2.returncode, 0, msg=proc2.stderr)
            summary2 = json.loads(proc2.stdout)
            # Only the updated cursor composer changed (b4 added); all other sessions unchanged
            self.assertGreaterEqual(summary2["sessions_unchanged"], 5)

            # Verify FTS5 search, source filter, time filter, CJK fallback, and CLI show
            res_cc = _run_cli(["search", "rollback migration", "--db", str(db_path), "--source", "claude-code", "--json"])
            self.assertEqual(res_cc.returncode, 0, msg=res_cc.stderr)
            hits = json.loads(res_cc.stdout)
            self.assertGreaterEqual(hits["count"], 1)
            sid = hits["results"][0]["session_id"]
            self.assertRegex(sid, r"^ses_[a-f0-9]{24}$")

            # Time filter excludes older claude-code (Dec 10) when since=2026-12-14
            res_time = store.search_history(db_path, "rollback migration", since="2026-12-14T00:00:00Z")
            self.assertEqual(res_time["count"], 0)

            # CJK query finds OpenClaw Markdown decision
            res_cjk = store.search_history(db_path, "无损检索", source="openclaw")
            self.assertEqual(res_cjk["count"], 1)
            self.assertIn("无损检索", res_cjk["results"][0]["snippet"])

            # Verify show command pagination and verbatim lossless output
            show_p1 = _run_cli(["show", sid, "--db", str(db_path), "--offset", "0", "--limit", "1", "--json"])
            self.assertEqual(show_p1.returncode, 0, msg=show_p1.stderr)
            page1 = json.loads(show_p1.stdout)
            self.assertEqual(len(page1["messages"]), 1)
            self.assertTrue(page1["has_more"])
            self.assertEqual(page1["next_offset"], 1)
            self.assertIn("reject Plan A for rollback migration", page1["messages"][0]["content"])

            # Verify status command (both human and JSON) never leaks vault secrets
            fake_vault_cfg = root / "vault_cfg.json"
            vault_secret_sentinel = "cvk_" + "ab" * 32
            fake_vault_cfg.write_text(
                json.dumps(
                    {
                        "vault_id": "cv_local_demo1234",
                        "endpoint": "",
                        "api_token": "cvt_SUPER_SECRET_TOKEN_NEVER_PRINT",
                        "master_key": vault_secret_sentinel,
                        "cipher": "aes",
                    }
                ),
                encoding="utf-8",
            )
            st_cli = _run_cli(["status", "--db", str(db_path), "--vault-config", str(fake_vault_cfg), "--json"])
            self.assertEqual(st_cli.returncode, 0, msg=st_cli.stderr)
            self.assertNotIn(vault_secret_sentinel, st_cli.stdout)
            self.assertNotIn("cvt_SUPER_SECRET_TOKEN_NEVER_PRINT", st_cli.stdout)
            st_json = json.loads(st_cli.stdout)
            self.assertEqual(st_json["version"], __version__)
            self.assertTrue(st_json["index"]["exists"])
            self.assertTrue(st_json["encrypted_backup"]["configured"])

            # Verify CLI show rejects path traversal with exit code 1
            bad_show = _run_cli(["show", "../../../etc/passwd", "--db", str(db_path)])
            self.assertNotEqual(bad_show.returncode, 0)
            self.assertIn("Invalid session_id", bad_show.stderr)

            # Verify sensitive sentinel never entered the DB
            secret_hits = store.search_history(db_path, info["secret_sentinel"])
            self.assertEqual(secret_hits["count"], 0)
            self.assertTrue(len(orig_bytes_before) > 0)

    def test_import_zip_chatgpt_claude_gemini(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db_path = root / "zip_index.db"

            # ChatGPT export ZIP
            gpt_zip = root / "chatgpt_export.zip"
            with zipfile.ZipFile(gpt_zip, "w") as zf:
                zf.writestr(
                    "conversations.json",
                    json.dumps(
                        [
                            {
                                "id": "cgpt-1",
                                "title": "PostgreSQL Partitioning",
                                "create_time": 1765500000,
                                "update_time": 1765500100,
                                "mapping": {
                                    "n1": {
                                        "message": {
                                            "author": {"role": "user"},
                                            "create_time": 1765500000,
                                            "content": {"parts": ["Should we partition events by month?"]},
                                        }
                                    },
                                    "n2": {
                                        "message": {
                                            "author": {"role": "assistant"},
                                            "create_time": 1765500050,
                                            "content": {"parts": ["Yes, monthly RANGE partitions keep vacuum bounded."]},
                                        }
                                    },
                                },
                            }
                        ]
                    ),
                )

            # Claude export ZIP
            claude_zip = root / "claude_export.zip"
            with zipfile.ZipFile(claude_zip, "w") as zf:
                zf.writestr("users.json", json.dumps([{"uuid": "u1"}]))
                zf.writestr(
                    "conversations.json",
                    json.dumps(
                        [
                            {
                                "uuid": "cl-1",
                                "name": "Rust Ownership Debugging",
                                "created_at": "2026-12-11T12:00:00Z",
                                "updated_at": "2026-12-11T12:05:00Z",
                                "chat_messages": [
                                    {"sender": "human", "text": "Why does borrow checker reject this mutable slice?", "created_at": "2026-12-11T12:00:00Z"},
                                    {"sender": "assistant", "text": "Use split_at_mut to obtain disjoint mutable borrows.", "created_at": "2026-12-11T12:02:00Z"},
                                ],
                            }
                        ]
                    ),
                )

            # Gemini Takeout ZIP
            gem_zip = root / "gemini_takeout.zip"
            with zipfile.ZipFile(gem_zip, "w") as zf:
                zf.writestr(
                    "Takeout/Gemini/activity.html",
                    "<html><body><p>Prompted: Compare SQLite FTS5 vs Lucene footprint.</p></body></html>",
                )

            proc = _run_cli(
                [
                    "index",
                    "--db",
                    str(db_path),
                    "--import-zip",
                    str(gpt_zip),
                    "--import-zip",
                    str(claude_zip),
                    "--import-zip",
                    str(gem_zip),
                    "--json",
                ]
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertEqual(store.search_history(db_path, "monthly RANGE partitions", source="chatgpt-export")["count"], 1)
            self.assertEqual(store.search_history(db_path, "split_at_mut", source="claude-export")["count"], 1)
            self.assertEqual(store.search_history(db_path, "Lucene footprint", source="gemini-export")["count"], 1)


class TestStdioMCPServerEndToEnd(unittest.TestCase):
    def test_mcp_stdio_handshake_3_tools_and_stdout_purity(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            home = root / "home"
            home.mkdir()
            db_path = root / "mcp_test.db"
            _create_synthetic_home(home)

            idx_proc = _run_cli(["index", "--db", str(db_path), "--home", str(home)])
            self.assertEqual(idx_proc.returncode, 0, msg=idx_proc.stderr)

            # Pre-discover one valid session_id for get_session test
            listed = store.list_sessions(db_path, source="claude-code")
            valid_sid = listed["sessions"][0]["session_id"]

            requests = [
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "test-agent", "version": "1.0"}},
                },
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "ping"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "list_sessions", "arguments": {"limit": 5, "offset": 0}},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {"name": "search_history", "arguments": {"query": "rollback migration", "source": "claude-code", "limit": 5}},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "tools/call",
                    "params": {"name": "get_session", "arguments": {"session_id": valid_sid, "offset": 0, "limit": 1}},
                },
                # Adversarial: arbitrary file path in get_session MUST fail
                {
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "tools/call",
                    "params": {"name": "get_session", "arguments": {"session_id": "../../../etc/passwd"}},
                },
                # Adversarial: unknown tool MUST fail with JSON-RPC -32602
                {
                    "jsonrpc": "2.0",
                    "id": 8,
                    "method": "tools/call",
                    "params": {"name": "delete_everything", "arguments": {}},
                },
                # Adversarial: extra path parameter in get_session MUST fail
                {
                    "jsonrpc": "2.0",
                    "id": 9,
                    "method": "tools/call",
                    "params": {"name": "get_session", "arguments": {"session_id": valid_sid, "path": "/etc/passwd"}},
                },
            ]
            stdin_payload = "\n".join(json.dumps(r) for r in requests) + "\n"
            proc = _run_cli(["mcp", "--db", str(db_path)], input_text=stdin_payload)
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)

            # Every line on stdout MUST be strictly valid JSON-RPC 2.0 (9 responses; notification produces 0 lines)
            stdout_lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
            self.assertEqual(len(stdout_lines), 9, f"Expected 9 JSON-RPC responses, got {len(stdout_lines)}: {proc.stdout}")
            responses = {json.loads(ln)["id"]: json.loads(ln) for ln in stdout_lines}

            # Diagnostics went to stderr, NOT stdout
            self.assertIn("[continuum-mcp]", proc.stderr)

            # 1. initialize
            self.assertEqual(responses[1]["result"]["protocolVersion"], "2024-11-05")
            self.assertEqual(responses[1]["result"]["serverInfo"]["name"], "continuum")
            self.assertEqual(responses[1]["result"]["serverInfo"]["version"], __version__)

            # 2. ping
            self.assertEqual(responses[2]["result"], {})

            # 3. tools/list — STRICTLY 3 read-only tools
            tools = responses[3]["result"]["tools"]
            tool_names = [t["name"] for t in tools]
            self.assertEqual(tool_names, ["search_history", "get_session", "list_sessions"])
            for t in tools:
                self.assertTrue(t["annotations"]["readOnlyHint"])
                self.assertFalse(t["annotations"]["destructiveHint"])

            # 4. list_sessions
            self.assertFalse(responses[4]["result"]["isError"])
            list_data = json.loads(responses[4]["result"]["content"][0]["text"])
            self.assertGreaterEqual(list_data["total"], 6)
            self.assertEqual(len(list_data["sessions"]), 5)
            self.assertTrue(list_data["has_more"])

            # 5. search_history
            self.assertFalse(responses[5]["result"]["isError"])
            search_data = json.loads(responses[5]["result"]["content"][0]["text"])
            self.assertGreaterEqual(search_data["count"], 1)
            self.assertEqual(search_data["results"][0]["session_id"], valid_sid)

            # 6. get_session paginated verbatim read-back
            self.assertFalse(responses[6]["result"]["isError"])
            sess_data = json.loads(responses[6]["result"]["content"][0]["text"])
            self.assertEqual(sess_data["session_id"], valid_sid)
            self.assertEqual(len(sess_data["messages"]), 1)
            self.assertTrue(sess_data["has_more"])
            self.assertIn("reject Plan A for rollback migration", sess_data["messages"][0]["content"])

            # 7. Path traversal rejected
            self.assertTrue(responses[7]["result"]["isError"])
            self.assertIn("Invalid session_id", responses[7]["result"]["content"][0]["text"])

            # 8. Unknown tool rejected with -32602
            self.assertIn("error", responses[8])
            self.assertEqual(responses[8]["error"]["code"], -32602)

            # 9. Unexpected 'path' arg rejected
            self.assertTrue(responses[9]["result"]["isError"])
            self.assertIn("Unexpected argument", responses[9]["result"]["content"][0]["text"])

    def test_mcp_never_creates_missing_db_file(self):
        with tempfile.TemporaryDirectory() as td:
            missing_db = Path(td) / "does_not_exist.db"
            err_buf = io.StringIO()
            srv = ContinuumMCPServer(db_path=missing_db, stderr=err_buf)
            resp = srv.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "list_sessions", "arguments": {}},
                }
            )
            self.assertTrue(resp["result"]["isError"])
            self.assertFalse(missing_db.exists(), "Read-only MCP server must NEVER create a DB file!")

    def test_mcp_recovers_after_malformed_json_line(self):
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "empty.db"
            store.open_readwrite(db_path).close()
            in_buf = io.StringIO('{bad json\n{"jsonrpc":"2.0","id":42,"method":"ping"}\n')
            out_buf = io.StringIO()
            err_buf = io.StringIO()
            srv = ContinuumMCPServer(db_path=db_path, stderr=err_buf)
            rc = srv.serve_stdio(stdin=in_buf, stdout=out_buf)
            self.assertEqual(rc, 0)
            lines = [json.loads(ln) for ln in out_buf.getvalue().splitlines() if ln.strip()]
            self.assertEqual(len(lines), 2)
            self.assertEqual(lines[0]["error"]["code"], -32700)
            self.assertEqual(lines[1]["id"], 42)
            self.assertEqual(lines[1]["result"], {})

    def test_mcp_empty_container_without_db_and_glama_packaging(self):
        # Simulates Glama Firecracker microVM / empty container with read-only HOME & /data and no index.db
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ro_home = root / "ro_home"
            ro_data = root / "ro_data"
            ro_home.mkdir()
            ro_data.mkdir()
            os.chmod(ro_home, 0o555)
            os.chmod(ro_data, 0o555)
            missing_db = ro_data / "index.db"

            requests = [
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "glama-inspector", "version": "1.0"}},
                },
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "ping"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "list_sessions", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "search_history", "arguments": {"query": "hello"}}},
                {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "get_session", "arguments": {"session_id": "ses_" + "a" * 24}}},
            ]
            stdin_payload = "\n".join(json.dumps(r) for r in requests) + "\n"
            env = {
                "PATH": os.environ.get("PATH", ""),
                "PYTHONPATH": str(REPO_ROOT),
                "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONUNBUFFERED": "1",
                "HOME": str(ro_home),
                "CONTINUUM_DB": str(missing_db),
            }
            try:
                proc = subprocess.run(
                    [sys.executable, "-u", "-m", "continuum", "mcp"],
                    cwd=str(REPO_ROOT),
                    env=env,
                    input=stdin_payload,
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
            finally:
                os.chmod(ro_home, 0o755)
                os.chmod(ro_data, 0o755)

            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            stdout_lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
            self.assertEqual(len(stdout_lines), 6, msg=proc.stdout)
            resps = {json.loads(ln)["id"]: json.loads(ln) for ln in stdout_lines}
            self.assertEqual(resps[1]["result"]["serverInfo"]["name"], "continuum")
            self.assertEqual(resps[2]["result"], {})
            self.assertEqual([t["name"] for t in resps[3]["result"]["tools"]], ["search_history", "get_session", "list_sessions"])
            for rid in (4, 5, 6):
                self.assertTrue(resps[rid]["result"]["isError"])
                self.assertIn("Continuum index not found", resps[rid]["result"]["content"][0]["text"])
            self.assertFalse(missing_db.exists(), "Empty-container MCP must never create index.db")

        # Validate glama.json against official Glama server.json schema fields
        glama = json.loads((REPO_ROOT / "glama.json").read_text(encoding="utf-8"))
        self.assertEqual(glama.get("$schema"), "https://glama.ai/mcp/schemas/server.json")
        self.assertEqual(glama.get("maintainers"), ["continuum-spec"])
        self.assertEqual(set(glama.keys()), {"$schema", "maintainers"})

        # Validate Dockerfile zero-dependency, non-root, read-only stdio invariants
        dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("FROM python:3.12-slim", dockerfile)
        self.assertIn("USER continuum", dockerfile)
        self.assertIn('ENTRYPOINT ["python3", "-u", "-m", "continuum", "mcp"]', dockerfile)
        self.assertNotIn("pip install", dockerfile.lower())
        copy_lines = [ln.strip() for ln in dockerfile.splitlines() if ln.strip().upper().startswith("COPY ")]
        self.assertEqual(copy_lines, ["COPY continuum/ /app/continuum/"])


class TestAdversarialSecurity(unittest.TestCase):
    def test_readonly_connection_blocks_all_writes(self):
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "ro.db"
            store.open_readwrite(db_path).close()

            conn = store.open_readonly(db_path)
            try:
                for sql in (
                    "INSERT INTO meta (key, value) VALUES ('pwn', '1')",
                    "UPDATE meta SET value = 'pwned'",
                    "DELETE FROM meta",
                    "DROP TABLE sessions",
                    "CREATE TABLE evil (x TEXT)",
                ):
                    with self.assertRaises(sqlite3.OperationalError):
                        conn.execute(sql)
            finally:
                conn.close()

    def test_sql_and_fts5_injection_hardening(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            home = root / "home"
            home.mkdir()
            db_path = root / "sqli.db"
            _create_synthetic_home(home)
            sessions, _ = collectors.collect_all(home=home)
            store.index_sessions(db_path, sessions)
            before = store.get_index_status(db_path)

            payloads = [
                "'; DROP TABLE messages; --",
                '" OR 1=1 --',
                "content:secret OR NOT NEAR(a, b) (((---***",
                "foo-bar:baz/qux@test",
                "'''\"\"\"\\x00; DELETE FROM sessions;",
                "! " * 1100,
                "token " * 1100,
                " ".join(f"!p{i}!" for i in range(1100)),
                "无损 " * 1100,
            ]
            for payload in payloads:
                res = store.search_history(db_path, payload, source="' OR '1'='1")
                self.assertEqual(res["count"], 0)

            # Verify CLI handles pathological 1100-token punctuation query cleanly without SQLite depth crash
            cli_long = _run_cli(["search", "! " * 1100, "--db", str(db_path), "--json"])
            self.assertEqual(cli_long.returncode, 0, msg=cli_long.stderr)
            self.assertEqual(json.loads(cli_long.stdout)["count"], 0)

            # Verify CLI catches sqlite3.Error cleanly on corrupt DB file without raw traceback
            corrupt_db = root / "corrupt.db"
            corrupt_db.write_bytes(b"not a valid sqlite database header")
            cli_corrupt = _run_cli(["search", "rollback", "--db", str(corrupt_db)])
            self.assertEqual(cli_corrupt.returncode, 1)
            self.assertIn("ERROR:", cli_corrupt.stderr)
            self.assertNotIn("Traceback", cli_corrupt.stderr)

            for bad_sid in (
                "/etc/passwd",
                "../../../etc/passwd",
                "~/.ssh/id_rsa",
                "ses_1234' OR '1'='1",
                "ses_" + "a" * 24 + "/../secret",
            ):
                with self.assertRaises(ValueError):
                    store.get_session(db_path, bad_sid)

            after = store.get_index_status(db_path)
            self.assertEqual(before["sessions_total"], after["sessions_total"])
            self.assertEqual(before["messages_total"], after["messages_total"])

    def test_zip_slip_symlinks_secrets_and_zip_bomb_blocked(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            evil_zip = root / "evil.zip"
            with zipfile.ZipFile(evil_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("../../outside_slip.txt", "SHOULD_NEVER_BE_READ")
                zf.writestr("/etc/passwd.txt", "ABSOLUTE_PATH_BLOCKED")
                zf.writestr("C:\\Windows\\evil.txt", "DRIVE_PATH_BLOCKED")
                zf.writestr(".ssh/id_rsa", "SSH_KEY_BLOCKED")
                zf.writestr("nested/.env", "API_KEY=SECRET_BLOCKED")
                zf.writestr("nested/.env.production", "PROD_SECRET_BLOCKED")
                zf.writestr("certs/private.pem", "PEM_BLOCKED")
                zf.writestr("keys/signing.key", "KEY_BLOCKED")
                zf.writestr("config/credentials.json", '{"token":"CRED_BLOCKED"}')
                # POSIX symlink entry inside ZIP
                sym_info = zipfile.ZipInfo("symlink_chat.txt")
                sym_info.external_attr = (stat.S_IFLNK | 0o777) << 16
                zf.writestr(sym_info, "/etc/passwd")
                # One legitimate chat file
                zf.writestr("good/chat.jsonl", json.dumps({"role": "user", "content": "LEGIT_CHAT_ONLY"}) + "\n")

            stats = collectors.CollectStats()
            sessions = collectors.collect_zip_archive(evil_zip, stats=stats)
            self.assertEqual(len(sessions), 1)
            self.assertEqual(sessions[0].messages[0].content, "LEGIT_CHAT_ONLY")
            self.assertGreaterEqual(stats.skipped_sensitive, 9)

            # Zip-Bomb test using tight streaming caps (single entry & archive total)
            bomb_zip = root / "bomb.zip"
            with zipfile.ZipFile(bomb_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("huge.txt", "A" * (512 * 1024))
            with self.assertRaises(ValueError):
                collectors.collect_zip_archive(bomb_zip, max_entry_bytes=64 * 1024, max_total_bytes=128 * 1024)

            total_bomb_zip = root / "total_bomb.zip"
            with zipfile.ZipFile(total_bomb_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("p1.txt", "B" * (50 * 1024))
                zf.writestr("p2.txt", "B" * (50 * 1024))
                zf.writestr("p3.txt", "B" * (50 * 1024))
            with self.assertRaises(ValueError):
                collectors.collect_zip_archive(total_bomb_zip, max_entry_bytes=64 * 1024, max_total_bytes=120 * 1024)

    def test_sensitive_paths_excluded_even_via_custom_path(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proj = root / "mixed_folder"
            proj.mkdir()
            secret = "EXPLICIT_PATH_SECRET_DO_NOT_INDEX"
            (proj / ".env").write_text(f"SECRET={secret}\n", encoding="utf-8")
            (proj / ".env.local").write_text(f"SECRET={secret}\n", encoding="utf-8")
            (proj / "server.pem").write_text(secret, encoding="utf-8")
            (proj / "signing.key").write_text(secret, encoding="utf-8")
            (proj / "credentials.json").write_text(json.dumps({"secret": secret}), encoding="utf-8")
            (proj / ".ssh").mkdir()
            (proj / ".ssh" / "notes.md").write_text(secret, encoding="utf-8")
            (proj / ".aws").mkdir()
            (proj / ".aws" / "notes.md").write_text(secret, encoding="utf-8")
            (proj / ".gnupg").mkdir()
            (proj / ".gnupg" / "notes.md").write_text(secret, encoding="utf-8")
            csec = proj / ".config" / "continuum" / "secrets"
            csec.mkdir(parents=True)
            (csec / "token.txt").write_text(secret, encoding="utf-8")
            (proj / "safe_log.md").write_text("SAFE_PUBLIC_DEV_NOTE", encoding="utf-8")

            # Outside symlink escape inside custom --path folder MUST also be blocked
            outside = root / "outside_dir"
            outside.mkdir()
            outside_file = outside / "private_note.md"
            outside_file.write_text("OUTSIDE_SYMLINK_ESCAPE_SENTINEL", encoding="utf-8")
            os.symlink(str(outside_file), str(proj / "escape_link.md"))

            sessions, stats = collectors.collect_all(custom_paths=[str(proj)], home=root)
            self.assertEqual(len(sessions), 1)
            self.assertEqual(sessions[0].messages[0].content, "SAFE_PUBLIC_DEV_NOTE")
            self.assertGreaterEqual(stats.skipped_sensitive, 9)

    def test_mcp_server_source_has_zero_network_or_write_primitives(self):
        src = (REPO_ROOT / "continuum" / "mcp_server.py").read_text(encoding="utf-8")
        for forbidden in ("urllib", "socket", "http.client", "open_readwrite", "INSERT INTO", "DELETE FROM", "UPDATE "):
            self.assertNotIn(forbidden, src, f"Forbidden token {forbidden!r} found in mcp_server.py")


class TestEncryptedVaultRegression(unittest.TestCase):
    @unittest.skipUnless(HAS_CRYPTOGRAPHY, "Optional PyCA 'cryptography' not installed")
    def test_freeze_thaw_self_test_and_status_regression(self):
        # 1. Self-test via unified CLI
        st_proc = _run_cli(["self-test"])
        self.assertEqual(st_proc.returncode, 0, msg=st_proc.stderr)
        self.assertIn("ALL CLIENT-SIDE ENCRYPTION SELF-TESTS PASSED.", st_proc.stdout)

        # 2. Local-only init -> freeze -> thaw round-trip + sensitive exclusion
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cfg = root / "vault_config.json"
            state = root / "vault_state.json"
            src_dir = root / "logs"
            src_dir.mkdir()
            sample_file = src_dir / "chat.jsonl"
            sample_bytes = (json.dumps({"role": "user", "content": "VAULT_ROUNDTRIP_SENTINEL_V03"}) + "\n").encode("utf-8")
            sample_file.write_bytes(sample_bytes)
            # Decoy secret must be skipped by vault freeze too
            (src_dir / "credentials.json").write_text('{"secret":"MUST_NOT_FREEZE"}', encoding="utf-8")

            enc_dir = root / "encrypted"
            out_dir = root / "restored"

            p_init = _run_cli(["--config", str(cfg), "--state", str(state), "init", "--local-only"])
            self.assertEqual(p_init.returncode, 0, msg=p_init.stderr)

            p_freeze = _run_cli(
                ["--config", str(cfg), "--state", str(state), "freeze", "--path", str(src_dir), "--local-out", str(enc_dir)]
            )
            self.assertEqual(p_freeze.returncode, 0, msg=p_freeze.stderr)

            # Verify ciphertext never contains plaintext
            chunk_files = list(enc_dir.glob("chk_*.json"))
            self.assertEqual(len(chunk_files), 1)
            wire = chunk_files[0].read_text(encoding="utf-8")
            self.assertNotIn("VAULT_ROUNDTRIP_SENTINEL_V03", wire)
            self.assertNotIn("MUST_NOT_FREEZE", wire)

            # Verify thaw restores byte-for-byte identical file
            p_thaw = _run_cli(
                ["--config", str(cfg), "--state", str(state), "thaw", "--local-in", str(enc_dir), "--out", str(out_dir)]
            )
            self.assertEqual(p_thaw.returncode, 0, msg=p_thaw.stderr)
            restored = out_dir / "custom" / "chat.jsonl"
            self.assertTrue(restored.is_file())
            self.assertEqual(
                hashlib.sha256(restored.read_bytes()).hexdigest(),
                hashlib.sha256(sample_bytes).hexdigest(),
            )
            self.assertFalse((out_dir / "custom" / "credentials.json").exists())

            # Verify direct legacy vault/continuum_vault.py status works offline
            legacy_status = subprocess.run(
                [sys.executable, str(REPO_ROOT / "vault" / "continuum_vault.py"), "--config", str(cfg), "--state", str(state), "status"],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(legacy_status.returncode, 0, msg=legacy_status.stderr)
            self.assertIn('"mode": "local-only"', legacy_status.stdout)


if __name__ == "__main__":
    unittest.main()
