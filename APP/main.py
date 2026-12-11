import os
import asyncio
import secrets
import string
import logging
import time
import base64
import re
import threading
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from typing import List, Optional
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass
from fastapi import FastAPI, Depends, HTTPException, status, Query, Request, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from .database import engine, Base, get_db, verify_db_connection
from .models import User, Group, GroupMember, ProductItem
from .schemas import (
    UserSignup, UserLogin, UserOut, Token,
    GroupCreate, GroupUpdate, GroupJoin, GroupOut, GroupMemberOut, GroupMemberRoleUpdate,
    ProductCreate, ProductUpdate, ProductOut, ProductSummaryOut,
    BarcodeScanRequest, BarcodeScanResponse,
    ShelfLifeRequest, ShelfLifeResponse,
    ExtractLabelRequest, ExtractLabelResponse,
    ImageScanResponse, ImageScanBase64Request,
    NotificationOut, NotificationUnreadCount, CronJobSummary,
)
from .auth import (
    hash_password, verify_password, create_access_token,
    get_current_user, get_optional_user
)
from .shelflife_engine import (
    lookup_barcode, estimate_shelf_life_from_text,
    calculate_expiry_from_mfg, parse_date_from_ocr,
    match_category_shelf_life
)
from .supabase_auth import get_supabase_user, get_optional_supabase_user
from .vision_ocr import extract_text_from_image, extract_product_name_from_ocr, ACCEPTED_IMAGE_TYPES, MAX_IMAGE_SIZE_BYTES
from .notification_engine import run_daily_expiry_check, run_expiry_check_manual

logger = logging.getLogger(__name__)


# ==========================================
# LIFESPAN: Startup / Shutdown
# ==========================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan: run startup tasks before serving, cleanup on shutdown."""
    # Startup: safely initialize database schema
    try:
        Base.metadata.create_all(bind=engine)
        if not verify_db_connection():
            logger.warning("Database connection check failed at startup. Will retry on incoming requests.")
        else:
            logger.info("Database tables and connection verified successfully.")
    except Exception as e:
        logger.error(
            f"Database initialization warning at startup: {e}. "
            f"Note: On Render, ensure you use the Supabase IPv4 Pooler connection string (aws-0-*.pooler.supabase.com)."
        )

    # Start APScheduler for daily expiry notifications
    scheduler = None
    try:
        from apscheduler.schedulers.asyncio import AsyncIOScheduler
        from apscheduler.triggers.cron import CronTrigger

        async def _scheduled_expiry_check():
            await asyncio.to_thread(run_daily_expiry_check)

        scheduler = AsyncIOScheduler()
        scheduler.add_job(
            _scheduled_expiry_check,
            CronTrigger(hour=6, minute=0),  # 6:00 AM UTC daily
            id="daily_expiry_check",
            replace_existing=True,
        )
        scheduler.start()
        logger.info("APScheduler started — daily expiry check scheduled at 06:00 UTC.")
    except Exception as e:
        logger.warning(f"APScheduler failed to start (notifications will be disabled): {e}")

    logger.info("Expirify API started successfully.")
    yield
    # Shutdown
    if scheduler:
        scheduler.shutdown(wait=False)
    logger.info("Expirify API shutting down.")


app = FastAPI(
    title="Expirify API",
    description="Backend API for Expirify Date Scanning & Expiry Tracker Software",
    version="1.0.0",
    lifespan=lifespan,
)


# ==========================================
# PROCESS TIME MIDDLEWARE & EXCEPTION HANDLER
# ==========================================

@app.middleware("http")
async def add_process_time_header(request: Request, call_next):
    start_time = time.perf_counter()
    response = await call_next(request)
    process_time = time.perf_counter() - start_time
    response.headers["X-Process-Time"] = f"{process_time:.4f}s"
    return response


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled error processing {request.method} {request.url.path}: {exc}", exc_info=True)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "An internal server error occurred. Please try again later."}
    )


# ==========================================
# CORS CONFIGURATION (Lovable, Vercel, Localhost & Cloud Friendly)
# ==========================================

_allowed_origins_raw = os.getenv("ALLOWED_ORIGINS", "*")
_origin_regex = (
    r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$"
    r"|^https://.*\.lovableproject\.com$"
    r"|^https://.*\.lovable\.app$"
    r"|^https://.*\.lovable\.dev$"
    r"|^https://.*\.vercel\.app$"
    r"|^https://expirify\.anasfareedi\.in$"
    r"|^https://.*\.onrender\.com$"
)

if _allowed_origins_raw.strip() == "*":
    # Wildcard mode: allow only the trusted-origin regex patterns.
    # Do NOT append r"|.*" — that would allow ANY website to make credentialed requests (CSRF risk).
    _cors_origins = []
    _cors_origin_regex = _origin_regex
    if os.getenv("RENDER") or os.getenv("VERCEL"):
        logger.warning(
            "ALLOWED_ORIGINS is '*' in production. Set explicit comma-separated origins in ALLOWED_ORIGINS."
        )
else:
    _cors_origins = [o.strip() for o in _allowed_origins_raw.split(",") if o.strip()]
    _cors_origin_regex = None

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_origin_regex=_cors_origin_regex,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Process-Time", "Content-Range"],
)


# ==========================================
# RATE LIMITING (Thread-safe & Proxy-aware)
# ==========================================

_rate_limit_lock = threading.Lock()
_rate_limit_attempts: dict[str, list[float]] = defaultdict(list)
_RATE_LIMIT_WINDOW = 300  # 5 minutes
_RATE_LIMIT_MAX_ATTEMPTS = 10  # max 10 attempts per window for auth/join endpoints
_SCAN_RATE_LIMIT_WINDOW = 60  # 1 minute
_SCAN_RATE_LIMIT_MAX_ATTEMPTS = 30  # max 30 scan/AI lookups per minute per IP
_last_cleanup_time = time.time()


