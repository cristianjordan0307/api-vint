"""
auth_jwt.py — Utilidades de hash bcrypt y tokens JWT para modo PostgreSQL 17.
Compatible con los hashes bcrypt migrados desde auth.users.encrypted_password.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt

from config import get_settings


@dataclass
class AuthUser:
    """Objeto usuario compatible con la interfaz esperada por routers/dependencias."""

    id: str
    email: str
    role: str = "comprador"
    id_usuario: int | None = None
    user_metadata: dict[str, Any] = field(default_factory=dict)


def hash_password(plain_password: str) -> str:
    """Genera un hash bcrypt ($2b$) compatible con pgcrypto y Supabase."""
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(plain_password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str | None) -> bool:
    """Verifica contraseña plana contra hash bcrypt ($2a$/$2b$/$2y$)."""
    if not hashed_password or not plain_password:
        return False
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"),
            hashed_password.encode("utf-8"),
        )
    except Exception:
        return False


def create_access_token(
    user_id: str,
    email: str,
    role: str = "comprador",
    id_usuario: int | None = None,
    extra_claims: dict[str, Any] | None = None,
) -> str:
    """Firma un token JWT HS256 con expiración configurable."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "email": email,
        "role": role,
        "id_usuario": id_usuario,
        "iat": now,
        "exp": now + timedelta(minutes=settings.JWT_EXPIRE_MINUTES),
    }
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any]:
    """Decodifica y valida firma/expiración de un JWT."""
    settings = get_settings()
    return jwt.decode(
        token,
        settings.JWT_SECRET,
        algorithms=[settings.JWT_ALGORITHM],
    )
