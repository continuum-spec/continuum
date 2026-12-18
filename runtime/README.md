# Optional Experimental Runtime Scripts (`runtime/`)

> **Strict Isolation & Trust Boundary**:
> - **Core Continuum** (`continuum index`, `search`, `show`, `mcp`, `status`, and local encrypted `freeze --local-out` / `thaw --local-in`) runs **100% offline with zero external dependencies and zero LLM calls**. Core Continuum never imports or executes any script in `runtime/`.
> - Scripts in `runtime/` are **standalone optional utilities** for disposable context projections.

## Network Behavior by Script

| Script | Network / LLM Calls | Purpose |
| :--- | :--- | :--- |
| `boot.py` | **None (100% offline)** | Prints SHA-256 checksums and head of local workspace files; respects `STOP` switch. |
| `audit.py` | **None (100% offline)** | Deterministic local token-budget, XML boundary, and secret-pattern checker. |
| `handoff.py` | **None (100% offline)** | Deterministic local secret-pattern check before exporting a Markdown episode. |
| `sleep.py` | **Opt-in external LLM API** (`generativelanguage.googleapis.com`) | **Standalone experimental projection script.** Only contacts Gemini when you explicitly configure `GOOGLE_AI_STUDIO_KEY` (or `--key-file`) and manually pass a sanitized `--log` file. |
| `verify.py` | **Opt-in external LLM API** (`generativelanguage.googleapis.com`) | **Standalone experimental wakeup probe.** Only contacts Gemini when you explicitly supply `GOOGLE_AI_STUDIO_KEY` and manually run it against a sanitized/synthetic bundle. |
