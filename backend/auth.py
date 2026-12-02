"""Users, password hashing and JWT sessions.

No third-party dependency on purpose: this box is often air-gapped, so the
password hash is ``hashlib.scrypt`` (stdlib) and the token is a hand-written
HS256 JWT (``hmac`` + ``base64``). Both are checked by ``tests/smoke.py``.

Design notes
------------
* Stored hash format ``scrypt$<n>$<r>$<p>$<salt_b64>$<hash_b64>`` so the cost
  parameters can be raised later without invalidating existing passwords.
* ``users.token_ver`` is embedded in the token: changing a password (or an admin
  disabling a user) bumps it, which invalidates every token already handed out.
* The signing secret lives in the data directory (``jwt.key``, 0600) so restarts
  keep sessions, or in ``ALPR_JWT_SECRET`` for containers.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from typing import Any, Dict, List, Optional

from . import db

ROLES = ("admin", "operator")
ROLE_LABELS = {"admin": "مدیر", "operator": "اپراتور"}

# cost: ~50-80 ms per hash on a normal CPU, enough to make guessing expensive
_N, _R, _P, _DKLEN = 2**14, 8, 1, 32
TOKEN_TTL = int(os.environ.get("ALPR_TOKEN_TTL", 12 * 3600))  # seconds
# «مرا به خاطر بسپار»: a gate operator who ticks it stays signed in for a month
# on that machine, so a shared desk browser does not need a login every shift.
REMEMBER_TTL = int(os.environ.get("ALPR_REMEMBER_TTL", 30 * 24 * 3600))
MIN_PASSWORD = int(os.environ.get("ALPR_MIN_PASSWORD", 8))

_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")

_JWT_HEADER = {"alg": "HS256", "typ": "JWT"}


# ------------------------------------------------------------------ passwords
def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def hash_password(password: str) -> str:
    """scrypt hash with a fresh salt, parameters recorded in the string."""
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=_N, r=_R, p=_P, dklen=_DKLEN)
    return f"scrypt${_N}${_R}${_P}${_b64e(salt)}${_b64e(dk)}"


def verify_password(password: str, stored: str) -> bool:
    """Constant-time check of a password against a stored hash."""
    try:
        kind, n, r, p, salt_b64, hash_b64 = stored.split("$")
        if kind != "scrypt":
            return False
        salt = _b64d(salt_b64)
        expected = _b64d(hash_b64)
        dk = hashlib.scrypt(
            password.encode("utf-8"), salt=salt, n=int(n), r=int(r), p=int(p), dklen=len(expected)
        )
        return hmac.compare_digest(dk, expected)
    except Exception:
        return False


# ---------------------------------------------------------------------- tokens
def _secret() -> bytes:
    """Signing key: ALPR_JWT_SECRET, else a key file next to the database."""
    env = os.environ.get("ALPR_JWT_SECRET", "").strip()
    if env:
        return env.encode("utf-8")
    path = os.path.join(os.path.dirname(os.path.abspath(db.DB_PATH)), "jwt.key")
    try:
        with open(path, "rb") as f:
            key = f.read().strip()
        if len(key) >= 32:
            return key
    except OSError:
        pass
    key = secrets.token_hex(32).encode()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(key)
    except OSError:
        pass  # read-only checkout: the token still works for this process
    return key


def make_token(user: Dict[str, Any], ttl: int = TOKEN_TTL) -> str:
    now = int(time.time())
    payload = {
        "sub": user["username"],
        "uid": int(user["id"]),
        "role": user.get("role") or "operator",
        "name": user.get("display_name") or user["username"],
        "pv": int(user.get("token_ver") or 1),
        "iat": now,
        "exp": now + int(ttl),
    }
    head = _b64e(json.dumps(_JWT_HEADER, separators=(",", ":")).encode())
    body = _b64e(json.dumps(payload, separators=(",", ":")).encode())
    signing_input = f"{head}.{body}".encode()
    sig = hmac.new(_secret(), signing_input, hashlib.sha256).digest()
    return f"{head}.{body}.{_b64e(sig)}"


def decode_token(token: str) -> Optional[dict]:
    """Claims of a token whose signature and expiry check out, else None."""
    try:
        head, body, sig = token.strip().split(".")
        expected = hmac.new(_secret(), f"{head}.{body}".encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _b64d(sig)):
            return None
        claims = json.loads(_b64d(body))
        if int(claims.get("exp") or 0) < int(time.time()):
            return None
        return claims
    except Exception:
        return None


# ----------------------------------------------------------------------- users
def _row_to_user(row: Dict[str, Any]) -> Dict[str, Any]:
    """Public shape: never leaks the hash."""
    return {
        "id": row["id"],
        "username": row["username"],
        "display_name": row.get("display_name") or "",
        "role": row.get("role") or "operator",
        "active": bool(row.get("active", 1)),
        "created_at": row.get("created_at"),
        "last_login": row.get("last_login"),
    }


def user_count() -> int:
    row = db.one("SELECT COUNT(*) AS n FROM users")
    return int((row or {}).get("n") or 0)


def list_users() -> List[Dict[str, Any]]:
    return [_row_to_user(r) for r in db.rows("SELECT * FROM users ORDER BY id")]


def get_user(uid: int) -> Optional[Dict[str, Any]]:
    row = db.one("SELECT * FROM users WHERE id=?", (int(uid),))
    return _row_to_user(row) if row else None


def user_by_name(username: str) -> Optional[Dict[str, Any]]:
    row = db.one("SELECT * FROM users WHERE lower(username)=lower(?)", (username or "",))
    return _row_to_user(row) if row else None


def _raw_by_name(username: str) -> Optional[Dict[str, Any]]:
    return db.one("SELECT * FROM users WHERE lower(username)=lower(?)", (username or "",))


def _check_username(username: str) -> str:
    name = (username or "").strip()
    if not _USERNAME_RE.match(name):
        raise ValueError("نام کاربری باید ۳ تا ۳۲ کاراکتر و شامل حروف انگلیسی، رقم، نقطه، خط تیره باشد")
    return name


def _check_password(password: str) -> str:
    if not password or len(password) < MIN_PASSWORD:
        raise ValueError(f"رمز عبور باید حداقل {MIN_PASSWORD} کاراکتر باشد")
    return password


def create_user(
    username: str, password: str, role: str = "operator", display_name: str = ""
) -> Dict[str, Any]:
    """Add a user; raises ValueError with a Persian message when invalid."""
    name = _check_username(username)
    _check_password(password)
    if role not in ROLES:
        raise ValueError("نقش نامعتبر است")
    if _raw_by_name(name):
        raise ValueError("این نام کاربری قبلاً ثبت شده است")
    uid = db.execute(
        "INSERT INTO users(username,display_name,role,pass_hash,active,token_ver,created_at)"
        " VALUES(?,?,?,?,1,1,?)",
        (name, (display_name or "").strip(), role, hash_password(password), db.now_iso()),
    )
    return get_user(uid)  # type: ignore[return-value]


def authenticate(username: str, password: str) -> Optional[Dict[str, Any]]:
    """The user when the password matches and the account is active."""
    row = _raw_by_name((username or "").strip())
    if not row or not row.get("active"):
        # Hash anyway: an unknown user must not answer faster than a known one.
        verify_password(password or "", hash_password("x"))
        return None
    if not verify_password(password or "", row["pass_hash"]):
        return None
    db.execute("UPDATE users SET last_login=? WHERE id=?", (db.now_iso(), row["id"]))
    return _row_to_user(row)


def set_password(uid: int, password: str) -> None:
    _check_password(password)
    # token_ver++ invalidates tokens issued before the change
    db.execute(
        "UPDATE users SET pass_hash=?, token_ver=COALESCE(token_ver,1)+1 WHERE id=?",
        (hash_password(password), int(uid)),
    )


def update_user(uid: int, **fields: Any) -> Dict[str, Any]:
    """Change role/active/display_name; refuses to remove the last admin."""
    user = get_user(uid)
    if not user:
        raise ValueError("کاربر پیدا نشد")
    if "role" in fields and fields["role"] not in ROLES:
        raise ValueError("نقش نامعتبر است")
    if ("role" in fields and fields["role"] != "admin") or fields.get("active") is False:
        if user["role"] == "admin" and _admin_count() <= 1:
            raise ValueError("این تنها مدیر سامانه است و نمی‌توان دسترسی‌اش را گرفت")
    if "display_name" in fields:
        db.execute("UPDATE users SET display_name=? WHERE id=?", ((fields["display_name"] or "").strip(), uid))
    if "role" in fields:
        db.execute("UPDATE users SET role=? WHERE id=?", (fields["role"], uid))
    if "active" in fields:
        db.execute(
            "UPDATE users SET active=?, token_ver=COALESCE(token_ver,1)+1 WHERE id=?",
            (1 if fields["active"] else 0, uid),
        )
    if "password" in fields:
        set_password(uid, fields["password"])
    return get_user(uid)  # type: ignore[return-value]


def delete_user(uid: int) -> None:
    user = get_user(uid)
    if not user:
        raise ValueError("کاربر پیدا نشد")
    if user["role"] == "admin" and _admin_count() <= 1:
        raise ValueError("این تنها مدیر سامانه است و حذف نمی‌شود")
    db.execute("DELETE FROM users WHERE id=?", (int(uid),))


def _admin_count() -> int:
    row = db.one("SELECT COUNT(*) AS n FROM users WHERE role='admin' AND active=1")
    return int((row or {}).get("n") or 0)


# -------------------------------------------------------------------- sessions
def user_from_token(token: str) -> Optional[Dict[str, Any]]:
    """The live user a token stands for (checks active + token_ver)."""
    claims = decode_token(token)
    if not claims:
        return None
    raw = db.one("SELECT * FROM users WHERE id=?", (int(claims.get("uid") or 0),))
    if not raw or not raw.get("active"):
        return None
    if int(raw.get("token_ver") or 1) != int(claims.get("pv") or 0):
        return None
    return _row_to_user(raw)


def bearer(request) -> str:
    """Session from the Authorization header, or ?auth=/?token= for <img>, <a> and WebSocket."""
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    try:
        for key in ("auth", "token"):
            value = (request.query_params.get(key) or "").strip()
            if value:
                return value
    except Exception:
        pass
    return ""


def user_from_request(request) -> Optional[Dict[str, Any]]:
    return user_from_token(bearer(request))
