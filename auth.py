"""Authentication helpers for VaniRead: Login ID + Password (scrypt) and Fast2SMS OTP."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any

import requests
from fastapi import HTTPException, Request, Response

import database as db

SESSION_COOKIE_NAME = "vaniread_session"
SESSION_TTL_SECONDS = 30 * 24 * 3600  # 30 days
OTP_TTL_SECONDS = 10 * 60  # 10 minutes
OTP_COOLDOWN_SECONDS = 45
OTP_MAX_PER_IDENTIFIER_15M = 5
OTP_MAX_PER_IP_15M = 15
OTP_MAX_ATTEMPTS = 5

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


def _get_secret() -> bytes:
    if _SECRET_KEY is None:
        raise RuntimeError("Auth secret not initialized")
    return _SECRET_KEY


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


# ---------- OTP Hashing & Token Helpers ----------

def hash_otp(identifier: str, code: str) -> str:
    msg = f"{identifier}:{code}".encode("utf-8")
    return hmac.new(_get_secret(), msg, hashlib.sha256).hexdigest()


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_otp_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


# ---------- Validation & Normalization ----------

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


def normalize_indian_phone(raw: str) -> str:
    """Normalize 10-digit Indian mobile numbers (or +91XXXXXXXXXX) to E.164 +91XXXXXXXXXX."""
    cleaned = re.sub(r"[\s\-().]+", "", (raw or "").strip())
    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]
    digits = re.sub(r"\D", "", cleaned)
    if len(digits) == 10 and digits[0] in "6789":
        return f"+91{digits}"
    if len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
        return f"+{digits}"
    raise HTTPException(
        status_code=400,
        detail="Please enter a valid 10-digit Indian mobile number (e.g. 9876543210).",
    )


def mask_phone(phone: str) -> str:
    if not phone:
        return ""
    if len(phone) <= 6:
        return phone
    return f"{phone[:3]}••••{phone[-4:]}"


def get_fast2sms_status() -> dict[str, Any]:
    """Return Fast2SMS configuration status."""
    fast2sms_configured = bool(os.getenv("FAST2SMS_API_KEY", "").strip())
    allow_demo = os.getenv("ALLOW_DEMO_OTP", "false").strip().lower() in ("1", "true", "yes")
    return {
        "fast2sms_configured": fast2sms_configured,
        "allow_demo_otp": allow_demo,
        "otp_available": fast2sms_configured or allow_demo,
    }


def send_fast2sms_otp(phone_e164: str, code: str) -> dict[str, Any]:
    """Send 6-digit OTP via Fast2SMS (Indian +91 mobile numbers)."""
    api_key = os.getenv("FAST2SMS_API_KEY", "").strip()
    allow_demo = os.getenv("ALLOW_DEMO_OTP", "false").strip().lower() in ("1", "true", "yes")

    digits = re.sub(r"\D", "", phone_e164)
    if digits.startswith("91") and len(digits) == 12:
        digits = digits[2:]
    if len(digits) != 10:
        raise HTTPException(status_code=400, detail="Fast2SMS supports 10-digit Indian (+91) mobile numbers.")

    if api_key:
        resp = requests.post(
            "https://www.fast2sms.com/dev/bulkV2",
            headers={"authorization": api_key, "Content-Type": "application/json"},
            json={"route": "otp", "variables_values": code, "numbers": digits},
            timeout=12,
        )
        try:
            payload = resp.json()
        except Exception:
            payload = {}
        if resp.status_code >= 400 or payload.get("return") is False:
            msg = payload.get("message") or f"HTTP {resp.status_code}"
            raise HTTPException(status_code=502, detail=f"Fast2SMS could not send OTP: {msg}")
        return {"mode": "fast2sms", "demo_code": None}

    if allow_demo:
        return {"mode": "demo", "demo_code": code}

    raise HTTPException(
        status_code=503,
        detail="Fast2SMS is not connected yet. Add FAST2SMS_API_KEY in Render Environment to send real SMS OTPs.",
    )


def verify_stored_otp(phone_e164: str, code: str) -> None:
    """Validate and consume the latest active OTP for a phone number."""
    clean_code = re.sub(r"\D", "", code or "")
    if len(clean_code) != 6:
        raise HTTPException(status_code=400, detail="Please enter the 6-digit SMS OTP code.")

    record = db.get_latest_active_otp(phone_e164)
    if not record:
        raise HTTPException(status_code=400, detail="No active OTP found for this number. Please tap Send OTP first.")
    if time.time() > float(record["expires_at"]):
        db.mark_otp_used(int(record["id"]))
        raise HTTPException(status_code=400, detail="This OTP has expired. Please request a new OTP.")
    if int(record["attempts"]) >= OTP_MAX_ATTEMPTS:
        db.mark_otp_used(int(record["id"]))
        raise HTTPException(status_code=429, detail="Too many wrong attempts. Please request a new OTP.")

    if not hmac.compare_digest(record["code_hash"], hash_otp(phone_e164, clean_code)):
        attempts_after = int(record["attempts"]) + 1
        invalidate = attempts_after >= OTP_MAX_ATTEMPTS
        db.increment_otp_attempts(int(record["id"]), invalidate=invalidate)
        remaining = max(0, OTP_MAX_ATTEMPTS - attempts_after)
        msg = (
            "Wrong OTP. Too many attempts — please request a new OTP."
            if invalidate
            else f"Incorrect OTP. {remaining} attempt{'s' if remaining != 1 else ''} left."
        )
        raise HTTPException(status_code=400, detail=msg)

    db.mark_otp_used(int(record["id"]))


def check_otp_rate_limit(phone_e164: str, request_ip: str) -> None:
    now = time.time()
    count_id, count_ip, latest_id = db.count_recent_otps(phone_e164, request_ip, now - 15 * 60)
    if latest_id is not None and (now - latest_id) < OTP_COOLDOWN_SECONDS:
        wait = int(OTP_COOLDOWN_SECONDS - (now - latest_id)) + 1
        raise HTTPException(status_code=429, detail=f"Please wait {wait} seconds before requesting another OTP.")
    if count_id >= OTP_MAX_PER_IDENTIFIER_15M:
        raise HTTPException(status_code=429, detail="Too many OTP requests. Please try again in 15 minutes.")
    if count_ip >= OTP_MAX_PER_IP_15M:
        raise HTTPException(status_code=429, detail="Too many requests from this network. Please try again later.")


# ---------- Sessions & Cookies ----------

def get_client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[0].strip()[:64]
    return (request.client.host if request.client else "unknown")[:64]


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
    phone = user.get("phone") or ""
    return {
        "id": user["id"],
        "login_id": user["identifier"],
        "display_name": user.get("display_name") or user["identifier"],
        "phone_masked": mask_phone(phone) if phone else "",
        "phone_verified": bool(user.get("phone_verified")),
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
