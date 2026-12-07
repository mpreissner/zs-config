"""Tenant comparison endpoints."""

import re

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse

from api.dependencies import AuthUser, check_tenant_access, require_user
from services.zia_compare_report import render_html
from services.zia_compare_service import CompareError, compare_tenants
from services.zpa_compare_service import compare_tenants as compare_zpa_tenants

router = APIRouter(prefix="/api/v1/compare", tags=["Compare"])


_COMPARERS = {"ZIA": compare_tenants, "ZPA": compare_zpa_tenants}


def _compare(product: str, tenant_a: int, tenant_b: int, user: AuthUser) -> dict:
    check_tenant_access(tenant_a, user)
    check_tenant_access(tenant_b, user)
    if tenant_a == tenant_b:
        raise HTTPException(status_code=400, detail="Choose two different tenants")
    try:
        return _COMPARERS[product](tenant_a, tenant_b, username=user.username)
    except CompareError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


def _report(product: str, tenant_a: int, tenant_b: int, user: AuthUser) -> HTMLResponse:
    result = _compare(product, tenant_a, tenant_b, user)
    slug = "-vs-".join(
        re.sub(r"[^A-Za-z0-9_-]+", "_", result[side]["name"]) for side in ("tenant_a", "tenant_b")
    )
    filename = f"{product.lower()}-compare-{slug}.html"
    return HTMLResponse(
        render_html(result, product),
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/zia")
def compare_zia(tenant_a: int, tenant_b: int, user: AuthUser = Depends(require_user)):
    return _compare("ZIA", tenant_a, tenant_b, user)


@router.get("/zia/report")
def compare_zia_report(tenant_a: int, tenant_b: int, user: AuthUser = Depends(require_user)):
    return _report("ZIA", tenant_a, tenant_b, user)


@router.get("/zpa")
def compare_zpa(tenant_a: int, tenant_b: int, user: AuthUser = Depends(require_user)):
    return _compare("ZPA", tenant_a, tenant_b, user)


@router.get("/zpa/report")
def compare_zpa_report(tenant_a: int, tenant_b: int, user: AuthUser = Depends(require_user)):
    return _report("ZPA", tenant_a, tenant_b, user)
