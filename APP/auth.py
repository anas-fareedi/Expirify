import os
import logging
import secrets
from datetime import datetime, timezone, timedelta
from typing import Optional
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .database import get_db
from .models import User

logger = logging.getLogger(__name__)

# SECRET_KEY: uses configured environment variable, with a generated fallback if unset
SECRET_KEY = os.getenv("SECRET_KEY")
if not SECRET_KEY:
    SECRET_KEY = secrets.token_hex(32)
    _log = logger.error if (os.getenv("RENDER") or os.getenv("VERCEL")) else logger.warning
    _log(
        "SECRET_KEY environment variable is not set. Generated temporary runtime key. "
        "Set SECRET_KEY in production for persistent JWT tokens across workers and restarts."
    )

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 30  # 30 Days

pwd_context = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="login", auto_error=False)


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def _decode_local_user(token: str, db: Session) -> Optional[User]:
    """Attempt to authenticate a local Expirify JWT and return the matching User."""
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        sub = payload.get("sub")
        if sub is not None:
            user_id = int(sub)
            return db.query(User).filter(User.id == user_id).first()
    except (JWTError, ValueError, TypeError):
        pass
    return None


def _is_verified_supabase_identity(sp_payload: dict) -> bool:
    """Reject anonymous or explicitly unverified Supabase email identities before linking accounts."""
    if sp_payload.get("is_anonymous") is True:
        return False
    if sp_payload.get("email_verified") is False:
        return False
    user_meta = sp_payload.get("user_metadata")
    if isinstance(user_meta, dict) and user_meta.get("email_verified") is False:
        return False
    if "email_confirmed_at" in sp_payload and not sp_payload["email_confirmed_at"]:
        return False
    return True


def _resolve_supabase_user(token: str, db: Session, auto_provision: bool) -> Optional[User]:
    """Authenticate a Supabase JWT and optionally auto-provision a matching local User."""
    try:
        from .supabase_auth import _decode_supabase_jwt
        sp_payload = _decode_supabase_jwt(token)
        sp_sub = sp_payload.get("sub")
        sp_email = sp_payload.get("email")
        if not sp_sub or not sp_email or not _is_verified_supabase_identity(sp_payload):
            return None

        clean_email = sp_email.strip().lower()
        user = db.query(User).filter(User.email == clean_email).first()
        if user or not auto_provision:
            return user

        try:
            user = User(
                name=clean_email.split("@")[0],
                email=clean_email,
                password_hash=hash_password(secrets.token_hex(32)),
            )
            db.add(user)
            db.commit()
            db.refresh(user)
            return user
        except IntegrityError:
            db.rollback()
            return db.query(User).filter(User.email == clean_email).first()
    except HTTPException:
        return None
    except Exception as exc:
        logger.debug(f"Supabase JWT user resolution failed: {exc}")
        return None


def get_current_user(token: Optional[str] = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = _decode_local_user(token, db) or _resolve_supabase_user(token, db, auto_provision=True)
    if user is not None:
        return user

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired authentication token",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_optional_user(token: Optional[str] = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> Optional[User]:
    if not token:
        return None
    return _decode_local_user(token, db) or _resolve_supabase_user(token, db, auto_provision=False)
