"""Authentication, OTP verification, and real Email/SMS delivery helpers for VaniRead."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import smtplib
import time
from email.message import EmailMessage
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

_EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$")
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


def hash_otp(identifier: str, code: str) -> str:
    msg = f"{identifier}:{code}".encode("utf-8")
    return hmac.new(_get_secret(), msg, hashlib.sha256).hexdigest()


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_otp_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def normalize_identifier(raw: str, id_type: str) -> tuple[str, str]:
    """Normalize and validate an email address or phone number."""
    val = (raw or "").strip()
    kind = (id_type or "").strip().lower()
    if kind not in ("email", "phone"):
        kind = "email" if "@" in val else "phone"

    if kind == "email":
        email = val.lower()
        if not _EMAIL_RE.match(email):
            raise HTTPException(status_code=400, detail="Please enter a valid email address.")
        return email, "email"

    # Phone number normalization (friendly to Indian 10-digit numbers & E.164 international numbers)
    cleaned = re.sub(r"[\s\-().]+", "", val)
    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]
    if not cleaned.startswith("+"):
        digits = re.sub(r"\D", "", cleaned)
        if len(digits) == 10 and digits[0] in "6789":
            cleaned = f"+91{digits}"
        elif len(digits) == 12 and digits.startswith("91"):
            cleaned = f"+{digits}"
        elif 7 <= len(digits) <= 15:
            cleaned = f"+{digits}"
        else:
            raise HTTPException(
                status_code=400,
                detail="Please enter a valid mobile number (e.g. 9876543210 or +919876543210).",
            )
    else:
        digits = re.sub(r"\D", "", cleaned[1:])
        if not (7 <= len(digits) <= 15):
            raise HTTPException(
                status_code=400,
                detail="Please enter a valid mobile number with country code (e.g. +919876543210).",
            )
        cleaned = f"+{digits}"

    return cleaned, "phone"


def mask_identifier(identifier: str, id_type: str) -> str:
    if id_type == "email":
        local, domain = identifier.split("@", 1)
        if len(local) <= 2:
            return f"{local[0]}*@{domain}"
        return f"{local[:2]}{'*' * min(5, len(local) - 2)}@{domain}"
    if len(identifier) <= 6:
        return identifier
    return f"{identifier[:3]}••••{identifier[-4:]}"


def get_delivery_capabilities() -> dict[str, Any]:
    """Check which real OTP delivery providers are configured via environment variables."""
    email_resend = bool(os.getenv("RESEND_API_KEY", "").strip() and os.getenv("EMAIL_FROM", "").strip())
    email_smtp = bool(
        os.getenv("SMTP_HOST", "").strip()
        and os.getenv("SMTP_USER", "").strip()
        and os.getenv("SMTP_PASSWORD", "").strip()
    )
    sms_fast2sms = bool(os.getenv("FAST2SMS_API_KEY", "").strip())
    sms_twilio = bool(
        os.getenv("TWILIO_ACCOUNT_SID", "").strip()
        and os.getenv("TWILIO_AUTH_TOKEN", "").strip()
        and os.getenv("TWILIO_FROM_NUMBER", "").strip()
    )
    allow_demo = os.getenv("ALLOW_DEMO_OTP", "false").strip().lower() in ("1", "true", "yes")
    return {
        "email_configured": email_resend or email_smtp,
        "email_provider": "resend" if email_resend else ("smtp" if email_smtp else None),
        "sms_configured": sms_fast2sms or sms_twilio,
        "sms_provider": "twilio" if sms_twilio else ("fast2sms" if sms_fast2sms else None),
        "allow_demo_otp": allow_demo,
    }


def _send_email_resend(to_email: str, code: str) -> None:
    api_key = os.getenv("RESEND_API_KEY", "").strip()
    from_addr = os.getenv("EMAIL_FROM", "").strip()
    resp = requests.post(
        "https://api.resend.com/emails",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={
            "from": from_addr,
            "to": [to_email],
            "subject": f"{code} is your VaniRead verification code",
            "html": (
                f"<div style='font-family:sans-serif;max-width:420px;margin:auto;padding:24px;"
                f"border:1px solid #e5dfd4;border-radius:12px;'>"
                f"<h2 style='color:#b84a27;margin:0 0 12px;'>VaniRead Verification</h2>"
                f"<p style='color:#333;font-size:15px;'>Use this 6-digit code to sign in to VaniRead:</p>"
                f"<p style='font-size:32px;font-weight:700;letter-spacing:6px;color:#1f1d1a;margin:20px 0;'>{code}</p>"
                f"<p style='color:#666;font-size:13px;'>This code expires in 10 minutes. If you didn't request this, you can safely ignore it.</p>"
                f"</div>"
            ),
        },
        timeout=12,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"Email delivery failed (HTTP {resp.status_code}): {resp.text[:200]}")


def _send_email_smtp(to_email: str, code: str) -> None:
    host = os.getenv("SMTP_HOST", "").strip()
    port = int(os.getenv("SMTP_PORT", "587").strip() or "587")
    user = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_PASSWORD", "").strip()
    from_addr = os.getenv("EMAIL_FROM", user).strip()

    msg = EmailMessage()
    msg["Subject"] = f"{code} is your VaniRead verification code"
    msg["From"] = from_addr
    msg["To"] = to_email
    msg.set_content(
        f"Your VaniRead verification code is: {code}\n\n"
        f"This code expires in 10 minutes. If you did not request this, you can ignore this email."
    )

    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=12) as server:
            server.login(user, password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=12) as server:
            server.starttls()
            server.login(user, password)
            server.send_message(msg)


def _send_sms_twilio(to_phone: str, code: str) -> None:
    sid = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
    token = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
    from_num = os.getenv("TWILIO_FROM_NUMBER", "").strip()
    resp = requests.post(
        f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
        auth=(sid, token),
        data={
            "From": from_num,
            "To": to_phone,
            "Body": f"Your VaniRead verification code is {code}. It expires in 10 minutes.",
        },
        timeout=12,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"SMS delivery failed (HTTP {resp.status_code}): {resp.text[:200]}")


def _send_sms_fast2sms(to_phone: str, code: str) -> None:
    api_key = os.getenv("FAST2SMS_API_KEY", "").strip()
    # Fast2SMS supports 10-digit Indian mobile numbers
    digits = re.sub(r"\D", "", to_phone)
    if digits.startswith("91") and len(digits) == 12:
        digits = digits[2:]
    if len(digits) != 10:
        raise RuntimeError("Fast2SMS only supports 10-digit Indian (+91) numbers.")
    resp = requests.post(
        "https://www.fast2sms.com/dev/bulkV2",
        headers={"authorization": api_key, "Content-Type": "application/json"},
        json={"route": "otp", "variables_values": code, "numbers": digits},
        timeout=12,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"Fast2SMS delivery failed (HTTP {resp.status_code}): {resp.text[:200]}")


def deliver_otp(identifier: str, id_type: str, code: str) -> dict[str, Any]:
    """Send OTP via configured real provider, or return demo_code ONLY when ALLOW_DEMO_OTP is explicitly enabled."""
    caps = get_delivery_capabilities()

    if id_type == "email":
        if caps["email_provider"] == "resend":
            _send_email_resend(identifier, code)
            return {"mode": "email", "provider": "resend", "demo_code": None}
        if caps["email_provider"] == "smtp":
            _send_email_smtp(identifier, code)
            return {"mode": "email", "provider": "smtp", "demo_code": None}
        if caps["allow_demo_otp"]:
            return {"mode": "demo", "provider": "demo", "demo_code": code}
        raise HTTPException(
            status_code=503,
            detail="Email verification is not configured yet. Please ask the app owner to add SMTP or Resend email settings (or temporarily enable ALLOW_DEMO_OTP=true for testing).",
        )

    # Phone SMS
    if caps["sms_provider"] == "twilio":
        _send_sms_twilio(identifier, code)
        return {"mode": "sms", "provider": "twilio", "demo_code": None}
    if caps["sms_provider"] == "fast2sms":
        _send_sms_fast2sms(identifier, code)
        return {"mode": "sms", "provider": "fast2sms", "demo_code": None}
    if caps["allow_demo_otp"]:
        return {"mode": "demo", "provider": "demo", "demo_code": code}
    raise HTTPException(
        status_code=503,
        detail="SMS verification is not configured yet. Please ask the app owner to add Fast2SMS or Twilio settings (or sign in with email once email is configured).",
    )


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


def get_current_user(request: Request) -> dict[str, Any]:
    token = extract_session_token(request)
    if not token:
        raise HTTPException(status_code=401, detail="Please sign in to use VaniRead.")
    user = db.get_session_user(hash_token(token))
    if not user:
        raise HTTPException(status_code=401, detail="Your session has expired. Please sign in again.")
    return {
        "id": user["id"],
        "identifier": user["identifier"],
        "identifier_masked": mask_identifier(user["identifier"], user["identifier_type"]),
        "identifier_type": user["identifier_type"],
        "display_name": user["display_name"],
        "created_at": user["created_at"],
    }


def check_otp_rate_limit(identifier: str, request_ip: str) -> None:
    now = time.time()
    count_id, count_ip, latest_id = db.count_recent_otps(identifier, request_ip, now - 15 * 60)
    if latest_id is not None and (now - latest_id) < OTP_COOLDOWN_SECONDS:
        wait = int(OTP_COOLDOWN_SECONDS - (now - latest_id)) + 1
        raise HTTPException(status_code=429, detail=f"Please wait {wait} seconds before requesting another code.")
    if count_id >= OTP_MAX_PER_IDENTIFIER_15M:
        raise HTTPException(status_code=429, detail="Too many verification codes requested. Please try again in 15 minutes.")
    if count_ip >= OTP_MAX_PER_IP_15M:
        raise HTTPException(status_code=429, detail="Too many requests from this network. Please try again later.")