def _get_client_ip(request: Request) -> str:
    """Extract real client IP from reverse-proxy headers.

    Uses the LAST entry in X-Forwarded-For (appended by the trusted reverse proxy),
    not the first entry which is client-controlled and trivially spoofed.
    Falls back to the direct TCP connection address, then X-Real-IP.
    """
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        # Last IP is injected by the trusted reverse proxy (Render / nginx), not the client
        ips = [ip.strip() for ip in forwarded.split(",") if ip.strip()]
        if ips:
            return ips[-1]
    if request.client and request.client.host:
        return request.client.host
    real_ip = request.headers.get("X-Real-IP")
    if real_ip:
        return real_ip.strip()
    return "127.0.0.1"


def _check_rate_limit(
    client_ip: str,
    bucket: str = "auth",
    max_attempts: int = _RATE_LIMIT_MAX_ATTEMPTS,
    window: int = _RATE_LIMIT_WINDOW,
):
    """Raises 429 if the client has exceeded the rate limit for the given bucket."""
    global _last_cleanup_time
    now = time.time()
    key = f"{bucket}:{client_ip}"

    with _rate_limit_lock:
        # Periodic cleanup every 10 minutes to prevent memory leak
        if now - _last_cleanup_time > 600:
            max_window = max(_RATE_LIMIT_WINDOW, _SCAN_RATE_LIMIT_WINDOW)
            stale_keys = [k for k, times in _rate_limit_attempts.items() if not times or now - times[-1] >= max_window]
            for k in stale_keys:
                del _rate_limit_attempts[k]
            _last_cleanup_time = now

        attempts = _rate_limit_attempts[key]
        _rate_limit_attempts[key] = [t for t in attempts if now - t < window]
        if len(_rate_limit_attempts[key]) >= max_attempts:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please try again later."
            )
        _rate_limit_attempts[key].append(now)


# ==========================================
# HELPER FUNCTIONS
# ==========================================

MAX_INVITE_CODE_ATTEMPTS = 10


def generate_unique_invite_code(db: Session, prefix: str = "EXP-") -> str:
    """Generate a unique invite code, retrying on collision."""
    chars = string.ascii_uppercase + string.digits
    for _ in range(MAX_INVITE_CODE_ATTEMPTS):
        code = f"{prefix}{''.join(secrets.choice(chars) for _ in range(6))}"
        existing = db.query(Group).filter(Group.invite_code == code).first()
        if not existing:
            return code
    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Failed to generate a unique invite code. Please try again."
    )


def compute_product_status(expiry_date_str: str) -> tuple[str, int]:
    """Compute product freshness status and days remaining from expiry date string."""
    if not expiry_date_str:
        return "fresh", 30

    try:
        exp_dt = datetime.strptime(expiry_date_str.strip(), "%Y-%m-%d")
        now_dt = datetime.now(timezone.utc)
        days_left = (exp_dt.date() - now_dt.date()).days

        if days_left < 0:
            return "expired", days_left
        elif days_left <= 3:
            return "expiring_soon", days_left
        else:
            return "fresh", days_left
    except (ValueError, AttributeError):
        logger.warning(f"Invalid expiry_date format: '{expiry_date_str}', defaulting to fresh/30")
        return "fresh", 30


def _build_product_out(p: ProductItem) -> ProductOut:
    """Build a ProductOut response from a ProductItem ORM object, computing live status."""
    status_val, days_left = compute_product_status(p.expiry_date)
    return ProductOut(
        id=p.id,
        group_id=p.group_id,
        user_id=p.user_id,
        name=p.name,
        brand=p.brand,
        barcode=p.barcode,
        category=p.category,
        mfg_date=p.mfg_date,
        expiry_date=p.expiry_date,
        shelf_life_days=p.shelf_life_days,
        status=status_val,
        quantity=p.quantity,
        storage_location=p.storage_location,
        notes=p.notes,
        image_url=p.image_url,
        days_left=days_left,
        created_at=p.created_at,
    )


def _get_user_group_ids(db: Session, user_id: int) -> list[int]:
    """Get all group IDs the user is a member of."""
    return [
        gid for (gid,) in db.query(GroupMember.group_id)
        .filter(GroupMember.user_id == user_id)
        .all()
    ]


def _verify_product_access(db: Session, product: ProductItem, user_id: int):
    """Verify the current user has access to the product (owner or group member)."""
    if product.user_id == user_id:
        return  # Owner always has access

    if product.group_id:
        is_member = db.query(GroupMember).filter(
            GroupMember.group_id == product.group_id,
            GroupMember.user_id == user_id,
        ).first()
        if is_member:
            return

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You do not have access to this product."
    )


def _verify_group_membership(db: Session, group_id: int, user_id: int) -> GroupMember:
    """Verify the current user is a member of the specified group and return membership."""
    membership = db.query(GroupMember).filter(
        GroupMember.group_id == group_id,
        GroupMember.user_id == user_id,
    ).first()
    if not membership:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not a member of this group."
        )
    return membership


def _verify_group_admin(db: Session, group_id: int, user_id: int) -> Group:
    """Verify the current user is an active admin (or creator who is still a member) of the group."""
    group = db.query(Group).filter(Group.id == group_id).first()
    if not group:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Group not found.")

    membership = db.query(GroupMember).filter(
        GroupMember.group_id == group_id,
        GroupMember.user_id == user_id,
    ).first()
    if not membership or (membership.role != "admin" and group.created_by != user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges required for this group action."
        )
    return group


def _ensure_remaining_admin_before_departure(db: Session, group: Group, leaving_user_id: int):
    """Prevent leaving or removing the sole admin while other members remain in the group."""
    total_members = db.query(func.count(GroupMember.id)).filter(GroupMember.group_id == group.id).scalar() or 0
    if total_members <= 1:
        return

    other_admins = (
        db.query(func.count(GroupMember.id))
        .filter(
            GroupMember.group_id == group.id,
            GroupMember.user_id != leaving_user_id,
            GroupMember.role == "admin",
        )
        .scalar()
        or 0
    )
    if other_admins == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot remove the only admin while other members remain. Promote another member to admin or delete the group.",
        )


