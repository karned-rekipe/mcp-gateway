"""Validate the versioned membership claim before any gateway relay."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID

ALLOWED_TENANT_ROLES = frozenset({"admin", "member", "child", "guest"})


class TenantContextError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class TenantContext:
    user_id: str
    tenant_id: str
    membership_id: str
    roles: frozenset[str]
    version: int


def select_tenant_context(
    claims: Mapping[str, Any], selected_tenant_id: str | None
) -> TenantContext:
    user_id = claims.get("sub")
    if not isinstance(user_id, str) or not user_id.strip():
        raise TenantContextError("invalid_subject")
    memberships = _parse_memberships(claims.get("rekipe_tenants"))
    selected_membership = _select_membership(memberships, selected_tenant_id)
    return TenantContext(
        user_id=user_id,
        tenant_id=selected_membership.tenant_id,
        membership_id=selected_membership.membership_id,
        roles=selected_membership.roles,
        version=selected_membership.version,
    )


def _parse_memberships(raw_claim: object) -> list[TenantContext]:
    claim = raw_claim
    if not isinstance(claim, Mapping) or claim.get("schema_version") != 1:
        raise TenantContextError("invalid_membership_claim")
    raw_memberships = claim.get("memberships")
    if not isinstance(raw_memberships, list) or not raw_memberships:
        raise TenantContextError("missing_membership")
    memberships = [_parse_membership(item) for item in raw_memberships]
    if len({item.tenant_id for item in memberships}) != len(memberships):
        raise TenantContextError("duplicate_tenant")
    return memberships


def _select_membership(
    memberships: list[TenantContext], selected_tenant_id: str | None
) -> TenantContext:
    if selected_tenant_id is None or not selected_tenant_id.strip():
        if len(memberships) != 1:
            raise TenantContextError("missing_active_tenant")
        return memberships[0]
    selected_uuid = _canonical_uuid(selected_tenant_id)
    selected_membership = next(
        (item for item in memberships if item.tenant_id == selected_uuid), None
    )
    if selected_membership is None:
        raise TenantContextError("invalid_tenant")
    return selected_membership


def _parse_membership(raw: Any) -> TenantContext:
    if not isinstance(raw, Mapping):
        raise TenantContextError("invalid_membership")
    return TenantContext(
        user_id="",
        tenant_id=_canonical_uuid(raw.get("tenant_id")),
        membership_id=_canonical_uuid(raw.get("membership_id")),
        roles=_parse_roles(raw.get("roles")),
        version=_parse_version(raw.get("version")),
    )


def _parse_roles(raw_roles: object) -> frozenset[str]:
    if not isinstance(raw_roles, list) or not raw_roles:
        raise TenantContextError("invalid_roles")
    if not all(isinstance(role, str) for role in raw_roles):
        raise TenantContextError("invalid_roles")
    normalized_roles = frozenset(raw_roles)
    if len(normalized_roles) != len(raw_roles) or not normalized_roles.issubset(
        ALLOWED_TENANT_ROLES
    ):
        raise TenantContextError("invalid_roles")
    return normalized_roles


def _parse_version(raw_version: object) -> int:
    if (
        isinstance(raw_version, bool)
        or not isinstance(raw_version, int)
        or raw_version < 1
    ):
        raise TenantContextError("invalid_membership_version")
    return raw_version


def _canonical_uuid(value: Any) -> str:
    if not isinstance(value, str):
        raise TenantContextError("invalid_uuid")
    try:
        parsed = UUID(value)
    except ValueError as exc:
        raise TenantContextError("invalid_uuid") from exc
    if str(parsed) != value.lower():
        raise TenantContextError("invalid_uuid")
    return str(parsed)
