import os
import time
from datetime import datetime, timedelta
from typing import Optional
from dataclasses import dataclass
from fastapi import Security, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
import bcrypt
import httpx
from jose import JWTError, jwt
from app.config.settings import settings

security = HTTPBearer(auto_error=False)

SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
JWKS_URL = f"{SUPABASE_URL}/auth/v1/.well-known/jwks.json" if SUPABASE_URL else None
SUPABASE_ISSUER = f"{SUPABASE_URL}/auth/v1" if SUPABASE_URL else None
SUPABASE_AUDIENCE = os.getenv("SUPABASE_JWT_AUDIENCE", "authenticated")
_JWKS_CACHE: dict = {"keys": None, "fetched_at": 0.0}
_JWKS_TTL_SECONDS = 600


@dataclass
class AuthenticatedUser:
    id: str
    email: str
    full_name: Optional[str] = None


def hash_password(password: str) -> str:
    pwd_bytes = password.encode('utf-8')[:72]
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(pwd_bytes, salt).decode('utf-8')


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        pwd_bytes = plain_password.encode('utf-8')[:72]
        hash_bytes = hashed_password.encode('utf-8')
        return bcrypt.checkpw(pwd_bytes, hash_bytes)
    except Exception:
        return False


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)
    return encoded_jwt


def _fetch_jwks() -> list:
    if not JWKS_URL:
        return []
    now = time.time()
    if _JWKS_CACHE["keys"] is not None and now - _JWKS_CACHE["fetched_at"] < _JWKS_TTL_SECONDS:
        return _JWKS_CACHE["keys"]
    try:
        with httpx.Client(timeout=10.0) as client:
            r = client.get(JWKS_URL)
            r.raise_for_status()
            keys = r.json().get("keys", [])
            _JWKS_CACHE["keys"] = keys
            _JWKS_CACHE["fetched_at"] = now
            return keys
    except Exception:
        return _JWKS_CACHE["keys"] or []


def _jwk_for_kid(kid: Optional[str]) -> Optional[dict]:
    keys = _fetch_jwks()
    if not keys:
        return None
    if kid:
        for k in keys:
            if k.get("kid") == kid:
                return k
    if len(keys) == 1:
        return keys[0]
    return None


_ASYMMETRIC_ALGS = {"ES256", "ES384", "ES512", "RS256", "RS384", "RS512"}


def _decode_token(token: str) -> dict:
    try:
        header = jwt.get_unverified_header(token)
    except Exception as e:
        raise JWTError(f"Malformed token header: {e}")

    alg = header.get("alg")
    if not alg:
        raise JWTError("Missing alg in token header")
    if alg == "none":
        raise JWTError("Unsigned tokens are not accepted")

    kid = header.get("kid")

    if alg in _ASYMMETRIC_ALGS:
        key = _jwk_for_kid(kid)
        if not key:
            raise JWTError("No JWKS key found for token kid")
        payload = jwt.decode(
            token,
            key,
            algorithms=[alg],
            audience=SUPABASE_AUDIENCE,
            issuer=SUPABASE_ISSUER,
            options={"verify_aud": bool(SUPABASE_AUDIENCE), "verify_iss": bool(SUPABASE_ISSUER)},
        )
        return payload

    # Symmetric fallback (legacy HS256 tokens signed by this backend).
    # Only accept the explicitly-configured algorithm; never derive it from the
    # token header (prevents alg-confusion when SUPABASE_URL is misconfigured).
    expected_alg = settings.JWT_ALGORITHM
    if expected_alg in _ASYMMETRIC_ALGS:
        raise JWTError("Symmetric token rejected under asymmetric policy")
    if alg != expected_alg:
        raise JWTError("Unexpected token algorithm")
    return jwt.decode(
        token,
        settings.JWT_SECRET,
        algorithms=[expected_alg],
        options={"verify_aud": False},
    )


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Security(security)
) -> AuthenticatedUser:
    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = credentials.credentials
    try:
        payload = _decode_token(token)
        user_id = payload.get("sub") or payload.get("user_id")
        email = payload.get("email") or "user@promptvault.io"
        meta = payload.get("user_metadata") or {}
        name = meta.get("full_name") or meta.get("name") or payload.get("name") or email.split("@")[0]

        if user_id:
            return AuthenticatedUser(
                id=str(user_id),
                email=str(email),
                full_name=str(name),
            )
    except Exception:
        pass

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
