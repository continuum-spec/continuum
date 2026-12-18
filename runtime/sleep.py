#!/usr/bin/env python3
"""
OPTIONAL EXPERIMENTAL PROJECTION SCRIPT — STRICTLY ISOLATED FROM CORE CONTINUUM.

Trust & Network Boundary Notice:
- Core Continuum (`continuum index`, `search`, `show`, `mcp`, `status`, and `vault/continuum_vault.py`)
  runs 100% offline with ZERO LLM calls and NEVER imports or invokes this script.
- `runtime/sleep.py` is a completely standalone, opt-in experimental projection helper.
- It ONLY transmits the explicitly passed `--log` file to Google's Gemini API
  (`generativelanguage.googleapis.com`) when you manually supply `GOOGLE_AI_STUDIO_KEY` (or `--key-file`)
  and explicitly run this script. Always pass sanitized or synthetic logs only.
"""
import argparse, json, os, sys, urllib.request
from pathlib import Path

def get_api_key(key_file: str) -> str:
    if os.environ.get("GOOGLE_AI_STUDIO_KEY"):
        return os.environ["GOOGLE_AI_STUDIO_KEY"].strip()
    p = Path(key_file).expanduser()
    if p.exists():
        return p.read_text(encoding="utf-8").strip()
    raise RuntimeError("Missing GOOGLE_AI_STUDIO_KEY env or key file.")

def call_gemini(api_key: str, model: str, prompt: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    req = urllib.request.Request(
        url,
        data=json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=45) as r:
        data = json.loads(r.read().decode("utf-8"))
        return data["candidates"][0]["content"]["parts"][0]["text"].strip()

def main():
    ap = argparse.ArgumentParser(description="Active Sleep Consolidation: discard 95% noise, distill 5% soul signal")
    ap.add_argument("--log", required=True, help="Path to sanitized/synthetic session log to consolidate")
    ap.add_argument("--out", required=True, help="Output Markdown path for distilled sleep report")
    ap.add_argument("--model", default="gemini-3-flash-preview")
    ap.add_argument("--key-file", default="~/.config/continuum/secrets/google_aistudio_key")
    args = ap.parse_args()

    raw = Path(args.log).read_text(encoding="utf-8")[:40000]
    prompt = (
        "You are Continuum's Sleep Consolidation Compiler. Discard 95% of execution noise (logs, curl outputs, git progress). "
        "Extract ONLY the high-signal 5% into 4 concise Markdown sections:\n"
        "1. ## New Decisions (max 3 bullets)\n"
        "2. ## New Lessons & Calibrations (max 3 bullets)\n"
        "3. ## User Model Deltas (observed facts only, zero speculation)\n"
        "4. ## Verbatim Episodic Anchors (preserve exact high-signal quotes, zero melodrama)\n"
        "5. ## 3-Line Wakeup Baton (next WIP=1 focus)\n\n"
        f"--- RAW SESSION LOG ---\n{raw}"
    )
    key = get_api_key(args.key_file)
    digest = call_gemini(key, args.model, prompt)
    Path(args.out).write_text(digest + "\n", encoding="utf-8")
    print(f"SLEEP_CONSOLIDATION_OK: wrote {args.out} ({len(digest)} chars)")

if __name__ == "__main__":
    main()
