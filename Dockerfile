FROM python:3.13-slim-bookworm AS builder

WORKDIR /app
RUN pip install --no-cache-dir uv
COPY pyproject.toml uv.lock ./
RUN uv export --frozen --no-dev --no-emit-project --output-file /tmp/requirements.txt
RUN python -m venv .venv \
 && .venv/bin/pip install --no-cache-dir --compile -r /tmp/requirements.txt

FROM python:3.13-slim-bookworm AS runtime
RUN groupadd --gid 1001 app \
 && useradd --uid 1001 --gid app --shell /sbin/nologin --no-create-home app
WORKDIR /app
COPY --from=builder --chown=app:app /app/.venv /app/.venv
COPY --chown=app:app mcp_gateway/ mcp_gateway/
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH="/app" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
USER app
EXPOSE 8051
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8051/health')" || exit 1
CMD ["python", "-m", "mcp_gateway.main"]
