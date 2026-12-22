from datetime import timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from .config import settings
from .timeutil import utcnow

_ph = PasswordHasher()


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _ph.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def make_token(user, device_id=None) -> str:
    """Web sessions last session_hours. A phone's token names its device and lasts device_session_days."""
    life = timedelta(days=settings.device_session_days) if device_id else timedelta(hours=settings.session_hours)
    exp = (utcnow() + life).replace(tzinfo=timezone.utc)
    payload = {"sub": str(user.id), "cid": str(user.company_id), "tv": user.token_version, "exp": exp}
    if device_id:
        payload["did"] = str(device_id)
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def read_token(token: str) -> dict:
    return jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
