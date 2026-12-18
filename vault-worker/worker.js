/**
 * Continuum Cryo Vault — Open-Source Client-Side Encrypted Sync Worker (Cloudflare Workers + D1)
 *
 * Security & Privacy Design (Hardened per AUDIT_CRYO_VAULT_001):
 * - Client-Side Encrypted: Server NEVER receives user encryption keys, plaintext transcripts,
 *   filenames, or session names. Only opaque AEAD ciphertext blobs and opaque chunk IDs.
 * - Auth: Bearer API token is hashed with SHA-256 before storage/lookup.
 * - Atomic Quota Enforcement: Conditional SQL UPDATE enforces 25 MB & 2000-chunk caps atomically.
 * - Anti-Spam Provisioning: Privacy-preserving daily IP hash rate limit (max 5 vaults/IP/day)
 *   + global free-tier vault cap + pre-parse Content-Length cap.
 * - Sovereignty: DELETE /v1/vault permanently erases all stored ciphertext for that vault.
 */

const MAX_CHUNK_BYTES = 512 * 1024;        // 512 KB compressed+encrypted per chunk
const MAX_BODY_BYTES = 768 * 1024;         // Pre-parse JSON body cap (base64 overhead + envelope)
const MAX_VAULT_BYTES = 25 * 1024 * 1024;  // 25 MB free-tier cap per vault
const MAX_CHUNKS_PER_VAULT = 2000;
const MAX_VAULTS_PER_IP_DAY = 5;
const MAX_GLOBAL_VAULTS = 20000;

const ALLOWED_CIPHERS = new Set([
  "v1:hkdf-sha256+aes-256-gcm",
  "v1:hkdf-sha256+chacha20-poly1305",
  "v1:argon2id+xchacha20-poly1305",
  "v1:scrypt+aes-256-gcm",
]);

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type, Authorization",
      "Cache-Control": "no-store",
    },
  });
}

