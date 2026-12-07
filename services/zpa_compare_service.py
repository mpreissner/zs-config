"""Functional comparison of two tenants' imported ZPA configuration.

Matching follows the ZIA comparison (hash first, then name).  What differs is the
normalization: ZPA embeds whole objects where it means a reference, and policy
conditions point at identity and posture data by tenant-local ids.
"""

import re
from typing import Dict, Optional

from db.database import get_session
from db.models import SyncLog, TenantConfig, ZPAResource
from services import audit_service
from services.zia_compare_service import (
    CompareError,
    _snake_keys,
    _sort_key,
    compare_type,
    functional_hash,
)
from services.zpa_extra_resources import EXTRA_RESOURCES

# Enrolled infrastructure, directory data, accounts, keys, per-tenant PKI and
# Zscaler catalogs: none of it is configuration that two tenants could share.
EXCLUDED_TYPES = frozenset(
    {
        "app_connector",
        "service_edge",
        "branch_connector",
        "cloud_connector",
        "private_cloud_controller",
        "machine_group",
        "scim_group",
        "scim_attribute",
        "saml_attribute",
        "administrator",
        "api_key",
        "emergency_access_user",
        "connector_provisioning_key",
        "service_edge_provisioning_key",
        "enrollment_cert",
        "inspection_predefined_control",
        "permission_group",
    }
)

SINGLETON_TYPES = frozenset(r.resource_type for r in EXTRA_RESOURCES if r.kind == "singleton")

_META_KEYS = frozenset({"name", "description"})

# Timestamps, runtime status, and identifiers belonging to the tenant or cloud.
_SKIP_KEYS = frozenset(
    {
        "id",
        "creation_time",
        "modified_time",
        "modified_by",
        "modified_at",
        "created_at",
        "customer_id",
        "customer_name",
        "microtenant_id",
        "zscaler_cloud",
        "master_customer_id",
        "read_only",
        "zscaler_managed",
        "restriction_type",
        "delta",
        "sync_version",
        "incarnation_number",
        "sequence",
        # A server-written change record full of local ids.
        "audit_message",
        "policy_migrated",
        "is_incomplete_dr_config",
        # Rule position is compared separately; the type already says which policy.
        "rule_order",
        "priority",
        "policy_type",
        "policy_set_id",
        "action_id",
        # Flat port lists lose their from/to pairing once sorted.
        "tcp_port_ranges",
        "udp_port_ranges",
        # Enrolled members.
        "connectors",
        "service_edges",
        "branch_connectors",
        "version",
        "version_details",
        "users",
        "api_keys",
        "associated_inspection_profile_names",
        # Per-tenant identity and isolation endpoints.
        "network_id",
        "posture_udid",
        "target_gid",
        "admin_metadata",
        "user_metadata",
        "admin_sp_signing_cert_id",
        "user_sp_signing_cert_id",
        "certificates",
        "scim_service_provider_endpoint",
        "scim_shared_secret_exists",
        "cbi_tenant_id",
        "cbi_profile_id",
        "cbi_url",
        "isolation_tenant_id",
        "isolation_profile_id",
        "isolation_url",
        "href",
    }
)

# The other end of a relationship reports membership, so it is not repeated here.
_TYPE_SKIP_KEYS = {
    "segment_group": {"applications"},
    "server_group": {"applications"},
    "app_connector_group": {"server_groups"},
}

# Embedded objects under these keys are references: only which one matters.
_REF_LISTS = frozenset(
    {
        "server_groups",
        "app_connector_groups",
        "app_server_groups",
        "service_edge_groups",
        "connector_groups",
        "applications",
        "trusted_networks",
        "pra_portals",
        "user_portals",
        "class_permission_groups",
        "enrollment_cert",
        "role",
        "regions",
    }
)

_CLOUD_SUFFIX = re.compile(r"\s*\(zs[\w-]*\.net\)$", re.I)
_LONG_ID = re.compile(r"^\d{15,}$")


def _clean_name(name: str) -> str:
    """Posture profiles and trusted networks carry the cloud name as a suffix."""
    return _CLOUD_SUFFIX.sub("", name)


