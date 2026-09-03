"""
Supabase JWT authentication for FastAPI.

Validates JWTs issued by Supabase Auth, allowing the FastAPI backend
to authenticate users from the Lovable/React frontend without requiring
separate signup/login endpoints.

Uses local JWT decoding (PyJWT + SUPABASE_JWT_SECRET) for zero-latency
validation — no network call to Supabase needed per request.
"""

import os
import logging
from typing import Optional
from dotenv import load_dotenv
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

load_dotenv()

logger = logging.getLogger(__name__)

# Supabase JWT Secret for local token verification
SUPABASE_JWT_SECRET = os.getenv("SUPABASE_JWT_SECRET")

# Use HTTPBearer instead of OAuth2PasswordBearer since Supabase tokens
# come from the frontend, not from a FastAPI login endpoint
_bearer_scheme = HTTPBearer(auto_error=False)


def _decode_supabase_jwt(token: str) -> dict:
    """
    Decode and verify a Supabase JWT using the project's JWT secret.
    Returns the full payload dict on success.
    Raises HTTPException on failure.
    """
    if not SUPABASE_JWT_SECRET:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Supabase JWT authentication is not configured on this server.",
        )

    try:
        import jwt as pyjwt

        payload = pyjwt.decode(
            token,
            SUPABASE_JWT_SECRET,
            algorithms=["HS256"],
            audience="authenticated",
        )
        return payload

    except pyjwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired. Please log in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except pyjwt.InvalidAudienceError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token audience.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except pyjwt.PyJWTError as e:
        logger.debug(f"Supabase JWT decode error: {e}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or malformed authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )


def get_supabase_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
) -> str:
    """
    FastAPI dependency — extracts and validates the Supabase JWT from the
    Authorization header, returns the user's UUID (sub claim).

    Usage:
        @app.get("/api/v1/protected")
        def protected_endpoint(user_id: str = Depends(get_supabase_user)):
            ...
    """
    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = _decode_supabase_jwt(credentials.credentials)
    user_id = payload.get("sub")

    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token is missing user identity (sub claim).",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user_id


def get_optional_supabase_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
) -> Optional[str]:
    """
    FastAPI dependency — like get_supabase_user but returns None instead of
    raising if no token is provided. Useful for endpoints that work both
    authenticated and unauthenticated.
    """
    if not credentials:
        return None

    try:
        payload = _decode_supabase_jwt(credentials.credentials)
        return payload.get("sub")
    except HTTPException:
        logger.debug("Optional Supabase JWT was invalid, proceeding unauthenticated.")
        return None
