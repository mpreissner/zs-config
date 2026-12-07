import json
import re
import time
from typing import Dict, List, Optional

import requests
from zscaler import ZscalerClient

from .auth import ZscalerAuth

# ── ZPA SDK ServiceEdge class-level patch ─────────────────────────────────────
# The SDK's `service_edges` property creates a new ServiceEdgeControllerAPI
# instance on every access. That class references `self._zpa` but the attribute
# does not exist on the instance, causing AttributeError on every call.
# Patching the class at import time (instance-level patching doesn't work because
# the @property returns a fresh instance on each access).
try:
    from zscaler.zpa.service_edges import ServiceEdgeControllerAPI as _SECA

    if not hasattr(_SECA, "_zpa") or not isinstance(getattr(_SECA, "_zpa", None), property):
        _SECA._zpa = property(lambda self: self._zpa_base_endpoint)
except Exception:
    pass  # SDK not installed or class moved — fail gracefully at call-time


def _unwrap(result, resp, err):
    if err:
        raise RuntimeError(str(err))
    return result


# ZPA's largest page size. Without it the API serves 20 per page, and each page
# is a separate request: where a list is ordered by a key that is not unique
# (SCIM groups by modification time, which a provisioning batch shares), two
# requests can disagree about the order of the ties, so a walk repeats some
# objects and skips others. One page of 500 keeps nearly every tenant to a
# single request.
_MAX_PAGE_SIZE = 500


def _list_params(**extra) -> dict:
    # A fresh dict per call: the SDK writes the next page number into it.
    return {"pagesize": _MAX_PAGE_SIZE, **extra}


def _unwrap_all(result, resp, err):
    """_unwrap for a list call: follow the response through every page.

    An SDK list method returns only the first page it is asked for; the rest
    come from resp.next(). Without this, any resource type with more objects
    than one page is silently truncated.
    """
    items = list(_unwrap(result, resp, err) or [])
    while resp is not None and resp.has_next():
        page, resp, err = resp.next()
        items.extend(_unwrap(page, resp, err) or [])
    return items


def _to_dicts(items) -> list:
    if not items:
        return []
    raw = [
        i if isinstance(i, dict) else (i.as_dict() if hasattr(i, "as_dict") else vars(i))
        for i in items
    ]
    # Round-trip through JSON to coerce any non-serializable SDK types (e.g. packaging.version.Version)
    # to their string representations before the caller stores them in the database.
    return json.loads(json.dumps(raw, default=str))


def _to_dict(item) -> dict:
    if item is None:
        return {}
    if isinstance(item, dict):
        return item
    if hasattr(item, "as_dict"):
        return item.as_dict()
    return vars(item)


