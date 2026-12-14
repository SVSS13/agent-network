"""Security & cryptography tests: AES-256-GCM, HttpOnly session cookies, CSRF guard, and headers."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.security import (
    SESSION_COOKIE_NAME,
    decrypt_text_at_rest,
    encrypt_text_at_rest,
    mint_session_cookie,
    verify_session_cookie,
)
from app.main import app


def test_aes256_gcm_roundtrip_random_nonce_and_tamper_detection():
    secret = "test-master-secret-32-chars-minimum"
    c1 = encrypt_text_at_rest("sensitive-webhook-secret", secret, context="webhook")
    c2 = encrypt_text_at_rest("sensitive-webhook-secret", secret, context="webhook")
    assert c1 != c2  # Random 96-bit nonce prevents deterministic ciphertext leakage
    assert "sensitive-webhook-secret" not in c1
    assert decrypt_text_at_rest(c1, secret, context="webhook") == "sensitive-webhook-secret"

    # Wrong AAD context must fail authentication tag verification
    with pytest.raises(ValueError):
        decrypt_text_at_rest(c1, secret, context="other_context")

    # Tampered ciphertext must fail authentication tag verification
    tampered = c1[:-2] + ("AA" if c1[-2:] != "AA" else "BB")
    with pytest.raises(ValueError):
        decrypt_text_at_rest(tampered, secret, context="webhook")

    # Wrong key must fail
    with pytest.raises(ValueError):
        decrypt_text_at_rest(c1, "different-master-secret", context="webhook")


def test_session_cookie_expiry_and_confidentiality():
    secret = "session-master-secret-test"
    token = mint_session_cookie(subject="admin", role="admin", master_secret=secret, ttl_seconds=60)
    assert "admin" not in token  # Encrypted with AES-256-GCM, not plaintext JWT!
    payload = verify_session_cookie(token, master_secret=secret)
    assert payload is not None
    assert payload["role"] == "admin"

    expired = mint_session_cookie(subject="admin", role="admin", master_secret=secret, ttl_seconds=-5)
    assert verify_session_cookie(expired, master_secret=secret) is None


def test_httponly_cookie_login_csrf_guard_and_logout(seeded_test_db):
    assert seeded_test_db["agents"] == 40
    admin_key = get_settings().admin_api_key.get_secret_value()

    with TestClient(app) as client:
        # 1. Initially unauthenticated
        me0 = client.get("/auth/me")
        assert me0.status_code == 200
        assert me0.json()["authenticated"] is False

        # 2. Invalid key rejected (401)
        bad = client.post("/auth/login", json={"admin_key": "wrong-key"})
        assert bad.status_code == 401
        assert SESSION_COOKIE_NAME not in bad.cookies

        # 3. Valid key sets HttpOnly + SameSite=Lax AES-256-GCM encrypted cookie
        ok = client.post("/auth/login", json={"admin_key": admin_key})
        assert ok.status_code == 200
        assert ok.json()["authenticated"] is True
        set_cookie = ok.headers.get("set-cookie", "")
        assert f"{SESSION_COOKIE_NAME}=" in set_cookie
        assert "httponly" in set_cookie.lower()
        assert "samesite=lax" in set_cookie.lower()
        assert admin_key not in set_cookie
        assert ok.headers.get("cache-control") == "no-store"

        # 4. /auth/me confirms session via HttpOnly cookie
        me1 = client.get("/auth/me")
        assert me1.json()["authenticated"] is True

        # 5. Cookie-authenticated mutation WITHOUT CSRF header is rejected (403)
        csrf_fail = client.patch(
            "/agents/swiggy/status",
            json={"status": "active"},
        )
        assert csrf_fail.status_code == 403

        # 6. Cookie-authenticated mutation WITH CSRF header succeeds (200)
        csrf_ok = client.patch(
            "/agents/swiggy/status",
            headers={"X-Requested-With": "AgentNetwork"},
            json={"status": "active"},
        )
        assert csrf_ok.status_code == 200

        # 7. Logout clears the HttpOnly cookie
        out = client.post("/auth/logout", headers={"X-Requested-With": "AgentNetwork"})
        assert out.status_code == 200
        assert out.json()["authenticated"] is False
        assert client.get("/auth/me").json()["authenticated"] is False


def test_security_response_headers_present():
    with TestClient(app) as client:
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.headers.get("x-content-type-options") == "nosniff"
        assert resp.headers.get("x-frame-options") == "DENY"
        assert resp.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
        assert "camera=()" in (resp.headers.get("permissions-policy") or "")
        assert "frame-ancestors 'none'" in (resp.headers.get("content-security-policy") or "")


def test_dev_login_loopback_only_and_blocked_in_production(monkeypatch):
    with TestClient(app) as client:
        # Missing CSRF header -> 403
        no_csrf = client.post("/auth/dev-login")
        assert no_csrf.status_code == 403

        # Proxied request (X-Forwarded-For) -> 403 even in dev
        proxied = client.post(
            "/auth/dev-login",
            headers={
                "X-Requested-With": "AgentNetwork",
                "X-Forwarded-For": "203.0.113.9",
            },
        )
        assert proxied.status_code == 403

        # Direct local dev with CSRF header -> sets real HttpOnly AES-256-GCM cookie
        ok = client.post("/auth/dev-login", headers={"X-Requested-With": "AgentNetwork"})
        assert ok.status_code == 200
        assert ok.json()["authenticated"] is True
        assert ok.json()["dev_quick_login"] is True
        sc = ok.headers.get("set-cookie", "")
        assert f"{SESSION_COOKIE_NAME}=" in sc and "httponly" in sc.lower()

        # In production (APP_ENV=prod, default DEMO_MODE=false), dev-login is strictly disabled (403)
        monkeypatch.setenv("APP_ENV", "prod")
        monkeypatch.setenv("DEMO_MODE", "false")
        get_settings.cache_clear()
        try:
            me_prod = client.get("/auth/me")
            assert me_prod.json()["dev_quick_login"] is False
            blocked = client.post(
                "/auth/dev-login", headers={"X-Requested-With": "AgentNetwork"}
            )
            assert blocked.status_code == 403

            # With explicit DEMO_MODE=true on a hosted demo, cross-domain SameSite=none + Secure cookie works
            monkeypatch.setenv("DEMO_MODE", "true")
            get_settings.cache_clear()
            demo_ok = client.post(
                "/auth/dev-login",
                headers={
                    "X-Requested-With": "AgentNetwork",
                    "X-Forwarded-For": "203.0.113.9",
                },
            )
            assert demo_ok.status_code == 200
            sc_prod = demo_ok.headers.get("set-cookie", "").lower()
            assert "samesite=none" in sc_prod and "secure" in sc_prod and "httponly" in sc_prod
        finally:
            monkeypatch.delenv("APP_ENV", raising=False)
            monkeypatch.delenv("DEMO_MODE", raising=False)
            get_settings.cache_clear()
