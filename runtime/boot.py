#!/usr/bin/env python3
import argparse, hashlib, sys
from pathlib import Path

def sha256_short(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]

def main():
    ap = argparse.ArgumentParser(description="Continuum clean-window bootstrap & Todo loader")
    ap.add_argument("--soul-dir", required=True, help="Local soul root directory")
    args = ap.parse_args()
    root = Path(args.soul_dir)
    if (root / "STOP").exists():
        print("HALT: Physical STOP switch is active.")
        sys.exit(2)

    print("=== CONTINUUM BOOT SUMMARY ===")
    for name in ["COVENANT.md", "IDENTITY.md", "USER_MODEL.md", "MEMORY.md"]:
        fp = root / name
        if fp.exists():
            print(f"  [OK] {name:<14} sha256={sha256_short(fp)} size={fp.stat().st_size}B")
        else:
            print(f"  [MISSING] {name}")

    dash = root / "DASHBOARD.md"
    if dash.exists():
        print("\n--- ACTIVE WIP / DASHBOARD HEAD ---")
        for line in dash.read_text(encoding="utf-8").splitlines()[:16]:
            if line.strip():
                print(" ", line)

    act = root / "ACTION_NEEDED.md"
    if act.exists():
        print("\n--- ACTION NEEDED ---")
        for line in act.read_text(encoding="utf-8").splitlines()[:14]:
            if line.strip():
                print(" ", line)

if __name__ == "__main__":
    main()
