"""Import-only ZPA resource types.

These are read over direct HTTP (raw camelCase, so no SDK model drops fields) and
stored as returned, for visibility.  Nothing pushes them: none is part of the push
service's RTYPE_ORDER.

Paths were taken from zscaler-sdk-python 1.11.5.
"""

import hashlib
import json
from dataclasses import dataclass
from typing import List

_V1 = "/zpa/mgmtconfig/v1/admin/customers/{customer_id}"
_CBI = "/zpa/cbiconfig/cbi/api/customers/{customer_id}"


@dataclass(frozen=True)
class ExtraResource:
    resource_type: str
    path: str
    kind: str = "list"  # list | singleton | search | predefined
    base: str = _V1


def _l(resource_type: str, path: str) -> ExtraResource:
    return ExtraResource(resource_type, path)


def _s(resource_type: str, path: str) -> ExtraResource:
    return ExtraResource(resource_type, path, kind="singleton")


def _c(resource_type: str, path: str) -> ExtraResource:
    return ExtraResource(resource_type, path, base=_CBI)


EXTRA_RESOURCES: List[ExtraResource] = [
    # AppProtection
    _l("inspection_profile", "inspectionProfile"),
    _l("inspection_custom_control", "inspectionControls/custom"),
    ExtraResource("inspection_predefined_control", "inspectionControls/predefined", "predefined"),
    _l("browser_protection_profile", "browserProtectionProfile"),
    # Browser isolation
    _l("isolation_profile", "isolation/profiles"),
    _c("cbi_profile", "profiles"),
    _c("cbi_zpa_profile", "zpaprofiles"),
    _c("cbi_banner", "banners"),
    _c("cbi_certificate", "certificates"),
    # Privileged access and user portal
    _l("pra_approval", "approval"),
    _l("pra_credential_pool", "credential-pool"),
    _l("user_portal_link", "userPortalLink"),
    _l("user_portal_aup", "userportal/aup"),
    _l("managed_browser_profile", "managedBrowserProfile/search"),
    # Infrastructure
    _l("branch_connector", "branchConnector"),
    _l("branch_connector_group", "branchConnectorGroup"),
    _l("cloud_connector", "cloudConnector"),
    _l("cloud_connector_group", "cloudConnectorGroup"),
    _l("private_cloud", "privateCloud"),
    _l("private_cloud_controller", "privateCloudController"),
    _l("private_cloud_controller_group", "privateCloudControllerGroup"),
    _l("connector_provisioning_key", "associationType/CONNECTOR_GRP/provisioningKey"),
    _l("service_edge_provisioning_key", "associationType/SERVICE_EDGE_GRP/provisioningKey"),
    _s("connector_schedule", "connectorSchedule"),
    _s("service_edge_schedule", "serviceEdgeSchedule"),
    _l("version_profile", "visible/versionProfiles"),
    _l("extranet_resource_partner", "extranetResource/partner"),
    _l("c2c_ip_range", "ipRanges"),
    # Policy support
    ExtraResource("tag_namespace", "namespace/search", "search"),
    ExtraResource("tag_group", "tagGroup/search", "search"),
    _l("policy_group_set", "policyGroupSet"),
    _l("step_up_auth_level", "stepupauthlevel"),
    # Administration
    _l("administrator", "administrators"),
    _l("admin_role", "roles"),
    _l("permission_group", "permissionGroups"),
    _l("api_key", "apiKeys"),
    _l("emergency_access_user", "emergencyAccess/users"),
    _s("sso_login_options", "ssoLoginOptions"),
    _s("auth_domains", "authDomains"),
    _s("iam_idp_mapping", "iamidpmapping"),
    _l("client_setting", "clientSetting/all"),
    _s("session_reauth_settings", "config/sessionTerminationOnReauth"),
    _s("zia_cloud_config", "config/ziaCloudConfig"),
    _l("config_override", "configOverrides"),
    _l("business_continuity_settings", "businessContinuitySettings"),
    _l("tenant_federation", "tenant-federation"),
    _l("tenant_federation_partner", "tenant-federation/partners"),
]

