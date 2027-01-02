# Continuum v0.3 — Local Lossless AI Memory Search & Read-Only MCP

[![Indexed on TensorBlock MCP Index](https://mcp-index.tensorblock.co/v1/servers/github-continuum-spec-continuum-6852436b/badge.svg)](https://www.tensorblock.co/mcp/servers/github-continuum-spec-continuum-6852436b)

[![continuum-spec/continuum MCP server](https://glama.ai/mcp/servers/continuum-spec/continuum/badges/score.svg)](https://glama.ai/mcp/servers/continuum-spec/continuum)

> **Search every raw AI conversation across Claude Code, Cursor, Codex CLI, OpenClaw, Antigravity, and ChatGPT/Claude/Gemini exports locally in seconds — and let your coding agent read back verbatim past sessions over a strictly read-only Stdio MCP server.**

Pure **Python 3.9+ standard library** (`0` third-party dependencies for search & MCP). **100% offline. No vector database. No lossy LLM summaries or RAG.**

Every auto-summary or `/compact` pass discards the exact phrasing, dead ends, and edge-case reasoning you later need. **Continuum** keeps the **100% lossless raw conversation substrate** locally searchable today — and optionally backs it up with **client-side encryption** across machines — until one lossless archive can reconstruct two people: the AI partner who knows every habit of how you work, and a digital version of you.

![Continuum v0.3.0 terminal demo: 100% offline local SQLite FTS5 indexing across Claude Code, Cursor (?mode=ro), and Codex CLI, instant cross-tool search, verbatim session show, and 3-tool read-only stdio MCP read-back](assets/continuum_v03_demo.gif)

---

## 30-Second Quickstart (Zero Dependencies, 100% Offline)

Requires only **Python 3.9+** (standard library `sqlite3` with FTS5). No `pip install` needed to start:

```bash
git clone https://github.com/continuum-spec/continuum.git
cd continuum

# 1. Index raw local conversations across Claude Code, Cursor, Codex, OpenClaw & Antigravity
python3 -m continuum index

# Or also import official ChatGPT / Claude / Gemini export ZIPs (Zip-Slip & Zip-Bomb hardened)
python3 -m continuum index --import-zip ~/Downloads/chatgpt_export.zip

# 2. Search verbatim history across every tool instantly (SQLite FTS5, strictly read-only)
python3 -m continuum search "rollback migration" --source claude-code

# 3. Read back lossless messages from any matched session_id
python3 -m continuum show ses_<session_id>

# 4. Inspect local index stats (and optional encrypted backup status)
python3 -m continuum status
```

*(Optional editable CLI install — installs the `continuum` command with `dependencies = []`:)*

```bash
pip install -e .
continuum index
continuum search "rollback migration"
continuum show ses_<session_id>
continuum mcp
```

---

## Connect Your Coding Agent (3-Tool Read-Only Stdio MCP)

`continuum mcp` (or `python3 -m continuum mcp`) starts a minimal **MCP JSON-RPC 2.0 over Stdio** server exposing **strictly 3 read-only tools**:

| Tool | Access | What It Does |
| :--- | :--- | :--- |
| `search_history` | Read-only | Full-text search (`SQLite FTS5`) over lossless snippets; supports `query`, `source`, `project`, `since`, `until`, `limit` (1–50). |
| `get_session` | Read-only | Paginated verbatim message read-back by validated opaque `session_id` (`ses_<hex>`); **never accepts arbitrary file paths**. |
| `list_sessions` | Read-only | Lists recently indexed sessions with optional `source` / `project` filters and pagination (`limit` / `offset`). |

### One-Line / Drop-In MCP Configurations

**Claude Code** (run inside your cloned repo or after `pip install -e .`):
```bash
claude mcp add continuum -- continuum mcp
# Or zero-install without pip:
claude mcp add continuum -- env PYTHONPATH=/absolute/path/to/continuum python3 -m continuum mcp
```

**Codex CLI**:
```bash
codex mcp add continuum -- continuum mcp
# Or zero-install without pip:
codex mcp add continuum -- env PYTHONPATH=/absolute/path/to/continuum python3 -m continuum mcp
```

**Cursor** (`~/.cursor/mcp.json` or `.cursor/mcp.json`):
```json
{
  "mcpServers": {
    "continuum": {
      "command": "python3",
      "args": ["-m", "continuum", "mcp"],
      "env": { "PYTHONPATH": "/absolute/path/to/continuum" }
    }
  }
}
```

**Antigravity** (`~/.gemini/config/mcp_config.json`):
```json
{
  "mcpServers": {
    "continuum": {
      "command": "python3",
      "args": ["-m", "continuum", "mcp"],
      "env": { "PYTHONPATH": "/absolute/path/to/continuum" }
    }
  }
}
```

*(Pass `--db /custom/path/index.db` or set `CONTINUUM_DB` to point at a custom SQLite index location.)*

### Glama MCP Directory & Online Inspector

Continuum is listed on the [Glama MCP Server Directory](https://glama.ai/mcp/servers/continuum-spec/continuum), where you can browse the 3 read-only tool schemas, check its quality score, and test the server online using [MCP Inspector](https://glama.ai/mcp/inspector) before installing.

---

## Supported Lossless Sources & Hard Safety Boundaries

| Source | Auto-Discovery / Input | Hardening |
| :--- | :--- | :--- |
| **Claude Code** | `~/.claude/projects/**/*.jsonl` | Canonical path check, symlink containment |
| **Cursor** | `workspaceStorage/*/state.vscdb` & `globalStorage/state.vscdb` | Copies DB (+WAL sidecars) to a temp dir and opens strictly `?mode=ro` + `PRAGMA query_only = ON` — **never locks or writes your running IDE** |
| **Codex CLI** | `~/.codex/sessions/**/*.jsonl` | Lossless `response_item` / `event_msg` / JSONL capture |
| **OpenClaw** | `~/.openclaw/workspace/**/*.{jsonl,md}` & `agents/**/sessions/*.jsonl` | Lossless raw text & JSONL capture |
| **Antigravity** | `~/.gemini/antigravity/brain/*/.system_generated/logs/transcript.jsonl` | Canonical path check, symlink containment |
| **Official ZIP Exports** | `--import-zip <export.zip>` (ChatGPT, Claude, Gemini Takeout) | Blocks Zip-Slip (`..`, absolute/drive paths), symlinks, sensitive files, and Zip-Bombs (50 MB/entry, 150 MB total, 5,000 entries) |

### Security & Trust Boundaries (Auditable)

1. **Zero LLM Calls in Core Continuum**: `continuum index`, `search`, `show`, `mcp`, `status`, and encrypted `freeze` / `thaw` run with **zero LLM calls**. Core local search and MCP make **zero network requests**.
2. **Strictly Read-Only MCP**: `continuum mcp` opens the local SQLite database with URI `?mode=ro` and `PRAGMA query_only = ON`. It performs **0 network calls, 0 file writes, and 0 arbitrary disk reads**. All logs go strictly to `stderr` so `stdout` carries clean JSON-RPC 2.0 lines only.
3. **Default Secret & Sensitive Path Exclusions**: Both lexical and symlink-resolved canonical paths are checked before reading. Continuum **refuses** to ingest `~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.config/continuum/secrets`, `~/.config/continuum-vault`, `.git`, `.env`, `.env.*`, `*.pem`, `*.key`, `credentials.json`, and private key files — even if passed via `--path`, symlinks, or inside ZIP archives.
4. **Isolated Optional Experimental Scripts (`runtime/sleep.py`, `runtime/verify.py`)**: Files under `runtime/` are **completely standalone optional utilities** that are **never imported or invoked** by `continuum` or `vault/continuum_vault.py`. `runtime/sleep.py` and `runtime/verify.py` only contact an external model API (`generativelanguage.googleapis.com`) if you explicitly configure `GOOGLE_AI_STUDIO_KEY` and manually invoke them on a sanitized log. See [runtime/README.md](runtime/README.md).

---

## Optional Client-Side Encrypted Cold Backup (`freeze` / `thaw`)

If you also want encrypted multi-machine backup or off-device cold storage, install optional PyCA `cryptography` (`pip3 install cryptography`) and use the built-in client-side encrypted vault commands (backward-compatible with `vault/continuum_vault.py`):

```bash
# 0. Verify client-side encryption, AAD tamper rejection & zip-slip guards offline (2s)
python3 -m continuum self-test

# 1. Offline BYO storage (zero server required) — or omit --local-only for hosted/self-hosted Worker
python3 -m continuum init --local-only

# 2. Encrypt client-side & write opaque ciphertext chunks locally (or sync to Cloudflare Worker)
python3 -m continuum freeze --local-out ./encrypted-chunks

# 3. Decrypt locally & verify byte-for-byte SHA-256 integrity on any machine
python3 -m continuum thaw --local-in ./encrypted-chunks --out ./restored-history

# 4. Inspect remote/local vault status or permanently delete remote ciphertext anytime
python3 -m continuum stats
python3 -m continuum nuke --yes
```

*(Direct legacy invocation `python3 vault/continuum_vault.py <init|freeze|thaw|self-test|stats|status|nuke>` remains 100% supported.)*

| Cryptographic Property | Implementation |
| :--- | :--- |
| **Master Key** | 256-bit random key (`os.urandom(32)`), stored strictly on your device (`0600`). Never leaves your machine. |
| **Per-Chunk Key Isolation** | Each chunk derives an independent 256-bit DEK via `HKDF-SHA256(master_key, salt=nonce, info=cipher\|chunk_id)`. |
| **Tamper & Swap Protection** | Client-side AEAD (`AES-256-GCM` or `ChaCha20-Poly1305`) binds `vault_id\|chunk_id\|cipher_version` in AAD. |
| **Metadata Minimization** | Harness name, relative path, mtime, and file SHA-256 are gzipped *inside* the AEAD ciphertext; `chunk_id` is keyed `HMAC-SHA256`. |
| **Server Auth & Erasure** | Optional open-source Cloudflare Worker (`vault-worker/worker.js`) stores only `SHA-256(api_token)` and opaque ciphertext; `nuke --yes` deletes all remote chunks immediately. |

---

## Running the Offline Test Suite

Zero external test runner required (Python standard library `unittest`):

```bash
python3 -m unittest discover -s tests -v
```

---

## Repository Map

- `continuum/` — Core zero-dependency Python package (`index`, `search`, `show`, `mcp`, `status`, security guards, SQLite FTS5 store, read-only Stdio MCP server)
- `tests/` — Zero-dependency `unittest` suite (collectors, Cursor `mode=ro` WAL snapshot, `--import-zip`, FTS5, end-to-end Stdio MCP, adversarial security, and `freeze`/`thaw` regression)
- `vault/continuum_vault.py` — Optional **client-side encrypted** cold-backup CLI (`init`, `freeze`, `thaw`, `self-test`, `stats`/`status`, `nuke`)
- `vault-worker/worker.js` & `schema.sql` — Auditable self-hostable Cloudflare Workers + D1 sync backend (`https://vault.continuumspec.com`)
- `runtime/` — Standalone optional lifecycle utilities (`boot.py`, `audit.py`, `handoff.py` offline; `sleep.py` & `verify.py` isolated opt-in external-model experiments — see [runtime/README.md](runtime/README.md))
- `skills/continuum-soul/SKILL.md` — Agent Skill for Claude Code / OpenClaw / Antigravity
- `docs-site/` — Official site (`https://continuumspec.com`, EN/ZH bilingual switcher & `/llms.txt`)

## Links
- **Website**: https://continuumspec.com
- **Live Sync Node Health**: https://vault.continuumspec.com/health
- **Open Architecture RFC**: https://github.com/continuum-spec/continuum/discussions/1
- **Build Log**: https://x.com/RZCreatorStudio
- **License**: MIT
