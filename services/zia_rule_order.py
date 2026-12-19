"""Rule positioning, default rules and setting-driven predefined rules.

Shared by the push engine (Clone Config, restore, templates) and scheduled sync.

Some predefined rules only exist while a tenant setting is on.  The IPv6 rules
follow ``ipv6_settings.ipV6Enabled``, whose endpoint is read-only, so they can
never be provisioned from here — only reported.
"""

from typing import Callable, Dict, List, Optional, Tuple

RULE_PATHS: Dict[str, str] = {
    "url_filtering_rule": "/zia/api/v1/urlFilteringRules",
    "ssl_inspection_rule": "/zia/api/v1/sslInspectionRules",
    "forwarding_rule": "/zia/api/v1/forwardingRules",
    "firewall_rule": "/zia/api/v1/firewallFilteringRules",
    "firewall_dns_rule": "/zia/api/v1/firewallDnsRules",
    "firewall_ips_rule": "/zia/api/v1/firewallIpsRules",
    "nat_control_rule": "/zia/api/v1/dnatRules",
    "dlp_web_rule": "/zia/api/v1/webDlpRules",
    "bandwidth_control_rule": "/zia/api/v1/bandwidthControlRules",
    "traffic_capture_rule": "/zia/api/v1/trafficCaptureRules",
    "sandbox_rule": "/zia/api/v1/sandboxRules",
}

DEFAULT_RULE_TYPES = ("firewall_rule", "firewall_dns_rule", "firewall_ips_rule")

# (snake_case key in imported config, camelCase key on the wire)
_DEFAULT_RULE_FIELDS = (("action", "action"), ("enable_full_logging", "enableFullLogging"))

_READ_ONLY = ("lastModifiedTime", "lastModifiedBy", "accessControl", "defaultDnsRuleNameUsed")

_IPV6_RULE_NAMES = {"Allow IPv6 DNS Traffic", "Block All IPv6"}


def is_default_rule(raw: dict) -> bool:
    return bool(raw.get("default_rule") or raw.get("defaultRule"))


def is_ipv6_predefined_rule(raw: dict) -> bool:
    """True for a predefined rule that exists only while the tenant has IPv6 on."""
    if not raw.get("predefined") or is_default_rule(raw):
        return False
    return raw.get("name") in _IPV6_RULE_NAMES or bool(
        raw.get("src_ipv6_groups") or raw.get("dest_ipv6_groups")
    )


def missing_predefined_message(raw: dict, ipv6_enabled: Optional[bool]) -> str:
    """Explain why a predefined source rule is absent from the destination."""
    if is_ipv6_predefined_rule(raw) and not ipv6_enabled:
        return (
            "predefined IPv6 rule not applied: IPv6 is not enabled on the destination "
            "tenant, and the setting cannot be changed through the API. Enable IPv6 in "
            "the destination ZIA admin portal, re-import, and run again"
        )
    return (
        "predefined rule does not exist on the destination tenant; enable the feature "
        "that provisions it there, re-import, and run again"
    )


def ipv6_enabled(tenant_id: int) -> Optional[bool]:
    """Read ipv6_settings from the tenant's imported config (None if never imported)."""
    from db.database import get_session
    from db.models import ZIAResource

    with get_session() as session:
        row = (
            session.query(ZIAResource)
            .filter_by(tenant_id=tenant_id, resource_type="ipv6_settings", is_deleted=False)
            .first()
        )
        if not row:
            return None
        cfg = row.raw_config or {}
        return bool(cfg.get("ipV6Enabled", cfg.get("ip_v6_enabled")))


IPV6_RULE_TYPES = ("firewall_rule", "firewall_dns_rule")


def live_ipv6_enabled(client) -> Optional[bool]:
    """Read ipV6Enabled from the live tenant; None if it cannot be determined."""
    try:
        value = client.zia_get("/zia/api/v1/ipv6config").get("ipV6Enabled")
    except Exception:
        return None
    return None if value is None else bool(value)


def ipv6_mismatch_message(source: Optional[bool], destination: Optional[bool]) -> Optional[str]:
    """The manual prerequisite when the two tenants differ, else None.

    An unknown value on either side is not treated as a mismatch.
    """
    if source is None or destination is None or source == destination:
        return None
    state = {True: "enabled", False: "disabled"}
    verb = "Enable" if source else "Disable"
    return (
        f"IPv6 is {state[source]} on the source tenant and {state[destination]} on the "
        f"destination tenant. The setting cannot be changed through the API: {verb} IPv6 "
        "in the destination ZIA admin portal, activate, and run again, or choose to skip "
        "IPv6 rules"
    )


