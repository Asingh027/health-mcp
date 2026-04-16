# hevy-mcp doesn't support SSE natively (removed in v1.18.0 — stdio only).
# mcp-proxy wraps the stdio process and exposes it as an SSE/HTTP server.
FROM node:20-slim

# Python + venv for mcp-proxy; wget for healthcheck
RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-venv wget \
    && rm -rf /var/lib/apt/lists/*

# Install mcp-proxy into an isolated venv
RUN python3 -m venv /opt/mcp-proxy-venv
RUN /opt/mcp-proxy-venv/bin/pip install --no-cache-dir mcp-proxy

# Pre-install hevy-mcp globally so runtime doesn't need internet access
RUN npm install -g hevy-mcp

ENV PATH="/opt/mcp-proxy-venv/bin:${PATH}"

EXPOSE 8002

# HEVY_API_KEY is passed in via docker-compose environment (never baked into image).
# --pass-environment forwards all container env vars (including HEVY_API_KEY)
# to the spawned hevy-mcp subprocess.
CMD ["mcp-proxy", "--port", "8002", "--host", "0.0.0.0", "--pass-environment", "--", "hevy-mcp"]
