from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import os
from pathlib import Path
import re
import secrets
import sqlite3
import uuid

from fastapi import HTTPException, Request
from pydantic import BaseModel

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "workbench.db"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SESSION_TTL_DAYS = 7


class UserOut(BaseModel):
    id: str
    name: str
    email: str
    created_at: str


class AuthResponse(BaseModel):
    token: str
    user: UserOut


def _get_conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_auth_db() -> None:
    with _get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """
        )
        conn.commit()


def _hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000)
    return f"pbkdf2_sha256${salt.hex()}${digest.hex()}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_hex, hash_hex = stored.split("$", 2)
        if scheme != "pbkdf2_sha256":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
        candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000)
        return hmac.compare_digest(candidate, expected)
    except Exception:
        return False


def _create_session(conn: sqlite3.Connection, user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(days=SESSION_TTL_DAYS)
    conn.execute(
        """
        INSERT INTO sessions (token, user_id, created_at, expires_at)
        VALUES (?, ?, ?, ?)
        """,
        (token, user_id, now.isoformat(), expires.isoformat()),
    )
    return token


def register_user(name: str, email: str, password: str) -> AuthResponse:
    clean_name = name.strip()
    clean_email = email.strip().lower()
    if len(clean_name) < 2:
        raise ValueError("Name must be at least 2 characters.")
    if not EMAIL_RE.match(clean_email):
        raise ValueError("Please enter a valid email address.")
    if len(password) < 6:
        raise ValueError("Password must be at least 6 characters.")

    user_id = uuid.uuid4().hex[:12]
    created_at = datetime.now(timezone.utc).isoformat()
    pw_hash = _hash_password(password)

    with _get_conn() as conn:
        existing = conn.execute(
            "SELECT 1 FROM users WHERE email = ?", (clean_email,)
        ).fetchone()
        if existing:
            raise ValueError("An account with that email already exists.")

        conn.execute(
            """
            INSERT INTO users (id, name, email, password_hash, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (user_id, clean_name, clean_email, pw_hash, created_at),
        )
        token = _create_session(conn, user_id)
        conn.commit()

    return AuthResponse(
        token=token,
        user=UserOut(
            id=user_id,
            name=clean_name,
            email=clean_email,
            created_at=created_at,
        ),
    )


def login_user(email: str, password: str) -> AuthResponse:
    clean_email = email.strip().lower()
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT id, name, email, password_hash, created_at FROM users WHERE email = ?",
            (clean_email,),
        ).fetchone()
        if row is None or not _verify_password(password, str(row["password_hash"])):
            raise ValueError("Invalid email or password.")

        token = _create_session(conn, str(row["id"]))
        conn.commit()

    return AuthResponse(
        token=token,
        user=UserOut(
            id=str(row["id"]),
            name=str(row["name"]),
            email=str(row["email"]),
            created_at=str(row["created_at"]),
        ),
    )


def logout_token(token: str) -> None:
    if not token:
        return
    with _get_conn() as conn:
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
        conn.commit()


def extract_token(request: Request) -> str | None:
    auth_header = request.headers.get("Authorization") or ""
    if auth_header.lower().startswith("bearer "):
        tok = auth_header[7:].strip()
        if tok:
            return tok
    cookie_tok = request.cookies.get("qp_session")
    return cookie_tok.strip() if cookie_tok else None


def get_optional_user(request: Request) -> UserOut | None:
    token = extract_token(request)
    if not token:
        return None
    now_iso = datetime.now(timezone.utc).isoformat()
    with _get_conn() as conn:
        row = conn.execute(
            """
            SELECT u.id, u.name, u.email, u.created_at, s.expires_at
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token = ?
            """,
            (token,),
        ).fetchone()
        if row is None:
            return None
        if str(row["expires_at"]) <= now_iso:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            conn.commit()
            return None
    return UserOut(
        id=str(row["id"]),
        name=str(row["name"]),
        email=str(row["email"]),
        created_at=str(row["created_at"]),
    )


def require_user(request: Request) -> UserOut:
    user = get_optional_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    return user
