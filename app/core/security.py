"""Cryptographic primitives: AES-256-GCM authenticated encryption & HKDF key derivation.

Used for:
  - Encrypting & authenticating HttpOnly admin session cookies (confidential + tamper-proof)
  - Encrypting sensitive fields at rest (e.g. webhook secrets / future PII)
"""

from __future__ import annotations

import base64
import json
import os
import time
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

SESSION_COOKIE_NAME = "agentnet_session"
_SESSION_AAD = b"agentnet-admin-session-v1"
_NONCE_BYTES = 12  # 96-bit standard GCM nonce


def derive_aes256_key(master_secret: str, *, info: bytes) -> bytes:
    """Derive an independent 256-bit AES key from a master secret via HKDF-SHA256."""
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"agent-network-hkdf-salt-v1",
        info=info,
    )
    return hkdf.derive(master_secret.encode("utf-8"))


def encrypt_aes256_gcm(plaintext: bytes, key: bytes, *, aad: bytes = b"") -> str:
    """Encrypt bytes with AES-256-GCM (random 96-bit nonce) -> URL-safe base64 token."""
    if len(key) != 32:
        raise ValueError("AES-256-GCM requires a 32-byte key")
    nonce = os.urandom(_NONCE_BYTES)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, aad or None)
    return base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")


def decrypt_aes256_gcm(token: str, key: bytes, *, aad: bytes = b"") -> bytes:
    """Verify authentication tag and decrypt an AES-256-GCM base64url token."""
    if len(key) != 32:
        raise ValueError("AES-256-GCM requires a 32-byte key")
    try:
        raw = base64.urlsafe_b64decode(token.encode("ascii"))
    except Exception as exc:
        raise ValueError("Malformed encrypted token") from exc
    if len(raw) <= _NONCE_BYTES + 16:
        raise ValueError("Encrypted token too short")
    nonce, ciphertext = raw[:_NONCE_BYTES], raw[_NONCE_BYTES:]
    try:
        return AESGCM(key).decrypt(nonce, ciphertext, aad or None)
    except InvalidTag as exc:
        raise ValueError("Authentication tag verification failed") from exc


def encrypt_text_at_rest(value: str, master_secret: str, *, context: str = "field") -> str:
    """Encrypt a UTF-8 sensitive string for at-rest storage using AES-256-GCM."""
    key = derive_aes256_key(master_secret, info=f"at-rest:{context}".encode("utf-8"))
    return encrypt_aes256_gcm(value.encode("utf-8"), key, aad=context.encode("utf-8"))


def decrypt_text_at_rest(token: str, master_secret: str, *, context: str = "field") -> str:
    """Decrypt a previously encrypted at-rest string."""
    key = derive_aes256_key(master_secret, info=f"at-rest:{context}".encode("utf-8"))
    return decrypt_aes256_gcm(token, key, aad=context.encode("utf-8")).decode("utf-8")


def mint_session_cookie(
    *,
    subject: str,
    role: str,
    master_secret: str,
    ttl_seconds: int = 28800,
) -> str:
    """Mint an AES-256-GCM encrypted, expiring session token for an HttpOnly cookie."""
    now = int(time.time())
    payload = {
        "sub": subject,
        "role": role,
        "iat": now,
        "exp": now + int(ttl_seconds),
    }
    key = derive_aes256_key(master_secret, info=b"session-cookie-v1")
    return encrypt_aes256_gcm(json.dumps(payload).encode("utf-8"), key, aad=_SESSION_AAD)


def verify_session_cookie(token: str, *, master_secret: str) -> dict[str, Any] | None:
    """Decrypt and validate an HttpOnly session cookie; returns payload or None if invalid/expired."""
    if not token:
        return None
    try:
        key = derive_aes256_key(master_secret, info=b"session-cookie-v1")
        raw = decrypt_aes256_gcm(token, key, aad=_SESSION_AAD)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            return None
        if int(data.get("exp", 0)) < int(time.time()):
            return None
        return data
    except Exception:
        return None
