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
from sqlalchemy.orm import Session

from .database import get_db
from .models import User

logger = logging.getLogger(__name__)

# SECRET_KEY: uses configured environment variable, with a generated fallback if unset
SECRET_KEY = os.getenv("SECRET_KEY")
if not SECRET_KEY:
    import secrets
    SECRET_KEY = secrets.token_hex(32)
    logger.warning(
        "SECRET_KEY environment variable is not set. Generated temporary runtime key. "
        "Set SECRET_KEY in production for persistent JWT tokens."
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


def get_current_user(token: Optional[str] = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided",
            headers={"WWW-Authenticate": "Bearer"},
        )
    # 1. Try local Expirify JWT decoding
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        sub = payload.get("sub")
        if sub is not None:
            user_id = int(sub)
            user = db.query(User).filter(User.id == user_id).first()
            if user is not None:
                return user
    except Exception:
        pass

    # 2. Try Supabase JWT decoding
    try:
        from .supabase_auth import _decode_supabase_jwt
        sp_payload = _decode_supabase_jwt(token)
        sp_sub = sp_payload.get("sub")
        sp_email = sp_payload.get("email")
        if sp_sub and sp_email:
            # Require a real email claim — never auto-create accounts with guessed addresses
            sp_email = sp_email.strip().lower()
            user = db.query(User).filter(User.email == sp_email).first()
            if not user:
                user = User(
                    name=sp_email.split("@")[0],
                    email=sp_email,
                    password_hash=hash_password(secrets.token_hex(32)),
                )
                db.add(user)
                db.commit()
                db.refresh(user)
            return user
    except Exception:
        pass

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired authentication token",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_optional_user(token: Optional[str] = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> Optional[User]:
    if not token:
        return None
    # 1. Try local Expirify JWT
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        sub = payload.get("sub")
        if sub is not None:
            user_id = int(sub)
            user = db.query(User).filter(User.id == user_id).first()
            if user is not None:
                return user
    except Exception:
        pass

    # 2. Try Supabase JWT
    try:
        from .supabase_auth import _decode_supabase_jwt
        sp_payload = _decode_supabase_jwt(token)
        sp_sub = sp_payload.get("sub")
        sp_email = sp_payload.get("email")
        if sp_sub and sp_email:
            return db.query(User).filter(User.email == sp_email.strip().lower()).first()
    except Exception:
        pass

    return None
