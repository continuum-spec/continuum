# Continuum Cryo Vault CLI (`continuum_vault.py`)

Auditable, zero-knowledge, lossless backup & cross-machine sync for raw AI conversation logs.

## Install Dependency
```bash
pip3 install cryptography
```

## Multi-Device Sync Example
**Machine A:**
```bash
python3 continuum_vault.py init
# Save the printed MASTER_KEY (cvk_...) and API_TOKEN (cvt_...) in your password manager.
python3 continuum_vault.py freeze --harness claude-code --harness codex
```

**Machine B:**
```bash
python3 continuum_vault.py init \
  --vault-id cv_... \
  --api-token cvt_... \
  --master-key cvk_...
python3 continuum_vault.py thaw --out ./restored
```

## Offline BYO-Storage Mode (Zero Server Required)
```bash
python3 continuum_vault.py init --local-only
python3 continuum_vault.py freeze --path ./my-logs --local-out ./encrypted-chunks
python3 continuum_vault.py thaw --local-in ./encrypted-chunks --out ./restored
```
