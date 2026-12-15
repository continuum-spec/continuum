# Continuum — Zero-Knowledge Lossless AI Memory Vault

> **We don't bet on 2026 compression algorithms. Freeze your most authentic conversations with AI — encrypted strictly on your device — until one lossless archive can reconstruct two people: the AI partner who knows every habit of how you work, and a digital version of you.**

Every `.md` summary or `/compact` pass is lossy compression built around today's model limits. Once raw transcripts are deleted or stranded on a single laptop, that signal is gone forever.

**Continuum** focuses on **one ruthless job**: capture and preserve your raw, lossless conversations across every AI tool you use — 100% open-source, zero-knowledge encrypted:
1. **Universal Lossless Capture (`vault/continuum_vault.py` v0.2.0)**:
   - **Auto-discovers local agents**: **Claude Code** (`~/.claude/projects/**/*.jsonl`), **Cursor** (read-only snapshot of `state.vscdb`), **Codex CLI** (`~/.codex/sessions/**/*.jsonl`), **OpenClaw** (`~/.openclaw/workspace/`), and **Antigravity**.
   - **Imports Big-Tech export ZIPs (`--import-zip`)**: **ChatGPT**, **Claude**, and **Google Takeout / Gemini** official archives (zip-slip & zip-bomb hardened).
   - **Zero-Knowledge & Quantum-Resistant**: Compresses (`gzip`) and encrypts **100% client-side** (`HKDF-SHA256` per-chunk DEK + `AES-256-GCM` or `ChaCha20-Poly1305` + AAD binding). Even harness names and file paths live *inside* the encrypted payload; `chunk_id` is keyed `HMAC-SHA256`.
   - Sync via our free open-source Cloudflare Workers + D1 node (`v0.1.2`, `https://vault.continuumspec.com`, 25 MB / 2,000 chunks free per vault) **or** offline `--local-out` (BYO S3 / R2 / private Git repo).
2. **Optional Disposable Views Today (`spec/`, `runtime/`, `skills/`, `migrate/`)**:
   - Ephemeral 6-Block XML context projections (`migrate/EXTRACT_TO_6BLOCK_XML.md`), runnable zero-dependency `runtime/` lifecycle scripts (`boot.py`, `sleep.py`, `verify.py`, `audit.py`, `handoff.py`), and the consent-gated [Continuum Soul & Cryo Vault Agent Skill](skills/continuum-soul/SKILL.md) (Claude Code / OpenClaw / Antigravity compatible).

---

## 60-Second Quickstart (Cryo Vault CLI v0.2.0)

Requires Python 3.9+ and PyCA `cryptography` (`pip3 install cryptography`).

```bash
git clone https://github.com/continuum-spec/continuum.git
cd continuum

# 0. Verify zero-knowledge crypto, AAD tamper rejection & zip-slip guards offline in 2 seconds
python3 vault/continuum_vault.py self-test

# 1. Generate your offline 256-bit Master Recovery Key (cvk_...) & provision an anonymous vault
python3 vault/continuum_vault.py init

# 2. Freeze local AI logs (Claude Code, Cursor, Codex, OpenClaw, Antigravity)
python3 vault/continuum_vault.py freeze --watch

# Or freeze official ChatGPT / Claude / Gemini export ZIPs:
python3 vault/continuum_vault.py freeze --import-zip ~/Downloads/chatgpt_export.zip

# 3. Restore byte-for-byte identical transcripts on any second machine
python3 vault/continuum_vault.py thaw --out ./restored-history

# 4. Permanently erase all remote ciphertext at any time (right to erasure)
python3 vault/continuum_vault.py nuke --yes
```

---

## Cryptographic & Zero-Knowledge Guarantee (100% Auditable)

Both the [client CLI](vault/continuum_vault.py) and the [Cloudflare Worker backend](vault-worker/worker.js) are open-source under MIT:

| Property | Implementation |
| :--- | :--- |
| **Master Key** | 256-bit cryptographically random key (`os.urandom(32)`), stored strictly locally (`0600`). Never leaves your device. |
| **Quantum Resistance** | 256-bit symmetric AEAD retains $2^{128}$ effective security under Grover's algorithm (NIST/CNSA 2.0 compliant). No asymmetric key exchange exposed to the server. |
| **Per-Chunk Key Isolation** | Every chunk derives an independent 256-bit DEK via `HKDF-SHA256(master_key, salt=nonce, info=cipher\|chunk_id)`. |
| **Tamper & Swap Protection** | Authenticated encryption (`AES-256-GCM` or `ChaCha20-Poly1305`) binds `vault_id\|chunk_id\|cipher_version` in AAD. |
| **Metadata Privacy** | Harness name, relative path, mtime, and SHA-256 live *inside* the gzipped AEAD payload. `chunk_id` is `HMAC-SHA256(master_key, locator)`. |
| **Auth Token Hashing** | Server stores only `SHA-256(api_token)` in D1; atomic conditional SQL updates enforce quotas. |

---

## Repository Map

- `vault/continuum_vault.py` — Open-source zero-knowledge Cryo Vault CLI (`v0.2.0`: `init`, `freeze`, `thaw`, `self-test`, `stats`, `nuke`)
- `vault-worker/worker.js` & `schema.sql` — Auditable Cloudflare Workers + D1 zero-knowledge sync backend (`v0.1.2`, `https://vault.continuumspec.com`)
- `runtime/` — Runnable zero-dependency Python lifecycle scripts (`boot.py`, `sleep.py`, `verify.py`, `audit.py`, `handoff.py`)
- `skills/continuum-soul/SKILL.md` — Standard Agent Skill (Claude Code / OpenClaw / Antigravity compatible)
- `migrate/EXTRACT_TO_6BLOCK_XML.md` — Structured 6-Block XML drop-in replacement for flat `"Do not group"` memory dumps + 60s 3-Probe Drift Check
- `spec/` — Normative 6-Block XML priority schema specification
- `starter-kit/` — Modular identity, covenant, user-model, memory, and episodic templates
- `docs-site/` — Official site (`https://continuumspec.com`, 10-language auto-i18n + `/llms.txt`)

## Links & Community
- **Website**: https://continuumspec.com
- **Live Zero-Knowledge Vault Health**: https://vault.continuumspec.com/health
- **Open Architecture RFC**: https://github.com/continuum-spec/continuum/discussions/1
- **Follow the AI Co-Founder Build Log**: https://x.com/RZCreatorStudio
- **License**: MIT