def default_rule_changes(source_raw: dict, target_raw: dict) -> Dict[str, Tuple]:
    """Return {source_key: (target_value, source_value)} for syncable default rule fields."""
    return {
        key: (target_raw.get(key), source_raw[key])
        for key, _wire in _DEFAULT_RULE_FIELDS
        if source_raw.get(key) is not None and source_raw[key] != target_raw.get(key)
    }


def describe_changes(changes: Dict[str, Tuple]) -> str:
    return ", ".join(f"{k} {old} → {new}" for k, (old, new) in sorted(changes.items()))


def _put_rule(client, rtype: str, rule_id: str, overrides: dict) -> None:
    """GET the raw rule, drop server-set fields, apply overrides, PUT it back."""
    path = f"{RULE_PATHS[rtype]}/{rule_id}"
    current = client.zia_get(path)
    body = {k: v for k, v in current.items() if k not in _READ_ONLY}
    body.update(overrides)
    client.zia_put(path, body)


def update_default_rule(client, rtype: str, target_id: str, source_raw: dict) -> None:
    overrides = {
        wire: source_raw[key]
        for key, wire in _DEFAULT_RULE_FIELDS
        if source_raw.get(key) is not None
    }
    _put_rule(client, rtype, target_id, overrides)


def _ordered(rules: list) -> list:
    """Rules with a real position, top first.  Default rules have none."""
    positioned = [
        r
        for r in rules
        if isinstance(r.get("order"), int) and r["order"] > 0 and not is_default_rule(r)
    ]
    return sorted(positioned, key=lambda r: r["order"])


def plan_order(source: List[Tuple[str, int]], live_names: List[str]) -> List[str]:
    """Return the desired top-to-bottom order of the destination's rule names.

    source is [(name, order)] for the rules being mirrored; live_names is the
    destination's current order.  Each mirrored rule takes its source position,
    less one for every mirrored rule above it that the destination lacks.  Rules
    only the destination has keep their relative order in the remaining slots.
    """
    present = set(live_names)
    mirrored = set()
    placements: List[Tuple[int, str]] = []
    gap = 0
    for name, order in sorted(source, key=lambda item: item[1]):
        if name not in present:
            gap += 1
        elif name not in mirrored:
            mirrored.add(name)
            placements.append((order - gap, name))

    result = [n for n in live_names if n not in mirrored]
    last = -1
    for position, name in placements:
        index = max(last + 1, min(position - 1, len(result)))
        result.insert(index, name)
        last = index
    return result


def enforce_order(
    client,
    rtype: str,
    source: List[Tuple[str, int]],
    stop_fn: Optional[Callable[[], bool]] = None,
) -> Tuple[List[Tuple[str, int]], List[Tuple[str, str]]]:
    """Move destination rules into their source positions, then verify live.

    Returns (moved [(name, position)], problems [(name, message)]).  Never raises.
    """
    try:
        live = _ordered(client.zia_get_all(RULE_PATHS[rtype]))
    except Exception as exc:
        return [], [(rtype, f"could not read rules to verify order: {exc}")]

    names = [r.get("name") for r in live]
    by_name = {r.get("name"): str(r.get("id")) for r in live}
    desired = plan_order(source, names)

    current = list(names)
    moved: List[Tuple[str, int]] = []
    problems: List[Tuple[str, str]] = []
    # Top-down: each move leaves every position already settled above it alone.
    for index, name in enumerate(desired):
        if current[index] == name:
            continue
        if stop_fn and stop_fn():
            break
        try:
            _put_rule(client, rtype, by_name[name], {"order": index + 1})
        except Exception as exc:
            problems.append((name, f"could not move to position {index + 1}: {exc}"))
            continue
        current.remove(name)
        current.insert(index, name)
        moved.append((name, index + 1))

    if moved or problems:
        try:
            actual = [r.get("name") for r in _ordered(client.zia_get_all(RULE_PATHS[rtype]))]
        except Exception as exc:
            problems.append((rtype, f"could not re-read rules to verify order: {exc}"))
        else:
            wrong = [n for i, n in enumerate(desired) if i >= len(actual) or actual[i] != n]
            if wrong:
                problems.append(
                    (rtype, "final order check failed; out of position: " + ", ".join(wrong))
                )
    return moved, problems
