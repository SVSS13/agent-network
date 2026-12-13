from __future__ import annotations

import hashlib
import re
from typing import Sequence

import numpy as np

_WS_RE = re.compile(r"\s+")


def l2_normalize(vec: Sequence[float] | np.ndarray, expected_dim: int | None = None) -> list[float]:
    """L2-normalize an embedding vector before storing or comparing."""
    arr = np.asarray(vec, dtype=np.float32)
    if arr.ndim != 1:
        raise ValueError(f"Expected 1-D vector, got shape {arr.shape}")
    if expected_dim is not None and arr.shape[0] != expected_dim:
        raise ValueError(f"Expected vector dim {expected_dim}, got {arr.shape[0]}")
    norm = float(np.linalg.norm(arr))
    if norm == 0.0 or not np.isfinite(norm):
        raise ValueError("Cannot L2-normalize a zero or non-finite vector")
    return (arr / norm).tolist()


def cosine_similarity(a: Sequence[float] | np.ndarray, b: Sequence[float] | np.ndarray) -> float:
    """Cosine similarity of two vectors (normalizes defensively before dot product)."""
    va = np.asarray(l2_normalize(a), dtype=np.float32)
    vb = np.asarray(l2_normalize(b), dtype=np.float32)
    return float(np.clip(np.dot(va, vb), -1.0, 1.0))


def normalize_text(text: str) -> str:
    """Canonical lowercase, collapsed-whitespace text for exact-dedupe hashing."""
    return _WS_RE.sub(" ", text.strip().lower())


def hash_normalized_text(text: str) -> str:
    """SHA-256 hex digest of normalized text."""
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()


def hash_api_key(raw_key: str) -> str:
    """SHA-256 hex digest of an agent API key (never store raw API keys in Postgres)."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
