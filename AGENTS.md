# AGENTS.md — `mcp-gateway/`

Read `../AGENTS.md` in the Rekipe workspace before changing this repository.

## Responsibility

`mcp-gateway` composes the public MCP servers owned by Recipe, Recipe Creator,
Meal Planner and Shopping. It discovers and relays their tools, resources and
prompts through a single endpoint. It owns no business model, database,
conversation state or LLM.

## Architecture rules

- Keep downstream ownership intact; never reimplement a domain tool here.
- All downstream calls use MCP. Readiness probes are the only HTTP calls to
  administrative endpoints.
- Namespace every downstream deterministically: `recipe`, `recipe_creator`,
  `planning`, `shopping`.
- Forward only the explicit header allowlist in `mcp_gateway/request_context.py`.
- Never log tool arguments, results, bearer tokens or tenant data.
- Treat resource URIs and downstream exception messages as sensitive input.
- Keep every `mcp.*` and `fastmcp.*` record payload redacted before handlers;
  use the gateway audit logger for safe operational metadata.
- Authentication can only be bypassed with the gateway-specific local flag;
  never inherit another service's bypass. OAuth issuer and JWKS use HTTPS.
- Never retry a tool call. In particular, a write must execute at most once.
- A downstream failure must not hide healthy domains. `/ready` reports the
  degraded domain explicitly.
- Direct domain MCP endpoints remain supported and unchanged.

## Stack and ports

- Python 3.13, FastMCP 3.1, Streamable HTTP.
- MCP plus probes: port `8051`.
- Dependency management: `uv` with a committed lock file.

## Quality

- Coverage is at least 80%.
- Run `make quality` after code changes.
- Add tests for configuration, namespaces, failure isolation, header
  propagation and the absence of implicit retries when those behaviors change.
- Record every non-trivial workspace change in `../journal/`.

## Out of scope

- Prompting or model-provider integration.
- Conversation persistence.
- Browser-facing REST or WebSocket chat APIs.
- Automatic approval of mutating actions.
- Business fallbacks when a downstream domain is unavailable.
