"""Functional comparison of two tenants' imported ZIA configuration.

Matching is hash first: objects with the same functional hash are the same thing
however they are named.  Whatever is left is paired by name and reported as a
functional difference, and the remainder exists on one side only.

The functional payload is deliberately not the push service's _build_payload:
that one drops references the target does not know, which is right for a push and
would hide exactly the differences this report exists to show.
"""

import hashlib
import json
import re
from typing import Dict, List, Optional

from db.database import get_session
from db.models import SyncLog, TenantConfig, ZIAResource
from services import audit_service
from services.zia_extra_resources import EXTRA_RESOURCES
from services.zia_import_service import SETTINGS_SINGLETONS
from services.zia_push_service import READONLY_FIELDS, _is_zscaler_managed

# Inventory and reference data: who exists or what Zscaler offers, not configuration.
EXCLUDED_TYPES = frozenset(
    {
        "user",
        "group",
        "department",
        "admin_user",
        "location_lite",
        "org_info",
        "subscription",
        "cloud_app_policy",
        "cloud_app_ssl_policy",
    }
)

SINGLETON_TYPES = (
    SETTINGS_SINGLETONS
    | {r.resource_type for r in EXTRA_RESOURCES if r.kind == "singleton"}
    | {"allowlist", "denylist"}
)

# Descriptive fields, left out of the hash.  `order` is handled on its own.
_NAME_KEYS = frozenset({"name", "configured_name", "instance_name", "display_name"})
_META_KEYS = _NAME_KEYS | {"description", "order"}

_VOLATILE_KEY = re.compile(
    r"(^|_)(last_)?(modified|modification|created|creation)(_|$)|^create_time$|(urls|ip_ranges|parent_category)_count$"
)
_VOLATILE_KEYS = frozenset(
    {"pac_url", "pac_sub_url", "profile_seq", "smart_isolation_profile_id"}
)

# Keys that only identify or count things for one type: hit counters, the tenant's
# cloud domain, and a label Zscaler sets on some tenants' predefined services.
_TYPE_SKIP_KEYS = {"pac_file": {"total_hits", "domain"}, "network_service": {"tag"}}

# Isolation profile URLs embed the tenant's own ids.
_ISOLATION_URL = re.compile(r"^https://redirect\.isolation\.[^/]+/tenant/")

# DLP engine expressions point at dictionaries as D<id>.S
_DICTIONARY_REF = re.compile(r"\bD(\d+)(?=\.S)")

# A nested dict carrying nothing beyond these is a pointer to another object.
_REF_KEYS = frozenset(
    {"id", "name", "extensions", "is_name_l10n_tag", "external_id", "predefined", "deleted", "uuid"}
)

_CUSTOM_CATEGORY = re.compile(r"^CUSTOM_\d+$")


class CompareError(Exception):
    """The two tenants cannot be compared as they stand."""


def _snake(key: str) -> str:
    key = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", key)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", key).lower()


