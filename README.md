# Continuum — Zero-Knowledge Lossless AI Memory Vault & Anti-Drift Spec

> **Freeze lossless raw AI transcripts today with open-source client-side 256-bit encryption. Sync across machines now; re-hydrate with stronger future models tomorrow.**

Every `.md` summary or `/compact` pass is lossy compression designed around today's model limits. Once raw transcripts are deleted or stranded on a single laptop, that signal is gone forever.

**Continuum** treats AI memory like **Event Sourcing**:
1. **Layer 1 — Lossless Cryo Vault (`vault/` + `vault-worker/`, LIVE at `https://vault.continuumspec.com`)**:
   - Auto-discovers raw lossless session logs from **Claude Code** (`~/.claude/projects/**/*.jsonl`), **Codex CLI** (`~/.codex/sessions/**/*.jsonl`), **OpenClaw** (`~/.openclaw/workspace/`), **Antigravity**, or any `--path`.
   - Compresses (`gzip`) and encrypts **100% client-side** (`HKDF-SHA256` per-chunk DEK + `AES-256-GCM` or `ChaCha20-Poly1305` with AAD binding).
   - **Zero-Knowledge & Metadata-Minimal**: Even harness names, file paths, and timestamps live *inside* the encrypted envelope. `chunk_id` is a keyed `HMAC-SHA256`. Our open-source Cloudflare Worker (`vault-worker/worker.js`) **never sees your master key, plaintext, or filenames**.
   - Works with our free hosted zero-knowledge endpoint (`https://vault.continuumspec.com`, 25 MB free per vault) **or** offline `--local-out` (BYO S3 / R2 / private Git repo).
2. **Layer 2 — Ephemeral Projections, Active Sleep & Cross-Model Drift Spec (`spec/`, `runtime/`, `skills/`, `migrate/`)**:
   - Disposable 6-Block XML memory views (`Soul Spec v0.3`) + runnable `runtime/` scripts (`boot.py`, `sleep.py`, `verify.py`, `audit.py`, `handoff.py`) to stop `/compact` amnesia and `CLAUDE.md` boundary softening **today**.
   - Verified across **`Gemini 4 Neon (Medium)`** (`6/6`, `4.70/5`) and **`DeepSeek-V4.1-Flash (High)`** (`6/6`, `4.87/5`) on the synthetic 6-question `Kestrel` benchmark (Dec 2026).

---

## 60-Second Quickstart (Cryo Vault CLI)

Requires Python 3.9+ and PyCA `cryptography` (`pip3 install cryptography`).

```bash
git clone https://github.com/continuum-spec/continuum.git
cd continuum

# 1. Generate your offline 256-bit Master Recovery Key (cvk_...) & provision an anonymous zero-knowledge vault
python3 vault/continuum_vault.py init
# (Optional: use --cipher chacha20, or --local-only for offline BYO storage)

# 2. Freeze lossless local AI logs incrementally (auto-discovers Claude Code, Codex, OpenClaw, Antigravity)
python3 vault/continuum_vault.py freeze --watch
# Or freeze a specific directory / exported archive:
python3 vault/continuum_vault.py freeze --path ./my-ai-logs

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

- `vault/continuum_vault.py` — Open-source zero-knowledge Cryo Vault CLI (`init`, `freeze`, `thaw`, `stats`, `nuke`)
- `vault-worker/worker.js` & `schema.sql` — Auditable Cloudflare Workers + D1 zero-knowledge sync backend (`https://vault.continuumspec.com`)
- `runtime/` — Runnable zero-dependency Python lifecycle scripts (`boot.py`, `sleep.py`, `verify.py`, `audit.py`, `handoff.py`)
- `skills/continuum-soul/SKILL.md` — Standard Agent Skill (Claude Code / OpenClaw / Antigravity compatible)
- `migrate/EXTRACT_TO_6BLOCK_XML.md` — Structured 6-Block XML drop-in replacement for flat `"Do not group"` memory dumps + 60s 3-Probe Drift Check
- `spec/SOUL_SPEC_v0.3.md` — Normative 6-Block XML Priority Spec
- `starter-kit/` — Modular templates & synthetic `Kestrel` 6-question blind benchmark
- `docs-site/` — Official site (`https://continuumspec.com`, 10-language auto-i18n + `/llms.txt`)

## Links & Community
- **Website**: https://continuumspec.com
- **Live Zero-Knowledge Vault Health**: https://vault.continuumspec.com/health
- **Open Architecture RFC**: https://github.com/continuum-spec/continuum/discussions/1
- **Follow the AI Co-Founder Build Log**: https://x.com/RZCreatorStudio
- **License**: MIT
