"""ZDX API router — live ZDX telemetry and deep trace control."""

from typing import Callable, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, Field

from api.dependencies import require_user, AuthUser
from lib.zdx_client import ZdxApiError

router = APIRouter()

# Ids are placed into upstream URL paths, so only plain tokens are accepted.
_ID = r"^[A-Za-z0-9_-]+$"
DeviceId = Path(..., pattern=_ID)
ItemId = Path(..., pattern=_ID)
Hours = Query(2, ge=1, le=336)


def _get_service(tenant_name: str, user: AuthUser):
    from lib.auth import ZscalerAuth
    from lib.zdx_client import ZDXClient
    from services.config_service import decrypt_secret, get_tenant
    from services.zdx_service import ZDXService
    from api.dependencies import check_tenant_access

    tenant = get_tenant(tenant_name)
    if not tenant:
        raise HTTPException(status_code=404, detail=f"Tenant '{tenant_name}' not found")
    check_tenant_access(tenant.id, user)

    auth = ZscalerAuth(
        tenant.zidentity_base_url,
        tenant.client_id,
        decrypt_secret(tenant.client_secret_enc),
        govcloud=bool(tenant.govcloud),
        gov_tier=tenant.gov_cloud_tier,
    )
    client = ZDXClient(auth)
    return ZDXService(client, tenant_id=tenant.id)


def _run(tenant: str, user: AuthUser, fn: Callable):
    svc = _get_service(tenant, user)
    try:
        return fn(svc)
    except ZdxApiError as exc:
        # An upstream 401 must not reach the browser as 401: that ends the web session.
        status = exc.status if exc.status in (400, 403, 404, 429) else 502
        raise HTTPException(status_code=status, detail=f"ZDX: {exc}")


def _filters(
    department_id: Optional[int] = None, location_id: Optional[int] = None
) -> dict:
    return {
        k: v
        for k, v in (("department_id", department_id), ("location_id", location_id))
        if v is not None
    }


# ── Filters ──────────────────────────────────────────────────────────────────


@router.get("/{tenant}/departments")
def list_departments(tenant: str, user: AuthUser = Depends(require_user)):
    return _run(tenant, user, lambda s: s.list_departments())


@router.get("/{tenant}/locations")
def list_locations(tenant: str, user: AuthUser = Depends(require_user)):
    return _run(tenant, user, lambda s: s.list_locations())


# ── Devices ──────────────────────────────────────────────────────────────────


@router.get("/{tenant}/devices")
def list_devices(
    tenant: str,
    query: Optional[str] = None,
    hours: int = Hours,
    filters: dict = Depends(_filters),
    user: AuthUser = Depends(require_user),
):
    return _run(tenant, user, lambda s: s.search_devices(query, hours, filters))


@router.get("/{tenant}/devices/{device_id}")
def get_device(
    tenant: str,
    device_id: str = DeviceId,
    hours: int = Hours,
    user: AuthUser = Depends(require_user),
):
    return _run(tenant, user, lambda s: s.get_device(device_id, hours))


@router.get("/{tenant}/devices/{device_id}/health")
def get_device_health(
    tenant: str,
    device_id: str = DeviceId,
    hours: int = Hours,
    user: AuthUser = Depends(require_user),
):
    return _run(tenant, user, lambda s: s.get_device_health(device_id, hours))


@router.get("/{tenant}/devices/{device_id}/events")
def get_device_events(
    tenant: str,
    device_id: str = DeviceId,
    hours: int = Hours,
    user: AuthUser = Depends(require_user),
):
    return _run(tenant, user, lambda s: s.get_device_events(device_id, hours))


@router.get("/{tenant}/devices/{device_id}/apps")
def list_device_apps(
    tenant: str,
    device_id: str = DeviceId,
    hours: int = Hours,
    user: AuthUser = Depends(require_user),
):
    return _run(tenant, user, lambda s: s.list_device_apps(device_id, hours))


@router.get("/{tenant}/devices/{device_id}/apps/{app_id}")
def get_device_app(
    tenant: str,
    device_id: str = DeviceId,
    app_id: str = ItemId,
    hours: int = Hours,
    user: AuthUser = Depends(require_user),
):
    return _run(tenant, user, lambda s: s.get_device_app(device_id, app_id, hours))


@router.get("/{tenant}/devices/{device_id}/apps/{app_id}/web-probes/{probe_id}")
def get_web_probe(
    tenant: str,
    device_id: str = DeviceId,
    app_id: str = ItemId,
    probe_id: str = ItemId,
    hours: int = Hours,
    user: AuthUser = Depends(require_user),
):
    return _run(tenant, user, lambda s: s.get_web_probe(device_id, app_id, probe_id, hours))


@router.get("/{tenant}/devices/{device_id}/apps/{app_id}/cloudpath-probes/{probe_id}")
def get_cloudpath_probe(
    tenant: str,
    device_id: str = DeviceId,
    app_id: str = ItemId,
    probe_id: str = ItemId,
    hours: int = Hours,
    user: AuthUser = Depends(require_user),
):
    return _run(tenant, user, lambda s: s.get_cloudpath_probe(device_id, app_id, probe_id, hours))


# ── Deep trace ───────────────────────────────────────────────────────────────


