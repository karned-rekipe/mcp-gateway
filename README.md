# Rekipe MCP Gateway

`mcp-gateway` exposes the MCP capabilities owned by Recipe, Recipe Creator,
Meal Planner, Shopping and Media through one stable Streamable HTTP endpoint. It is a transparent
composition layer: it owns no business entity, persists no business data and
does not contain an LLM.

The gateway is the common MCP entry point for clients such as Codex and for the
future Rekipe conversational assistant. Conversation history, model selection
and human approval of write operations belong to that assistant, not here.

## Public contract

- MCP endpoint: `http://127.0.0.1:8051/mcp`
- Liveness: `http://127.0.0.1:8051/health`
- Detailed readiness: `http://127.0.0.1:8051/ready`

Detailed readiness checks both the downstream probe and its MCP TCP listener.
A domain can therefore be operational for REST while still being reported as
degraded when its MCP transport is unavailable. The two signals are collected
independently as `probe_ready` and `mcp_reachable`.

Every downstream is namespaced deterministically:

| Domain | Direct MCP | Gateway prefix |
|---|---|---|
| Recipe | `http://127.0.0.1:8001/mcp` | `recipe_` |
| Recipe Creator | `http://127.0.0.1:8004/mcp` | `recipe_creator_` |
| Meal Planner | `http://127.0.0.1:8011/mcp` | `planning_` |
| Shopping | `http://127.0.0.1:8021/mcp` | `shopping_` |
| Media | `http://127.0.0.1:8030/mcp` | `media_` |
| Platform | local gateway readiness | `platform_` |

For example, `list_recipes` remains available directly from Recipe and is
exposed as `recipe_list_recipes` by the gateway. Namespacing all components
prevents collisions and makes their owning domain explicit.

## Run locally

Python 3.13 and `uv` are required.

```bash
uv sync --frozen --group dev
MCP_GATEWAY_AUTH_DISABLED=true uv run --frozen python -m mcp_gateway.main
```

The five downstream MCP servers must be running. In the Rekipe workspace,
prefer:

```bash
./rekipe_dev.sh up all
```

Then verify the gateway:

```bash
curl -fsS http://127.0.0.1:8051/health
curl -fsS http://127.0.0.1:8051/ready
```

## Container image

Version tags publish the multi-architecture image
`ghcr.io/karned-rekipe/mcp-gateway:<version>`. Pull requests and pushes to
`main` build the image without publishing it.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `MCP_GATEWAY_HOST` | `127.0.0.1` | Listen address |
| `MCP_GATEWAY_PORT` | `8051` | MCP and probe port |
| `MCP_GATEWAY_ENABLED_DOMAINS` | `recipe,recipe_creator,planning,shopping,media` | Enabled downstreams |
| `MCP_GATEWAY_RECIPE_URL` | `http://127.0.0.1:8001/mcp` | Recipe MCP URL |
| `MCP_GATEWAY_RECIPE_READY_URL` | `http://127.0.0.1:9000/ready` | Recipe readiness URL |
| `MCP_GATEWAY_RECIPE_CREATOR_URL` | `http://127.0.0.1:8004/mcp` | Recipe Creator MCP URL |
| `MCP_GATEWAY_RECIPE_CREATOR_READY_URL` | `http://127.0.0.1:9004/ready` | Recipe Creator readiness URL |
| `MCP_GATEWAY_PLANNING_URL` | `http://127.0.0.1:8011/mcp` | Meal Planner MCP URL |
| `MCP_GATEWAY_PLANNING_READY_URL` | `http://127.0.0.1:9010/ready` | Meal Planner readiness URL |
| `MCP_GATEWAY_SHOPPING_URL` | `http://127.0.0.1:8021/mcp` | Shopping MCP URL |
| `MCP_GATEWAY_SHOPPING_READY_URL` | `http://127.0.0.1:9020/ready` | Shopping readiness URL |
| `MCP_GATEWAY_MEDIA_URL` | `http://127.0.0.1:8030/mcp` | Media MCP URL |
| `MCP_GATEWAY_MEDIA_READY_URL` | `http://127.0.0.1:8030/ready` | Media readiness URL |
| `MCP_GATEWAY_REQUEST_TIMEOUT_SECONDS` | `300` | Downstream MCP timeout |
| `MCP_GATEWAY_READY_TIMEOUT_SECONDS` | `2` | One readiness probe timeout |
| `MCP_GATEWAY_MAX_CONCURRENCY` | `32` | Maximum concurrent MCP messages |
| `MCP_GATEWAY_AUTH_DISABLED` | `false` | Explicit local-only OAuth bypass |
| `MCP_GATEWAY_PUBLIC_BASE_URL` | `http://127.0.0.1:8051` | Public base used in OAuth metadata |
| `MCP_GATEWAY_AUTH_ISSUER_URL` | — | HTTPS Keycloak realm issuer, required with OAuth |
| `MCP_GATEWAY_AUTH_JWKS_URI` | — | HTTPS Keycloak JWKS URI, required with OAuth |
| `MCP_GATEWAY_AUTH_AUDIENCE` | public `/mcp` URL | Audience required by the gateway |
| `MCP_GATEWAY_AUTH_REQUIRED_ROLE` | `rekipe:mcp-access` | Required Keycloak realm role |