class _Names:
    """One tenant's identifier -> name index."""

    def __init__(self, rows: list):
        self.by_id: Dict[str, set] = {}
        self.by_type: Dict[tuple, str] = {}
        for row in rows:
            if not row["name"]:
                continue
            name = _clean_name(row["name"])
            raw = _snake_keys(row["raw"])
            self.by_id.setdefault(row["zpa_id"], set()).add(name)
            self.by_type[(row["type"], row["zpa_id"])] = name
            # Policy conditions name these two by something other than the id.
            for key in ("posture_udid", "network_id"):
                if raw.get(key):
                    self.by_type[(key, str(raw[key]))] = name

    def lookup(self, ref_id, kind: str = "") -> str:
        ref_id = str(ref_id)
        if (kind, ref_id) in self.by_type:
            return self.by_type[(kind, ref_id)]
        names = self.by_id.get(ref_id, set())
        return next(iter(names)) if len(names) == 1 else f"unresolved:{ref_id}"


def _reference(value, names: _Names):
    if not isinstance(value, dict):
        return value
    if value.get("name"):
        return _clean_name(value["name"])
    return names.lookup(value.get("id"))


def _operand(operand: dict, names: _Names) -> dict:
    kind = operand.get("object_type") or ""
    lhs, rhs = operand.get("lhs"), operand.get("rhs")
    if kind == "CLIENT_TYPE":
        pass  # fixed constants, the same in every tenant
    elif lhs == "id":
        rhs = names.lookup(rhs)
    elif kind == "SAML":
        lhs = names.lookup(lhs, "saml_attribute")
    elif kind == "SCIM":
        lhs = names.lookup(lhs, "scim_attribute")
    elif kind == "SCIM_GROUP":
        lhs, rhs = names.lookup(lhs, "idp"), names.lookup(rhs, "scim_group")
    elif kind == "POSTURE":
        lhs = names.lookup(lhs, "posture_udid")
    elif kind == "TRUSTED_NETWORK":
        lhs = names.lookup(lhs, "network_id")
    out = {"object_type": kind, "lhs": lhs, "rhs": rhs, "idp": operand.get("idp_name")}
    return {k: v for k, v in out.items() if v not in (None, "")}


def _canonical(value, names: _Names, key: str = ""):
    """Normalize a value: references become names, lists become order-free."""
    if key in _REF_LISTS:
        if isinstance(value, list):
            return sorted((_reference(v, names) for v in value), key=_sort_key)
        return _reference(value, names)
    if key == "operands":
        return sorted((_operand(v, names) for v in value), key=_sort_key)
    if isinstance(value, dict):
        return _fields(value, names)
    if isinstance(value, list):
        return sorted((_canonical(v, names, key) for v in value), key=_sort_key)
    return value


def _fields(obj: dict, names: _Names, skip: frozenset = frozenset()) -> dict:
    out = {}
    for key, value in obj.items():
        # Absent, null and empty all mean "not set".
        if key in _SKIP_KEYS or key in skip or value in (None, "", [], {}):
            continue
        stem = re.sub(r"_(id|gid)$", "", key)
        if stem != key:
            # Keep the name when the API sends both; otherwise resolve the id.
            if obj.get(f"{stem}_name"):
                continue
            if key in ("app_id", "idp_id") or _LONG_ID.match(str(value)):
                value = names.lookup(value)
        out[key] = _canonical(value, names, key)
    return out


def _flatten_lss(raw: dict) -> dict:
    """A log receiver is stored as its config, connector groups and policy rule."""
    rule = raw.get("policy_rule") or {}
    kept = {k: rule.get(k) for k in ("action", "conditions")}
    return {
        **(raw.get("config") or {}),
        "connector_groups": raw.get("connector_groups"),
        "policy_rule": {k: v for k, v in kept.items() if v},
    }


def functional_payload(resource_type: str, raw: dict, names: _Names) -> dict:
    """The parts of an object that change what it does."""
    skip = _META_KEYS | _TYPE_SKIP_KEYS.get(resource_type, set())
    return _fields(raw, names, frozenset(skip))


