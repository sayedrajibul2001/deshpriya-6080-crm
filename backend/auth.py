"""Workshop authentication (PBKDF2-HMAC-SHA256 + signed HMAC session cookies/tokens)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from typing import Any

from fastapi import Depends, HTTPException, Request

from backend.config import DB_PATH
from backend.database import db_session

SESSION_COOKIE_NAME = "crm_session"
SESSION_TTL_SECONDS = 7 * 24 * 3600  # 7 days
PBKDF2_ITERATIONS = 120_000


def hash_password(password: str) -> str:
    """Hash password using PBKDF2-HMAC-SHA256 with random 16-byte salt."""
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify password against stored PBKDF2 hash in constant time."""
    try:
        algo, iters_s, salt_hex, dk_hex = stored_hash.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        iters = int(iters_s)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
        calc = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iters)
        return hmac.compare_digest(calc, expected)
    except Exception:
        return False


def get_session_secret(conn: sqlite3.Connection) -> str:
    """Return CRM_SECRET_KEY from env, or persist an auto-generated secret in app_settings."""
    env_sec = os.environ.get("CRM_SECRET_KEY", "").strip()
    if env_sec:
        return env_sec
    row = conn.execute("SELECT value FROM app_settings WHERE key = 'session_secret'").fetchone()
    if row and row["value"]:
        return row["value"]
    generated = secrets.token_urlsafe(48)
    conn.execute("INSERT OR REPLACE INTO app_settings(key, value) VALUES ('session_secret', ?)", (generated,))
    return generated


def _b64u_enc(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_dec(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def create_session_token(username: str, role: str, display_name: str, secret: str) -> str:
    """Create HMAC-SHA256 signed session token with 7-day expiry."""
    payload = {
        "u": username,
        "r": role,
        "d": display_name,
        "exp": int(time.time()) + SESSION_TTL_SECONDS,
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    p_b64 = _b64u_enc(raw)
    sig = hmac.new(secret.encode("utf-8"), p_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{p_b64}.{_b64u_enc(sig)}"


def verify_session_token(token: str, secret: str) -> dict[str, Any] | None:
    """Verify HMAC signature & expiry, returning user claims or None."""
    try:
        p_b64, s_b64 = token.split(".", 1)
        expected_sig = hmac.new(secret.encode("utf-8"), p_b64.encode("ascii"), hashlib.sha256).digest()
        got_sig = _b64u_dec(s_b64)
        if not hmac.compare_digest(expected_sig, got_sig):
            return None
        payload = json.loads(_b64u_dec(p_b64).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return {
            "username": payload["u"],
            "role": payload["r"],
            "display_name": payload.get("d") or payload["u"],
        }
    except Exception:
        return None


def seed_default_users(conn: sqlite3.Connection) -> None:
    """Seed initial workshop Admin & CRE accounts if not already present."""
    admin_user = os.environ.get("CRM_ADMIN_USER", "admin").strip().lower() or "admin"
    admin_pw = os.environ.get("CRM_ADMIN_PASSWORD", "Deshpriya@6080")
    cre_pw = os.environ.get("CRM_CRE_PASSWORD", "Cre@6080")

    defaults = [
        (admin_user, "Rajibul (Admin)", "admin", admin_pw),
        ("sefali", "Sefali (CRE)", "cre", cre_pw),
        ("mukesh", "Mukesh (Advisor)", "cre", cre_pw),
        ("dinesh", "Dinesh (Advisor)", "cre", cre_pw),
    ]
    for uname, dname, role, pw in defaults:
        existing = conn.execute("SELECT username FROM users WHERE username = ?", (uname,)).fetchone()
        if not existing:
            conn.execute(
                """
                INSERT INTO users(username, display_name, role, password_hash, is_active, created_at)
                VALUES (?, ?, ?, ?, 1, datetime('now'))
                """,
                (uname, dname, role, hash_password(pw)),
            )


def _extract_token(request: Request) -> str | None:
    auth_hdr = request.headers.get("Authorization", "")
    if auth_hdr.lower().startswith("bearer "):
        return auth_hdr[7:].strip()
    cookie_val = request.cookies.get(SESSION_COOKIE_NAME)
    if cookie_val:
        return cookie_val.strip()
    return None


def require_user(request: Request) -> dict[str, Any]:
    """FastAPI dependency enforcing an authenticated, active workshop user."""
    token = _extract_token(request)
    if not token:
        raise HTTPException(status_code=401, detail="Authentication required")
    with db_session(DB_PATH) as conn:
        secret = get_session_secret(conn)
        claims = verify_session_token(token, secret)
        if not claims:
            raise HTTPException(status_code=401, detail="Invalid or expired session")
        row = conn.execute(
            "SELECT username, display_name, role, is_active FROM users WHERE username = ?",
            (claims["username"],),
        ).fetchone()
        if not row or row["is_active"] != 1:
            raise HTTPException(status_code=401, detail="Account inactive or missing")
        return {
            "username": row["username"],
            "display_name": row["display_name"],
            "role": row["role"],
        }


def require_admin(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    """FastAPI dependency enforcing admin role."""
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin permission required")
    return user
