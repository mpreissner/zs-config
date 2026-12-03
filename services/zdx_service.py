"""ZDX service — live ZDX reads and deep trace control, with audit logging.

ZDX data is time-windowed telemetry, so nothing here is stored in the database.
"""

from typing import Any, Callable, Dict, List, Optional

from lib.zdx_client import ZDXClient, ZdxApiError, flatten_health
from services import audit_service

TRACE_SECTIONS = {
    "web_probes": "webprobe-metrics",
    "cloudpath": "cloudpath",
    "health": "health-metrics",
    "events": "events",
    "top_processes": "top-processes",
}


def _gather(sections: Dict[str, Callable[[], Any]]) -> tuple:
    """Run independent reads; a refused one is reported, not hidden.

    Returns (results, errors), both keyed by section name.
    """
    results: Dict[str, Any] = {}
    errors: Dict[str, str] = {}
    for name, fn in sections.items():
        try:
            results[name] = fn()
        except ZdxApiError as exc:
            results[name] = None
            errors[name] = str(exc)
    return results, errors


class ZDXService:
    def __init__(self, client: ZDXClient, tenant_id: int):
        self.client = client
        self.tenant_id = tenant_id

    # ------------------------------------------------------------------
    # Audit
    # ------------------------------------------------------------------

    def _log(self, operation: str, status: str, action: str = "READ", **kwargs) -> None:
        audit_service.log(
            product="ZDX",
            operation=operation,
            action=action,
            status=status,
            tenant_id=self.tenant_id,
            **kwargs,
        )

    def _call(self, operation: str, fn: Callable[[], Any], action: str = "READ", **kwargs) -> Any:
        try:
            result = fn()
        except Exception as exc:
            self._log(operation, "FAILURE", action, error_message=str(exc), **kwargs)
            raise
        self._log(operation, "SUCCESS", action, **kwargs)
        return result

    def _composite(self, operation: str, sections: Dict[str, Callable[[], Any]], **kwargs) -> Dict:
        results, errors = _gather(sections)
        status = "SUCCESS" if not errors else ("FAILURE" if len(errors) == len(sections) else "PARTIAL")
        self._log(
            operation,
            status,
            error_message="; ".join(f"{k}: {v}" for k, v in errors.items()) or None,
            **kwargs,
        )
        return {**results, "errors": errors}

    @staticmethod
    def _page(result: tuple) -> Dict:
        items, truncated = result
        return {"items": items, "truncated": truncated}

    # ------------------------------------------------------------------
    # Filters
    # ------------------------------------------------------------------

    def list_departments(self, hours: int = 2) -> List[Dict]:
        return self._call("list_departments", lambda: self.client.list_departments(hours))

    def list_locations(self, hours: int = 2) -> List[Dict]:
        return self._call("list_locations", lambda: self.client.list_locations(hours))

    # ------------------------------------------------------------------
    # Devices and users
    # ------------------------------------------------------------------

    def search_devices(
        self, query: Optional[str] = None, hours: int = 2, filters: Optional[dict] = None
    ) -> Dict:
        """Devices seen in the window, with user names where the API will give them."""
        query = (query or "").strip()
        filters = dict(filters or {})
        if "@" in query:
            filters["emails"] = query

        def fetch() -> Dict:
            devices, truncated = self.client.list_devices_page(hours, filters)
            warnings: List[str] = []
            names: Dict[Any, str] = {}
            if devices:
                try:
                    # The device list carries only a user id. Many subscriptions cap
                    # the user list at 2 hours, so never ask for more here.
                    users, _ = self.client.list_users_page(min(hours, 2))
                    names = {u.get("id"): u.get("name") or u.get("email") for u in users}
                except ZdxApiError as exc:
                    warnings.append(f"User names unavailable: {exc.message}")
            items = [{**d, "user_name": names.get(d.get("userid"))} for d in devices]
            if query and "@" not in query:
                needle = query.lower()
                items = [
                    d
                    for d in items
                    if needle in str(d.get("name", "")).lower()
                    or needle in str(d.get("user_name") or "").lower()
                ]
            return {"items": items, "truncated": truncated, "warnings": warnings}

        return self._call("list_devices", fetch, details={"query": query or None, "hours": hours})

    def get_device(self, device_id: str, hours: int) -> Dict:
        return self._call(
            "get_device",
            lambda: self.client.get_device(device_id, hours),
            resource_type="device",
            resource_id=device_id,
        )

    def get_device_health(self, device_id: str, hours: int) -> List[Dict]:
        return self._call(
            "get_device_health",
            lambda: self.client.get_health_categories(device_id, hours),
            resource_type="device",
            resource_id=device_id,
        )

    def get_device_events(self, device_id: str, hours: int) -> List[Dict]:
        return self._call(
            "get_device_events",
            lambda: self.client.get_device_events(device_id, hours),
            resource_type="device",
            resource_id=device_id,
        )

    def list_device_apps(self, device_id: str, hours: int) -> List[Dict]:
        return self._call(
            "list_device_apps",
            lambda: self.client.list_device_apps(device_id, hours),
            resource_type="device",
            resource_id=device_id,
        )

    def get_device_app(self, device_id: str, app_id: str, hours: int) -> Dict:
        c = self.client
        return self._composite(
            "get_device_app",
            {
                "score": lambda: c.get_device_app(device_id, app_id, hours),
                "web_probes": lambda: c.list_web_probes(device_id, app_id, hours),
                "cloudpath_probes": lambda: c.list_cloudpath_probes(device_id, app_id, hours),
            },
            resource_type="device",
            resource_id=device_id,
            details={"app_id": app_id, "hours": hours},
        )

    def get_web_probe(self, device_id: str, app_id: str, probe_id: str, hours: int) -> List[Dict]:
        return self._call(
            "get_web_probe",
            lambda: self.client.get_web_probe(device_id, app_id, probe_id, hours),
            resource_type="device",
            resource_id=device_id,
        )

    def get_cloudpath_probe(self, device_id: str, app_id: str, probe_id: str, hours: int) -> Dict:
        c = self.client
        return self._composite(
            "get_cloudpath_probe",
            {
                "legs": lambda: c.get_cloudpath_probe(device_id, app_id, probe_id, hours),
                "path": lambda: c.get_cloudpath(device_id, app_id, probe_id, hours),
            },
            resource_type="device",
            resource_id=device_id,
        )

    def get_device_summary(self, device_id: str, hours: int) -> Dict:
        """Health and events together (used by the TUI)."""
        result = self._composite(
            "get_device_summary",
            {
                "health": lambda: self.client.get_health_categories(device_id, hours),
                "events": lambda: self.client.get_device_events(device_id, hours),
            },
            resource_type="device",
            resource_id=device_id,
            details={"hours": hours},
        )
        health = result["health"]
        return {
            "health": {"metrics": flatten_health(health), "raw": health} if health else {},
            "events": result["events"] or [],
            "errors": result["errors"],
        }

    def lookup_user(self, query: str, hours: Optional[int] = None) -> List[Dict]:
        return self._call(
            "lookup_user",
            lambda: self.client.list_users(search=query, hours=hours),
            details={"query": query},
        )

    def search_users(self, query: str, hours: int) -> Dict:
        """lookup_user plus whether the listing was cut off."""

        def fetch() -> Dict:
            users, truncated = self.client.list_users_page(hours)
            needle = query.strip().lower()
            if needle:
                users = [
                    u
                    for u in users
                    if needle in str(u.get("name", "")).lower()
                    or needle in str(u.get("email", "")).lower()
                ]
            return {"items": users, "truncated": truncated}

        return self._call("lookup_user", fetch, details={"query": query or None})

    def get_user(self, user_id: str, hours: int) -> Dict:
        return self._call(
            "get_user",
            lambda: self.client.get_user(user_id, hours),
            resource_type="user",
            resource_id=user_id,
        )

    # ------------------------------------------------------------------
    # Applications and alerts
    # ------------------------------------------------------------------

    def list_apps(self, hours: int, filters: Optional[dict] = None) -> List[Dict]:
        return self._call(
            "list_apps", lambda: self.client.list_apps(hours, filters), details={"hours": hours}
        )

    def get_app(self, app_id: str, hours: int, filters: Optional[dict] = None) -> Dict:
        c = self.client
        return self._composite(
            "get_app",
            {
                "app": lambda: c.get_app(app_id, hours, filters),
                "score": lambda: c.get_app_score(app_id, hours, filters),
                "metrics": lambda: c.get_app_metrics(app_id, hours, filters),
            },
            resource_type="application",
            resource_id=app_id,
        )

    def list_app_users(self, app_id: str, hours: int, filters: Optional[dict] = None) -> Dict:
        return self._page(
            self._call(
                "list_app_users",
                lambda: self.client.list_app_users(app_id, hours, filters),
                resource_type="application",
                resource_id=app_id,
            )
        )

    def list_alerts(self, historical: bool, hours: int, filters: Optional[dict] = None) -> Dict:
        return self._page(
            self._call(
                "list_alerts",
                lambda: self.client.list_alerts(historical, hours, filters),
                details={"historical": historical},
            )
        )

    def get_alert(self, alert_id: str) -> Dict:
        return self._call(
            "get_alert",
            lambda: self.client.get_alert(alert_id),
            resource_type="alert",
            resource_id=alert_id,
        )

    def list_alert_devices(self, alert_id: str, hours: int) -> Dict:
        return self._page(
            self._call(
                "list_alert_devices",
                lambda: self.client.list_alert_devices(alert_id, hours),
                resource_type="alert",
                resource_id=alert_id,
            )
        )

    # ------------------------------------------------------------------
    # Software inventory
    # ------------------------------------------------------------------

    def list_software(self, filters: Optional[dict] = None) -> Dict:
        return self._page(
            self._call("list_software", lambda: self.client.list_software(filters))
        )

    def list_software_installs(self, software_key: str, filters: Optional[dict] = None) -> Dict:
        return self._page(
            self._call(
                "list_software_installs",
                lambda: self.client.list_software_installs(software_key, filters),
                resource_type="software",
                resource_name=software_key,
            )
        )

    # ------------------------------------------------------------------
    # Deep trace
    # ------------------------------------------------------------------

    def list_deep_traces(self, device_id: str) -> List[Dict]:
        return self._call(
            "list_deep_traces",
            lambda: self.client.list_deep_traces(device_id),
            resource_type="device",
            resource_id=device_id,
        )

    def get_deep_trace(self, device_id: str, trace_id: str) -> Dict:
        c = self.client
        sections: Dict[str, Callable[[], Any]] = {"trace": lambda: c.get_deep_trace(device_id, trace_id)}
        for name, path in TRACE_SECTIONS.items():
            sections[name] = lambda path=path: c.get_deep_trace_result(device_id, trace_id, path)
        return self._composite(
            "get_deep_trace",
            sections,
            resource_type="deep_trace",
            resource_id=trace_id,
            details={"device_id": device_id},
        )

    def start_deep_trace(self, device_id: str, session_name: str, **options) -> Dict:
        entry = dict(
            action="CREATE",
            resource_type="deep_trace",
            resource_name=session_name,
            details={"device_id": device_id, **options},
        )
        try:
            result = self.client.start_deep_trace(device_id, session_name, **options)
        except Exception as exc:
            self._log("start_deep_trace", "FAILURE", error_message=str(exc), **entry)
            raise
        trace_id = result.get("trace_id") if isinstance(result, dict) else None
        self._log(
            "start_deep_trace",
            "SUCCESS",
            resource_id=str(trace_id) if trace_id else None,
            **entry,
        )
        return result

    def stop_deep_trace(self, device_id: str, trace_id: str) -> None:
        self._call(
            "stop_deep_trace",
            lambda: self.client.stop_deep_trace(device_id, trace_id),
            action="DELETE",
            resource_type="deep_trace",
            resource_id=trace_id,
            details={"device_id": device_id},
        )
