#!/usr/bin/env python3
"""
Continuum Cryo Vault v0.3.0 — Optional Client-Side Encrypted Lossless Backup CLI

Optional cold-backup companion to Continuum's 100% offline local SQLite FTS5 index & read-only MCP server.
Runs with ZERO LLM calls. Encrypts raw conversation transcripts strictly on your device before optional sync
to self-hosted storage (--local-out) or the open-source Cloudflare Workers + D1 node.

Supported Lossless Capture Sources:
- Auto-discovered local agents:
    * Claude Code  (~/.claude/projects/**/*.jsonl)
    * Codex CLI    (~/.codex/sessions/**/*.jsonl)
    * OpenClaw     (~/.openclaw/workspace/**/*.{jsonl,md})
    * Antigravity  (~/.gemini/antigravity/brain/*/.system_generated/logs/transcript.jsonl)
    * Cursor       (read-only snapshot of Cursor workspace/global state.vscdb opened ?mode=ro + PRAGMA query_only=ON)
- Exported Big-Tech Archives (--import-zip <export.zip>):
    * ChatGPT, Claude, and Google Takeout / Gemini official export ZIPs (zip-slip & zip-bomb hardened)
- Any local file or folder (--path <dir_or_file>, subject to sensitive-path exclusions)

Cryptographic Properties (100% Client-Side Encrypted, Auditable):
- 256-bit random Master Recovery Key (cvk_...), generated strictly on-device (0600).
  Quantum-resistant against Grover's algorithm (2^128 effective symmetric security).
- Per-chunk unique 256-bit DEK derived via HKDF-SHA256(ikm=master_key, salt=nonce, info=cipher|chunk_id).
- Authenticated encryption: AES-256-GCM (default) or ChaCha20-Poly1305 with AAD binding
  (vault_id | chunk_id | cipher_version).
- Metadata-minimal: harness name, relative path, timestamps, and raw bytes are gzip-compressed
  INSIDE the AEAD ciphertext. chunk_id is keyed HMAC-SHA256(master_key, locator).
"""

import argparse
import base64
import gzip
import hashlib
import hmac
import json
import os
import re
import shutil
import sqlite3
import stat
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM, ChaCha20Poly1305
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
except ImportError:
    print(
        "ERROR: Optional PyCA 'cryptography' library is required for client-side encrypted vault commands.\n"
        "Install with: pip3 install cryptography\n"
        "(Note: Core local search & MCP commands via 'python3 -m continuum index/search/show/mcp' require zero external packages.)",
        file=sys.stderr,
    )
    sys.exit(1)

VERSION = "0.3.0"
DEFAULT_ENDPOINT = "https://vault.continuumspec.com"
DEFAULT_CONFIG = Path.home() / ".config" / "continuum-vault" / "config.json"
DEFAULT_STATE = Path.home() / ".config" / "continuum-vault" / "state.json"
RAW_PART_LIMIT = 900 * 1024            # 900 KB raw per part -> ~120-250 KB gzipped (< 512 KB server cap)
MAX_ZIP_ENTRY_BYTES = 50 * 1024 * 1024   # 50 MB max single decompressed zip entry (zip-bomb guard)
MAX_ZIP_TOTAL_BYTES = 150 * 1024 * 1024  # 150 MB max total extracted bytes per zip import
MAX_ZIP_ENTRIES = 5000
ZIP_READ_CHUNK = 64 * 1024

SENSITIVE_DIR_NAMES = {".ssh", ".aws", ".gnupg", ".git", "__pycache__", "node_modules"}
SENSITIVE_SEGMENT_SEQUENCES = (
    (".config", "continuum", "secrets"),
    (".config", "continuum-vault"),
)
SENSITIVE_FILE_EXACT = {
    ".env",
    "credentials.json",
    "secrets.json",
    "secret.json",
    "id_rsa",
    "id_dsa",
    "id_ecdsa",
    "id_ed25519",
    "known_hosts",
    "authorized_keys",
    ".netrc",
    "netrc",
    ".npmrc",
    ".pypirc",
}
SENSITIVE_FILE_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".jks", ".kdbx", ".gpg", ".asc", ".ovpn", ".der", ".crt")

