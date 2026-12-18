"""Security boundaries, path canonicalization, sensitive-file exclusions, ZIP guards, and query validation.

Zero external dependencies (Python standard library only).
"""

from __future__ import annotations

import os
import re
import stat
import zipfile
from pathlib import Path
from typing import List, Optional, Tuple

MAX_ZIP_ENTRY_BYTES = 50 * 1024 * 1024     # 50 MB decompressed cap per entry
MAX_ZIP_TOTAL_BYTES = 150 * 1024 * 1024    # 150 MB decompressed cap per ZIP archive
MAX_ZIP_ENTRIES = 5000                     # Max file entries per ZIP archive
MAX_ZIP_READ_CHUNK = 64 * 1024             # 64 KB streaming chunk size
MAX_SINGLE_FILE_BYTES = 50 * 1024 * 1024   # 50 MB cap for regular text/JSONL logs
MAX_SEARCH_QUERY_CHARS = 1000              # Cap query length to avoid pathological SQL/FTS trees
MAX_FTS_TERMS = 32                         # Max deduplicated terms in FTS5 MATCH query
MAX_FALLBACK_TERMS = 16                    # Max deduplicated terms in substring fallback query

ALLOWED_TEXT_EXTENSIONS = {".json", ".jsonl", ".md", ".txt", ".html"}

# Strict opaque session ID validation: prevents path traversal or arbitrary disk reads via get_session.
SESSION_ID_RE = re.compile(r"^ses_[a-f0-9]{16,40}$")

# Sensitive directory names blocked anywhere in a path (both lexical and symlink-resolved).
SENSITIVE_DIR_NAMES = {
    ".ssh",
    ".aws",
    ".gnupg",
    ".git",
    "__pycache__",
    "node_modules",
}

# Multi-segment directory patterns blocked anywhere in a path.
SENSITIVE_SEGMENT_SEQUENCES = (
    (".config", "continuum", "secrets"),
    (".config", "continuum-vault"),
)

# Exact sensitive filenames (lowercased).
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
    ".dockerconfigjson",
    "kubeconfig",
}

# Sensitive file extensions (lowercased).
SENSITIVE_FILE_SUFFIXES = (
    ".pem",
    ".key",
    ".p12",
    ".pfx",
    ".jks",
    ".kdbx",
    ".gpg",
    ".asc",
    ".ovpn",
    ".der",
    ".crt",
    ".keystore",
)

# Sensitive filename prefixes (lowercased).
SENSITIVE_FILE_PREFIXES = (
    ".env.",
)


def _has_sensitive_segments(parts: Tuple[str, ...]) -> Optional[str]:
    lowered = tuple(p.lower() for p in parts)
    for part in lowered:
        if part in SENSITIVE_DIR_NAMES:
            return f"sensitive directory segment '{part}'"
    for seq in SENSITIVE_SEGMENT_SEQUENCES:
        seq_len = len(seq)
        for i in range(0, len(lowered) - seq_len + 1):
            if lowered[i : i + seq_len] == seq:
                return f"sensitive directory path '{'/'.join(seq)}'"
    return None


def _is_sensitive_filename(filename: str) -> Optional[str]:
    name = filename.lower()
    if not name:
        return None
    if name in SENSITIVE_FILE_EXACT:
        return f"sensitive filename '{filename}'"
    for pref in SENSITIVE_FILE_PREFIXES:
        if name.startswith(pref):
            return f"sensitive env file '{filename}'"
    for suf in SENSITIVE_FILE_SUFFIXES:
        if name.endswith(suf):
            return f"sensitive key/certificate extension '{suf}'"
    if "credentials" in name and name.endswith(".json"):
        return f"sensitive credentials file '{filename}'"
    return None


