from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, Text, UniqueConstraint
from sqlalchemy.orm import relationship
from .database import Base


def _utc_now():
    """Timezone-aware UTC timestamp factory for SQLAlchemy defaults."""
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    email = Column(String(150), unique=True, index=True, nullable=True)
    phone = Column(String(50), unique=True, index=True, nullable=True)
    password_hash = Column(String(255), nullable=False)
    created_at = Column(DateTime(timezone=True), default=_utc_now)

    memberships = relationship("GroupMember", back_populates="user", cascade="all, delete-orphan")
    products = relationship("ProductItem", back_populates="creator", cascade="all, delete-orphan")


class Group(Base):
    __tablename__ = "groups"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    group_type = Column(String(50), default="Home")  # Home, Office, Hostel, Gym, Custom
    invite_code = Column(String(20), unique=True, index=True, nullable=False)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_utc_now)

    members = relationship("GroupMember", back_populates="group", cascade="all, delete-orphan")
    products = relationship("ProductItem", back_populates="group", cascade="all, delete-orphan")


class GroupMember(Base):
    __tablename__ = "group_members"
    __table_args__ = (
        UniqueConstraint("group_id", "user_id", name="uq_group_member"),
    )

    id = Column(Integer, primary_key=True, index=True)
    group_id = Column(Integer, ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role = Column(String(50), default="member")  # admin, member
    joined_at = Column(DateTime(timezone=True), default=_utc_now)

    group = relationship("Group", back_populates="members")
    user = relationship("User", back_populates="memberships")


class ProductItem(Base):
    __tablename__ = "product_items"

    id = Column(Integer, primary_key=True, index=True)
    group_id = Column(Integer, ForeignKey("groups.id", ondelete="CASCADE"), nullable=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    brand = Column(String(100), nullable=True)
    barcode = Column(String(100), index=True, nullable=True)
    category = Column(String(100), default="General Food")
    mfg_date = Column(String(20), nullable=True)  # Format: YYYY-MM-DD
    expiry_date = Column(String(20), nullable=False, index=True)  # Format: YYYY-MM-DD
    shelf_life_days = Column(Integer, nullable=True)
    status = Column(String(50), default="fresh", index=True)  # fresh, expiring_soon, expired
    quantity = Column(Integer, default=1)
    storage_location = Column(String(50), default="Pantry")  # Fridge, Pantry, Freezer
    notes = Column(Text, nullable=True)
    image_url = Column(String(500), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_utc_now)

    group = relationship("Group", back_populates="products")
    creator = relationship("User", back_populates="products")
