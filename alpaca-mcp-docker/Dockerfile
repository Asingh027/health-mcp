FROM python:3.11-slim

# curl is used by the docker-compose healthcheck (SSE-stream pattern).
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

# alpaca-mcp-server has native SSE transport — no mcp-proxy wrapper needed.
RUN pip install --no-cache-dir alpaca-mcp-server

# Credentials injected at runtime via docker-compose environment block.
# ALPACA_PAPER_TRADE defaults to "true" in the server if unset.
ENV ALPACA_API_KEY=""
ENV ALPACA_SECRET_KEY=""
ENV ALPACA_PAPER_TRADE="true"

EXPOSE 8003

CMD ["alpaca-mcp-server", "--transport", "sse", "--host", "0.0.0.0", "--port", "8003"]
