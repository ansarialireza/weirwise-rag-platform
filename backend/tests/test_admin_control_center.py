"""Tests for Super Admin Control Center RBAC, Vault Encryption, and Token Router Status."""

import uuid
from datetime import timedelta

import pytest
from backend.app.adapters.token_router_client import token_router_client
from backend.app.core.security import create_jwt_token, hash_password
from backend.app.db.session import async_session_factory
from backend.app.main import app
from backend.app.models.auth import User
from backend.app.services.vault import decrypt_credential_secret, encrypt_credential_secret
from httpx import ASGITransport, AsyncClient


def test_vault_encryption_decryption():
    """Verify AES-CBC/HMAC-SHA256 encryption, zero plaintext exposure, and prefix masking."""
    raw_secret = "sk-proj-super-secret-api-key-998877"
    encrypted, secret_hash, prefix = encrypt_credential_secret(raw_secret)

    assert encrypted != raw_secret
    assert "super-secret" not in encrypted
    assert prefix == "sk-proj...8877"
    assert len(secret_hash) == 64

    decrypted = decrypt_credential_secret(encrypted)
    assert decrypted == raw_secret


@pytest.mark.asyncio
async def test_admin_api_rbac_and_endpoints(monkeypatch):
    """Test Super Admin RBAC access boundaries, system metrics, and Token Router status endpoint."""

    async def fake_check_health() -> dict:
        return {"status": "ready"}

    async def fake_get_status() -> dict:
        return {
            "configured": True,
            "healthy": True,
            "base_url": "http://localhost:8080",
            "health_status": "ok",
            "error": None,
        }

    monkeypatch.setattr(token_router_client, "check_health", fake_check_health)
    monkeypatch.setattr(token_router_client, "get_status", fake_get_status)

    async with async_session_factory() as session:
        regular_user = User(
            email=f"user-{uuid.uuid4().hex[:6]}@example.com",
            full_name="Regular User",
            hashed_password=hash_password("Password123!"),
            is_active=True,
            is_superuser=False,
        )
        super_admin = User(
            email=f"admin-{uuid.uuid4().hex[:6]}@weirwise.local",
            full_name="Super Administrator",
            hashed_password=hash_password("Password123!"),
            is_active=True,
            is_superuser=True,
        )
        session.add_all([regular_user, super_admin])
        await session.commit()
        reg_id = regular_user.id
        admin_id = super_admin.id

    token_regular = create_jwt_token({"sub": str(reg_id)}, timedelta(minutes=30))
    token_admin = create_jwt_token({"sub": str(admin_id)}, timedelta(minutes=30))

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        denied_res = await client.get("/api/v1/admin/metrics", headers={"Authorization": f"Bearer {token_regular}"})
        assert denied_res.status_code == 403

        denied_access_res = await client.get(
            "/api/v1/admin/access",
            headers={"Authorization": f"Bearer {token_regular}"},
        )
        assert denied_access_res.status_code == 403

        allowed_res = await client.get("/api/v1/admin/metrics", headers={"Authorization": f"Bearer {token_admin}"})
        assert allowed_res.status_code == 200
        metrics = allowed_res.json()
        assert "total_users" in metrics

        access_res = await client.get("/api/v1/admin/access", headers={"Authorization": f"Bearer {token_admin}"})
        assert access_res.status_code == 200
        assert access_res.json() == {"is_admin": True, "role": "super_admin"}

        router_res = await client.get(
            "/api/v1/admin/token-router/status",
            headers={"Authorization": f"Bearer {token_admin}"},
        )
        assert router_res.status_code == 200
        assert router_res.json()["healthy"] is True

        settings_res = await client.get(
            "/api/v1/admin/operations/settings",
            headers={"Authorization": f"Bearer {token_admin}"},
        )
        assert settings_res.status_code == 200

        self_deactivation_res = await client.patch(
            f"/api/v1/admin/users/{admin_id}/status",
            headers={"Authorization": f"Bearer {token_admin}"},
            json={"is_active": False},
        )
        assert self_deactivation_res.status_code == 409

        # Legacy provider/routing endpoints are removed
        legacy_providers_res = await client.get(
            "/api/v1/admin/providers",
            headers={"Authorization": f"Bearer {token_admin}"},
        )
        assert legacy_providers_res.status_code == 404
