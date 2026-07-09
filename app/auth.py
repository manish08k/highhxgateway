import hashlib
import secrets
from dataclasses import dataclass

from fastapi import Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import APIKey, Tenant

settings = get_settings()


def generate_api_key() -> tuple[str, str, str]:
    """Returns (plaintext_key, key_hash, key_prefix)."""
    raw = secrets.token_urlsafe(32)
    plaintext_key = f"{settings.API_KEY_PREFIX}{raw}"
    key_hash = hash_api_key(plaintext_key)
    key_prefix = plaintext_key[: len(settings.API_KEY_PREFIX) + 6]
    return plaintext_key, key_hash, key_prefix


def hash_api_key(plaintext_key: str) -> str:
    # SHA-256 is appropriate here (not bcrypt): API keys are high-entropy
    # random tokens, not low-entropy passwords, so we don't need salted
    # slow-hashing — we need fast, deterministic lookup by hash.
    return hashlib.sha256(plaintext_key.encode("utf-8")).hexdigest()


@dataclass
class AuthContext:
    tenant: Tenant
    api_key: APIKey


async def resolve_api_key(db: AsyncSession, plaintext_key: str) -> AuthContext:
    if not plaintext_key or not plaintext_key.startswith(settings.API_KEY_PREFIX):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key format")

    key_hash = hash_api_key(plaintext_key)
    result = await db.execute(select(APIKey).where(APIKey.key_hash == key_hash))
    api_key = result.scalar_one_or_none()

    if api_key is None or not api_key.is_active or api_key.revoked_at is not None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked API key")

    tenant_result = await db.execute(select(Tenant).where(Tenant.id == api_key.tenant_id))
    tenant = tenant_result.scalar_one_or_none()

    if tenant is None or not tenant.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant account is inactive")

    return AuthContext(tenant=tenant, api_key=api_key)


def extract_api_key_header(x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> str:
    if not x_api_key:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing X-API-Key header")
    return x_api_key