CIPHERS = {
    "aes": ("v1:hkdf-sha256+aes-256-gcm", AESGCM),
    "chacha20": ("v1:hkdf-sha256+chacha20-poly1305", ChaCha20Poly1305),
}
CIPHER_BY_VERSION = {v: cls for v, cls in CIPHERS.values()}


def _is_sensitive_parts(parts: Tuple[str, ...], filename: str) -> bool:
    lowered = tuple(p.lower() for p in parts)
    for part in lowered:
        if part in SENSITIVE_DIR_NAMES:
            return True
    for seq in SENSITIVE_SEGMENT_SEQUENCES:
        n = len(seq)
        for i in range(0, len(lowered) - n + 1):
            if lowered[i : i + n] == seq:
                return True
    fn = filename.lower()
    if fn in SENSITIVE_FILE_EXACT or fn.startswith(".env.") or fn.endswith(SENSITIVE_FILE_SUFFIXES):
        return True
    if "credentials" in fn and fn.endswith(".json"):
        return True
    return False


def is_sensitive_path(path: Path) -> bool:
    raw_str = str(path)
    if "\x00" in raw_str:
        return True
    expanded = os.path.expanduser(raw_str)
    lexical = Path(os.path.abspath(expanded))
    try:
        canonical = Path(os.path.realpath(expanded))
    except OSError:
        return True
    for cand in (lexical, canonical):
        if _is_sensitive_parts(cand.parts, cand.name):
            return True
    return False


