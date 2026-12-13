# SKILLS.md — `mcp-gateway/`

## SK-MG01 — Add or remove a downstream

1. Add the domain configuration in `mcp_gateway/config.py` with an explicit,
   stable namespace.
2. Keep the downstream disabled or enabled through
   `MCP_GATEWAY_ENABLED_DOMAINS`; do not add conditional business code.
3. Add namespace, discovery, degraded-readiness and routing tests.
4. Update `README.md`, the workspace Quickstart and the workspace journal.
5. Run `make quality` and a real read-only MCP smoke test.

## SK-MG02 — Change forwarded request context

1. Justify the new header as identity, tenant or trace context.
2. Update the fixed allowlist in `mcp_gateway/request_context.py`.
3. Add a test proving sensitive unrelated headers remain stripped.
4. Never forward cookies, hop-by-hop headers or a token minted for a different
   audience.
5. Document the trust boundary and run an authenticated downstream smoke test.

## SK-MG03 — Diagnose a degraded gateway

1. Read `/health`; a failure means the gateway process itself is unavailable.
2. Read `/ready` and identify the affected downstream.
3. Check that domain's direct readiness endpoint and direct MCP endpoint.
4. Verify a healthy domain remains discoverable through the gateway.
5. Do not restart or retry a write until its outcome is known.