class ZPAClient:
    """SDK adapter for the Zscaler Private Access (ZPA) API.

    Wraps zscaler-sdk-python behind the same method signatures as the
    original hand-rolled HTTP client so all callers remain unchanged.
    """

    # ── Direct HTTP (types read as raw camelCase) ──────────────────────

    def _zpa_request(self, method: str, path: str, params=None, json_body=None):
        """Authenticated request that retries 429 up to 3 times.

        The error message carries the response body so callers can tell an
        unentitled feature from a real failure.
        """
        url = f"{self._oneapi_base_url}{path}"
        for attempt in range(4):
            # A token failure carries an HTTP status too; rewrap it so it is not
            # mistaken for this endpoint being unavailable to the tenant.
            try:
                token = self.auth.get_token()
            except requests.RequestException as exc:
                raise RuntimeError(f"token request failed: {exc}") from exc
            resp = requests.request(
                method,
                url,
                headers={"Authorization": f"Bearer {token}"},
                params=params,
                json=json_body,
                timeout=30,
            )
            if resp.status_code != 429 or attempt == 3:
                break
            # Retry-After may arrive as "13" or "13s".
            wait = re.match(r"\d+", resp.headers.get("Retry-After", ""))
            time.sleep(int(wait.group()) if wait else 2 ** (attempt + 1))
        if not resp.ok:
            raise requests.HTTPError(f"{resp.status_code} Error: {resp.text[:300]}", response=resp)
        return resp.json() if resp.content else None

    def zpa_get(self, path: str, params=None):
        return self._zpa_request("GET", path, params=params)

    def zpa_get_all(self, path: str, params=None) -> list:
        """GET every page of a list endpoint, whether or not it wraps its pages."""
        items: list = []
        page = 1
        while True:
            data = self.zpa_get(path, {**(params or {}), "page": page, "pagesize": _MAX_PAGE_SIZE})
            if isinstance(data, list):
                return data
            if not isinstance(data, dict) or not ({"list", "totalPages"} & data.keys()):
                raise ValueError(f"expected a list from {path}")
            items.extend(data.get("list") or [])
            if page >= int(data.get("totalPages") or 0):
                return items
            page += 1

    def zpa_search_all(self, path: str) -> list:
        """POST search endpoints that are the only way to list their objects."""
        items: list = []
        page = 1
        while True:
            body = {
                "sortBy": {"sortName": "name", "sortOrder": "ASC"},
                "pageBy": {"page": page, "pageSize": 100, "validPage": 0, "validPageSize": 0},
            }
            data = self._zpa_request("POST", path, json_body=body) or {}
            items.extend(data.get("list") or [])
            if page >= int(data.get("totalPages") or 0):
                return items
            page += 1

    def __init__(
        self,
        auth: ZscalerAuth,
        customer_id: str,
        oneapi_base_url: str = "https://api.zsapi.net",
    ):
        self.auth = auth
        self._oneapi_base_url = oneapi_base_url.rstrip("/")
        self.customer_id = customer_id
        sdk_config = {
            "clientId": auth.client_id,
            "clientSecret": auth.client_secret,
            "vanityDomain": auth.vanity_domain,
            "customerId": customer_id,
        }
        # GovCloud: the SDK resolves the ZIdentity token host, the OneAPI
        # gateway and the ZPA config host from this single key.
        if auth.sdk_cloud:
            sdk_config["cloud"] = auth.sdk_cloud
        self._sdk = ZscalerClient(sdk_config)

    # ------------------------------------------------------------------
    # Certificates
    # ------------------------------------------------------------------

    def list_certificates(self, page: int = 1, page_size: int = 500) -> List[Dict]:
        result, resp, err = self._sdk.zpa.certificates.list_certificates(
            query_params={"pagesize": page_size}
        )
        return _to_dicts(_unwrap_all(result, resp, err))

    def list_issued_certificates(self) -> List[Dict]:
        result, resp, err = self._sdk.zpa.certificates.list_issued_certificates(
            query_params=_list_params()
        )
        return _to_dicts(_unwrap_all(result, resp, err))

    def get_certificate(self, cert_id: str) -> Optional[Dict]:
        try:
            result, resp, err = self._sdk.zpa.certificates.get_certificate(cert_id)
            return _to_dict(_unwrap(result, resp, err))
        except Exception:
            return None

    def upload_certificate(self, name: str, cert_blob: str, description: str = "") -> Dict:
        result, resp, err = self._sdk.zpa.certificates.add_certificate(
            name=name, pem=cert_blob, description=description
        )
        return _to_dict(_unwrap(result, resp, err))

    def delete_certificate(self, cert_id: str) -> bool:
        result, resp, err = self._sdk.zpa.certificates.delete_certificate(cert_id)
        _unwrap(result, resp, err)
        return True

    # ------------------------------------------------------------------
    # Application Segments
    # ------------------------------------------------------------------

    def list_applications(self, app_type: str = "BROWSER_ACCESS") -> List[Dict]:
        result, resp, err = self._sdk.zpa.application_segment.list_segments(
            query_params=_list_params()
        )
        return _to_dicts(_unwrap_all(result, resp, err))

    def get_application(self, app_id: str) -> Dict:
        result, resp, err = self._sdk.zpa.application_segment.get_segment(app_id)
        return _to_dict(_unwrap(result, resp, err))

    def update_application(self, app_id: str, config: Dict) -> bool:
        result, resp, err = self._sdk.zpa.application_segment.update_segment(app_id, **config)
        _unwrap(result, resp, err)
        return True

    def create_application(self, **kwargs) -> Dict:
        result, resp, err = self._sdk.zpa.application_segment.add_segment(**kwargs)
        return _to_dict(_unwrap(result, resp, err))

    def delete_application(self, app_id: str) -> bool:
        result, resp, err = self._sdk.zpa.application_segment.delete_segment(app_id)
        _unwrap(result, resp, err)
        return True

    def enable_application(self, app_id: str) -> bool:
        config = self.get_application(app_id)
        config["enabled"] = True
        # The GET response contains both tcp_port_range and tcp_port_ranges;
        # passing both to the SDK raises a conflict error — strip the plural forms.
        config.pop("tcp_port_ranges", None)
        config.pop("udp_port_ranges", None)
        return self.update_application(app_id, config)

    def disable_application(self, app_id: str) -> bool:
        config = self.get_application(app_id)
        config["enabled"] = False
        config.pop("tcp_port_ranges", None)
        config.pop("udp_port_ranges", None)
        return self.update_application(app_id, config)

    # ------------------------------------------------------------------
    # PRA Portals
    # ------------------------------------------------------------------

    def list_pra_portals(self) -> List[Dict]:
        result, resp, err = self._sdk.zpa.pra_portal.list_portals(query_params=_list_params())
        return _to_dicts(_unwrap_all(result, resp, err))

    def get_pra_portal(self, portal_id: str) -> Dict:
        result, resp, err = self._sdk.zpa.pra_portal.get_portal(portal_id)
        return _to_dict(_unwrap(result, resp, err))

    def update_pra_portal(self, portal_id: str, config: Dict) -> bool:
        result, resp, err = self._sdk.zpa.pra_portal.update_portal(portal_id, **config)
        _unwrap(result, resp, err)
        return True

    def create_pra_portal(self, **kwargs) -> Dict:
        result, resp, err = self._sdk.zpa.pra_portal.add_portal(**kwargs)
        return _to_dict(_unwrap(result, resp, err))

    def delete_pra_portal(self, portal_id: str) -> bool:
        result, resp, err = self._sdk.zpa.pra_portal.delete_portal(portal_id)
        _unwrap(result, resp, err)
        return True

    # ------------------------------------------------------------------
    # User Portals
    # ------------------------------------------------------------------

    def list_user_portals(self) -> List[Dict]:
        result, resp, err = self._sdk.zpa.user_portal_controller.list_user_portals(
            query_params=_list_params()
        )
        return _to_dicts(_unwrap_all(result, resp, err))

    def get_user_portal(self, portal_id: str) -> Dict:
        result, resp, err = self._sdk.zpa.user_portal_controller.get_user_portal(portal_id)
        return _to_dict(_unwrap(result, resp, err))

    def create_user_portal(self, **kwargs) -> Dict:
        result, resp, err = self._sdk.zpa.user_portal_controller.add_user_portal(**kwargs)
        return _to_dict(_unwrap(result, resp, err))

    def update_user_portal(self, portal_id: str, config: Dict) -> bool:
        result, resp, err = self._sdk.zpa.user_portal_controller.update_user_portal(
            portal_id, **config
        )
        _unwrap(result, resp, err)
        return True

    def delete_user_portal(self, portal_id: str) -> bool:
        result, resp, err = self._sdk.zpa.user_portal_controller.delete_user_portal(portal_id)
        _unwrap(result, resp, err)
        return True

    # ------------------------------------------------------------------
    # Privileged Credentials
    # ------------------------------------------------------------------

    def list_credentials(self) -> List[Dict]:
        result, resp, err = self._sdk.zpa.pra_credential.list_credentials(
            query_params=_list_params()
        )
        return _to_dicts(_unwrap_all(result, resp, err))

    # ------------------------------------------------------------------
    # Segment Groups
    # ------------------------------------------------------------------

    def list_segment_groups(self) -> List[Dict]:
        result, resp, err = self._sdk.zpa.segment_groups.list_groups(query_params=_list_params())
        return _to_dicts(_unwrap_all(result, resp, err))

    def create_segment_group(self, name: str, enabled: bool = True) -> Dict:
        result, resp, err = self._sdk.zpa.segment_groups.add_group(name=name, enabled=enabled)
        return _to_dict(_unwrap(result, resp, err))

    def create_segment_group_full(self, **kwargs) -> Dict:
        result, resp, err = self._sdk.zpa.segment_groups.add_group(**kwargs)
        return _to_dict(_unwrap(result, resp, err))

    def update_segment_group(self, group_id: str, config: Dict) -> bool:
        result, resp, err = self._sdk.zpa.segment_groups.update_group(group_id, **config)
        _unwrap(result, resp, err)
        return True

    def delete_segment_group(self, group_id: str) -> bool:
        result, resp, err = self._sdk.zpa.segment_groups.delete_group(group_id)
        _unwrap(result, resp, err)
        return True

    # ------------------------------------------------------------------
    # Server Groups
    # ------------------------------------------------------------------

    def list_server_groups(self) -> List[Dict]:
        result, resp, err = self._sdk.zpa.server_groups.list_groups(query_params=_list_params())
        return _to_dicts(_unwrap_all(result, resp, err))

    def create_server_group(self, name: str, enabled: bool = True) -> Dict:
        result, resp, err = self._sdk.zpa.server_groups.add_group(name=name, enabled=enabled)
        return _to_dict(_unwrap(result, resp, err))

    def create_server_group_full(self, **kwargs) -> Dict:
        result, resp, err = self._sdk.zpa.server_groups.add_group(**kwargs)
        return _to_dict(_unwrap(result, resp, err))

    def update_server_group(self, group_id: str, config: Dict) -> bool:
        result, resp, err = self._sdk.zpa.server_groups.update_group(group_id, **config)
        _unwrap(result, resp, err)
        return True

    def delete_server_group(self, group_id: str) -> bool:
        result, resp, err = self._sdk.zpa.server_groups.delete_group(group_id)
        _unwrap(result, resp, err)
        return True

    # ------------------------------------------------------------------
    # App Connectors & Connector Groups
    # ------------------------------------------------------------------

    def list_connector_groups(self) -> List[Dict]:
        result, resp, err = self._sdk.zpa.app_connector_groups.list_connector_groups(
            query_params=_list_params()
        )
        return _to_dicts(_unwrap_all(result, resp, err))

    def list_connectors(self) -> List[Dict]:
        result, resp, err = self._sdk.zpa.app_connectors.list_connectors(
            query_params=_list_params()
        )
        return _to_dicts(_unwrap_all(result, resp, err))

    # Connectors
    def get_connector(self, connector_id: str) -> Dict:
        result, resp, err = self._sdk.zpa.app_connectors.get_connector(connector_id)
        return _to_dict(_unwrap(result, resp, err))

    def update_connector(self, connector_id: str, config: Dict) -> bool:
        result, resp, err = self._sdk.zpa.app_connectors.update_connector(connector_id, **config)
        _unwrap(result, resp, err)
        return True

    def delete_connector(self, connector_id: str) -> bool:
        result, resp, err = self._sdk.zpa.app_connectors.delete_connector(connector_id)
        _unwrap(result, resp, err)
        return True

    # Connector Groups
    def get_connector_group(self, group_id: str) -> Dict:
        result, resp, err = self._sdk.zpa.app_connector_groups.get_connector_group(group_id)
        return _to_dict(_unwrap(result, resp, err))

    def create_connector_group(self, **kwargs) -> Dict:
        result, resp, err = self._sdk.zpa.app_connector_groups.add_connector_group(**kwargs)
        return _to_dict(_unwrap(result, resp, err))

    def update_connector_group(self, group_id: str, config: Dict) -> bool:
        result, resp, err = self._sdk.zpa.app_connector_groups.update_connector_group(
            group_id, **config
        )
        _unwrap(result, resp, err)
        return True

    def delete_connector_group(self, group_id: str) -> bool:
        result, resp, err = self._sdk.zpa.app_connector_groups.delete_connector_group(group_id)
        _unwrap(result, resp, err)
        return True

    # ------------------------------------------------------------------
    # IdP / SAML / SCIM
    # ------------------------------------------------------------------

    def list_idp(self) -> List[Dict]:
        result, resp, err = self._sdk.zpa.idp.list_idps(query_params=_list_params())
        return _to_dicts(_unwrap_all(result, resp, err))

    def list_saml_attributes(self, idp_id: Optional[str] = None) -> List[Dict]:
        result, resp, err = self._sdk.zpa.saml_attributes.list_saml_attributes(
            query_params=_list_params()
        )
        return _to_dicts(_unwrap_all(result, resp, err))

    def list_scim_groups(self, idp_id: str) -> List[Dict]:
        # Ordered by modification time by default, which ties across a
        # provisioning batch; id is unique and this endpoint honours sort_by
        # (most other ZPA list endpoints ignore it, and app connectors reject it).
        result, resp, err = self._sdk.zpa.scim_groups.list_scim_groups(
            idp_id, query_params=_list_params(sort_by="id", sort_order="ASC")
        )
        return _to_dicts(_unwrap_all(result, resp, err))

    def list_scim_attributes(self, idp_id: str) -> List[Dict]:
        result, resp, err = self._sdk.zpa.scim_attributes.list_scim_attributes(
            idp_id, query_params=_list_params()
        )
        return _to_dicts(_unwrap_all(result, resp, err))

    # ------------------------------------------------------------------
    # Microtenants
    # ------------------------------------------------------------------

    def list_microtenants(self) -> List[Dict]:
        result, resp, err = self._sdk.zpa.microtenants.list_microtenants(
            query_params=_list_params()
        )
        return _to_dicts(_unwrap_all(result, resp, err))

    # ------------------------------------------------------------------
    # Enrollment Certificates
    # ------------------------------------------------------------------

    def list_enrollment_certificates(self) -> List[Dict]:
        result, resp, err = self._sdk.zpa.enrollment_certificates.list_enrolment(
            query_params=_list_params()
        )
        return _to_dicts(_unwrap_all(result, resp, err))

    # ------------------------------------------------------------------
    # Policy Sets
    # ------------------------------------------------------------------

    def list_policy_rules(self, policy_type: str) -> List[Dict]:
        result, resp, err = self._sdk.zpa.policies.list_rules(
            policy_type, query_params=_list_params()
        )
        return _to_dicts(_unwrap_all(result, resp, err))

    def get_policy_set(self, policy_type: str) -> Dict:
        result, resp, err = self._sdk.zpa.policies.get_policy(policy_type)
        return _to_dict(_unwrap(result, resp, err))

    def get_policy_rule(self, policy_type: str, rule_id: str) -> Dict:
        result, resp, err = self._sdk.zpa.policies.get_rule(policy_type, rule_id)
        return _to_dict(_unwrap(result, resp, err))

    def update_policy_rule(self, policy_type: str, rule_id: str, config: Dict) -> bool:
        result, resp, err = self._sdk.zpa.policies.update_rule(policy_type, rule_id, **config)
        _unwrap(result, resp, err)
        return True

    def create_access_rule(self, name: str, action: str, **kwargs) -> Dict:
        result, resp, err = self._sdk.zpa.policies.add_access_rule(
            name=name, action=action, **kwargs
        )
        return _to_dict(_unwrap(result, resp, err))

    def update_access_rule(self, rule_id: str, name: str, action: str, **kwargs) -> Dict:
        result, resp, err = self._sdk.zpa.policies.update_rule(
            "access", rule_id, name=name, action=action, **kwargs
        )
        return _to_dict(_unwrap(result, resp, err))

    def delete_access_rule(self, rule_id: str) -> None:
        _, _, err = self._sdk.zpa.policies.delete_rule("access", rule_id)
        if err:
            raise RuntimeError(str(err))

    def bulk_reorder_access_rules(self, rule_ids: List[str]) -> None:
        _, _, err = self._sdk.zpa.policies.bulk_reorder_rules("access", rule_ids)
        if err:
            raise RuntimeError(str(err))

    def delete_policy_rule(self, policy_type: str, rule_id: str) -> bool:
        result, resp, err = self._sdk.zpa.policies.delete_rule(policy_type, rule_id)
        _unwrap(result, resp, err)
        return True

    # ------------------------------------------------------------------
    # PRA Consoles
    # ------------------------------------------------------------------

    def list_pra_consoles(self) -> List[Dict]:
        result, resp, err = self._sdk.zpa.pra_console.list_consoles(query_params=_list_params())
        return _to_dicts(_unwrap_all(result, resp, err))

    def get_pra_console(self, console_id: str) -> Dict:
        result, resp, err = self._sdk.zpa.pra_console.get_console(console_id)
        return _to_dict(_unwrap(result, resp, err))

    def create_pra_console(self, **kwargs) -> Dict:
        result, resp, err = self._sdk.zpa.pra_console.add_console(**kwargs)
        return _to_dict(_unwrap(result, resp, err))

    def update_pra_console(self, console_id: str, config: Dict) -> bool:
        result, resp, err = self._sdk.zpa.pra_console.update_console(console_id, **config)
        _unwrap(result, resp, err)
        return True

    def delete_pra_console(self, console_id: str) -> bool:
        result, resp, err = self._sdk.zpa.pra_console.delete_console(console_id)
        _unwrap(result, resp, err)
        return True

    # ------------------------------------------------------------------
    # Service Edge Groups
    # ------------------------------------------------------------------

    def list_service_edge_groups(self) -> List[Dict]:
        result, resp, err = self._sdk.zpa.service_edge_group.list_service_edge_groups(
            query_params=_list_params()
        )
        return _to_dicts(_unwrap_all(result, resp, err))

    # ------------------------------------------------------------------
    # Service Edges
    # ------------------------------------------------------------------

    def list_service_edges(self) -> List[Dict]:
        result, resp, err = self._sdk.zpa.service_edges.list_service_edges(
            query_params=_list_params()
        )
        return _to_dicts(_unwrap_all(result, resp, err))

    def get_service_edge(self, service_edge_id: str) -> Dict:
        result, resp, err = self._sdk.zpa.service_edges.get_service_edge(service_edge_id)
        return _to_dict(_unwrap(result, resp, err))

    def update_service_edge(self, service_edge_id: str, config: Dict) -> bool:
        result, resp, err = self._sdk.zpa.service_edges.update_service_edge(
            service_edge_id, **config
        )
        _unwrap(result, resp, err)
        return True

    # ------------------------------------------------------------------
    # Servers
    # ------------------------------------------------------------------

    def list_servers(self) -> List[Dict]:
        result, resp, err = self._sdk.zpa.servers.list_servers(query_params=_list_params())
        return _to_dicts(_unwrap_all(result, resp, err))

    # ------------------------------------------------------------------
    # Posture Profiles
    # ------------------------------------------------------------------

    def list_posture_profiles(self) -> List[Dict]:
        result, resp, err = self._sdk.zpa.posture_profiles.list_posture_profiles(
            query_params=_list_params()
        )
        return _to_dicts(_unwrap_all(result, resp, err))

    # ------------------------------------------------------------------
    # Machine Groups
    # ------------------------------------------------------------------

    def list_machine_groups(self) -> List[Dict]:
        result, resp, err = self._sdk.zpa.machine_groups.list_machine_groups(
            query_params=_list_params()
        )
        return _to_dicts(_unwrap_all(result, resp, err))

    # ------------------------------------------------------------------
    # Trusted Networks
    # ------------------------------------------------------------------

    def list_trusted_networks(self) -> List[Dict]:
        result, resp, err = self._sdk.zpa.trusted_networks.list_trusted_networks(
            query_params=_list_params()
        )
        return _to_dicts(_unwrap_all(result, resp, err))

    # ------------------------------------------------------------------
    # LSS Configs
    # ------------------------------------------------------------------

    def list_lss_configs(self) -> List[Dict]:
        result, resp, err = self._sdk.zpa.lss.list_configs(query_params=_list_params())
        return _to_dicts(_unwrap_all(result, resp, err))