def b64e(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def b64d(s: str) -> bytes:
    return base64.b64decode(s.encode("ascii"))


def decode_master_key(key_str: str) -> bytes:
    s = key_str.strip()
    if s.startswith("cvk_"):
        s = s[4:]
    raw = bytes.fromhex(s)
    if len(raw) != 32:
        raise ValueError("Master key must be exactly 32 bytes (64 hex chars).")
    return raw


def encode_master_key(raw: bytes) -> str:
    return "cvk_" + raw.hex()


def derive_dek(master_key: bytes, nonce: bytes, chunk_id: str, cipher_version: str) -> bytes:
    info = f"continuum-cryo|{cipher_version}|{chunk_id}".encode("utf-8")
    hkdf = HKDF(algorithm=hashes.SHA256(), length=32, salt=nonce, info=info)
    return hkdf.derive(master_key)


def make_opaque_chunk_id(master_key: bytes, harness: str, rel_path: str, part_idx: int) -> str:
    msg = f"{harness}|{rel_path}|part={part_idx}".encode("utf-8")
    digest = hmac.new(master_key, msg, hashlib.sha256).hexdigest()[:40]
    return f"chk_{digest}"


def encrypt_envelope(
    master_key: bytes,
    vault_id: str,
    chunk_id: str,
    envelope_obj: dict,
    cipher_name: str = "aes",
) -> dict:
    cipher_version, aead_cls = CIPHERS[cipher_name]
    compressed = gzip.compress(json.dumps(envelope_obj, ensure_ascii=False).encode("utf-8"), compresslevel=6)
    nonce = os.urandom(12)
    dek = derive_dek(master_key, nonce, chunk_id, cipher_version)
    aad = f"{vault_id}|{chunk_id}|{cipher_version}".encode("utf-8")
    ciphertext = aead_cls(dek).encrypt(nonce, compressed, aad)
    ct_b64 = b64e(ciphertext)
    return {
        "chunk_id": chunk_id,
        "cipher_version": cipher_version,
        "nonce_b64": b64e(nonce),
        "ciphertext_b64": ct_b64,
        "sha256_cipher": hashlib.sha256(ct_b64.encode("ascii")).hexdigest(),
    }


def decrypt_envelope(master_key: bytes, vault_id: str, record: dict) -> dict:
    chunk_id = record["chunk_id"]
    cipher_version = record["cipher_version"]
    if cipher_version not in CIPHER_BY_VERSION:
        raise ValueError(f"Unsupported cipher_version: {cipher_version}")
    aead_cls = CIPHER_BY_VERSION[cipher_version]
    nonce = b64d(record["nonce_b64"])
    ciphertext = b64d(record["ciphertext_b64"])
    dek = derive_dek(master_key, nonce, chunk_id, cipher_version)
    aad = f"{vault_id}|{chunk_id}|{cipher_version}".encode("utf-8")
    compressed = aead_cls(dek).decrypt(nonce, ciphertext, aad)
    return json.loads(gzip.decompress(compressed).decode("utf-8"))


def http_json(url: str, method: str = "GET", token: Optional[str] = None, data: Optional[dict] = None) -> dict:
    headers = {"User-Agent": f"continuum-vault-cli/{VERSION}", "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = None
    if data is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"HTTP {e.code} {url}: {err_body}")


def save_secure_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")
    os.chmod(path, 0o600)


def load_config(path: Path) -> dict:
    if not path.exists():
        raise FileNotFoundError(f"Config not found at {path}. Run 'init' first.")
    return json.loads(path.read_text(encoding="utf-8"))


def extract_cursor_chats_readonly(db_path: Path) -> Optional[bytes]:
    """Safely copies Cursor state.vscdb (+WAL sidecars if present) to a temp file and extracts AI chat records read-only."""
    if is_sensitive_path(db_path) or not db_path.is_file():
        return None
    with tempfile.TemporaryDirectory(prefix="continuum_vault_cursor_ro_") as td:
        tmp_dir = Path(td)
        tmp_db = tmp_dir / db_path.name
        try:
            shutil.copy2(db_path, tmp_db)
            for suf in ("-wal", "-shm"):
                side = Path(str(db_path) + suf)
                if side.is_file():
                    shutil.copy2(side, tmp_dir / side.name)
            quoted = urllib.parse.quote(str(tmp_db.resolve()), safe="/:")
            conn = None
            for uri in (f"file:{quoted}?mode=ro", f"file:{quoted}?mode=ro&immutable=1"):
                try:
                    conn = sqlite3.connect(uri, uri=True, timeout=3.0)
                    conn.execute("PRAGMA query_only = ON;")
                    conn.execute("SELECT name FROM sqlite_master LIMIT 1;").fetchall()
                    break
                except sqlite3.Error:
                    if conn is not None:
                        conn.close()
                        conn = None
            if conn is None:
                return None
            cur = conn.cursor()
            rows = []
            for table in ("ItemTable", "cursorDiskKV"):
                try:
                    cur.execute(
                        f"SELECT key, value FROM {table} "
                        "WHERE key LIKE '%aichat%' OR key LIKE '%composer%' OR key LIKE '%chatdata%' OR key LIKE 'bubbleId:%'"
                    )
                    for k, v in cur.fetchall():
                        val = v.decode("utf-8", errors="replace") if isinstance(v, bytes) else v
                        rows.append({"table": table, "key": k, "value": val})
                except sqlite3.OperationalError:
                    continue
            conn.close()
            if not rows:
                return None
            return json.dumps({"source": str(db_path.parent.name), "records": rows}, ensure_ascii=False).encode("utf-8")
        except Exception:
            return None


def extract_zip_archives(zip_paths: List[str]) -> List[Tuple[str, str, bytes, int]]:
    """
    Safely extracts text/JSON/Markdown chat files from ChatGPT, Claude, or Gemini Takeout ZIP exports.
    Guards strictly against zip-slip, symlinks, sensitive filenames, and zip-bomb payloads.
    Returns list of (harness_name, logical_rel_path, raw_bytes, mtime).
    """
    items: List[Tuple[str, str, bytes, int]] = []
    for raw_zp in zip_paths:
        if is_sensitive_path(Path(raw_zp)):
            raise PermissionError(f"Refusing to read sensitive path: {raw_zp}")
        zp = Path(raw_zp).expanduser().resolve()
        if not zp.is_file():
            raise FileNotFoundError(f"ZIP archive not found: {zp}")
        total_read = 0
        with zipfile.ZipFile(zp, "r") as zf:
            infolist = zf.infolist()
            if len(infolist) > MAX_ZIP_ENTRIES:
                raise RuntimeError(f"ZIP archive {zp.name} exceeds {MAX_ZIP_ENTRIES} entry safety cap.")
            names_lower = [i.filename.lower() for i in infolist if not i.is_dir()]
            if any("takeout" in n or "gemini" in n for n in names_lower):
                harness = "gemini-export"
            elif any("projects.json" in n or "users.json" in n for n in names_lower) and any("conversations.json" in n for n in names_lower):
                harness = "claude-export"
            elif any("conversations.json" in n for n in names_lower):
                harness = "chatgpt-export"
            else:
                harness = "zip-export"

            for info in infolist:
                if info.is_dir():
                    continue
                mode = (info.external_attr >> 16) & 0o170000
                if mode == stat.S_IFLNK:
                    continue
                fn = info.filename
                if not fn or "\x00" in fn or fn.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", fn):
                    continue
                parts = tuple(p for p in re.split(r"[/\\]+", fn) if p)
                if not parts or any(p in (".", "..") for p in parts):
                    continue
                if _is_sensitive_parts(parts, parts[-1]):
                    continue
                norm_name = "/".join(parts)
                suffix = Path(norm_name).suffix.lower()
                if suffix not in (".json", ".jsonl", ".md", ".txt", ".html"):
                    continue
                if info.file_size > MAX_ZIP_ENTRY_BYTES:
                    print(f"[SKIP] Entry exceeds 50MB guard: {norm_name}", file=sys.stderr)
                    continue
                chunks: List[bytes] = []
                entry_len = 0
                exceeded = False
                with zf.open(info, "r") as member:
                    while True:
                        buf = member.read(ZIP_READ_CHUNK)
                        if not buf:
                            break
                        entry_len += len(buf)
                        if entry_len > MAX_ZIP_ENTRY_BYTES:
                            print(f"[SKIP] Decompressed entry exceeds 50MB guard: {norm_name}", file=sys.stderr)
                            exceeded = True
                            break
                        if total_read + entry_len > MAX_ZIP_TOTAL_BYTES:
                            raise RuntimeError(f"ZIP archive {zp.name} exceeds 150MB total decompressed safety cap.")
                        chunks.append(buf)
                if exceeded:
                    continue
                raw = b"".join(chunks)
                total_read += len(raw)
                mtime = int(time.mktime(info.date_time + (0, 0, -1))) if info.date_time[0] >= 1980 else int(time.time())
                rel_logical = f"{zp.stem}/{norm_name}"
                items.append((harness, rel_logical, raw, mtime))
    return items


def discover_sources(
    custom_paths: List[str],
    harnesses: List[str],
    import_zips: List[str],
) -> List[Tuple[str, str, bytes, int]]:
    """Returns list of (harness_name, logical_relative_path, raw_bytes, mtime), excluding sensitive paths."""
    found: List[Tuple[str, str, bytes, int]] = []
    home = Path.home()

    if import_zips:
        found.extend(extract_zip_archives(import_zips))

    if custom_paths:
        for raw_p in custom_paths:
            p = Path(raw_p).expanduser()
            if is_sensitive_path(p):
                continue
            p_res = p.resolve()
            if p_res.is_file():
                found.append(("custom", p_res.name, p_res.read_bytes(), int(p_res.stat().st_mtime)))
            elif p_res.is_dir():
                for f in sorted(p_res.rglob("*")):
                    if is_sensitive_path(f):
                        continue
                    if f.is_file() and f.suffix.lower() in (".jsonl", ".json", ".md", ".txt") and not f.name.startswith("."):
                        found.append(("custom", str(f.relative_to(p_res)), f.read_bytes(), int(f.stat().st_mtime)))

    if custom_paths or import_zips:
        return found

    enabled = set(harnesses) if harnesses else {"claude-code", "codex", "openclaw", "antigravity", "cursor"}

    if "claude-code" in enabled:
        base = home / ".claude" / "projects"
        if base.exists():
            for f in sorted(base.rglob("*.jsonl")):
                if not is_sensitive_path(f):
                    found.append(("claude-code", str(f.relative_to(base)), f.read_bytes(), int(f.stat().st_mtime)))

    if "codex" in enabled:
        base = home / ".codex" / "sessions"
        if base.exists():
            for f in sorted(base.rglob("*.jsonl")):
                if not is_sensitive_path(f):
                    found.append(("codex", str(f.relative_to(base)), f.read_bytes(), int(f.stat().st_mtime)))

    if "openclaw" in enabled:
        base = home / ".openclaw" / "workspace"
        if base.exists():
            for ext in ("*.jsonl", "*.md"):
                for f in sorted(base.rglob(ext)):
                    if not is_sensitive_path(f):
                        found.append(("openclaw", str(f.relative_to(base)), f.read_bytes(), int(f.stat().st_mtime)))

    if "antigravity" in enabled:
        base = home / ".gemini" / "antigravity" / "brain"
        if base.exists():
            for f in sorted(base.glob("*/.system_generated/logs/transcript.jsonl")):
                if not is_sensitive_path(f):
                    found.append(("antigravity", str(f.relative_to(base)), f.read_bytes(), int(f.stat().st_mtime)))

    if "cursor" in enabled:
        cursor_roots = [
            home / "Library" / "Application Support" / "Cursor" / "User" / "workspaceStorage",
            home / ".config" / "Cursor" / "User" / "workspaceStorage",
        ]
        for croot in cursor_roots:
            if croot.exists():
                for db in sorted(croot.glob("*/state.vscdb")):
                    extracted = extract_cursor_chats_readonly(db)
                    if extracted:
                        found.append(("cursor", f"{db.parent.name}/chats.json", extracted, int(db.stat().st_mtime)))

    return found


def cmd_init(args: argparse.Namespace) -> None:
    cfg_path = Path(args.config).expanduser()
    if cfg_path.exists() and not args.force:
        print(f"Config already exists at {cfg_path}. Pass --force to overwrite.", file=sys.stderr)
        sys.exit(1)

    master_key = decode_master_key(args.master_key) if args.master_key else os.urandom(32)
    master_key_str = encode_master_key(master_key)

    if args.local_only:
        vault_id = "cv_local_" + os.urandom(8).hex()
        api_token = ""
        endpoint = ""
    elif args.vault_id and args.api_token:
        vault_id = args.vault_id
        api_token = args.api_token
        endpoint = args.endpoint.rstrip("/")
    else:
        endpoint = args.endpoint.rstrip("/")
        resp = http_json(f"{endpoint}/v1/vaults", method="POST")
        vault_id = resp["vault_id"]
        api_token = resp["api_token"]

    cfg = {
        "vault_id": vault_id,
        "endpoint": endpoint,
        "api_token": api_token,
        "master_key": master_key_str,
        "cipher": args.cipher,
        "created_at": int(time.time()),
    }
    save_secure_json(cfg_path, cfg)

    print(f"=== CONTINUUM CRYO VAULT v{VERSION} INITIALIZED (CLIENT-SIDE ENCRYPTED) ===")
    print(f"  Config saved (0600): {cfg_path}")
    print(f"  Vault ID:            {vault_id}")
    print(f"  Endpoint:            {endpoint or '(local-only BYO storage)'}")
    print(f"  Cipher Suite:        {CIPHERS[args.cipher][0]}")
    print("\n[CRITICAL] Back up your Master Recovery Key offline (password manager / paper):")
    print(f"  MASTER_KEY = {master_key_str}")
    if api_token:
        print(f"  API_TOKEN  = {api_token}")
    print("  The server NEVER receives MASTER_KEY. If you lose it, nobody can decrypt your vault.")


def freeze_once(
    cfg: dict,
    state_path: Path,
    sources: List[Tuple[str, str, bytes, int]],
    local_out: Optional[Path],
) -> Tuple[int, int]:
    master_key = decode_master_key(cfg["master_key"])
    vault_id = cfg["vault_id"]
    cipher_name = cfg.get("cipher", "aes")
    endpoint = cfg.get("endpoint", "")
    api_token = cfg.get("api_token", "")

    state: Dict[str, str] = {}
    if state_path.exists():
        state = json.loads(state_path.read_text(encoding="utf-8"))

    uploaded_chunks = 0
    skipped_files = 0

    for harness, rel_path, raw_bytes, mtime in sources:
        file_sha = hashlib.sha256(raw_bytes).hexdigest()
        state_key = f"{harness}|{rel_path}"
        if state.get(state_key) == file_sha:
            skipped_files += 1
            continue

        total_parts = max(1, (len(raw_bytes) + RAW_PART_LIMIT - 1) // RAW_PART_LIMIT)

        for part_idx in range(total_parts):
            slice_bytes = raw_bytes[part_idx * RAW_PART_LIMIT : (part_idx + 1) * RAW_PART_LIMIT]
            chunk_id = make_opaque_chunk_id(master_key, harness, rel_path, part_idx)
            envelope = {
                "schema": "continuum-cryo-envelope/v1",
                "harness": harness,
                "rel_path": rel_path,
                "part_index": part_idx,
                "total_parts": total_parts,
                "file_sha256": file_sha,
                "file_mtime": mtime,
                "frozen_at": int(time.time()),
                "content_b64": b64e(slice_bytes),
            }
            payload = encrypt_envelope(master_key, vault_id, chunk_id, envelope, cipher_name=cipher_name)

            if local_out is not None:
                local_out.mkdir(parents=True, exist_ok=True)
                (local_out / f"{chunk_id}.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
            else:
                if not endpoint or not api_token:
                    raise RuntimeError("No remote endpoint configured. Use --local-out or init with remote vault.")
                http_json(f"{endpoint}/v1/chunks", method="POST", token=api_token, data=payload)

            uploaded_chunks += 1

        state[state_key] = file_sha

    save_secure_json(state_path, state)
    return uploaded_chunks, skipped_files


def cmd_freeze(args: argparse.Namespace) -> None:
    cfg = load_config(Path(args.config).expanduser())
    state_path = Path(args.state).expanduser()
    local_out = Path(args.local_out).expanduser() if args.local_out else None

    while True:
        sources = discover_sources(args.path or [], args.harness or [], args.import_zip or [])
        uploaded, skipped = freeze_once(cfg, state_path, sources, local_out)
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        print(f"[{ts}] Freeze complete: scanned={len(sources)} files, encrypted_chunks_synced={uploaded}, unchanged={skipped}")
        if not args.watch:
            break
        time.sleep(max(5, args.interval))


def cmd_thaw(args: argparse.Namespace) -> None:
    cfg = load_config(Path(args.config).expanduser())
    master_key = decode_master_key(args.master_key or cfg["master_key"])
    vault_id = cfg["vault_id"]
    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    records: List[dict] = []
    if args.local_in:
        src_dir = Path(args.local_in).expanduser()
        for f in sorted(src_dir.glob("chk_*.json")):
            records.append(json.loads(f.read_text(encoding="utf-8")))
    else:
        endpoint = cfg["endpoint"]
        api_token = cfg["api_token"]
        seen_ids = set()
        offset = 0
        page_limit = 500
        while True:
            listing = http_json(
                f"{endpoint}/v1/chunks?limit={page_limit}&offset={offset}",
                method="GET",
                token=api_token,
            )
            batch = listing.get("chunks", [])
            if not batch:
                break
            for item in batch:
                cid = item["chunk_id"]
                if cid in seen_ids:
                    continue
                seen_ids.add(cid)
                safe_cid = urllib.parse.quote(cid, safe="")
                rec = http_json(f"{endpoint}/v1/chunks/{safe_cid}", method="GET", token=api_token)
                records.append(rec)
            if not listing.get("has_more"):
                break
            next_offset = listing.get("next_offset")
            offset = next_offset if isinstance(next_offset, int) and next_offset > offset else offset + len(batch)

    grouped: Dict[Tuple[str, str], Dict[int, dict]] = {}
    for rec in records:
        env = decrypt_envelope(master_key, vault_id, rec)
        key = (env["harness"], env["rel_path"])
        grouped.setdefault(key, {})[env["part_index"]] = env

    restored_files = 0
    for (harness, rel_path), parts_map in sorted(grouped.items()):
        sample = next(iter(parts_map.values()))
        total_parts = sample["total_parts"]
        if len(parts_map) != total_parts:
            print(f"[WARN] Incomplete parts for {harness}/{rel_path}: {len(parts_map)}/{total_parts}", file=sys.stderr)
            continue
        raw = b"".join(b64d(parts_map[i]["content_b64"]) for i in range(total_parts))
        actual_sha = hashlib.sha256(raw).hexdigest()
        if actual_sha != sample["file_sha256"]:
            raise RuntimeError(f"SHA-256 mismatch on {harness}/{rel_path}!")

        # Strict path traversal guard
        safe_rel = Path(rel_path)
        if safe_rel.is_absolute() or ".." in safe_rel.parts:
            safe_rel = Path(safe_rel.name)
        dest = (out_dir / harness / safe_rel).resolve()
        if not str(dest).startswith(str(out_dir) + os.sep) and dest != out_dir:
            raise RuntimeError(f"Blocked unsafe restore path: {dest}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(raw)
        restored_files += 1

    print(f"Thaw complete: decrypted & verified {len(records)} chunks -> {restored_files} lossless files in {out_dir}")


def cmd_self_test(_args: argparse.Namespace) -> None:
    """Offline 2-second cryptographic self-test proving client-side encryption, AAD tamper rejection, and lossless thaw."""
    print(f"=== CONTINUUM CRYO VAULT v{VERSION} — OFFLINE CLIENT-SIDE ENCRYPTION SELF-TEST ===")
    sentinel = "CONTINUUM_SENTINEL_RAW_THOUGHT_2026_MUST_NEVER_LEAK"
    sample = (json.dumps({"role": "user", "text": sentinel}) + "\n").encode("utf-8")
    orig_sha = hashlib.sha256(sample).hexdigest()

    for cname in ("aes", "chacha20"):
        mk = os.urandom(32)
        wrong_mk = os.urandom(32)
        vid = "cv_selftest_" + os.urandom(6).hex()
        cid = make_opaque_chunk_id(mk, "claude-code", "secret_project/chat.jsonl", 0)
        env = {
            "schema": "continuum-cryo-envelope/v1",
            "harness": "claude-code",
            "rel_path": "secret_project/chat.jsonl",
            "part_index": 0,
            "total_parts": 1,
            "file_sha256": orig_sha,
            "file_mtime": int(time.time()),
            "frozen_at": int(time.time()),
            "content_b64": b64e(sample),
        }
        enc = encrypt_envelope(mk, vid, cid, env, cipher_name=cname)
        wire = json.dumps(enc)
        assert sentinel not in wire, "Plaintext leaked into ciphertext!"
        assert "secret_project" not in wire, "Filename leaked into metadata!"
        assert "claude-code" not in wire, "Harness name leaked into metadata!"

        # Wrong key must fail
        failed_wrong_key = False
        try:
            decrypt_envelope(wrong_mk, vid, enc)
        except Exception:
            failed_wrong_key = True
        assert failed_wrong_key, "Wrong key did not fail!"

        # Cross-vault AAD swap must fail
        failed_aad_swap = False
        try:
            decrypt_envelope(mk, "cv_other_vault", enc)
        except Exception:
            failed_aad_swap = True
        assert failed_aad_swap, "Cross-vault AAD swap did not fail!"

        # Valid key must restore byte-for-byte
        dec = decrypt_envelope(mk, vid, enc)
        restored = b64d(dec["content_b64"])
        assert hashlib.sha256(restored).hexdigest() == orig_sha, "Lossless SHA-256 mismatch!"
        print(f"  [PASS] {CIPHERS[cname][0]}: 0 plaintext/metadata leak | wrong-key rejected | AAD swap rejected | lossless SHA-256 verified")

    # Test hardened ZIP archive importer
    with tempfile.TemporaryDirectory() as td:
        zp = Path(td) / "chatgpt_export.zip"
        with zipfile.ZipFile(zp, "w") as zf:
            zf.writestr("conversations.json", json.dumps([{"title": "test", "msg": sentinel}]))
            zf.writestr("../../evil.txt", "should_be_ignored")
            zf.writestr(".ssh/id_rsa", "should_be_ignored")
        extracted = extract_zip_archives([str(zp)])
        assert len(extracted) == 1 and extracted[0][0] == "chatgpt-export"
        print("  [PASS] ZIP importer: ChatGPT/Claude/Gemini archive detected | zip-slip & sensitive entries blocked")

    print("ALL CLIENT-SIDE ENCRYPTION SELF-TESTS PASSED.")


def cmd_stats(args: argparse.Namespace) -> None:
    cfg = load_config(Path(args.config).expanduser())
    if not cfg.get("endpoint") or not cfg.get("api_token"):
        state_path = Path(args.state).expanduser()
        tracked = len(json.loads(state_path.read_text(encoding="utf-8"))) if state_path.exists() else 0
        print(
            json.dumps(
                {
                    "ok": True,
                    "mode": "local-only",
                    "vault_id": cfg.get("vault_id", ""),
                    "cipher": cfg.get("cipher", "aes"),
                    "tracked_files": tracked,
                },
                indent=2,
            )
        )
        return
    resp = http_json(f"{cfg['endpoint']}/v1/stats", method="GET", token=cfg["api_token"])
    print(json.dumps(resp, indent=2))


def cmd_nuke(args: argparse.Namespace) -> None:
    if not args.yes:
        print("Refusing to nuke without --yes flag.", file=sys.stderr)
        sys.exit(1)
    cfg = load_config(Path(args.config).expanduser())
    resp = http_json(f"{cfg['endpoint']}/v1/vault", method="DELETE", token=cfg["api_token"])
    print(json.dumps(resp, indent=2))


def main() -> None:
    p = argparse.ArgumentParser(
        description=f"Continuum Cryo Vault v{VERSION} — Optional Client-Side Encrypted Lossless AI Chat Backup"
    )
    p.add_argument("--config", default=str(DEFAULT_CONFIG), help="Path to local vault config (0600)")
    p.add_argument("--state", default=str(DEFAULT_STATE), help="Path to local incremental sync state")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="Generate offline 256-bit Master Key & provision client-side encrypted vault")
    p_init.add_argument("--endpoint", default=DEFAULT_ENDPOINT)
    p_init.add_argument("--cipher", choices=["aes", "chacha20"], default="aes")
    p_init.add_argument("--master-key", help="Reuse an existing cvk_... master key (e.g. on a second device)")
    p_init.add_argument("--vault-id", help="Attach to an existing vault_id (with --api-token & --master-key)")
    p_init.add_argument("--api-token", help="Existing api_token for multi-device attach")
    p_init.add_argument("--local-only", action="store_true", help="Offline BYO-storage mode (no remote server)")
    p_init.add_argument("--force", action="store_true")
    p_init.set_defaults(func=cmd_init)

    p_freeze = sub.add_parser("freeze", help="Encrypt client-side & incrementally back up lossless AI chat logs")
    p_freeze.add_argument("--path", action="append", help="Explicit file or directory to freeze (repeatable)")
    p_freeze.add_argument("--import-zip", action="append", help="Official ChatGPT / Claude / Gemini Takeout export .zip (repeatable)")
    p_freeze.add_argument("--harness", action="append", choices=["claude-code", "codex", "openclaw", "antigravity", "cursor"])
    p_freeze.add_argument("--local-out", help="Write ciphertext chunks to a local directory instead of remote server")
    p_freeze.add_argument("--watch", action="store_true", help="Continuously watch & sync changes")
    p_freeze.add_argument("--interval", type=int, default=30, help="Watch poll interval in seconds")
    p_freeze.set_defaults(func=cmd_freeze)

    p_thaw = sub.add_parser("thaw", help="Download, decrypt locally, and restore lossless AI chat logs")
    p_thaw.add_argument("--out", required=True, help="Target directory for restored lossless files")
    p_thaw.add_argument("--local-in", help="Decrypt from a local ciphertext directory instead of remote server")
    p_thaw.add_argument("--master-key", help="Optional override master key")
    p_thaw.set_defaults(func=cmd_thaw)

    p_self = sub.add_parser("self-test", help="Run 2-second offline client-side encryption & zip-slip self-test")
    p_self.set_defaults(func=cmd_self_test)

    p_stats = sub.add_parser("stats", aliases=["status"], help="Show remote or local-only encrypted vault status")
    p_stats.set_defaults(func=cmd_stats)

    p_nuke = sub.add_parser("nuke", help="Permanently delete all ciphertext for this vault from remote server")
    p_nuke.add_argument("--yes", action="store_true", required=True)
    p_nuke.set_defaults(func=cmd_nuke)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
