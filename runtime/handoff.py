#!/usr/bin/env python3
import argparse, re, sys
from pathlib import Path

BANNED_REGEX = [
    r"ghp_[A-Za-z0-9]{20,}",
    r"AIza[0-9A-Za-z\-_]{30,}",
    r"sk-[A-Za-z0-9]{20,}",
    r"-----BEGIN .* PRIVATE KEY-----",
]

def main():
    ap = argparse.ArgumentParser(description="Validate one-way cross-workspace episode export before merging")
    ap.add_argument("--file", required=True, help="Exported Markdown episode file")
    args = ap.parse_args()
    txt = Path(args.file).read_text(encoding="utf-8")
    hits = [pat for pat in BANNED_REGEX if re.search(pat, txt)]
    if hits:
        print("HANDOFF_VERDICT: FAIL (Secret patterns detected):", hits)
        sys.exit(1)
    print(f"HANDOFF_VERDICT: PASS ({len(txt)} chars, 0 secret leaks)")

if __name__ == "__main__":
    main()