EXTRA_BY_TYPE = {r.resource_type: r for r in EXTRA_RESOURCES}

_UNAVAILABLE_MARKERS = ("resource.not.found", "authz.featureflag")


def is_unavailable(exc: Exception) -> bool:
    """True when the tenant simply does not have this feature or object."""
    status = getattr(getattr(exc, "response", None), "status_code", None)
    return status in (401, 403, 404) or (
        status == 400 and any(marker in str(exc) for marker in _UNAVAILABLE_MARKERS)
    )


def _identify(item, resource_type: str) -> dict:
    """Give every record an id and a name so it stores like any other resource."""
    if not isinstance(item, dict):
        item = {"value": item}
    name = next(
        (item[k] for k in ("name", "controlGroup", "configKey", "username", "link") if item.get(k)),
        "",
    )
    ident = item.get("id")
    if ident in (None, ""):
        ident = name or hashlib.sha256(
            json.dumps(item, sort_keys=True, default=str).encode()
        ).hexdigest()[:16]
    return {**item, "id": str(ident), "name": str(name or ident)}


def _latest_version(versions: list) -> str:
    def key(version):
        return [int(p) if p.isdigit() else 0 for p in str(version).rsplit("/", 1)[-1].split(".")]

    return max(versions, key=key)


def _stable(item):
    """Sort lists the API returns in a different order on every call."""
    if isinstance(item, dict) and isinstance(item.get("versionDetails"), list):
        details = sorted(item["versionDetails"], key=lambda v: json.dumps(v, sort_keys=True))
        return {**item, "versionDetails": details}
    return item


def fetch_extra(client, spec: ExtraResource) -> list:
    path = f"{spec.base.format(customer_id=client.customer_id)}/{spec.path}"
    if spec.kind == "singleton":
        data = client.zpa_get(path)
        if not data:
            return []
        body = data if isinstance(data, dict) else {"items": data}
        # The wrapper wins: a setting called "id" or "name" must not rekey the row.
        return [{**body, "id": spec.resource_type, "name": spec.resource_type}]
    if spec.kind == "search":
        items = client.zpa_search_all(path)
    elif spec.kind == "predefined":
        versions = client.zpa_get(f"{path}/versions")
        if not versions:
            return []
        items = client.zpa_get_all(path, params={"version": _latest_version(versions)})
    else:
        items = client.zpa_get_all(path)
    return [_identify(_stable(item), spec.resource_type) for item in items]


def list_imported(tenant_id: int, resource_type: str) -> dict:
    """Return the imported records of one type, plus why there may be none."""
    from sqlalchemy import select

    from db.database import get_session
    from db.models import TenantConfig, ZPAResource
    from services import audit_service

    with get_session() as session:
        tenant = session.get(TenantConfig, tenant_id)
        status = None
        if tenant:
            status = (tenant.zpa_unavailable_resources or {}).get(resource_type)
            if resource_type in (tenant.zpa_disabled_resources or []):
                status = "unavailable"
        rows = session.execute(
            select(ZPAResource)
            .where(
                ZPAResource.tenant_id == tenant_id,
                ZPAResource.resource_type == resource_type,
                ZPAResource.is_deleted == False,  # noqa: E712
                ZPAResource.candidate_status == None,  # noqa: E711
            )
            .order_by(ZPAResource.name)
        ).scalars().all()
        items = [{"id": r.zpa_id, "name": r.name, "config": r.raw_config} for r in rows]

    audit_service.log(
        product="ZPA",
        operation="list_imported",
        action="READ",
        status="SUCCESS",
        tenant_id=tenant_id,
        resource_type=resource_type,
        details={"count": len(items), "source": "db"},
    )
    return {"status": status, "items": items}
