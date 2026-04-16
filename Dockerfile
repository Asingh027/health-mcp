FROM python:3.11-slim

# curl for healthcheck
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

# uv for fast, reproducible installs
RUN pip install --no-cache-dir uv

WORKDIR /app

# Copy lockfile and project metadata first for layer caching
COPY pyproject.toml uv.lock ./
COPY src/ ./src/
COPY README.md ./
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh

# Install all dependencies exactly as locked
RUN uv sync --frozen

EXPOSE 8001

# Overridden by docker-compose env if needed
ENV MCP_HOST=0.0.0.0
ENV MCP_PORT=8001
# DELETE mode avoids mmap(.db-shm) which fails on Docker Desktop Windows
# volume mounts (WSL2/DrvFS).  WAL is the default for local uv dev.
ENV SQLITE_JOURNAL_MODE=DELETE

ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["uv", "run", "health-mcp", "--transport", "sse"]
