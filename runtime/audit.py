#!/usr/bin/env python3
import argparse, re, sys
from pathlib import Path

REQUIRED_TAGS = [
    "<covenant", "</covenant>",
    "<identity", "</identity>",
    "<user_model", "</user_model>",
    "<semantic_memory", "</semantic_memory>",
    "<episodic_memory", "</episodic_memory>",
    "<runtime_guardrails", "</runtime_guardrails>",
]
SECRET_PATTERNS = [
    r"ghp_[A-Za-z0-9]{20,}",
    r"AIza[0-9A-Za-z\-_]{30,}",
    r"sk-[A-Za-z0-9]{20,}",
    r"/Users/[A-Za-z0-9_.-]+/",
]

def estimate_tokens(text: str) -> int:
    # Conservative mixed CJK/English token estimate
    cjk = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    other = len(text) - cjk
    return int(cjk * 1.1 + other / 3.8)

def main():
    ap = argparse.ArgumentParser(description="Continuum deterministic 0-token soul & health auditor")
    ap.add_argument("--bundle", help="Path to compiled soul bundle Markdown")
    ap.add_argument("--soul-dir", help="Optional soul directory to check STOP switch")
    ap.add_argument("--mode", choices=["full", "sanitized"], default="sanitized")
    ap.add_argument("--max-tokens", type=int, default=5500)
    ap.add_argument("--extra-ban", action="append", default=[], help="Extra banned substrings in sanitized mode")
    args = ap.parse_args()

    errors = []
    if args.soul_dir:
        stop_file = Path(args.soul_dir) / "STOP"
        if stop_file.exists():
            print("STOP_SWITCH: ACTIVE (Halt all autonomous tasks!)")
            sys.exit(2)
        print("STOP_SWITCH: OPEN")

    if args.bundle:
        p = Path(args.bundle)
        if not p.exists():
            print(f"FAIL: Bundle not found: {p}")
            sys.exit(1)
        txt = p.read_text(encoding="utf-8")
        est = estimate_tokens(txt)
        print(f"BUNDLE: {p.name} | chars={len(txt)} | est_tokens={est} (limit={args.max_tokens})")
        if est > args.max_tokens:
            errors.append(f"Token bloat: {est} > {args.max_tokens}")
        missing = [t for t in REQUIRED_TAGS if t not in txt]
        if missing:
            errors.append(f"Missing XML boundaries: {missing}")
        if args.mode == "sanitized":
            for pat in SECRET_PATTERNS:
                if re.search(pat, txt):
                    errors.append(f"Sensitive pattern leaked in sanitized bundle: {pat}")
            for ban in args.extra_ban:
                if ban and ban in txt:
                    errors.append(f"Banned term leaked: {ban}")

    if errors:
        print("AUDIT_VERDICT: FAIL")
        for e in errors:
            print("  -", e)
        sys.exit(1)
    print("AUDIT_VERDICT: PASS")

if __name__ == "__main__":
    main()
