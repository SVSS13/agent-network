"""Validate backend and frontend .env files without ever printing secret values."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

BACKEND_REQUIRED = [
    "LLM_PROVIDER",
    "GEMINI_API_KEY",
    "JUDGE_MODEL",
    "EMBED_MODEL",
    "EMBED_DIM",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    "POSTGRES_DB",
    "POSTGRES_PORT",
    "DATABASE_URL",
    "REDIS_URL",
    "APP_ENV",
    "LOG_LEVEL",
    "API_PORT",
    "CORS_ORIGINS",
    "ADMIN_API_KEY",
]

FRONTEND_REQUIRED = [
    "VITE_API_BASE_URL",
]


def parse_env_keys(path: Path) -> dict[str, bool]:
    """Return {key: is_non_empty} without exposing any values."""
    present: dict[str, bool] = {}
    if not path.exists():
        return present
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        # Strip inline comment only when unquoted and preceded by whitespace
        val = val.strip()
        if val and val[0] not in ('"', "'") and " #" in val:
            val = val.split(" #", 1)[0].strip()
        val = val.strip('"').strip("'")
        present[key] = bool(val)
    return present


def check_file(label: str, path: Path, required: list[str]) -> list[str]:
    if not path.exists():
        print(f"[FAIL] {label}: file not found at {path}")
        return required
    parsed = parse_env_keys(path)
    missing = [k for k in required if not parsed.get(k, False)]
    if missing:
        print(f"[FAIL] {label}: missing or empty keys: {', '.join(missing)}")
    else:
        print(f"[OK]   {label}: all {len(required)} required keys are set (values hidden)")
    return missing


def main() -> int:
    missing_backend = check_file("Backend .env", PROJECT_ROOT / ".env", BACKEND_REQUIRED)
    frontend_env_path = PROJECT_ROOT / "frontend" / ".env"
    missing_frontend = check_file("Frontend .env", frontend_env_path, FRONTEND_REQUIRED)
    if frontend_env_path.exists():
        fe_keys = parse_env_keys(frontend_env_path)
        if "VITE_ADMIN_KEY" in fe_keys:
            print(
                "[WARN] Frontend .env still defines deprecated VITE_ADMIN_KEY; "
                "remove that line (admin auth now uses HttpOnly cookies via POST /auth/login)."
            )

    if missing_backend or missing_frontend:
        return 1

    # Also validate via Pydantic Settings when running inside the venv
    try:
        sys.path.insert(0, str(PROJECT_ROOT))
        from app.core.config import get_settings

        settings = get_settings()
        print(
            "[OK]   Settings loaded cleanly "
            f"(provider={settings.llm_provider}, "
            f"judge={settings.judge_model}, "
            f"embed={settings.embed_model}, "
            f"embed_dim={settings.embed_dim})"
        )
    except ImportError:
        print("[INFO] pydantic-settings not installed yet; skipping Settings parse check.")
    except Exception as exc:
        print(f"[FAIL] Settings validation failed: {exc.__class__.__name__}")
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
