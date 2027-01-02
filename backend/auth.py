import ipaddress
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from dotenv import load_dotenv
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from jwt.exceptions import InvalidTokenError
from pwdlib import PasswordHash


ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "scoutdrill.db"
load_dotenv(ROOT / ".env")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 30
password_hasher = PasswordHash.recommended()
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/login")


def get_secret():
    secret = os.environ.get("JWT_SECRET", "")
    if len(secret) < 32:
        raise HTTPException(status_code=500, detail="JWT_SECRET must be set to at least 32 characters")
    return secret


def hash_password(password):
    return password_hasher.hash(password)


def initialize_database(db_path):
    with closing(sqlite3.connect(db_path)) as connection:
        with connection:
            connection.execute("""CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('player', 'coach')),
                display_name TEXT NOT NULL
            )""")
            answers_exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'answers'"
            ).fetchone()
            if answers_exists:
                columns = {row[1] for row in connection.execute("PRAGMA table_info(answers)")}
                if "user_id" not in columns:
                    connection.execute(
                        "ALTER TABLE answers ADD COLUMN user_id INTEGER REFERENCES users(user_id)"
                    )


def find_user(db_path, username):
    with closing(sqlite3.connect(db_path)) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT user_id, username, password_hash, role, display_name FROM users WHERE username = ?",
            (username,),
        ).fetchone()
    return dict(row) if row else None


def public_user(user):
    return {
        "user_id": user["user_id"],
        "username": user["username"],
        "role": user["role"],
        "display_name": user["display_name"],
    }


def authenticate_user(db_path, username, password):
    user = find_user(db_path, username)
    if not user or not password_hasher.verify(password, user["password_hash"]):
        return None
    return user


def create_access_token(user):
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {"sub": str(user["user_id"]), "iat": now, "exp": now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)},
        get_secret(),
        algorithm=ALGORITHM,
    )


def _unauthorized():
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(token=Depends(oauth2_scheme)):
    try:
        claims = jwt.decode(token, get_secret(), algorithms=[ALGORITHM])
        user_id = int(claims["sub"])
    except (InvalidTokenError, KeyError, TypeError, ValueError):
        raise _unauthorized() from None

    with closing(sqlite3.connect(DB)) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT user_id, username, role, display_name FROM users WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    if not row:
        raise _unauthorized()
    return dict(row)


def require_role(*roles):
    def check(user=Depends(get_current_user)):
        if user["role"] not in roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This account is not allowed to perform this action")
        return user
    return check


def demo_user(db_path, role):
    username = "demo_coach" if role == "coach" else "demo_player_1"
    user = find_user(db_path, username)
    if not user or user["role"] != role:
        raise HTTPException(status_code=503, detail="Demo accounts have not been seeded")
    return user


def require_local_demo(request: Request):
    enabled = os.environ.get("DEMO_AUTH_ENABLED", "").strip().lower() in {"1", "true", "yes"}
    if not enabled:
        raise HTTPException(status_code=404, detail="Demo authentication is disabled")

    address = request.client.host if request.client else ""
    try:
        if not ipaddress.ip_address(address).is_loopback:
            raise HTTPException(status_code=403, detail="Demo authentication is only available locally")
    except ValueError:
        raise HTTPException(status_code=403, detail="Demo authentication is only available locally") from None

    if request.url.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise HTTPException(status_code=403, detail="Demo authentication requires a local host")
    proxy_headers = {"forwarded", "via", "x-real-ip"}
    if any(
        header.lower() in proxy_headers or header.lower().startswith("x-forwarded-")
        for header in request.headers
    ):
        raise HTTPException(status_code=403, detail="Demo authentication is unavailable through a proxy")
    origin = request.headers.get("origin")
    if origin and origin != "http://localhost:5173":
        raise HTTPException(status_code=403, detail="Demo authentication requires the local ScoutDrill frontend")