"""Authentication helpers for VaniRead: Login ID + Password (scrypt)."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request, Response

import database as db

SESSION_COOKIE_NAME = "vaniread_session"
SESSION_TTL_SECONDS = 30 * 24 * 3600  # 30 days

_LOGIN_ID_RE = re.compile(r"^[a-zA-Z0-9._@+\-]{3,80}$")
_SECRET_KEY: bytes | None = None


def init_auth_secret(data_dir: Path) -> None:
    """Load SESSION_SECRET from env or persist a random secret key on disk."""
    global _SECRET_KEY
    env_secret = os.getenv("SESSION_SECRET", "").strip()
    if env_secret:
        _SECRET_KEY = env_secret.encode("utf-8")
        return
    key_file = data_dir / ".secret_key"
    data_dir.mkdir(parents=True, exist_ok=True)
    if key_file.exists():
        raw = key_file.read_text(encoding="utf-8").strip()
        if len(raw) >= 32:
            _SECRET_KEY = raw.encode("utf-8")
            return
    generated = secrets.token_hex(32)
    key_file.write_text(generated, encoding="utf-8")
    try:
        os.chmod(key_file, 0o600)
    except OSError:
        pass
    _SECRET_KEY = generated.encode("utf-8")


# ---------- Password Hashing (stdlib scrypt) ----------

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${derived.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    if not stored_hash or not stored_hash.startswith("scrypt$"):
        return False
    parts = stored_hash.split("$")
    if len(parts) != 3:
        return False
    try:
        salt = bytes.fromhex(parts[1])
        expected = bytes.fromhex(parts[2])
    except ValueError:
        return False
    derived = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=len(expected))
    return hmac.compare_digest(derived, expected)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ---------- Validation ----------

def normalize_login_id(raw: str) -> str:
    val = (raw or "").strip().lower()
    if len(val) < 3 or len(val) > 80:
        raise HTTPException(status_code=400, detail="Login ID must be between 3 and 80 characters.")
    if not _LOGIN_ID_RE.match(val):
        raise HTTPException(
            status_code=400,
            detail="Login ID can only use letters, numbers, and . _ - @ + (no spaces).",
        )
    return val


# ---------- Sessions & Cookies ----------

def set_session_cookie(response: Response, token: str, request: Request) -> None:
    is_https = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=is_https,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")


def extract_session_token(request: Request) -> str | None:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if token:
        return token.strip()
    auth_hdr = request.headers.get("authorization", "")
    if auth_hdr.lower().startswith("bearer "):
        return auth_hdr[7:].strip()
    return None


def public_user_dict(user: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": user["id"],
        "login_id": user["identifier"],
        "display_name": user.get("display_name") or user["identifier"],
        "created_at": user.get("created_at"),
    }


def get_current_user(request: Request) -> dict[str, Any]:
    token = extract_session_token(request)
    if not token:
        raise HTTPException(status_code=401, detail="Please sign in to use VaniRead.")
    user = db.get_session_user(hash_token(token))
    if not user:
        raise HTTPException(status_code=401, detail="Your session has expired. Please sign in again.")
    return public_user_dict(user)
