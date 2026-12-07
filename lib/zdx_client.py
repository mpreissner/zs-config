"""ZDX (Zscaler Digital Experience) API client.

Requests go through the zscaler-sdk-python request executor (auth, retry and
rate-limit backoff), but responses are returned as the API's raw JSON.  The SDK's
ZDX service layer is bypassed for two reasons:

* it camel-cases query parameter names it does not special-case (``user_ids`` ->
  ``userIds``) and the API silently ignores names it does not know;
* several of its response models drop or mis-parse fields.

OneAPI endpoint base: /zdx/v1
"""

import json
import re
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from zscaler import ZscalerClient

from .auth import ZscalerAuth

BASE = "/zdx/v1"

# The API allows 30 requests a minute, so a single listing must not run away.
MAX_PAGES = 10


class ZdxApiError(RuntimeError):
    """A ZDX request the API refused or could not serve."""

    def __init__(self, status: Optional[int], message: str):
        super().__init__(f"{status}: {message}" if status else message)
        self.status = status
        self.message = message


def _api_error(err) -> ZdxApiError:
    """Reduce an SDK error to its status and the API's own message."""
    text = str(err)
    start = text.find("{")
    if start >= 0:
        try:
            body = json.loads(text[start : text.rfind("}") + 1])
            return ZdxApiError(body.get("status"), body.get("message") or "ZDX request failed")
        except (ValueError, AttributeError):
            pass
    match = re.match(r"\s*(\d{3})\b", text)
    return ZdxApiError(int(match[1]) if match else None, "ZDX request failed")


def _as_list(body: Any) -> List:
    if isinstance(body, list):
        return body
    return [body] if body else []


def flatten_health(categories: List[Dict]) -> List[Dict]:
    """Latest non-negative value of every health series, as {metric, value, unit}."""
    flat: List[Dict] = []
    for cat in categories:
        category = cat.get("category") or ""
        for inst in cat.get("instances") or []:
            for m in inst.get("metrics") or []:
                datapoints = m.get("datapoints") or []
                value = next(
                    (dp["value"] for dp in reversed(datapoints) if dp.get("value", -1) >= 0),
                    None,
                )
                flat.append(
                    {
                        "metric": f"{category}.{m.get('metric', '')}",
                        "value": value,
                        "unit": m.get("unit") or "",
                    }
                )
    return flat


