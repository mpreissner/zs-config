"""Tenant comparison endpoints."""

import re

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse

from api.dependencies import AuthUser, check_tenant_access, require_user
from services.zia_compare_report import render_html
from services.zia_compare_service import CompareError, compare_tenants

router = APIRouter(prefix="/api/v1/compare", tags=["Compare"])


def _compare(tenant_a: int, tenant_b: int, user: AuthUser) -> dict:
    check_tenant_access(tenant_a, user)
    check_tenant_access(tenant_b, user)
    if tenant_a == tenant_b:
        raise HTTPException(status_code=400, detail="Choose two different tenants")
    try:
        return compare_tenants(tenant_a, tenant_b, username=user.username)
    except CompareError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.get("/zia")
def compare_zia(tenant_a: int, tenant_b: int, user: AuthUser = Depends(require_user)):
    return _compare(tenant_a, tenant_b, user)


@router.get("/zia/report")
def compare_zia_report(tenant_a: int, tenant_b: int, user: AuthUser = Depends(require_user)):
    result = _compare(tenant_a, tenant_b, user)
    slug = "-vs-".join(
        re.sub(r"[^A-Za-z0-9_-]+", "_", result[side]["name"]) for side in ("tenant_a", "tenant_b")
    )
    return HTMLResponse(
        render_html(result),
        headers={"Content-Disposition": f'attachment; filename="zia-compare-{slug}.html"'},
    )