def _snake_keys(value):
    if isinstance(value, dict):
        return {_snake(str(k)): _snake_keys(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_snake_keys(v) for v in value]
    return value


def _sort_key(value) -> str:
    return json.dumps(value, sort_keys=True, default=str)


class _Names:
    """One tenant's id -> name index, used to make references comparable."""

    def __init__(self, rows: list):
        self.by_id: Dict[str, set] = {}
        self.categories: Dict[str, str] = {}
        self.dictionaries: Dict[str, str] = {}
        for row in rows:
            if not row["name"]:
                continue
            self.by_id.setdefault(row["zia_id"], set()).add(row["name"])
            if row["type"] == "url_category":
                self.categories[row["zia_id"]] = row["name"]
            elif row["type"] == "dlp_dictionary":
                self.dictionaries[row["zia_id"]] = row["name"]

    def lookup(self, ref_id) -> str:
        # Negative ids are system objects, identical in every tenant.
        if str(ref_id).startswith("-"):
            return f"system:{ref_id}"
        names = self.by_id.get(str(ref_id), set())
        # Ids are only unique per type, so an ambiguous one stays unresolved.
        return next(iter(names)) if len(names) == 1 else f"unresolved:{ref_id}"


def _canonical(value, names: _Names, key: str = ""):
    """Normalize a nested value: references become names, lists become order-free."""
    if isinstance(value, dict):
        if "id" in value and set(value) <= _REF_KEYS:
            ref_id = str(value["id"])
            if _CUSTOM_CATEGORY.match(ref_id):
                return names.categories.get(ref_id, ref_id)
            return value.get("name") or names.lookup(ref_id)
        return {
            k: _canonical(v, names, k)
            for k, v in value.items()
            if k != "id" and not _skip(k) and v not in (None, "", [], {})
        }
    if isinstance(value, list):
        if key.endswith("_ids"):
            value = [names.lookup(v) if isinstance(v, (int, str)) else v for v in value]
        return sorted((_canonical(v, names, key) for v in value), key=_sort_key)
    if isinstance(value, str) and _CUSTOM_CATEGORY.match(value):
        return names.categories.get(value, value)
    if isinstance(value, str) and _ISOLATION_URL.match(value):
        return "tenant isolation profile URL"
    if isinstance(value, str) and key == "engine_expression":
        return _DICTIONARY_REF.sub(lambda m: f"[{names.dictionaries.get(m[1], m[1])}]", value)
    return value


def _skip(key: str) -> bool:
    return key in READONLY_FIELDS or key in _VOLATILE_KEYS or bool(_VOLATILE_KEY.search(key))


def functional_payload(raw: dict, names: _Names) -> dict:
    """The parts of an object that change what it does."""
    return {
        k: _canonical(v, names, k)
        for k, v in _snake_keys(raw).items()
        # Absent, null and empty all mean "not set".
        if k not in _META_KEYS and not _skip(k) and v not in (None, "", [], {})
    }


def functional_hash(payload: dict) -> str:
    return hashlib.sha256(_sort_key(payload).encode()).hexdigest()


def _prepare(row: dict, names: _Names) -> dict:
    raw = row["raw"]
    snake = _snake_keys(raw)
    skipped = _TYPE_SKIP_KEYS.get(row["type"], set())
    payload = {k: v for k, v in functional_payload(raw, names).items() if k not in skipped}
    name = row["name"] or row["zia_id"]
    # A record with no name of its own is stored under its id, which is local to
    # the tenant and must not be reported as a naming difference.
    meta_name = "" if name == row["zia_id"] and name.isdigit() else name
    return {
        "name": name,
        "meta": {"name": meta_name, "description": snake.get("description") or ""},
        "order": snake.get("order"),
        "payload": payload,
        "hash": functional_hash(payload),
        "managed": _is_zscaler_managed(row["type"], raw),
    }


def diff_fields(a, b, path: str = "") -> List[dict]:
    """Field-level differences between two canonical payloads."""
    if a == b:
        return []
    if isinstance(a, dict) and isinstance(b, dict):
        out: List[dict] = []
        for key in sorted(set(a) | set(b)):
            out += diff_fields(a.get(key), b.get(key), f"{path}.{key}" if path else key)
        return out
    if isinstance(a, list) and isinstance(b, list):
        keys_a = [_sort_key(v) for v in a]
        keys_b = [_sort_key(v) for v in b]
        return [
            {
                "field": path,
                "a": [v for v, k in zip(a, keys_a) if k not in keys_b],
                "b": [v for v, k in zip(b, keys_b) if k not in keys_a],
                "list": True,
            }
        ]
    return [{"field": path, "a": a, "b": b, "list": False}]


def _order_diffs(pairs: list) -> List[dict]:
    """Matched rules that sit in a different relative order.

    Raw order numbers shift whenever one side has an extra rule, so only rules
    outside the longest common ordering are reported.
    """
    ranked = [
        (x, y)
        for x, y in pairs
        if isinstance(x["order"], int) and isinstance(y["order"], int) and x["order"] > 0
    ]
    ranked.sort(key=lambda p: p[0]["order"])
    if len(ranked) < 2:
        return []
    chains: List[list] = []
    for i, (_, y) in enumerate(ranked):
        best: list = []
        for j in range(i):
            if ranked[j][1]["order"] < y["order"] and len(chains[j]) > len(best):
                best = chains[j]
        chains.append(best + [i])
    keep = set(max(chains, key=len))
    return [
        {"name": x["name"], "order_a": x["order"], "order_b": y["order"]}
        for i, (x, y) in enumerate(ranked)
        if i not in keep
    ]


def compare_type(
    resource_type: str, side_a: list, side_b: list, singletons: frozenset = SINGLETON_TYPES
) -> dict:
    """Match one resource type's prepared objects from both tenants."""
    result = {
        "type": resource_type,
        "identical": 0,
        "meta_mismatch": [],
        "functional_diff": [],
        "only_a": [],
        "only_b": [],
        "order_diff": [],
    }
    rest_a = sorted(side_a, key=lambda o: (o["name"].lower(), o["order"] or 0))
    rest_b = sorted(side_b, key=lambda o: (o["name"].lower(), o["order"] or 0))
    pairs: list = []

    def take(match) -> None:
        for obj in list(rest_a):
            found = next((other for other in rest_b if match(obj, other)), None)
            if found is not None:
                rest_a.remove(obj)
                rest_b.remove(found)
                pairs.append((obj, found))

    if resource_type in singletons:
        take(lambda x, y: True)
    else:
        # Same hash and same name first, so duplicates pair with their namesake.
        # An empty payload hashes the same for everything, so it needs the name.
        take(lambda x, y: x["hash"] == y["hash"] and x["name"] == y["name"])
        take(lambda x, y: x["hash"] == y["hash"] and bool(x["payload"]))
        take(lambda x, y: x["name"].lower() == y["name"].lower())

    for x, y in pairs:
        meta = [
            {"field": field, "a": x["meta"][field], "b": y["meta"][field]}
            for field in x["meta"]
            if x["meta"][field] != y["meta"][field]
        ]
        if x["hash"] != y["hash"]:
            result["functional_diff"].append(
                {
                    "name": x["name"],
                    "managed": x["managed"] or y["managed"],
                    "changes": diff_fields(x["payload"], y["payload"]),
                    "meta": meta,
                }
            )
        elif meta:
            result["meta_mismatch"].append(
                {"name_a": x["name"], "name_b": y["name"], "fields": meta}
            )
        else:
            result["identical"] += 1

    result["only_a"] = [{"name": o["name"], "managed": o["managed"]} for o in rest_a]
    result["only_b"] = [{"name": o["name"], "managed": o["managed"]} for o in rest_b]
    result["order_diff"] = _order_diffs(pairs)
    return result


def _load(tenant_id: int) -> dict:
    with get_session() as session:
        tenant = session.get(TenantConfig, tenant_id)
        if tenant is None:
            raise CompareError("Tenant not found")
        sync = (
            session.query(SyncLog)
            .filter(
                SyncLog.tenant_id == tenant_id,
                SyncLog.product == "ZIA",
                SyncLog.status.in_(["SUCCESS", "PARTIAL"]),
            )
            .order_by(SyncLog.completed_at.desc())
            .first()
        )
        if sync is None or tenant.zia_unavailable_resources is None:
            raise CompareError(f"Run a ZIA import for {tenant.name} before comparing")
        rows = [
            {"type": r.resource_type, "zia_id": str(r.zia_id), "name": r.name or "", "raw": r.raw_config or {}}
            for r in session.query(ZIAResource).filter(
                ZIAResource.tenant_id == tenant_id,
                ZIAResource.is_deleted == False,  # noqa: E712
                ZIAResource.source == "tenant",
            )
        ]
        gaps = dict(tenant.zia_unavailable_resources)
        gaps.update({t: "not entitled" for t in tenant.zia_disabled_resources or []})
        return {
            "id": tenant_id,
            "name": tenant.name,
            "imported_at": sync.completed_at.isoformat() + "Z" if sync.completed_at else None,
            "rows": rows,
            "gaps": gaps,
        }


def compare_tenants(tenant_a: int, tenant_b: int, username: Optional[str] = None) -> dict:
    """Compare the last imported ZIA configuration of two tenants."""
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
        compare_type(t, prepared[0].get(t, []), prepared[1].get(t, []))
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
            product="ZIA",
            operation="compare_tenants",
            action="READ",
            status="SUCCESS",
            tenant_id=side["id"],
            resource_type="tenant_comparison",
            resource_name=other["name"],
            details={"compared_with": other["id"], "requested_by": username},
        )
    return result
