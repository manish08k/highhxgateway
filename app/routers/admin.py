from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import generate_api_key
from app.database import get_db
from app.models import APIKey, Tenant
from app.schemas import (
    APIKeyCreate,
    APIKeyCreatedOut,
    APIKeyOut,
    TenantCreate,
    TenantOut,
)

router = APIRouter(prefix="/admin", tags=["admin"])


@router.post("/tenants", response_model=TenantOut, status_code=status.HTTP_201_CREATED)
async def create_tenant(payload: TenantCreate, db: AsyncSession = Depends(get_db)) -> Tenant:
    existing = await db.execute(select(Tenant).where(Tenant.slug == payload.slug))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Tenant slug already in use")

    tenant = Tenant(
        name=payload.name,
        slug=payload.slug,
        email=payload.email,
        upstream_base_url=payload.upstream_base_url,
        plan=payload.plan,
    )
    db.add(tenant)
    await db.commit()
    await db.refresh(tenant)
    return tenant


@router.get("/tenants", response_model=list[TenantOut])
async def list_tenants(db: AsyncSession = Depends(get_db)) -> list[Tenant]:
    result = await db.execute(select(Tenant).order_by(Tenant.created_at.desc()))
    return list(result.scalars().all())


@router.get("/tenants/{tenant_id}", response_model=TenantOut)
async def get_tenant(tenant_id: str, db: AsyncSession = Depends(get_db)) -> Tenant:
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found")
    return tenant


@router.post(
    "/tenants/{tenant_id}/api-keys",
    response_model=APIKeyCreatedOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_api_key(
    tenant_id: str, payload: APIKeyCreate, db: AsyncSession = Depends(get_db)
) -> APIKeyCreatedOut:
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found")

    plaintext_key, key_hash, key_prefix = generate_api_key()
    api_key = APIKey(
        tenant_id=tenant.id,
        key_hash=key_hash,
        key_prefix=key_prefix,
        label=payload.label,
        rate_limit_per_minute=payload.rate_limit_per_minute,
    )
    db.add(api_key)
    await db.commit()
    await db.refresh(api_key)

    return APIKeyCreatedOut(
        id=api_key.id,
        key_prefix=api_key.key_prefix,
        label=api_key.label,
        rate_limit_per_minute=api_key.rate_limit_per_minute,
        is_active=api_key.is_active,
        created_at=api_key.created_at,
        plaintext_key=plaintext_key,
    )


@router.get("/tenants/{tenant_id}/api-keys", response_model=list[APIKeyOut])
async def list_api_keys(tenant_id: str, db: AsyncSession = Depends(get_db)) -> list[APIKey]:
    result = await db.execute(select(APIKey).where(APIKey.tenant_id == tenant_id))
    return list(result.scalars().all())


@router.delete("/api-keys/{api_key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_api_key(api_key_id: str, db: AsyncSession = Depends(get_db)) -> None:
    from datetime import datetime, timezone

    api_key = await db.get(APIKey, api_key_id)
    if api_key is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API key not found")

    api_key.is_active = False
    api_key.revoked_at = datetime.now(timezone.utc)
    await db.commit()