def _is_under(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def safe_home() -> Path:
    """Return user home directory, falling back to /tmp in minimal containers without HOME or passwd entry."""
    try:
        return Path.home()
    except RuntimeError:
        return Path("/tmp")


def get_sensitive_roots(home: Optional[Path] = None) -> List[Path]:
    h = (home or safe_home()).expanduser()
    candidates = [
        h / ".ssh",
        h / ".aws",
        h / ".gnupg",
        h / ".config" / "continuum" / "secrets",
        h / ".config" / "continuum-vault",
    ]
    roots: List[Path] = []
    for c in candidates:
        roots.append(Path(os.path.abspath(str(c))))
        try:
            resolved = Path(os.path.realpath(str(c)))
            if resolved not in roots:
                roots.append(resolved)
        except OSError:
            pass
    return roots


def is_sensitive_path(path: Path, home: Optional[Path] = None) -> Tuple[bool, str]:
    """Check BOTH lexical normalized path and symlink-resolved canonical path against secret exclusions."""
    raw_str = str(path)
    if "\x00" in raw_str:
        return True, "null byte in path"

    expanded = os.path.expanduser(raw_str)
    lexical = Path(os.path.abspath(expanded))
    try:
        canonical = Path(os.path.realpath(expanded))
    except OSError as exc:
        return True, f"cannot canonicalize path: {exc}"

    sensitive_roots = get_sensitive_roots(home=home)
    for candidate in (lexical, canonical):
        for root in sensitive_roots:
            if _is_under(candidate, root):
                return True, f"inside excluded sensitive root '{root.name}'"
        seg_reason = _has_sensitive_segments(candidate.parts)
        if seg_reason:
            return True, seg_reason
        fn_reason = _is_sensitive_filename(candidate.name)
        if fn_reason:
            return True, fn_reason

    return False, ""


def is_path_within_base(path: Path, base_dir: Path) -> bool:
    """Verify symlink-resolved path stays strictly within symlink-resolved base_dir."""
    try:
        real_base = Path(os.path.realpath(str(base_dir.expanduser())))
        real_target = Path(os.path.realpath(str(path.expanduser())))
        real_target.relative_to(real_base)
        return True
    except (ValueError, OSError):
        return False


def normalize_zip_logical_path(filename: str) -> Tuple[Optional[str], str]:
    """Validate and normalize a ZIP entry path against Zip-Slip and sensitive-file leaks."""
    if not filename or "\x00" in filename:
        return None, "empty or null-byte zip entry"

    # Reject Windows drive letters or absolute paths on any OS
    if filename.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", filename):
        return None, f"absolute path in zip entry '{filename}'"

    # Split on both POSIX and Windows separators to catch mixed traversal payloads
    raw_parts = [p for p in re.split(r"[/\\]+", filename) if p != ""]
    if not raw_parts:
        return None, "empty path segments"

    for part in raw_parts:
        if part in (".", ".."):
            return None, f"path traversal component '{part}' in zip entry '{filename}'"

    seg_reason = _has_sensitive_segments(tuple(raw_parts))
    if seg_reason:
        return None, f"zip entry blocked ({seg_reason})"

    fn_reason = _is_sensitive_filename(raw_parts[-1])
    if fn_reason:
        return None, f"zip entry blocked ({fn_reason})"

    return "/".join(raw_parts), ""


def validate_zip_member(info: zipfile.ZipInfo) -> Tuple[Optional[str], str]:
    """Validate a ZipInfo member (rejects directories, symlinks, Zip-Slip, secrets, bad extensions, size caps)."""
    if info.is_dir():
        return None, "directory"

    # Reject POSIX symlinks stored in ZIP external attributes
    mode = (info.external_attr >> 16) & 0o170000
    if mode == stat.S_IFLNK:
        return None, f"symlink entry blocked '{info.filename}'"

    norm_path, err = normalize_zip_logical_path(info.filename)
    if norm_path is None:
        return None, err

    suffix = Path(norm_path).suffix.lower()
    if suffix not in ALLOWED_TEXT_EXTENSIONS:
        return None, f"unsupported extension '{suffix}'"

    if info.file_size > MAX_ZIP_ENTRY_BYTES:
        return None, f"declared size {info.file_size} exceeds {MAX_ZIP_ENTRY_BYTES}B cap"

    return norm_path, ""


def read_zip_member_bounded(
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    remaining_total_bytes: int,
    max_entry_bytes: int = MAX_ZIP_ENTRY_BYTES,
) -> bytes:
    """Stream-read a ZIP entry with strict per-entry and archive-wide decompressed byte caps (Zip-Bomb guard)."""
    chunks: List[bytes] = []
    total = 0
    with zf.open(info, "r") as member:
        while True:
            buf = member.read(MAX_ZIP_READ_CHUNK)
            if not buf:
                break
            total += len(buf)
            if total > max_entry_bytes:
                raise ValueError(
                    f"ZIP entry '{info.filename}' exceeded {max_entry_bytes}B decompressed safety cap (zip-bomb guard)."
                )
            if total > remaining_total_bytes:
                raise ValueError(
                    f"ZIP archive exceeded total decompressed safety cap ({MAX_ZIP_TOTAL_BYTES}B)."
                )
            chunks.append(buf)
    return b"".join(chunks)


def validate_session_id(session_id: str) -> str:
    """Strictly validate an opaque session_id; rejects file paths, traversal, or SQL metacharacters."""
    if not isinstance(session_id, str):
        raise ValueError("session_id must be a string.")
    sid = session_id.strip()
    if not SESSION_ID_RE.match(sid):
        raise ValueError(
            "Invalid session_id format. Expected opaque ID matching 'ses_<16..40 lowercase hex chars>'."
        )
    return sid


def sanitize_fts_query(raw_query: str) -> str:
    """Convert arbitrary user text into a safe, injection-proof SQLite FTS5 MATCH expression.

    Preserves quoted phrases and individual terms while wrapping every token in escaped double quotes
    so FTS5 operators (AND/OR/NOT/NEAR/col:/-/^/*) can never trigger syntax errors or column injection.
    """
    if not isinstance(raw_query, str):
        return ""
    cleaned = raw_query.replace("\x00", " ").strip()[:MAX_SEARCH_QUERY_CHARS]
    if not cleaned:
        return ""

    # Extract quoted phrases and non-whitespace tokens (deduplicated & bounded)
    parts: List[str] = []
    seen = set()
    for match in re.finditer(r'"([^"]+)"|(\S+)', cleaned):
        token = (match.group(1) or match.group(2) or "").strip()
        if not token:
            continue
        # Strip stray double-quotes inside unquoted tokens and escape any remaining quote
        token = token.replace('"', "").strip()
        if not token:
            continue
        # Skip tokens that contain zero word/alphanumeric characters (pure punctuation breaks FTS5 unicode61)
        if not any(ch.isalnum() for ch in token):
            continue
        key = token.lower()
        if key in seen:
            continue
        seen.add(key)
        parts.append('"' + token.replace('"', '""') + '"')
        if len(parts) >= MAX_FTS_TERMS:
            break

    return " ".join(parts)


def contains_cjk(text: str) -> bool:
    """Return True if text contains CJK Unified Ideographs, Hiragana, Katakana, or Hangul."""
    for ch in text:
        code = ord(ch)
        if (
            0x3040 <= code <= 0x30FF
            or 0x3400 <= code <= 0x4DBF
            or 0x4E00 <= code <= 0x9FFF
            or 0xAC00 <= code <= 0xD7AF
        ):
            return True
    return False
