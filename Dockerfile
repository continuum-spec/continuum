# Minimal zero-dependency container for Continuum v0.3 read-only Stdio MCP server.
# Pure Python standard library (sqlite3 FTS5): 0 third-party pip packages, 0 LLM calls,
# non-root user, strictly read-only SQLite access (?mode=ro + PRAGMA query_only = ON).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    CONTINUUM_DB=/data/index.db

WORKDIR /app

# Unprivileged non-root user + read-only mount point for optional host index.db
RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin continuum \
    && mkdir -p /data \
    && chmod 0555 /data

# Copy strictly the zero-dependency core package (excludes optional runtime/ scripts)
COPY continuum/ /app/continuum/

USER continuum

ENTRYPOINT ["python3", "-u", "-m", "continuum", "mcp"]