At least one known domain must remain enabled. URLs only accept HTTP(S) and
must not contain embedded credentials. IPv6 listen hosts are bracketed when
deriving the default public OAuth URL. Readiness applies its own finite bound
to both HTTP and MCP-listener probes, independently of client factories.

## Authentication and tenant context

OAuth is enabled by default. The gateway validates the Keycloak signature,
issuer, gateway audience, expiration, subject and `rekipe:mcp-access` realm
role before proxying a request. It neither mints credentials nor widens scopes.
`MCP_GATEWAY_AUTH_DISABLED=true` is reserved for an explicitly local stack.
The broader `REKIPE_AUTH_DISABLED` flag is deliberately ignored. When OAuth is
enabled, both issuer and JWKS URLs must use HTTPS.

All `mcp.*` and `fastmcp.*` log messages, plus root-logger records originating
from those SDK source trees, are reduced to a static label before handlers run,
because SDK DEBUG, WARNING and ERROR paths may contain protocol payloads.
Request observability comes from the gateway's structured audit log.

For each MCP request the gateway forwards the original bearer token unchanged,
using only this header allowlist:

- `Authorization`
- `X-Rekipe-Tenant-Id`
- `X-Request-ID`
- `traceparent`
- `tracestate`

Cookies, connection headers and every other incoming header are removed. Each
domain backend remains the authorization authority for its own capabilities.
The gateway never retries a tool call, so non-idempotent writes are not replayed
implicitly.

OAuth discovery advertises only scopes implemented by enabled downstreams.
Recipe and Recipe Creator currently define `recipes:*` scopes. Recipe Creator
requires both `recipes:write` and `recipes:image:generate`; Planning and
Shopping and Media retain their direct scopes. The local
`platform_readiness` tool only reports bounded operational metadata and still
requires the gateway role plus a valid tenant membership.

Audit records include only static component names, target domain, duration,
outcome and request ID. Resource URIs, arguments, results and downstream
exception payloads are redacted from both gateway and FastMCP logs.

In OAuth mode, the Keycloak access token must carry the gateway audience and
the direct audience required by the targeted domain. Configure those audience
mappers on the client scope; do not replace downstream authorization with a
gateway service credential. This preserves the user's subject and scopes end
to end.

## Add or remove a downstream

The initial domains are declared in `mcp_gateway/config.py`. Operators can
enable any non-empty subset without changing code:

```bash
MCP_GATEWAY_ENABLED_DOMAINS=recipe,shopping \
  MCP_GATEWAY_AUTH_DISABLED=true \
  uv run --frozen python -m mcp_gateway.main
```

Adding a new domain requires one configuration definition, a unique namespace,
readiness coverage and routing/schema tests. Specialized agents are not added
implicitly.

## Rollback

Stop the gateway and point the client back to the required direct endpoint:
Recipe `8001/mcp`, Recipe Creator `8004/mcp`, Meal Planner `8011/mcp`,
Shopping `8021/mcp` or Media `8030/mcp`. No business data is stored by the gateway, so rollback has
no data migration or cleanup.

## Quality checks

```bash
make lint
make typecheck
make security
make complexity
make coverage
```

The tests use in-memory MCP servers. They do not mutate Rekipe data.
