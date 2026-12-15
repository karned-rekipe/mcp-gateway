import json
from pathlib import Path

from mcp_gateway.auth import _DOMAIN_SCOPES
from mcp_gateway.request_context import FORWARDED_HEADER_NAMES

ROOT = Path(__file__).parents[1]
POLICY = json.loads((ROOT / "security" / "surface-policy.json").read_text())


def test_gateway_components_and_scopes_are_classified_exactly() -> None:
    assert POLICY["default"] == "deny"
    assert POLICY["downstreams"] == _DOMAIN_SCOPES


def test_forwarded_header_allowlist_is_classified_exactly() -> None:
    expected = set(POLICY["forwarded_headers"])

    assert expected == set(FORWARDED_HEADER_NAMES) | {"x-rekipe-tenant-id"}


def test_only_probes_are_anonymous() -> None:
    anonymous = {
        (item["method"], item["path"])
        for item in POLICY["http"]
        if item["access"] == "anonymous-probe"
    }

    assert anonymous == {("GET", "/health"), ("GET", "/ready")}
    mcp = next(item for item in POLICY["http"] if item["path"] == "/mcp")
    assert mcp["audience"] == "rekipe-mcp-gateway"
    assert mcp["required_role"] == "rekipe:mcp-access"