function toHex(buf) {
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function sha256Hex(str) {
  const data = new TextEncoder().encode(str);
  const hash = await crypto.subtle.digest("SHA-256", data);
  return toHex(hash);
}

function randomHex(bytes = 32) {
  const arr = new Uint8Array(bytes);
  crypto.getRandomValues(arr);
  return toHex(arr);
}

async function authenticate(request, env) {
  const auth = request.headers.get("Authorization") || "";
  if (!auth.startsWith("Bearer ")) return null;
  const token = auth.slice(7).trim();
  if (token.length < 32 || token.length > 256) return null;
  const tokenHash = await sha256Hex(token);
  const row = await env.DB.prepare(
    "SELECT vault_id, bytes_used, chunk_count, created_at FROM vaults WHERE token_hash = ?"
  ).bind(tokenHash).first();
  return row || null;
}

export default {
  async fetch(request, env) {
    if (request.method === "OPTIONS") {
      return new Response(null, {
        status: 204,
        headers: {
          "Access-Control-Allow-Origin": "*",
          "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
          "Access-Control-Allow-Headers": "Content-Type, Authorization",
        },
      });
    }

    const url = new URL(request.url);
    const path = url.pathname;

    try {
      // Pre-parse Content-Length protection against Worker memory exhaustion
      const contentLength = parseInt(request.headers.get("Content-Length") || "0", 10);
      if (contentLength > MAX_BODY_BYTES) {
        return json({ ok: false, error: "payload_too_large", max_body_bytes: MAX_BODY_BYTES }, 413);
      }

      // 1. Health & Public Metadata
      if (request.method === "GET" && (path === "/" || path === "/health")) {
        return json({
          ok: true,
          service: "continuum-cryo-vault",
          version: "0.1.2",
          client_side_encrypted: true,
          cipher_suites: [...ALLOWED_CIPHERS],
          limits: {
            max_chunk_bytes: MAX_CHUNK_BYTES,
            max_vault_bytes: MAX_VAULT_BYTES,
            max_chunks_per_vault: MAX_CHUNKS_PER_VAULT,
            max_vaults_per_ip_day: MAX_VAULTS_PER_IP_DAY,
          },
          docs: "https://github.com/continuum-spec/continuum",
        });
      }

      // 2. Provision a new anonymous client-side encrypted vault (with privacy-preserving daily IP rate limit)
      if (request.method === "POST" && path === "/v1/vaults") {
        const ip = request.headers.get("CF-Connecting-IP") || "unknown";
        const dayKey = new Date().toISOString().slice(0, 10);
        const rateKey = await sha256Hex(`vault-init|${ip}|${dayKey}`);

        // Enforce per-IP daily vault creation limit atomically
        const existingRate = await env.DB.prepare(
          "SELECT count FROM rate_limits WHERE rate_key = ?"
        ).bind(rateKey).first();

        if (existingRate && existingRate.count >= MAX_VAULTS_PER_IP_DAY) {
          return json({ ok: false, error: "rate_limit_exceeded", limit_per_day: MAX_VAULTS_PER_IP_DAY }, 429);
        }

        const totalRow = await env.DB.prepare("SELECT COUNT(*) AS cnt FROM vaults").first();
        if (totalRow && totalRow.cnt >= MAX_GLOBAL_VAULTS) {
          return json({ ok: false, error: "free_tier_capacity_reached" }, 503);
        }

        const rateUpdate = await env.DB.prepare(
          `INSERT INTO rate_limits (rate_key, count, updated_at) VALUES (?, 1, ?)
           ON CONFLICT(rate_key) DO UPDATE SET count = count + 1, updated_at = excluded.updated_at
           WHERE rate_limits.count < ?`
        ).bind(rateKey, Math.floor(Date.now() / 1000), MAX_VAULTS_PER_IP_DAY).run();

        if (!rateUpdate.meta || rateUpdate.meta.changes < 1) {
          return json({ ok: false, error: "rate_limit_exceeded", limit_per_day: MAX_VAULTS_PER_IP_DAY }, 429);
        }

        const vaultId = "cv_" + randomHex(12);
        const apiToken = "cvt_" + randomHex(32);
        const tokenHash = await sha256Hex(apiToken);
        const now = Math.floor(Date.now() / 1000);

        await env.DB.prepare(
          "INSERT INTO vaults (vault_id, token_hash, bytes_used, chunk_count, created_at) VALUES (?, ?, 0, 0, ?)"
        ).bind(vaultId, tokenHash, now).run();

        return json({
          ok: true,
          vault_id: vaultId,
          api_token: apiToken,
          warning: "Store api_token securely. Server stores only its SHA-256 hash and cannot recover it. Never send your encryption master key to this server.",
        }, 201);
      }

      // All remaining /v1/* endpoints require Bearer authentication
      const vault = await authenticate(request, env);
      if (!vault) {
        return json({ ok: false, error: "unauthorized" }, 401);
      }

      // 3. Vault stats
      if (request.method === "GET" && path === "/v1/stats") {
        return json({
          ok: true,
          vault_id: vault.vault_id,
          chunk_count: vault.chunk_count,
          bytes_used: vault.bytes_used,
          bytes_limit: MAX_VAULT_BYTES,
          chunks_limit: MAX_CHUNKS_PER_VAULT,
          created_at: vault.created_at,
        });
      }

      // 4. Upload encrypted chunk (atomic quota enforcement + server-computed integrity hash)
      if (request.method === "POST" && path === "/v1/chunks") {
        const rawText = await request.text();
        if (rawText.length > MAX_BODY_BYTES) {
          return json({ ok: false, error: "payload_too_large", max_body_bytes: MAX_BODY_BYTES }, 413);
        }
        let body = null;
        try {
          body = JSON.parse(rawText);
        } catch {
          return json({ ok: false, error: "invalid_json" }, 400);
        }
        if (!body || typeof body !== "object") {
          return json({ ok: false, error: "invalid_json" }, 400);
        }

        const { chunk_id, cipher_version, nonce_b64, ciphertext_b64 } = body;

        if (typeof chunk_id !== "string" || !/^[a-zA-Z0-9._-]{8,128}$/.test(chunk_id)) {
          return json({ ok: false, error: "invalid_chunk_id" }, 400);
        }
        if (typeof cipher_version !== "string" || !ALLOWED_CIPHERS.has(cipher_version)) {
          return json({ ok: false, error: "unsupported_cipher_version" }, 400);
        }
        if (typeof nonce_b64 !== "string" || nonce_b64.length < 12 || nonce_b64.length > 64) {
          return json({ ok: false, error: "invalid_nonce" }, 400);
        }
        if (typeof ciphertext_b64 !== "string" || ciphertext_b64.length < 16) {
          return json({ ok: false, error: "invalid_ciphertext" }, 400);
        }

        const byteSize = Math.ceil((ciphertext_b64.length * 3) / 4);
        if (byteSize > MAX_CHUNK_BYTES) {
          return json({ ok: false, error: "chunk_too_large", max_bytes: MAX_CHUNK_BYTES }, 413);
        }

        const existing = await env.DB.prepare(
          "SELECT byte_size FROM chunks WHERE vault_id = ? AND chunk_id = ?"
        ).bind(vault.vault_id, chunk_id).first();

        const deltaBytes = existing ? (byteSize - existing.byte_size) : byteSize;
        const deltaChunks = existing ? 0 : 1;

        // Atomic conditional quota reservation in SQLite D1 (prevents parallel check-then-act bypass)
        const quotaRes = await env.DB.prepare(
          `UPDATE vaults
           SET bytes_used = bytes_used + ?, chunk_count = chunk_count + ?
           WHERE vault_id = ?
             AND bytes_used + ? <= ?
             AND chunk_count + ? <= ?`
        ).bind(
          deltaBytes, deltaChunks,
          vault.vault_id,
          deltaBytes, MAX_VAULT_BYTES,
          deltaChunks, MAX_CHUNKS_PER_VAULT
        ).run();

        if (!quotaRes.meta || quotaRes.meta.changes < 1) {
          return json({
            ok: false,
            error: "vault_quota_exceeded",
            bytes_limit: MAX_VAULT_BYTES,
            chunks_limit: MAX_CHUNKS_PER_VAULT,
          }, 413);
        }

        const now = Math.floor(Date.now() / 1000);
        // Always compute ciphertext hash server-side (never blindly trust client hash)
        const cipherHash = await sha256Hex(ciphertext_b64);

        try {
          await env.DB.prepare(
            `INSERT INTO chunks (vault_id, chunk_id, cipher_version, nonce_b64, ciphertext_b64, sha256_cipher, byte_size, created_at)
             VALUES (?, ?, ?, ?, ?, ?, ?, ?)
             ON CONFLICT(vault_id, chunk_id) DO UPDATE SET
               cipher_version = excluded.cipher_version,
               nonce_b64 = excluded.nonce_b64,
               ciphertext_b64 = excluded.ciphertext_b64,
               sha256_cipher = excluded.sha256_cipher,
               byte_size = excluded.byte_size,
               created_at = excluded.created_at`
          ).bind(vault.vault_id, chunk_id, cipher_version, nonce_b64, ciphertext_b64, cipherHash, byteSize, now).run();
        } catch (insertErr) {
          // Roll back quota reservation on unexpected insert error
          await env.DB.prepare(
            "UPDATE vaults SET bytes_used = MAX(0, bytes_used - ?), chunk_count = MAX(0, chunk_count - ?) WHERE vault_id = ?"
          ).bind(deltaBytes, deltaChunks, vault.vault_id).run();
          throw insertErr;
        }

        return json({
          ok: true,
          chunk_id,
          byte_size: byteSize,
          sha256_cipher: cipherHash,
          updated: Boolean(existing),
        }, existing ? 200 : 201);
      }

      // 5. List encrypted chunk metadata (supports incremental ?since=<unix_ts> & ?offset=<n> pagination)
      if (request.method === "GET" && path === "/v1/chunks") {
        const since = parseInt(url.searchParams.get("since") || "0", 10) || 0;
        const limit = Math.min(Math.max(parseInt(url.searchParams.get("limit") || "500", 10) || 500, 1), 1000);
        const offset = Math.max(parseInt(url.searchParams.get("offset") || "0", 10) || 0, 0);
        const rows = await env.DB.prepare(
          `SELECT chunk_id, cipher_version, sha256_cipher, byte_size, created_at
           FROM chunks WHERE vault_id = ? AND created_at >= ?
           ORDER BY created_at ASC, chunk_id ASC LIMIT ? OFFSET ?`
        ).bind(vault.vault_id, since, limit + 1, offset).all();

        const hasMore = rows.results.length > limit;
        const items = hasMore ? rows.results.slice(0, limit) : rows.results;

        return json({
          ok: true,
          vault_id: vault.vault_id,
          count: items.length,
          offset,
          has_more: hasMore,
          next_offset: hasMore ? offset + items.length : null,
          chunks: items,
        });
      }

      // 6. Download single encrypted chunk
      if (request.method === "GET" && path.startsWith("/v1/chunks/")) {
        const chunkId = decodeURIComponent(path.slice("/v1/chunks/".length));
        const row = await env.DB.prepare(
          `SELECT chunk_id, cipher_version, nonce_b64, ciphertext_b64, sha256_cipher, byte_size, created_at
           FROM chunks WHERE vault_id = ? AND chunk_id = ?`
        ).bind(vault.vault_id, chunkId).first();

        if (!row) {
          return json({ ok: false, error: "not_found" }, 404);
        }
        return json({ ok: true, ...row });
      }

      // 7. Permanent nuke (user sovereignty / right to erasure)
      if (request.method === "DELETE" && path === "/v1/vault") {
        await env.DB.batch([
          env.DB.prepare("DELETE FROM chunks WHERE vault_id = ?").bind(vault.vault_id),
          env.DB.prepare("DELETE FROM vaults WHERE vault_id = ?").bind(vault.vault_id),
        ]);
        return json({ ok: true, deleted: true, vault_id: vault.vault_id });
      }

      return json({ ok: false, error: "not_found" }, 404);
    } catch (err) {
      return json({ ok: false, error: "internal_error" }, 500);
    }
  },
};