class ZDXClient:
    """Client for the Zscaler Digital Experience (ZDX) API."""

    def __init__(self, auth: ZscalerAuth):
        sdk_config = {
            "clientId": auth.client_id,
            "clientSecret": auth.client_secret,
            "vanityDomain": auth.vanity_domain,
        }
        if auth.sdk_cloud:
            sdk_config["cloud"] = auth.sdk_cloud
        self._sdk = ZscalerClient(sdk_config)
        self._executor = self._sdk.zdx.devices._request_executor
        # Send query parameter names as written (this instance only).
        self._executor._prepare_params = lambda service_type, endpoint, params, body: params

    # ------------------------------------------------------------------
    # Transport
    # ------------------------------------------------------------------

    def _request(
        self,
        method: str,
        path: str,
        params: Optional[dict] = None,
        body: Optional[dict] = None,
    ) -> Any:
        request, err = self._executor.create_request(
            method=method,
            endpoint=f"{BASE}{path}",
            body=body or {},
            params={k: v for k, v in (params or {}).items() if v not in (None, "")},
        )
        if err:
            raise _api_error(err)
        response, err = self._executor.execute(request)
        if err:
            raise _api_error(err)
        if method == "DELETE" or response is None:
            return None
        return response.get_body()

    def _get(self, path: str, params: Optional[dict] = None) -> Any:
        return self._request("GET", path, params)

    def _paged(self, path: str, key: str, params: dict) -> Tuple[List[Dict], bool]:
        """Follow next_offset. Returns (items, truncated)."""
        params = dict(params)
        items: List[Dict] = []
        for _ in range(MAX_PAGES):
            body = self._get(path, params) or {}
            page = body.get(key) or []
            items.extend(page)
            offset = body.get("next_offset")
            if not offset or not page or offset == params.get("offset"):
                return items, False
            params["offset"] = offset
        return items, True

    @staticmethod
    def _window(hours: Optional[int], filters: Optional[dict] = None) -> dict:
        """Query parameters for the last `hours` hours plus any filters.

        The API takes epoch `from`/`to` and names the department and location
        filters `dept` and `loc`; unknown names are silently ignored.
        """
        names = {"department_id": "dept", "location_id": "loc"}
        params = {names.get(k, k): v for k, v in (filters or {}).items()}
        if hours:
            now = int(time.time())
            params.update({"from": now - hours * 3600, "to": now})
        return params

    # ------------------------------------------------------------------
    # Administration
    # ------------------------------------------------------------------

    def list_departments(self, hours: int = 2) -> List[Dict]:
        return _as_list(self._get("/administration/departments", self._window(hours)))

    def list_locations(self, hours: int = 2) -> List[Dict]:
        return _as_list(self._get("/administration/locations", self._window(hours)))

    # ------------------------------------------------------------------
    # Devices
    # ------------------------------------------------------------------

    def list_devices_page(
        self, hours: int = 2, filters: Optional[dict] = None
    ) -> Tuple[List[Dict], bool]:
        return self._paged("/devices", "devices", self._window(hours, filters))

    def list_devices(self, search: Optional[str] = None, hours: int = 2) -> List[Dict]:
        """Devices seen in the window; search is an email address or part of a name."""
        search = (search or "").strip()
        is_email = "@" in search
        items, _ = self.list_devices_page(hours, {"emails": search} if is_email else None)
        if search and not is_email:
            needle = search.lower()
            items = [d for d in items if needle in str(d.get("name", "")).lower()]
        return items

    def get_device(self, device_id: str, hours: Optional[int] = None) -> Dict:
        return self._get(f"/devices/{device_id}", self._window(hours)) or {}

    def get_health_categories(self, device_id: str, hours: int) -> List[Dict]:
        return _as_list(self._get(f"/devices/{device_id}/health-metrics", self._window(hours)))

    def get_device_health(self, device_id: str, hours: int) -> Dict:
        raw = self.get_health_categories(device_id, hours)
        return {"metrics": flatten_health(raw), "raw": raw}

    def get_device_events(self, device_id: str, hours: int) -> List[Dict]:
        return _as_list(self._get(f"/devices/{device_id}/events", self._window(hours)))

    def list_device_apps(self, device_id: str, hours: int) -> List[Dict]:
        return _as_list(self._get(f"/devices/{device_id}/apps", self._window(hours)))

    def get_device_app(self, device_id: str, app_id: str, hours: int) -> List[Dict]:
        return _as_list(self._get(f"/devices/{device_id}/apps/{app_id}", self._window(hours)))

    def list_web_probes(self, device_id: str, app_id: str, hours: int) -> List[Dict]:
        return _as_list(
            self._get(f"/devices/{device_id}/apps/{app_id}/web-probes", self._window(hours))
        )

    def get_web_probe(self, device_id: str, app_id: str, probe_id: str, hours: int) -> List[Dict]:
        return _as_list(
            self._get(
                f"/devices/{device_id}/apps/{app_id}/web-probes/{probe_id}", self._window(hours)
            )
        )

    def list_cloudpath_probes(self, device_id: str, app_id: str, hours: int) -> List[Dict]:
        return _as_list(
            self._get(f"/devices/{device_id}/apps/{app_id}/cloudpath-probes", self._window(hours))
        )

    def get_cloudpath_probe(
        self, device_id: str, app_id: str, probe_id: str, hours: int
    ) -> List[Dict]:
        return _as_list(
            self._get(
                f"/devices/{device_id}/apps/{app_id}/cloudpath-probes/{probe_id}",
                self._window(hours),
            )
        )

    def get_cloudpath(self, device_id: str, app_id: str, probe_id: str, hours: int) -> List[Dict]:
        return _as_list(
            self._get(
                f"/devices/{device_id}/apps/{app_id}/cloudpath-probes/{probe_id}/cloudpath",
                self._window(hours),
            )
        )

    # ------------------------------------------------------------------
    # Users
    # ------------------------------------------------------------------

    def list_users_page(
        self, hours: Optional[int] = None, filters: Optional[dict] = None
    ) -> Tuple[List[Dict], bool]:
        return self._paged("/users", "users", self._window(hours, filters))

    def list_users(self, search: Optional[str] = None, hours: Optional[int] = None) -> List[Dict]:
        """Active users; search matches part of the name or email."""
        items, _ = self.list_users_page(hours)
        needle = (search or "").strip().lower()
        if not needle:
            return items
        return [
            u
            for u in items
            if needle in str(u.get("name", "")).lower()
            or needle in str(u.get("email", "")).lower()
        ]

    def get_user(self, user_id: str, hours: Optional[int] = None) -> Dict:
        return self._get(f"/users/{user_id}", self._window(hours)) or {}

    # ------------------------------------------------------------------
    # Applications
    # ------------------------------------------------------------------

    def list_apps(self, hours: int = 2, filters: Optional[dict] = None) -> List[Dict]:
        return _as_list(self._get("/apps", self._window(hours, filters)))

    def get_app(self, app_id: str, hours: int, filters: Optional[dict] = None) -> Dict:
        return self._get(f"/apps/{app_id}", self._window(hours, filters)) or {}

    def get_app_score(self, app_id: str, hours: int, filters: Optional[dict] = None) -> List[Dict]:
        return _as_list(self._get(f"/apps/{app_id}/score", self._window(hours, filters)))

    def get_app_metrics(
        self, app_id: str, hours: int, filters: Optional[dict] = None
    ) -> List[Dict]:
        return _as_list(self._get(f"/apps/{app_id}/metrics", self._window(hours, filters)))

    def list_app_users(
        self, app_id: str, hours: int, filters: Optional[dict] = None
    ) -> Tuple[List[Dict], bool]:
        return self._paged(f"/apps/{app_id}/users", "users", self._window(hours, filters))

    # ------------------------------------------------------------------
    # Alerts
    # ------------------------------------------------------------------

    def list_alerts(
        self, historical: bool, hours: int, filters: Optional[dict] = None
    ) -> Tuple[List[Dict], bool]:
        if historical:
            return self._paged("/alerts/historical", "alerts", self._window(hours, filters))
        return self._paged("/alerts/ongoing", "alerts", self._window(None, filters))

    def get_alert(self, alert_id: str) -> Dict:
        return self._get(f"/alerts/{alert_id}") or {}

    def list_alert_devices(self, alert_id: str, hours: int) -> Tuple[List[Dict], bool]:
        return self._paged(f"/alerts/{alert_id}/affected_devices", "devices", self._window(hours))

    # ------------------------------------------------------------------
    # Software inventory
    # ------------------------------------------------------------------

    def list_software(self, filters: Optional[dict] = None) -> Tuple[List[Dict], bool]:
        return self._paged("/inventory/software", "software", self._window(None, filters))

    def list_software_installs(
        self, software_key: str, filters: Optional[dict] = None
    ) -> Tuple[List[Dict], bool]:
        return self._paged(
            f"/inventory/software/{quote(software_key, safe='')}", "software", self._window(None, filters)
        )

    # ------------------------------------------------------------------
    # Deep trace
    # ------------------------------------------------------------------

    def list_deep_traces(self, device_id: str) -> List[Dict]:
        return _as_list(self._get(f"/devices/{device_id}/deeptraces"))

    def get_deep_trace(self, device_id: str, trace_id: str) -> Dict:
        return self._get(f"/devices/{device_id}/deeptraces/{trace_id}") or {}

    def get_deep_trace_result(self, device_id: str, trace_id: str, section: str) -> Any:
        """section: webprobe-metrics, cloudpath, health-metrics, events or top-processes."""
        return self._get(f"/devices/{device_id}/deeptraces/{trace_id}/{section}")

    def start_deep_trace(
        self,
        device_id: str,
        session_name: str,
        app_id: Optional[str] = None,
        web_probe_id: Optional[str] = None,
        cloudpath_probe_id: Optional[str] = None,
        session_length_minutes: int = 5,
        probe_device: bool = True,
    ) -> Dict:
        body: dict = {
            "session_name": session_name,
            "session_length_minutes": session_length_minutes,
            "probe_device": probe_device,
        }
        for key, value in (
            ("app_id", app_id),
            ("web_probe_id", web_probe_id),
            ("cloudpath_probe_id", cloudpath_probe_id),
        ):
            if value:
                body[key] = int(value)
        return self._request("POST", f"/devices/{device_id}/deeptraces", body=body) or {}

    def stop_deep_trace(self, device_id: str, trace_id: str) -> None:
        self._request("DELETE", f"/devices/{device_id}/deeptraces/{trace_id}")
