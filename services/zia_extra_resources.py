"""Import-only ZIA resource types.

These are read over direct HTTP (raw camelCase, so no SDK model drops fields) and
stored for visibility and tenant comparison.  Nothing pushes them: every type here
is part of the push service's SKIP_TYPES.

Paths were taken from zscaler-sdk-python 1.11.5.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from typing import List

_BASE = "/zia/api/v1"
_CHANNELS = (
    "PRINTING",
    "REMOVABLE_DRIVE_TRANSFER",
    "NETWORK_DRIVE_TRANSFER",
    "PERSONAL_CLOUD_STORAGE",
)


@dataclass(frozen=True)
class ExtraResource:
    resource_type: str
    path: str
    kind: str = "list"  # list | singleton | channel
    paged: bool = False


def _l(resource_type: str, path: str, paged: bool = False) -> ExtraResource:
    return ExtraResource(resource_type, path, paged=paged)


def _s(resource_type: str, path: str) -> ExtraResource:
    return ExtraResource(resource_type, path, kind="singleton")


def _c(resource_type: str, path: str) -> ExtraResource:
    return ExtraResource(resource_type, path, kind="channel")


EXTRA_RESOURCES: List[ExtraResource] = [
    # Threat protection
    _s("atp_settings", "cyberThreatProtection/advancedThreatSettings"),
    _s("atp_security_exceptions", "cyberThreatProtection/securityExceptions"),
    _s("atp_malicious_urls", "cyberThreatProtection/maliciousUrls"),
    _s("malware_policy", "cyberThreatProtection/malwarePolicy"),
    _s("malware_inspection", "cyberThreatProtection/atpMalwareInspection"),
    _s("malware_protocols", "cyberThreatProtection/atpMalwareProtocols"),
    _s("malware_settings", "cyberThreatProtection/malwareSettings"),
    _s("mobile_threat_settings", "mobileAdvanceThreatSettings"),
    _s("sandbox_settings", "behavioralAnalysisAdvancedSettings"),
    # Web policy
    _l("file_type_rule", "fileTypeRules"),
    _s("ftp_control_settings", "ftpSettings"),
    _l("http_header_profile", "httpHeaderProfile"),
    _l("http_header_action_profile", "httpHeaderActionProfile"),
    _l("custom_file_type", "customFileTypes", paged=True),
    _l("adaptive_access_profile", "adaptiveAccessProfiles"),
    _l("adaptive_access_profile_rule", "adaptiveAccessProfiles/profiles/rules"),
    _l("browser_isolation_profile", "browserIsolation/profiles"),
    # DLP / CASB
    _l("casb_dlp_rule", "casbDlpRules/all"),
    _l("casb_malware_rule", "casbMalwareRules/all"),
    _l("email_dlp_rule", "emailDlpRules"),
    _l("endpoint_dlp_rule", "endPointDlpRules"),
    _c("endpoint_dlp_resource", "dlpEndpointResource/{channel}"),
    _c("endpoint_dlp_resource_group", "endPointDlpResourceGroups/{channel}"),
    _l("dlp_icap_server", "icapServers"),
    _l("dlp_incident_receiver", "incidentReceiverServers"),
    _l("dlp_idm_profile", "idmprofile"),
    _l("dlp_edm_schema", "dlpExactDataMatchSchemas", paged=True),
    _l("dlp_notification_template", "dlpNotificationTemplates"),
    _s("web_dlp_global_options", "webDlpGlobalOptions"),
    # Network
    _l("ipv6_destination_group", "ipDestinationGroups/ipv6DestinationGroups"),
    _l("ipv6_source_group", "ipSourceGroups/ipv6SourceGroups"),
    _l("time_window", "timeWindows"),
    _l("dns_gateway", "dnsGateways", paged=True),
    _l("dns_application_group", "dnsApplicationGroups"),
    _l("zpa_gateway", "zpaGateways"),
    _s("ipv6_settings", "ipv6config"),
    _l("dns64_prefix", "ipv6config/dns64prefix"),
    _l("nat64_prefix", "ipv6config/nat64prefix", paged=True),
    _l("extranet", "extranet", paged=True),
    _l("dc_exclusion", "dcExclusions"),
    _l("vzen_cluster", "virtualZenClusters"),
    _l("vzen_node", "virtualZenNodes"),
    _l("dedicated_ip_gateway", "dedicatedIPGateways/lite"),
    # Administration / platform
    _s("authentication_settings", "authSettings"),
    _s("auth_exempted_urls", "authSettings/exemptedUrls"),
    _s("password_expiry_settings", "passwordExpiry/settings"),
    _s("end_user_notification", "eun"),
    _l("user_confirmation_template", "userConfirmation/globalDefaultTemplates"),
    _s("remote_assistance", "remoteAssistance"),
    _l("intermediate_ca_certificate", "intermediateCaCertificate"),
    _l("nss_server", "nssServers"),
    _l("nss_feed", "nssFeeds"),
    _l("nss_collector", "nssCollectors"),
    _l("alert_definition", "alertDefinitions"),
    _l("alert_rule", "alertRuleConfiguration/rules"),
    _l("alert_ueba_rule", "alertRuleConfiguration/uebaRules"),
    _l("alert_webhook", "alertRuleConfiguration/webhooks"),
    _l("alert_subscription", "alertSubscriptions"),
    _l("risk_profile", "riskProfiles"),
    _l("email_recipient_profile", "emailRecipientProfile", paged=True),
    _l("integration_partner", "integrationPartners"),
    _l("crowdstrike_endpoint", "integrationPartners/crowdStrike/endpoints"),
    _l("subscription", "subscriptions"),
    # Endpoint
    _l("endpoint_custom_app", "endPointApplications/customApps"),
    _l("endpoint_application_group", "endPointApplicationGroups"),
]

EXTRA_BY_TYPE = {r.resource_type: r for r in EXTRA_RESOURCES}
IMPORT_ONLY_TYPES = frozenset(EXTRA_BY_TYPE)

_SECRET_KEY = re.compile(
    r"secret|password|token|apikey|api_key|authorization|connectionheaders|privatekey", re.I
)


def redact(obj):
    """Replace credential values before they are hashed or stored.

    Booleans and numbers survive, so settings such as password expiry stay readable.
    """
    if isinstance(obj, list):
        return [redact(i) for i in obj]
    if not isinstance(obj, dict):
        return obj
    return {
        k: "***" if _SECRET_KEY.search(k) and v and isinstance(v, (str, list, dict)) else redact(v)
        for k, v in obj.items()
    }


def _as_records(data) -> list:
    if data is None:
        return []
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return [data]
    raise ValueError(f"unexpected response type {type(data).__name__}")


def _identify(item, prefix: str = "") -> dict:
    """Give every record an id and a name so it stores like any other resource."""
    if not isinstance(item, dict):
        item = {"value": item}
    name = item.get("name") or item.get("configuredName") or ""
    ident = item.get("id")
    if ident in (None, ""):
        ident = (
            name
            or hashlib.sha256(
                json.dumps(item, sort_keys=True, default=str).encode()
            ).hexdigest()[:16]
        )
    return {**item, "id": f"{prefix}{ident}", "name": str(name or ident)}


def fetch_extra(client, spec: ExtraResource) -> list:
    path = f"{_BASE}/{spec.path}"
    if spec.kind == "singleton":
        data = client.zia_get(path)
        body = data if isinstance(data, dict) else {"items": data}
        # The wrapper wins: a setting called "id" or "name" must not rekey the row.
        records = [{**body, "id": spec.resource_type, "name": spec.resource_type}]
    elif spec.kind == "channel":
        records = [
            _identify(item, prefix=f"{channel}:")
            for channel in _CHANNELS
            for item in _as_records(client.zia_get(path.format(channel=channel)))
        ]
    else:
        data = client.zia_get_all(path) if spec.paged else client.zia_get(path)
        records = [_identify(item) for item in _as_records(data)]
    return redact(records)


def list_imported(tenant_id: int, resource_type: str) -> dict:
    """Return the imported records of one type, plus why there may be none."""
    from sqlalchemy import select

    from db.database import get_session
    from db.models import TenantConfig, ZIAResource
    from services import audit_service

    with get_session() as session:
        tenant = session.get(TenantConfig, tenant_id)
        status = (tenant.zia_unavailable_resources or {}).get(resource_type) if tenant else None
        rows = session.execute(
            select(ZIAResource)
            .where(
                ZIAResource.tenant_id == tenant_id,
                ZIAResource.resource_type == resource_type,
                ZIAResource.is_deleted == False,  # noqa: E712
                ZIAResource.candidate_status == None,  # noqa: E711
            )
            .order_by(ZIAResource.name)
        ).scalars().all()
        items = [{"id": r.zia_id, "name": r.name, "config": r.raw_config} for r in rows]

    audit_service.log(
        product="ZIA",
        operation="list_imported",
        action="READ",
        status="SUCCESS",
        tenant_id=tenant_id,
        resource_type=resource_type,
        details={"count": len(items), "source": "db"},
    )
    return {"status": status, "items": items}
