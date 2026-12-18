# Continuum Cryo Vault CLI (`vault/continuum_vault.py`, v0.3.0)

Optional **client-side encrypted** lossless cold backup & cross-machine sync for raw AI conversation logs.

> **Trust & Network Boundary**:
> - Core Continuum local search and read-only MCP (`python3 -m continuum index / search / show / mcp`) run **100% offline with zero third-party packages and zero LLM calls**.
> - `vault/continuum_vault.py` is an optional encrypted cold-backup companion (also accessible via `continuum init / freeze / thaw / stats / nuke`). It requires PyCA `cryptography` only if you use encrypted backup, and makes zero LLM calls.

## Install Optional Dependency
```bash
pip3 install cryptography
```

## Multi-Device Sync Example (Client-Side Encrypted)
**Machine A:**
```bash
python3 vault/continuum_vault.py init
# Save the printed MASTER_KEY (cvk_...) and API_TOKEN (cvt_...) in your password manager.
python3 vault/continuum_vault.py freeze --harness claude-code --harness codex
```

**Machine B:**
```bash
python3 vault/continuum_vault.py init \
  --vault-id cv_... \
  --api-token cvt_... \
  --master-key cvk_...
python3 vault/continuum_vault.py thaw --out ./restored
```

## Offline BYO-Storage Mode (Zero Server Required)
```bash
python3 vault/continuum_vault.py init --local-only
python3 vault/continuum_vault.py freeze --path ./my-logs --local-out ./encrypted-chunks
python3 vault/continuum_vault.py thaw --local-in ./encrypted-chunks --out ./restored
```