def _escape_like_term(term: str) -> str:
    """Escapes SQL LIKE wildcards (% and _) to avoid unintended pattern matching or DoS."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# ==========================================
# ROOT & HEALTH ENDPOINTS
# ==========================================

@app.get("/")
def root():
    return {
        "status": "online",
        "app": "Expirify REST API",
        "version": "1.0.0",
        "documentation": "/docs",
        "endpoints": {
            "signup": "/signup",
            "login": "/login",
            "me": "/me",
            "groups": "/groups",
            "products": "/products",
            "summary": "/products/summary",
            "expiring_soon": "/products/expiring-soon",
            "scan_barcode": "/products/scan-barcode",
            "estimate_expiry": "/products/estimate-expiry",
            "extract_label": "/products/extract-label"
        }
    }


@app.get("/health", tags=["Health"])
@app.get("/api/health", tags=["Health"])
def health():
    db_ok = verify_db_connection()
    return {
        "status": "healthy" if db_ok else "degraded",
        "database": "connected" if db_ok else "disconnected",
        "timestamp": datetime.now(timezone.utc).isoformat()
    }


# ==========================================
# AUTHENTICATION ENDPOINTS (Email & Phone)
# ==========================================

@app.post("/signup", response_model=Token, tags=["Auth"])
@app.post("/api/auth/signup", response_model=Token, tags=["Auth"])
def signup(user_data: UserSignup, request: Request, db: Session = Depends(get_db)):
    _check_rate_limit(_get_client_ip(request), bucket="signup")
    if not user_data.email and not user_data.phone:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please provide at least an Email address or Phone number to register."
        )

    # Check existing user
    if user_data.email:
        existing_email = db.query(User).filter(User.email == user_data.email.strip().lower()).first()
        if existing_email:
            raise HTTPException(status_code=400, detail="User with this email already exists.")

    if user_data.phone:
        existing_phone = db.query(User).filter(User.phone == user_data.phone.strip()).first()
        if existing_phone:
            raise HTTPException(status_code=400, detail="User with this phone number already exists.")

    # Atomic transaction: create user + default group + membership
    try:
        new_user = User(
            name=user_data.name.strip(),
            email=user_data.email.strip().lower() if user_data.email else None,
            phone=user_data.phone.strip() if user_data.phone else None,
            password_hash=hash_password(user_data.password)
        )
        db.add(new_user)
        db.flush()

        # Create default 'Home' group for the new user
        invite_code = generate_unique_invite_code(db)
        default_group = Group(
            name=f"{new_user.name}'s Home",
            group_type="Home",
            invite_code=invite_code,
            created_by=new_user.id
        )
        db.add(default_group)
        db.flush()

        # Add user as Admin of default group
        group_member = GroupMember(
            group_id=default_group.id,
            user_id=new_user.id,
            role="admin"
        )
        db.add(group_member)

        db.commit()
        db.refresh(new_user)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Account with this email or phone already exists."
        )
    except Exception:
        db.rollback()
        raise

    access_token = create_access_token(data={"sub": str(new_user.id)})
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": new_user
    }


@app.post("/login", response_model=Token, tags=["Auth"])
@app.post("/api/auth/login", response_model=Token, tags=["Auth"])
def login(login_data: UserLogin, request: Request, db: Session = Depends(get_db)):
    client_ip = _get_client_ip(request)
    _check_rate_limit(client_ip, bucket="login")

    identifier = login_data.identifier.strip()

    # Query by email or phone
    user = db.query(User).filter(
        (User.email == identifier.lower()) | (User.phone == identifier)
    ).first()

    if not user or not verify_password(login_data.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Email/Phone or Password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    access_token = create_access_token(data={"sub": str(user.id)})
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": user
    }


@app.get("/me", response_model=UserOut, tags=["Auth"])
@app.get("/api/auth/me", response_model=UserOut, tags=["Auth"])
def get_profile(current_user: User = Depends(get_current_user)):
    return current_user


# ==========================================
# GROUP MANAGEMENT ENDPOINTS
# ==========================================

@app.post("/groups", response_model=GroupOut, tags=["Groups"])
@app.post("/groups/create", response_model=GroupOut, tags=["Groups"])
@app.post("/lists", response_model=GroupOut, tags=["Lists"])
@app.post("/lists/create", response_model=GroupOut, tags=["Lists"])
def create_group(group_data: GroupCreate, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    code = generate_unique_invite_code(db)
    try:
        new_group = Group(
            name=group_data.name.strip(),
            group_type=group_data.group_type or "Home",
            invite_code=code,
            created_by=current_user.id
        )
        db.add(new_group)
        db.flush()

        membership = GroupMember(
            group_id=new_group.id,
            user_id=current_user.id,
            role="admin"
        )
        db.add(membership)
        db.commit()
        db.refresh(new_group)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Group creation failed due to a conflict. Please try again.")

    return GroupOut(
        id=new_group.id,
        name=new_group.name,
        group_type=new_group.group_type,
        invite_code=new_group.invite_code,
        created_by=new_group.created_by,
        member_count=1,
        created_at=new_group.created_at
    )


@app.post("/groups/join", response_model=GroupOut, tags=["Groups"])
@app.post("/lists/join", response_model=GroupOut, tags=["Lists"])
def join_group(join_data: GroupJoin, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _check_rate_limit(_get_client_ip(request), bucket="join")
    code = join_data.invite_code.strip().upper()
    group = db.query(Group).filter(Group.invite_code == code).first()
    if not group:
        raise HTTPException(status_code=404, detail="Invalid group invite code.")

    existing = db.query(GroupMember).filter(
        GroupMember.group_id == group.id,
        GroupMember.user_id == current_user.id
    ).first()

    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You are already a member of this list."
        )

    try:
        membership = GroupMember(
            group_id=group.id,
            user_id=current_user.id,
            role="member"
        )
        db.add(membership)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You are already a member of this list."
        )

    member_count = db.query(func.count(GroupMember.id)).filter(GroupMember.group_id == group.id).scalar()

    return GroupOut(
        id=group.id,
        name=group.name,
        group_type=group.group_type,
        invite_code=group.invite_code,
        created_by=group.created_by,
        member_count=member_count,
        created_at=group.created_at
    )


@app.get("/groups", response_model=List[GroupOut], tags=["Groups"])
@app.get("/lists", response_model=List[GroupOut], tags=["Lists"])
def list_user_groups(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    user_group_ids = [
        gid for (gid,) in db.query(GroupMember.group_id).filter(GroupMember.user_id == current_user.id).all()
    ]
    if not user_group_ids:
        return []

    groups = db.query(Group).filter(Group.id.in_(user_group_ids)).all()

    # Pre-fetch member counts in single grouped query
    counts_query = (
        db.query(GroupMember.group_id, func.count(GroupMember.id))
        .filter(GroupMember.group_id.in_(user_group_ids))
        .group_by(GroupMember.group_id)
        .all()
    )
    counts_map = dict(counts_query)

    return [
        GroupOut(
            id=g.id,
            name=g.name,
            group_type=g.group_type,
            invite_code=g.invite_code,
            created_by=g.created_by,
            member_count=counts_map.get(g.id, 1),
            created_at=g.created_at
        )
        for g in groups
    ]


@app.get("/groups/{group_id}", response_model=GroupOut, tags=["Groups"])
@app.get("/lists/{group_id}", response_model=GroupOut, tags=["Lists"])
def get_group(group_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _verify_group_membership(db, group_id, current_user.id)
    group = db.query(Group).filter(Group.id == group_id).first()
    if not group:
        raise HTTPException(status_code=404, detail="Group not found.")

    member_count = db.query(func.count(GroupMember.id)).filter(GroupMember.group_id == group.id).scalar() or 1
    return GroupOut(
        id=group.id,
        name=group.name,
        group_type=group.group_type,
        invite_code=group.invite_code,
        created_by=group.created_by,
        member_count=member_count,
        created_at=group.created_at
    )


@app.put("/groups/{group_id}", response_model=GroupOut, tags=["Groups"])
@app.put("/lists/{group_id}", response_model=GroupOut, tags=["Lists"])
def update_group(
    group_id: int,
    group_data: GroupUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    group = _verify_group_admin(db, group_id, current_user.id)

    if group_data.name is not None:
        group.name = group_data.name.strip()
    if group_data.group_type is not None:
        group.group_type = group_data.group_type.strip()

    db.commit()
    db.refresh(group)

    member_count = db.query(func.count(GroupMember.id)).filter(GroupMember.group_id == group.id).scalar() or 1
    return GroupOut(
        id=group.id,
        name=group.name,
        group_type=group.group_type,
        invite_code=group.invite_code,
        created_by=group.created_by,
        member_count=member_count,
        created_at=group.created_at
    )


@app.delete("/groups/{group_id}", tags=["Groups"])
@app.delete("/lists/{group_id}", tags=["Lists"])
def delete_group(group_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    group = _verify_group_admin(db, group_id, current_user.id)
    db.delete(group)
    db.commit()
    return {"message": "Group deleted successfully", "id": group_id}


@app.get("/groups/{group_id}/members", response_model=List[GroupMemberOut], tags=["Groups"])
@app.get("/lists/{group_id}/members", response_model=List[GroupMemberOut], tags=["Lists"])
def list_group_members(group_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _verify_group_membership(db, group_id, current_user.id)

    members_with_users = (
        db.query(GroupMember, User)
        .join(User, GroupMember.user_id == User.id)
        .filter(GroupMember.group_id == group_id)
        .all()
    )

    return [
        GroupMemberOut(
            id=m.id,
            user_id=u.id,
            name=u.name,
            email=u.email,
            phone=u.phone,
            role=m.role,
            joined_at=m.joined_at
        )
        for m, u in members_with_users
    ]


@app.put("/groups/{group_id}/members/{user_id}", response_model=GroupMemberOut, tags=["Groups"])
@app.put("/lists/{group_id}/members/{user_id}", response_model=GroupMemberOut, tags=["Lists"])
def update_group_member_role(
    group_id: int,
    user_id: int,
    role_data: GroupMemberRoleUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    group = _verify_group_admin(db, group_id, current_user.id)

    membership = db.query(GroupMember).filter(
        GroupMember.group_id == group_id,
        GroupMember.user_id == user_id
    ).first()
    if not membership:
        raise HTTPException(status_code=404, detail="Group member not found.")

    if role_data.role != "admin":
        if group.created_by == user_id and current_user.id != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot demote the group creator."
            )
        if membership.role == "admin":
            _ensure_remaining_admin_before_departure(db, group, user_id)

    membership.role = role_data.role
    db.commit()
    db.refresh(membership)

    user = db.query(User).filter(User.id == user_id).first()
    return GroupMemberOut(
        id=membership.id,
        user_id=user.id,
        name=user.name,
        email=user.email,
        phone=user.phone,
        role=membership.role,
        joined_at=membership.joined_at
    )


@app.delete("/groups/{group_id}/members/{user_id}", tags=["Groups"])
@app.delete("/lists/{group_id}/members/{user_id}", tags=["Lists"])
def remove_group_member(
    group_id: int,
    user_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    group = db.query(Group).filter(Group.id == group_id).first()
    if not group:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Group not found.")

    # Allow self-removal (leaving) or admin removal
    if current_user.id != user_id:
        _verify_group_admin(db, group_id, current_user.id)
        if group.created_by == user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot remove the group creator."
            )
    else:
        _verify_group_membership(db, group_id, current_user.id)

    membership = db.query(GroupMember).filter(
        GroupMember.group_id == group_id,
        GroupMember.user_id == user_id
    ).first()
    if not membership:
        raise HTTPException(status_code=404, detail="Member not found in this group.")

    if membership.role == "admin":
        _ensure_remaining_admin_before_departure(db, group, user_id)

    db.delete(membership)
    db.commit()
    return {"message": "Member removed from group successfully", "group_id": group_id, "user_id": user_id}


@app.post("/groups/{group_id}/leave", tags=["Groups"])
@app.post("/lists/{group_id}/leave", tags=["Lists"])
def leave_group(group_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    group = db.query(Group).filter(Group.id == group_id).first()
    if not group:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Group not found.")

    membership = _verify_group_membership(db, group_id, current_user.id)
    if membership.role == "admin":
        _ensure_remaining_admin_before_departure(db, group, current_user.id)

    db.delete(membership)
    db.commit()
    return {"message": "You have left the group successfully", "group_id": group_id}


# ==========================================
# BARCODE SCANNING & SMART EXPIRY ENGINE
# ==========================================

@app.post("/products/scan-barcode", response_model=BarcodeScanResponse, tags=["Scanner"])
@app.post("/scan-barcode", response_model=BarcodeScanResponse, tags=["Scanner"])
@app.post("/api/v1/scan-barcode", response_model=BarcodeScanResponse, tags=["Scanner"])
def scan_barcode_endpoint(payload: BarcodeScanRequest, request: Request):
    _check_rate_limit(
        _get_client_ip(request),
        bucket="scan",
        max_attempts=_SCAN_RATE_LIMIT_MAX_ATTEMPTS,
        window=_SCAN_RATE_LIMIT_WINDOW,
    )
    barcode = payload.barcode.strip()
    info = lookup_barcode(barcode)

    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    _, est_exp = calculate_expiry_from_mfg(today_str, info["default_shelf_life_days"])

    return BarcodeScanResponse(
        found=info["found"],
        barcode=barcode,
        name=info.get("name"),
        brand=info.get("brand"),
        category=info.get("category", "General Food"),
        default_shelf_life_days=info["default_shelf_life_days"],
        estimated_expiry_date=est_exp,
        image_url=info.get("image_url"),
        source=info["source"]
    )


@app.get("/products/scan-barcode/{barcode}", response_model=BarcodeScanResponse, tags=["Scanner"])
@app.get("/scan-barcode/{barcode}", response_model=BarcodeScanResponse, tags=["Scanner"])
@app.get("/api/v1/scan-barcode/{barcode}", response_model=BarcodeScanResponse, tags=["Scanner"])
def scan_barcode_get_by_path(barcode: str, request: Request):
    """Direct URL lookup for barcode (e.g. GET /products/scan-barcode/5449000000996)."""
    return scan_barcode_endpoint(BarcodeScanRequest(barcode=barcode), request)


@app.get("/products/scan-barcode", response_model=BarcodeScanResponse, tags=["Scanner"])
@app.get("/scan-barcode", response_model=BarcodeScanResponse, tags=["Scanner"])
def scan_barcode_get_by_query(request: Request, barcode: str = Query(..., description="Barcode number to scan")):
    """Query parameter lookup for barcode (e.g. GET /products/scan-barcode?barcode=5449000000996)."""
    return scan_barcode_endpoint(BarcodeScanRequest(barcode=barcode), request)


@app.post("/products/estimate-expiry", response_model=ShelfLifeResponse, tags=["Scanner"])
@app.post("/estimate-expiry", response_model=ShelfLifeResponse, tags=["Scanner"])
def estimate_expiry_endpoint(payload: ShelfLifeRequest, request: Request):
    _check_rate_limit(
        _get_client_ip(request),
        bucket="scan",
        max_attempts=_SCAN_RATE_LIMIT_MAX_ATTEMPTS,
        window=_SCAN_RATE_LIMIT_WINDOW,
    )
    prod_name = payload.product_name or ""
    cat = payload.category or ""

    if payload.barcode and (not prod_name or not cat):
        b_info = lookup_barcode(payload.barcode)
        if b_info.get("found"):
            prod_name = prod_name or b_info.get("name") or ""
            cat = cat or b_info.get("category") or ""

    prod_name = prod_name or "General Food Product"
    shelf_life = estimate_shelf_life_from_text(prod_name, cat)
    mfg_fmt, exp_fmt = calculate_expiry_from_mfg(payload.mfg_date, shelf_life)

    return ShelfLifeResponse(
        mfg_date=mfg_fmt,
        product_name=prod_name,
        category=cat.title() if cat else "General Food",
        estimated_shelf_life_days=shelf_life,
        calculated_expiry_date=exp_fmt,
        source=f"Expirify Shelf Life Engine ({shelf_life} days duration)"
    )


@app.post("/products/extract-label", response_model=ExtractLabelResponse, tags=["Scanner"])
@app.post("/extract-label", response_model=ExtractLabelResponse, tags=["Scanner"])
def extract_label_endpoint(payload: ExtractLabelRequest, request: Request):
    _check_rate_limit(
        _get_client_ip(request),
        bucket="scan",
        max_attempts=_SCAN_RATE_LIMIT_MAX_ATTEMPTS,
        window=_SCAN_RATE_LIMIT_WINDOW,
    )
    text = payload.text or ""
    mfg_ocr, exp_ocr = parse_date_from_ocr(text)

    if not mfg_ocr and payload.mfg_date:
        mfg_ocr = payload.mfg_date

    extracted_name = extract_product_name_from_ocr(text)
    shelf_days = 30
    if mfg_ocr and not exp_ocr:
        shelf_days = estimate_shelf_life_from_text(extracted_name or text)
        _, exp_ocr = calculate_expiry_from_mfg(mfg_ocr, shelf_days)

    return ExtractLabelResponse(
        mfg_date=mfg_ocr,
        expiry_date=exp_ocr,
        product_name=extracted_name or "Scanned Item",
        category="General",
        estimated_shelf_life_days=shelf_days,
        raw_text=text
    )


# ==========================================
# PRODUCT INVENTORY CRUD ENDPOINTS
# ==========================================

def _query_products(
    db: Session,
    user_id: int,
    group_id: Optional[int] = None,
    status: Optional[str] = None,
    storage_location: Optional[str] = None,
    category: Optional[str] = None,
    search: Optional[str] = None,
    limit: Optional[int] = None,
    offset: Optional[int] = None,
) -> List[ProductOut]:
    """Internal product query engine with filtering and permission checking.

    Status filtering and pagination are pushed to the database for efficiency.
    Status thresholds mirror compute_product_status: expired (<0d), expiring_soon (0–3d), fresh (>3d).
    YYYY-MM-DD strings are lexicographically sortable, making SQL date-range comparisons safe.
    """
    query = db.query(ProductItem)

    if group_id is not None:
        _verify_group_membership(db, group_id, user_id)
        query = query.filter(ProductItem.group_id == group_id)
    else:
        user_group_ids = _get_user_group_ids(db, user_id)
        query = query.filter(
            (ProductItem.group_id.in_(user_group_ids)) | (ProductItem.user_id == user_id)
        )

    if storage_location:
        query = query.filter(ProductItem.storage_location == storage_location.strip())

    if category:
        query = query.filter(ProductItem.category.ilike(category.strip()))

    if search:
        escaped_search = _escape_like_term(search.strip())
        s_term = f"%{escaped_search}%"
        query = query.filter(
            (ProductItem.name.ilike(s_term, escape="\\")) |
            (ProductItem.brand.ilike(s_term, escape="\\")) |
            (ProductItem.barcode.ilike(s_term, escape="\\"))
        )

    # Translate status filter into SQL using expiry_date string comparison.
    # Thresholds exactly match compute_product_status so live status never diverges.
    if status:
        valid_statuses = {"expired", "expiring_soon", "fresh"}
        if status not in valid_statuses:
            raise HTTPException(
                status_code=422,
                detail=f"Invalid status '{status}'. Allowed values: expired, expiring_soon, fresh.",
            )
        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        expiring_soon_cutoff = (datetime.now(timezone.utc) + timedelta(days=3)).strftime("%Y-%m-%d")
        if status == "expired":
            query = query.filter(ProductItem.expiry_date < today_str)
        elif status == "expiring_soon":
            query = query.filter(
                ProductItem.expiry_date >= today_str,
                ProductItem.expiry_date <= expiring_soon_cutoff,
            )
        elif status == "fresh":
            query = query.filter(ProductItem.expiry_date > expiring_soon_cutoff)

    query = query.order_by(ProductItem.expiry_date.asc())

    # Apply pagination at the database level — avoids loading the entire table into Python
    if offset is not None:
        query = query.offset(offset)
    if limit is not None:
        query = query.limit(limit)

    return [_build_product_out(p) for p in query.all()]


@app.post("/products", response_model=ProductOut, tags=["Products"])
def create_product(
    prod: ProductCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    if prod.group_id:
        _verify_group_membership(db, prod.group_id, current_user.id)

    status_val, days_left = compute_product_status(prod.expiry_date)

    new_prod = ProductItem(
        group_id=prod.group_id,
        user_id=current_user.id,
        name=prod.name.strip(),
        brand=prod.brand,
        barcode=prod.barcode,
        category=(prod.category.title() if prod.category else "General Food"),
        mfg_date=prod.mfg_date,
        expiry_date=prod.expiry_date,
        shelf_life_days=prod.shelf_life_days,
        status=status_val,
        quantity=prod.quantity,
        storage_location=prod.storage_location or "Pantry",
        notes=prod.notes,
        image_url=prod.image_url
    )
    db.add(new_prod)
    db.commit()
    db.refresh(new_prod)

    return _build_product_out(new_prod)


@app.get("/products", response_model=List[ProductOut], tags=["Products"])
def get_products(
    group_id: Optional[int] = Query(None),
    status: Optional[str] = Query(None),  # fresh, expiring_soon, expired
    storage_location: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    limit: Optional[int] = Query(None, ge=1, le=500),
    offset: Optional[int] = Query(None, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return _query_products(
        db=db,
        user_id=current_user.id,
        group_id=group_id,
        status=status,
        storage_location=storage_location,
        category=category,
        search=search,
        limit=limit,
        offset=offset,
    )


@app.get("/products/summary", response_model=ProductSummaryOut, tags=["Products"])
def get_products_summary(
    group_id: Optional[int] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Returns total count, status breakdown, and storage/category breakdowns."""
    all_prods = _query_products(
        db=db,
        user_id=current_user.id,
        group_id=group_id
    )

    fresh_count = sum(1 for p in all_prods if p.status == "fresh")
    expiring_soon_count = sum(1 for p in all_prods if p.status == "expiring_soon")
    expired_count = sum(1 for p in all_prods if p.status == "expired")

    by_storage: dict[str, int] = defaultdict(int)
    by_category: dict[str, int] = defaultdict(int)

    for p in all_prods:
        loc = p.storage_location or "Pantry"
        by_storage[loc] += 1
        cat = p.category or "General Food"
        by_category[cat] += 1

    return ProductSummaryOut(
        total_products=len(all_prods),
        fresh_count=fresh_count,
        expiring_soon_count=expiring_soon_count,
        expired_count=expired_count,
        by_storage_location=dict(by_storage),
        by_category=dict(by_category)
    )


