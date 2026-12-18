-- Continuum Cryo Vault D1 Schema (Client-Side Encrypted, Metadata-Minimal)
CREATE TABLE IF NOT EXISTS vaults (
    vault_id TEXT PRIMARY KEY,
    token_hash TEXT UNIQUE NOT NULL,
    bytes_used INTEGER NOT NULL DEFAULT 0,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS chunks (
    vault_id TEXT NOT NULL,
    chunk_id TEXT NOT NULL,
    cipher_version TEXT NOT NULL,
    nonce_b64 TEXT NOT NULL,
    ciphertext_b64 TEXT NOT NULL,
    sha256_cipher TEXT NOT NULL,
    byte_size INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (vault_id, chunk_id)
);

CREATE INDEX IF NOT EXISTS idx_chunks_vault_time ON chunks(vault_id, created_at);

CREATE TABLE IF NOT EXISTS rate_limits (
    rate_key TEXT PRIMARY KEY,
    count INTEGER NOT NULL DEFAULT 0,
    updated_at INTEGER NOT NULL
);