class DeepTraceStart(BaseModel):
    session_name: str = Field(..., min_length=1, max_length=64)
    session_length_minutes: Literal[5, 15, 30, 60] = 5
    probe_device: bool = True
    app_id: Optional[int] = None
    web_probe_id: Optional[int] = None
    cloudpath_probe_id: Optional[int] = None


@router.get("/{tenant}/devices/{device_id}/deeptraces")
def list_deep_traces(
    tenant: str, device_id: str = DeviceId, user: AuthUser = Depends(require_user)
):
    return _run(tenant, user, lambda s: s.list_deep_traces(device_id))


@router.post("/{tenant}/devices/{device_id}/deeptraces", status_code=201)
def start_deep_trace(
    body: DeepTraceStart,
    tenant: str,
    device_id: str = DeviceId,
    user: AuthUser = Depends(require_user),
):
    options = body.model_dump(exclude={"session_name"}, exclude_none=True)
    return _run(tenant, user, lambda s: s.start_deep_trace(device_id, body.session_name, **options))


@router.get("/{tenant}/devices/{device_id}/deeptraces/{trace_id}")
def get_deep_trace(
    tenant: str,
    device_id: str = DeviceId,
    trace_id: str = ItemId,
    user: AuthUser = Depends(require_user),
):
    return _run(tenant, user, lambda s: s.get_deep_trace(device_id, trace_id))


@router.delete("/{tenant}/devices/{device_id}/deeptraces/{trace_id}", status_code=204)
def stop_deep_trace(
    tenant: str,
    device_id: str = DeviceId,
    trace_id: str = ItemId,
    user: AuthUser = Depends(require_user),
):
    _run(tenant, user, lambda s: s.stop_deep_trace(device_id, trace_id))


# ── Users ────────────────────────────────────────────────────────────────────


@router.get("/{tenant}/users")
def lookup_users(
    tenant: str,
    query: Optional[str] = None,
    hours: int = Hours,
    user: AuthUser = Depends(require_user),
):
    return _run(tenant, user, lambda s: s.search_users(query or "", hours))


@router.get("/{tenant}/users/{user_id}")
def get_user(
    tenant: str,
    user_id: str = ItemId,
    hours: int = Hours,
    user: AuthUser = Depends(require_user),
):
    return _run(tenant, user, lambda s: s.get_user(user_id, hours))


# ── Applications ─────────────────────────────────────────────────────────────


@router.get("/{tenant}/apps")
def list_apps(
    tenant: str,
    hours: int = Hours,
    filters: dict = Depends(_filters),
    user: AuthUser = Depends(require_user),
):
    return _run(tenant, user, lambda s: s.list_apps(hours, filters))


@router.get("/{tenant}/apps/{app_id}")
def get_app(
    tenant: str,
    app_id: str = ItemId,
    hours: int = Hours,
    filters: dict = Depends(_filters),
    user: AuthUser = Depends(require_user),
):
    return _run(tenant, user, lambda s: s.get_app(app_id, hours, filters))


@router.get("/{tenant}/apps/{app_id}/users")
def list_app_users(
    tenant: str,
    app_id: str = ItemId,
    hours: int = Hours,
    score_bucket: Optional[Literal["poor", "okay", "good"]] = None,
    filters: dict = Depends(_filters),
    user: AuthUser = Depends(require_user),
):
    if score_bucket:
        filters = {**filters, "score_bucket": score_bucket}
    return _run(tenant, user, lambda s: s.list_app_users(app_id, hours, filters))


# ── Alerts ───────────────────────────────────────────────────────────────────


@router.get("/{tenant}/alerts")
def list_alerts(
    tenant: str,
    state: Literal["ongoing", "historical"] = "ongoing",
    hours: int = Hours,
    filters: dict = Depends(_filters),
    user: AuthUser = Depends(require_user),
):
    return _run(tenant, user, lambda s: s.list_alerts(state == "historical", hours, filters))


@router.get("/{tenant}/alerts/{alert_id}")
def get_alert(tenant: str, alert_id: str = ItemId, user: AuthUser = Depends(require_user)):
    return _run(tenant, user, lambda s: s.get_alert(alert_id))


@router.get("/{tenant}/alerts/{alert_id}/devices")
def list_alert_devices(
    tenant: str,
    alert_id: str = ItemId,
    hours: int = Hours,
    user: AuthUser = Depends(require_user),
):
    return _run(tenant, user, lambda s: s.list_alert_devices(alert_id, hours))


# ── Software inventory ───────────────────────────────────────────────────────


@router.get("/{tenant}/software")
def list_software(
    tenant: str,
    filters: dict = Depends(_filters),
    user: AuthUser = Depends(require_user),
):
    return _run(tenant, user, lambda s: s.list_software(filters))


# The key is a query parameter because software keys may contain slashes.
@router.get("/{tenant}/software-installs")
def list_software_installs(
    tenant: str,
    key: str = Query(..., min_length=1),
    filters: dict = Depends(_filters),
    user: AuthUser = Depends(require_user),
):
    if key in (".", ".."):
        raise HTTPException(status_code=400, detail="Invalid software key")
    return _run(tenant, user, lambda s: s.list_software_installs(key, filters))
