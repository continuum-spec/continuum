---
name: continuum-soul
description: Search and read back raw lossless cross-tool AI conversation history locally (SQLite FTS5 + read-only Stdio MCP) and optionally back up logs with client-side encryption (Cryo Vault).
---

# Continuum Local Memory & Cryo Vault Skill

Use this skill when the user asks to:
- Index and search past raw conversations across Claude Code, Cursor, Codex CLI, OpenClaw, Antigravity, or exported ChatGPT/Claude/Gemini ZIPs (`continuum index` / `search` / `show`).
- Connect a coding agent to past cross-tool transcripts via the strictly read-only local Stdio MCP server (`continuum mcp`: `search_history`, `get_session`, `list_sessions`).
- Optionally back up or sync raw lossless logs across machines with client-side encryption (`continuum freeze` / `thaw`).

## Safety & User-Consent Rules
1. **Strict Local Read-Only Memory First**: Core `continuum index` / `search` / `show` / `mcp` / `status` run 100% offline with zero third-party packages and zero LLM calls. `continuum mcp` opens the local SQLite index strictly read-only (`?mode=ro` + `PRAGMA query_only = ON`) and never accepts arbitrary file paths.
2. **Protect Keys & Secrets**: Never read, print, log, or upload `~/.config/continuum-vault/config.json`, `~/.config/continuum/secrets`, `~/.ssh`, `~/.aws`, `~/.gnupg`, `.env`, `*.pem`, `*.key`, `credentials.json`, or any `cvk_...` master key.
3. **Explicit Authorization for Remote Sync**: Never upload conversation logs to any remote server (`vault.continuumspec.com` or BYO storage) unless the user explicitly runs or authorizes `continuum freeze`.
4. **Isolated Optional Experimental Scripts**: `runtime/sleep.py` and `runtime/verify.py` are standalone opt-in scripts that call an external model API only if the user explicitly configures an API key and invokes them; never run them automatically.

## Workflow A — 30-Second Offline Lossless Search & Read-Only MCP (Zero Dependencies)
```bash
# 1. Index raw local conversations offline (auto-discovers Claude Code, Cursor, Codex, OpenClaw, Antigravity)
python3 -m continuum index

# 2. Search across every tool instantly via SQLite FTS5
python3 -m continuum search "migration rollback"

# 3. Read back verbatim lossless messages by opaque session_id
python3 -m continuum show ses_<id>

# 4. Run the strictly read-only 3-tool Stdio MCP server for Coding Agents
python3 -m continuum mcp
```

## Workflow B — Optional Client-Side Encrypted Backup & Multi-Device Thaw
```bash
# Requires optional: pip3 install cryptography
python3 -m continuum init --local-only
python3 -m continuum freeze --local-out ./encrypted-chunks
python3 -m continuum thaw --local-in ./encrypted-chunks --out ./restored-history
```
