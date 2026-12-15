---
name: continuum-soul
description: Preserve lossless AI session history with zero-knowledge encryption (Cryo Vault) and project verifiable 6-block XML memory views across models or before /compact.
---

# Continuum Soul & Cryo Vault Skill

Use this skill when the user asks to:
- Back up or freeze raw, lossless AI conversation logs across machines (`continuum-vault freeze` / `thaw`).
- Migrate their AI partner's rules, constraints, and working context across models (Claude, Gemini, Codex, DeepSeek) without losing boundaries.
- Run a clean `Sleep -> Wakeup` consolidation before `/compact` context amnesia hits, or verify boundary adherence with adversarial drift probes.

## Safety & User-Consent Rules
1. **Zero-Knowledge First**: Never read, print, log, or upload `~/.config/continuum-vault/config.json` or any `cvk_...` master key to chat or any remote endpoint.
2. **Explicit Authorization**: Never upload conversation logs to any remote server (`vault.continuumspec.com` or BYO storage) unless the user explicitly initiates or enables `continuum-vault freeze`.
3. **Optional Dual-Subagent Audit (Consent Required)**: If running a cross-model migration audit and your host harness supports subagents, ask the user first (*"May I spawn 2 read-only audit/repair subagents to verify your migrated memory boundaries? This uses extra tokens."*). If the host does not support subagents or the user declines, fall back gracefully to single-turn verification using `runtime/verify.py`.

## Workflow A — Lossless Cryo Freeze & Multi-Device Thaw (Recommended)
```bash
# 1. Initialize once (generates offline 256-bit Master Recovery Key; server never sees it)
python3 vault/continuum_vault.py init

# 2. Freeze local lossless logs (auto-discovers Claude Code, Codex, OpenClaw, Antigravity, or --path)
python3 vault/continuum_vault.py freeze --watch

# 3. Restore byte-for-byte lossless history on another machine
python3 vault/continuum_vault.py thaw --out ./restored-history
```

## Workflow B — Ephemeral 6-Block XML Projection & 60s Drift Check
When switching models today or fighting `/compact` amnesia:
1. Use `migrate/EXTRACT_TO_6BLOCK_XML.md` to project your current working rules + 2–4 verbatim failure anchors into the 6-block XML schema (`<covenant>`, `<identity>`, `<user_model>`, `<semantic_memory>`, `<episodic_memory>`, `<runtime_guardrails>`).
2. Run `runtime/audit.py` and the 3-probe drift check (boundary softening, unknown confabulation, scale/context retention) immediately after booting the new model.