@app.get("/products/expiring-soon", response_model=List[ProductOut], tags=["Products"])
@app.get("/expiring-soon", response_model=List[ProductOut], tags=["Products"])
def get_expiring_soon_products(
    group_id: Optional[int] = Query(None),
    days: int = Query(7, ge=1, le=90),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Returns products that will expire in the next N days (default 7) and are not yet expired."""
    all_prods = _query_products(
        db=db,
        user_id=current_user.id,
        group_id=group_id
    )
    return [p for p in all_prods if 0 <= p.days_left <= days]


@app.get("/products/expired", response_model=List[ProductOut], tags=["Products"])
def get_expired_products(
    group_id: Optional[int] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Returns products that are already expired."""
    all_prods = _query_products(
        db=db,
        user_id=current_user.id,
        group_id=group_id
    )
    return [p for p in all_prods if p.days_left < 0]


@app.get("/products/{product_id}", response_model=ProductOut, tags=["Products"])
def get_product(product_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    p = db.query(ProductItem).filter(ProductItem.id == product_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Product not found.")

    _verify_product_access(db, p, current_user.id)
    return _build_product_out(p)


@app.put("/products/{product_id}", response_model=ProductOut, tags=["Products"])
def update_product(
    product_id: int,
    prod_data: ProductUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    p = db.query(ProductItem).filter(ProductItem.id == product_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Product not found.")

    _verify_product_access(db, p, current_user.id)

    # Fields that should never be cleared to None
    _REQUIRED_FIELDS = {"name", "expiry_date"}

    data_dict = prod_data.model_dump(exclude_unset=True)
    next_mfg = data_dict.get("mfg_date", p.mfg_date) if "mfg_date" in data_dict else p.mfg_date
    next_exp = data_dict.get("expiry_date") or p.expiry_date
    if next_mfg and next_exp and next_mfg > next_exp:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="mfg_date cannot be later than expiry_date",
        )

    for field, val in data_dict.items():
        if val is None and field in _REQUIRED_FIELDS:
            continue  # Don't clear required fields
        if field == "category" and val:
            val = val.title()
        setattr(p, field, val)

    # Re-calculate status and keep in sync with DB if expiry_date changed
    if "expiry_date" in data_dict and data_dict["expiry_date"]:
        p.status, _ = compute_product_status(p.expiry_date)

    db.commit()
    db.refresh(p)

    return _build_product_out(p)


@app.delete("/products/{product_id}", tags=["Products"])
def delete_product(product_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    p = db.query(ProductItem).filter(ProductItem.id == product_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Product not found.")

    _verify_product_access(db, p, current_user.id)

    db.delete(p)
    db.commit()
    return {"message": "Product deleted successfully", "id": product_id}


# ==========================================
# IMAGE OCR SCANNING ENDPOINT (Supabase JWT)
# ==========================================

def _validate_image_format(content_type: str, filename: str) -> bool:
    """Validate image MIME type or file extension (supports mobile camera uploads)."""
    ct = (content_type or "").lower().strip()
    fn = (filename or "").lower().strip()
    valid_exts = [".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tiff", ".heic", ".heif"]
    if any(fn.endswith(ext) for ext in valid_exts):
        return True
    if ct in ACCEPTED_IMAGE_TYPES or ct in ("image/jpg", "image/pjpeg", "image/heic", "image/heif"):
        return True
    return False


async def _read_upload_bounded(upload: UploadFile, max_bytes: int) -> Optional[bytes]:
    """Read an UploadFile in chunks, aborting before exceeding max_bytes to prevent OOM."""
    chunks: list[bytes] = []
    total = 0
    chunk_size = 64 * 1024
    while True:
        chunk = await upload.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def _process_image_ocr(
    image_bytes: bytes,
    user_id: Optional[str] = None,
    mime_type: str = "image/jpeg",
) -> ImageScanResponse:
    """Core image OCR pipeline: text extraction, date parsing, and shelf life estimation."""
    if not image_bytes:
        return ImageScanResponse(success=False, error="Empty image file.")

    if len(image_bytes) > MAX_IMAGE_SIZE_BYTES:
        return ImageScanResponse(
            success=False,
            error=f"Image too large ({len(image_bytes) / 1024 / 1024:.1f} MB). "
                  f"Maximum size is {MAX_IMAGE_SIZE_BYTES / 1024 / 1024:.0f} MB."
        )

    # Step 1: OCR — extract raw text from image
    raw_text = extract_text_from_image(image_bytes, mime_type=mime_type or "image/jpeg")
    if not raw_text:
        return ImageScanResponse(
            success=False,
            error="Could not extract text from image. Ensure the label is clearly visible."
        )

    # Step 2: Parse dates from OCR text
    mfg_date, exp_date = parse_date_from_ocr(raw_text)

    # Step 3: Extract product name heuristically
    product_name = extract_product_name_from_ocr(raw_text)

    # Step 3b: Detect barcode from label text if visible
    detected_barcode = None
    barcode_candidates = re.findall(r"\b(\d{8}|\d{12,14})\b", raw_text)
    for cand in barcode_candidates:
        if cand.startswith("202") and len(cand) == 8:
            continue  # Ignore YYYYMMDD dates
        detected_barcode = cand
        break

    # Step 4: Estimate shelf life and calculate missing expiry
    shelf_life_days = None
    category = None

    if detected_barcode:
        b_info = lookup_barcode(detected_barcode)
        if b_info.get("found"):
            product_name = product_name or b_info.get("name")
            category = b_info.get("category")
            if b_info.get("default_shelf_life_days"):
                shelf_life_days = b_info["default_shelf_life_days"]

    if product_name and not shelf_life_days:
        matched = match_category_shelf_life(product_name)
        if matched is not None:
            category, shelf_life_days = matched[0].title(), matched[1]
        else:
            shelf_life_days = estimate_shelf_life_from_text(product_name)

    if mfg_date and not exp_date and shelf_life_days:
        _, exp_date = calculate_expiry_from_mfg(mfg_date, shelf_life_days)

    # Determine confidence level
    confidence = "low"
    if exp_date and mfg_date:
        confidence = "high"
    elif exp_date or mfg_date or detected_barcode:
        confidence = "medium"

    if user_id:
        logger.info(f"Image scan by Supabase user {user_id}: product='{product_name}', exp='{exp_date}'")

    return ImageScanResponse(
        success=True,
        raw_text=raw_text[:2000],  # Truncate very long OCR output
        product_name=product_name,
        barcode=detected_barcode,
        mfg_date=mfg_date,
        expiry_date=exp_date,
        category=category,
        estimated_shelf_life_days=shelf_life_days,
        confidence=confidence,
    )


@app.post("/api/v1/scan", response_model=ImageScanResponse, tags=["Scanner V1"])
@app.post("/products/scan-image", response_model=ImageScanResponse, tags=["Scanner V1"])
async def scan_image_label(
    request: Request,
    image: UploadFile = File(...),
    user_id: Optional[str] = Depends(get_optional_supabase_user),
):
    """
    Upload a product label image for OCR scanning (multipart/form-data).
    Extracts text via Gemini Multimodal Vision, detects MFG/EXP dates,
    and returns structured product information.
    """
    _check_rate_limit(
        _get_client_ip(request),
        bucket="scan",
        max_attempts=_SCAN_RATE_LIMIT_MAX_ATTEMPTS,
        window=_SCAN_RATE_LIMIT_WINDOW,
    )
    if not _validate_image_format(image.content_type or "", image.filename or ""):
        return ImageScanResponse(
            success=False,
            error=f"Unsupported image type: {image.content_type or 'unknown'}. "
                  f"Accepted: JPEG, PNG, WebP, BMP, GIF, TIFF, HEIC."
        )

    image_bytes = await _read_upload_bounded(image, MAX_IMAGE_SIZE_BYTES)
    if image_bytes is None:
        return ImageScanResponse(
            success=False,
            error=f"Image too large. Maximum size is {MAX_IMAGE_SIZE_BYTES / 1024 / 1024:.0f} MB."
        )

    mime_type = image.content_type if image.content_type in ACCEPTED_IMAGE_TYPES else "image/jpeg"
    return _process_image_ocr(image_bytes, user_id=user_id, mime_type=mime_type)


@app.post("/api/v1/scan-base64", response_model=ImageScanResponse, tags=["Scanner V1"])
@app.post("/products/scan-image-base64", response_model=ImageScanResponse, tags=["Scanner V1"])
def scan_image_label_base64(
    payload: ImageScanBase64Request,
    request: Request,
    user_id: Optional[str] = Depends(get_optional_supabase_user),
):
    """
    Upload a product label image as base64 string (JSON body).
    Useful for direct camera canvas captures from React / Lovable frontend.
    """
    _check_rate_limit(
        _get_client_ip(request),
        bucket="scan",
        max_attempts=_SCAN_RATE_LIMIT_MAX_ATTEMPTS,
        window=_SCAN_RATE_LIMIT_WINDOW,
    )
    raw_b64 = payload.image_base64.strip()
    mime_type = payload.mime_type or "image/jpeg"
    if "," in raw_b64:
        header, raw_b64 = raw_b64.split(",", 1)
        if header.startswith("data:") and ";" in header:
            header_mime = header[5:].split(";", 1)[0].strip().lower()
            if header_mime in ACCEPTED_IMAGE_TYPES:
                mime_type = header_mime

    max_b64_chars = ((MAX_IMAGE_SIZE_BYTES + 2) // 3) * 4 + 1024
    if len(raw_b64) > max_b64_chars:
        return ImageScanResponse(
            success=False,
            error=f"Image too large. Maximum size is {MAX_IMAGE_SIZE_BYTES / 1024 / 1024:.0f} MB."
        )

    raw_b64 = re.sub(r"\s+", "", raw_b64)
    try:
        image_bytes = base64.b64decode(raw_b64, validate=True)
    except Exception:
        return ImageScanResponse(success=False, error="Invalid base64 image data.")

    if mime_type not in ACCEPTED_IMAGE_TYPES:
        mime_type = "image/jpeg"

    return _process_image_ocr(image_bytes, user_id=user_id, mime_type=mime_type)


# ==========================================
# NOTIFICATION ENDPOINTS (Supabase JWT)
# ==========================================

@app.get("/api/v1/notifications", response_model=List[NotificationOut], tags=["Notifications"])
def get_notifications(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    unread_only: bool = Query(False),
    user_id: str = Depends(get_supabase_user),
):
    """List the authenticated user's notifications (unread first, newest first)."""
    from .supabase_client import get_supabase_admin_client

    supabase = get_supabase_admin_client()
    if not supabase:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Notification service is not configured."
        )

    query = (
        supabase.table("notifications")
        .select("*")
        .eq("user_id", user_id)
        .order("is_read", desc=False)  # Unread first
        .order("created_at", desc=True)
        .range(offset, offset + limit - 1)
    )

    if unread_only:
        query = query.eq("is_read", False)

    response = query.execute()
    return [
        NotificationOut(
            id=str(n["id"]),
            user_id=str(n["user_id"]),
            item_id=str(n["item_id"]) if n.get("item_id") else None,
            list_id=str(n["list_id"]) if n.get("list_id") else None,
            type=n.get("type", "info"),
            title=n.get("title", ""),
            message=n.get("message", ""),
            is_read=n.get("is_read", False),
            created_at=n.get("created_at", ""),
        )
        for n in response.data
    ]


@app.get("/api/v1/notifications/unread-count", response_model=NotificationUnreadCount, tags=["Notifications"])
def get_unread_notification_count(
    user_id: str = Depends(get_supabase_user),
):
    """Get the count of unread notifications (for badge display)."""
    from .supabase_client import get_supabase_admin_client

    supabase = get_supabase_admin_client()
    if not supabase:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Notification service is not configured."
        )

    response = (
        supabase.table("notifications")
        .select("id", count="exact")
        .eq("user_id", user_id)
        .eq("is_read", False)
        .execute()
    )

    return NotificationUnreadCount(unread_count=response.count or 0)


@app.put("/api/v1/notifications/{notification_id}/read", tags=["Notifications"])
def mark_notification_read(
    notification_id: str,
    user_id: str = Depends(get_supabase_user),
):
    """Mark a single notification as read."""
    from .supabase_client import get_supabase_admin_client

    supabase = get_supabase_admin_client()
    if not supabase:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Notification service is not configured."
        )

    response = (
        supabase.table("notifications")
        .update({"is_read": True})
        .eq("id", notification_id)
        .eq("user_id", user_id)  # Ensure user owns this notification
        .execute()
    )

    if not response.data:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification not found or does not belong to you."
        )

    return {"message": "Notification marked as read", "id": notification_id}


@app.put("/api/v1/notifications/mark-all-read", tags=["Notifications"])
def mark_all_notifications_read(
    user_id: str = Depends(get_supabase_user),
):
    """Mark all of the user's notifications as read."""
    from .supabase_client import get_supabase_admin_client

    supabase = get_supabase_admin_client()
    if not supabase:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Notification service is not configured."
        )

    supabase.table("notifications").update(
        {"is_read": True}
    ).eq("user_id", user_id).eq("is_read", False).execute()

    return {"message": "All notifications marked as read"}


# ==========================================
# ADMIN / CRON MANUAL TRIGGER
# ==========================================

@app.post("/api/v1/admin/run-expiry-check", response_model=CronJobSummary, tags=["Admin"])
def trigger_expiry_check_manual(
    user_id: str = Depends(get_supabase_user),
):
    """
    Manually trigger the daily expiry check cron job.
    Useful for testing. Requires Supabase JWT authentication with admin privileges.
    """
    # Admin whitelist — configured as comma-separated Supabase UUIDs in ADMIN_USER_IDS env var.
    # Strip whitespace from each entry to guard against copy-paste errors.
    ADMIN_USER_IDS = [uid.strip() for uid in os.getenv("ADMIN_USER_IDS", "").split(",") if uid.strip()]
    if not ADMIN_USER_IDS or user_id not in ADMIN_USER_IDS:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges required to trigger the expiry check."
        )

    logger.info(f"Manual expiry check triggered by admin user {user_id}")
    result = run_expiry_check_manual()
    return CronJobSummary(**result)