def _prepare(row: dict, names: _Names) -> dict:
    raw = _snake_keys(row["raw"])
    stored = row["name"]
    if row["type"] == "lss_config" and "config" in raw:
        raw = _flatten_lss(raw)
        # The importer files these under their id; the real name is in the config.
        stored = raw.get("name") or stored
    payload = functional_payload(row["type"], raw, names)
    name = _clean_name(stored or row["zpa_id"])
    order = str(raw.get("rule_order") or "")
    return {
        "name": name,
        "meta": {
            "name": "" if name == row["zpa_id"] and name.isdigit() else name,
            "description": raw.get("description") or "",
        },
        "order": int(order) if order.isdigit() else None,
        "payload": payload,
        "hash": functional_hash(payload),
        "managed": any(
            raw.get(k) is True
            for k in ("zscaler_managed", "default_rule", "system_role", "is_default")
        ),
    }


def _load(tenant_id: int) -> dict:
    with get_session() as session:
        tenant = session.get(TenantConfig, tenant_id)
        if tenant is None:
            raise CompareError("Tenant not found")
        sync = (
            session.query(SyncLog)
            .filter(
                SyncLog.tenant_id == tenant_id,
                SyncLog.product == "ZPA",
                SyncLog.status.in_(["SUCCESS", "PARTIAL"]),
            )
            .order_by(SyncLog.completed_at.desc())
            .first()
        )
        if sync is None or tenant.zpa_unavailable_resources is None:
            raise CompareError(f"Run a ZPA import for {tenant.name} before comparing")
        rows = [
            {"type": r.resource_type, "zpa_id": str(r.zpa_id), "name": r.name or "", "raw": r.raw_config or {}}
            for r in session.query(ZPAResource).filter(
                ZPAResource.tenant_id == tenant_id,
                ZPAResource.is_deleted == False,  # noqa: E712
                ZPAResource.source == "tenant",
            )
        ]
        gaps = dict(tenant.zpa_unavailable_resources)
        gaps.update({t: "not entitled" for t in tenant.zpa_disabled_resources or []})
        return {
            "id": tenant_id,
            "name": tenant.name,
            "imported_at": sync.completed_at.isoformat() + "Z" if sync.completed_at else None,
            "rows": rows,
            "gaps": gaps,
        }


def compare_tenants(tenant_a: int, tenant_b: int, username: Optional[str] = None) -> dict:
    """Compare the last imported ZPA configuration of two tenants."""
    if tenant_a == tenant_b:
        raise CompareError("Choose two different tenants")
    a, b = _load(tenant_a), _load(tenant_b)

    gaps = set(a["gaps"]) | set(b["gaps"])
    prepared = []
    for side in (a, b):
        names = _Names(side["rows"])
        by_type: Dict[str, list] = {}
        for row in side["rows"]:
            if row["type"] not in EXCLUDED_TYPES and row["type"] not in gaps:
                by_type.setdefault(row["type"], []).append(_prepare(row, names))
        prepared.append(by_type)

    types = [
        compare_type(t, prepared[0].get(t, []), prepared[1].get(t, []), SINGLETON_TYPES)
        for t in sorted(set(prepared[0]) | set(prepared[1]))
    ]
    counted = ("meta_mismatch", "functional_diff", "only_a", "only_b", "order_diff")
    summary = {key: sum(len(t[key]) for t in types) for key in counted}
    summary["identical"] = sum(t["identical"] for t in types)

    result = {
        "tenant_a": {k: a[k] for k in ("id", "name", "imported_at")},
        "tenant_b": {k: b[k] for k in ("id", "name", "imported_at")},
        "summary": summary,
        "types": types,
        "not_compared": [
            {"type": t, "a": a["gaps"].get(t), "b": b["gaps"].get(t)}
            for t in sorted(gaps - EXCLUDED_TYPES)
        ],
    }

    for side, other in ((a, b), (b, a)):
        audit_service.log(
            product="ZPA",
            operation="compare_tenants",
            action="READ",
            status="SUCCESS",
            tenant_id=side["id"],
            resource_type="tenant_comparison",
            resource_name=other["name"],
            details={"compared_with": other["id"], "requested_by": username},
        )
    return result
