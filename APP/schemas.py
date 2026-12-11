import re
from typing import Optional, Dict, Any, List
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# ==========================================
# Authentication Schemas
# ==========================================

class UserSignup(BaseModel):
    name: str = Field(..., min_length=1, max_length=100, json_schema_extra={"example": "John Doe"})
    email: Optional[str] = Field(None, json_schema_extra={"example": "user@example.com"})
    phone: Optional[str] = Field(None, json_schema_extra={"example": "+1234567890"})
    password: str = Field(..., min_length=8, max_length=128, json_schema_extra={"example": "Secret@123"})

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        clean = v.strip()
        if not clean:
            raise ValueError("Name cannot be empty or whitespace only")
        return clean

    @field_validator("password")
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        if not re.search(r"[A-Za-z]", v):
            raise ValueError("Password must contain at least one letter")
        if not re.search(r"\d", v):
            raise ValueError("Password must contain at least one digit")
        return v

    @field_validator("email")
    @classmethod
    def validate_email_format(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            v = v.strip().lower()
            if not v:
                return None
            if not re.match(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$", v):
                raise ValueError("Invalid email format")
        return v

    @field_validator("phone")
    @classmethod
    def validate_phone_format(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            v = v.strip()
            if not v:
                return None
            if not re.match(r"^\+?\d{7,15}$", v):
                raise ValueError("Phone must be 7-15 digits, optionally starting with +")
        return v


class UserLogin(BaseModel):
    identifier: str = Field(..., min_length=1, json_schema_extra={"example": "user@example.com or +1234567890"})
    password: str = Field(..., json_schema_extra={"example": "Secret@123"})

    @field_validator("identifier")
    @classmethod
    def validate_identifier(cls, v: str) -> str:
        clean = v.strip()
        if not clean:
            raise ValueError("Identifier cannot be empty")
        return clean


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: Optional[str] = None
    phone: Optional[str] = None
    created_at: datetime


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


# ==========================================
# Group Schemas
# ==========================================

class GroupCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100, json_schema_extra={"example": "My Sweet Home"})
    group_type: Optional[str] = Field("Home", json_schema_extra={"example": "Home"})  # Home, Office, Hostel, Gym, Custom

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        clean = v.strip()
        if not clean:
            raise ValueError("Group name cannot be empty or whitespace only")
        return clean


class GroupUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=100, json_schema_extra={"example": "Main Kitchen Pantry"})
    group_type: Optional[str] = Field(None, json_schema_extra={"example": "Office"})

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            clean = v.strip()
            if not clean:
                raise ValueError("Group name cannot be empty or whitespace only")
            return clean
        return v


class GroupJoin(BaseModel):
    invite_code: str = Field(..., min_length=1, json_schema_extra={"example": "EXP-7890"})

    @model_validator(mode="before")
    @classmethod
    def normalize_keys(cls, data: Any) -> Any:
        if isinstance(data, dict):
            code = data.get("invite_code") or data.get("join_code") or data.get("code")
            if code:
                data["invite_code"] = str(code).strip().upper()
        return data

    @field_validator("invite_code")
    @classmethod
    def validate_invite_code(cls, v: str) -> str:
        clean = v.strip().upper()
        if not clean:
            raise ValueError("Invite code cannot be empty")
        return clean


class GroupMemberOut(BaseModel):
    id: int
    user_id: int
    name: str
    email: Optional[str] = None
    phone: Optional[str] = None
    role: str
    joined_at: datetime


class GroupMemberRoleUpdate(BaseModel):
    role: str = Field(..., pattern="^(admin|member)$", json_schema_extra={"example": "admin"})


class GroupOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    group_type: str
    invite_code: str
    join_code: Optional[str] = None
    created_by: Optional[int] = None
    member_count: int = 1
    created_at: datetime

    @model_validator(mode="after")
    def set_join_code(self) -> "GroupOut":
        if not self.join_code and self.invite_code:
            self.join_code = self.invite_code
        return self


# ==========================================
# Product Schemas
# ==========================================

_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ProductCreate(BaseModel):
    group_id: Optional[int] = None
    name: str = Field(..., min_length=1, max_length=200, json_schema_extra={"example": "Organic Fresh Milk"})
    brand: Optional[str] = Field(None, max_length=100, json_schema_extra={"example": "Amul / Nestlé"})
    barcode: Optional[str] = Field(None, max_length=100, json_schema_extra={"example": "8901234567890"})
    category: Optional[str] = Field("General Food", max_length=100, json_schema_extra={"example": "Dairy"})
    mfg_date: Optional[str] = Field(None, json_schema_extra={"example": "2026-09-01"})  # YYYY-MM-DD
    expiry_date: str = Field(..., json_schema_extra={"example": "2026-09-10"})           # YYYY-MM-DD
    shelf_life_days: Optional[int] = Field(None, ge=0, json_schema_extra={"example": 9})
    quantity: int = Field(1, ge=1, json_schema_extra={"example": 1})
    storage_location: str = Field("Pantry", json_schema_extra={"example": "Fridge"})  # Fridge, Pantry, Freezer
    notes: Optional[str] = Field(None, max_length=1000, json_schema_extra={"example": "Buy 2 more next week"})
    image_url: Optional[str] = None

    @field_validator("name")
    @classmethod
    def validate_product_name(cls, v: str) -> str:
        clean = v.strip()
        if not clean:
            raise ValueError("Product name cannot be empty")
        return clean

    @field_validator("brand", "barcode", "category", "storage_location", "notes", "image_url")
    @classmethod
    def clean_optional_strings(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            clean = v.strip()
            return clean if clean else None
        return None

    @field_validator("image_url")
    @classmethod
    def validate_image_url(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not re.match(r"^https?://", v, re.IGNORECASE):
            raise ValueError("image_url must use http:// or https://")
        return v

    @field_validator("expiry_date")
    @classmethod
    def validate_expiry_date(cls, v: str) -> str:
        v = v.strip()
        if not _DATE_PATTERN.match(v):
            raise ValueError("expiry_date must be in YYYY-MM-DD format")
        try:
            datetime.strptime(v, "%Y-%m-%d")
        except ValueError:
            raise ValueError("expiry_date is not a valid calendar date")
        return v

    @field_validator("mfg_date")
    @classmethod
    def validate_mfg_date(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            v = v.strip()
            if not v:
                return None
            if not _DATE_PATTERN.match(v):
                raise ValueError("mfg_date must be in YYYY-MM-DD format")
            try:
                datetime.strptime(v, "%Y-%m-%d")
            except ValueError:
                raise ValueError("mfg_date is not a valid calendar date")
            return v
        return None

    @model_validator(mode="after")
    def validate_date_order(self) -> "ProductCreate":
        if self.mfg_date and self.expiry_date:
            if self.mfg_date > self.expiry_date:
                raise ValueError("mfg_date cannot be later than expiry_date")
        return self


class ProductUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=200)
    brand: Optional[str] = Field(None, max_length=100)
    barcode: Optional[str] = Field(None, max_length=100)
    category: Optional[str] = Field(None, max_length=100)
    mfg_date: Optional[str] = None
    expiry_date: Optional[str] = None
    shelf_life_days: Optional[int] = Field(None, ge=0)
    quantity: Optional[int] = Field(None, ge=1)
    storage_location: Optional[str] = None
    notes: Optional[str] = Field(None, max_length=1000)
    image_url: Optional[str] = None

    @field_validator("name")
    @classmethod
    def validate_product_name(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            clean = v.strip()
            if not clean:
                raise ValueError("Product name cannot be empty")
            return clean
        return None

    @field_validator("brand", "barcode", "category", "storage_location", "notes", "image_url")
    @classmethod
    def clean_optional_strings(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            clean = v.strip()
            return clean if clean else None
        return None

    @field_validator("image_url")
    @classmethod
    def validate_image_url(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not re.match(r"^https?://", v, re.IGNORECASE):
            raise ValueError("image_url must use http:// or https://")
        return v

    @field_validator("expiry_date")
    @classmethod
    def validate_expiry_date(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            v = v.strip()
            if not v:
                return None
            if not _DATE_PATTERN.match(v):
                raise ValueError("expiry_date must be in YYYY-MM-DD format")
            try:
                datetime.strptime(v, "%Y-%m-%d")
            except ValueError:
                raise ValueError("expiry_date is not a valid calendar date")
            return v
        return None

    @field_validator("mfg_date")
    @classmethod
    def validate_mfg_date(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            v = v.strip()
            if not v:
                return None
            if not _DATE_PATTERN.match(v):
                raise ValueError("mfg_date must be in YYYY-MM-DD format")
            try:
                datetime.strptime(v, "%Y-%m-%d")
            except ValueError:
                raise ValueError("mfg_date is not a valid calendar date")
            return v
        return None

    @model_validator(mode="after")
    def validate_date_order(self) -> "ProductUpdate":
        if self.mfg_date and self.expiry_date:
            if self.mfg_date > self.expiry_date:
                raise ValueError("mfg_date cannot be later than expiry_date")
        return self


class ProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    group_id: Optional[int] = None
    user_id: int
    name: str
    brand: Optional[str] = None
    barcode: Optional[str] = None
    category: str
    mfg_date: Optional[str] = None
    expiry_date: str
    shelf_life_days: Optional[int] = None
    status: str
    quantity: int
    storage_location: str
    notes: Optional[str] = None
    image_url: Optional[str] = None
    days_left: int
    created_at: datetime


class ProductSummaryOut(BaseModel):
    total_products: int
    fresh_count: int
    expiring_soon_count: int
    expired_count: int
    by_storage_location: Dict[str, int]
    by_category: Dict[str, int]


# ==========================================
# Scanner & Shelf Life Calculation Schemas
# ==========================================

class BarcodeScanRequest(BaseModel):
    barcode: str = Field(..., min_length=1, max_length=100, json_schema_extra={"example": "5449000000996"})

    @field_validator("barcode")
    @classmethod
    def validate_barcode(cls, v: str) -> str:
        clean = v.strip()
        if not clean:
            raise ValueError("Barcode cannot be empty")
        return clean


class BarcodeScanResponse(BaseModel):
    found: bool
    barcode: str
    name: Optional[str] = None
    brand: Optional[str] = None
    category: Optional[str] = "General Food"
    default_shelf_life_days: int = 30
    estimated_expiry_date: Optional[str] = None
    image_url: Optional[str] = None
    source: str = "Open Food Facts & Expirify Engine"


class ShelfLifeRequest(BaseModel):
    mfg_date: str = Field(..., json_schema_extra={"example": "2026-09-01"})  # YYYY-MM-DD
    product_name: Optional[str] = Field(None, max_length=200, json_schema_extra={"example": "Pasteurized Whole Milk"})
    category: Optional[str] = Field(None, max_length=100, json_schema_extra={"example": "Dairy"})
    barcode: Optional[str] = None

    @field_validator("mfg_date")
    @classmethod
    def validate_mfg(cls, v: str) -> str:
        v = v.strip()
        if not _DATE_PATTERN.match(v):
            raise ValueError("mfg_date must be in YYYY-MM-DD format")
        try:
            datetime.strptime(v, "%Y-%m-%d")
        except ValueError:
            raise ValueError("mfg_date is not a valid calendar date")
        return v


class ShelfLifeResponse(BaseModel):
    mfg_date: str
    product_name: str
    category: str
    estimated_shelf_life_days: int
    calculated_expiry_date: str
    source: str


class ExtractLabelRequest(BaseModel):
    text: Optional[str] = Field(None, max_length=5000, json_schema_extra={"example": "MFG: 01/09/2026 EXP: 10/09/2026 BATCH 442A"})
    mfg_date: Optional[str] = None

    @field_validator("mfg_date")
    @classmethod
    def validate_mfg_date(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            v = v.strip()
            if not v:
                return None
            if not _DATE_PATTERN.match(v):
                raise ValueError("mfg_date must be in YYYY-MM-DD format")
            try:
                datetime.strptime(v, "%Y-%m-%d")
            except ValueError:
                raise ValueError("mfg_date is not a valid calendar date")
            return v
        return None


class ExtractLabelResponse(BaseModel):
    mfg_date: Optional[str] = None
    expiry_date: Optional[str] = None
    product_name: Optional[str] = None
    category: Optional[str] = None
    estimated_shelf_life_days: Optional[int] = None
    raw_text: Optional[str] = None


# ==========================================
# Image Scan (OCR) Schemas
# ==========================================

class ImageScanResponse(BaseModel):
    """Response from the /api/v1/scan image OCR endpoint."""
    success: bool
    raw_text: Optional[str] = None
    product_name: Optional[str] = None
    barcode: Optional[str] = None
    mfg_date: Optional[str] = None
    expiry_date: Optional[str] = None
    category: Optional[str] = None
    estimated_shelf_life_days: Optional[int] = None
    confidence: str = "low"  # low, medium, high
    error: Optional[str] = None


class ImageScanBase64Request(BaseModel):
    """Payload for uploading a base64 encoded image (e.g. from camera canvas or data URL)."""
    image_base64: str = Field(..., max_length=15_000_000, description="Base64 encoded image string, with or without data URL prefix")
    mime_type: Optional[str] = Field("image/jpeg", description="MIME type of the image if known")


# ==========================================
# Notification Schemas
# ==========================================

class NotificationOut(BaseModel):
    """A single notification record."""
    id: str
    user_id: str
    item_id: Optional[str] = None
    list_id: Optional[str] = None
    type: str  # expiry_warning, expired, info
    title: str
    message: str
    is_read: bool = False
    created_at: str


class NotificationUnreadCount(BaseModel):
    """Quick unread notification count for badge display."""
    unread_count: int


class CronJobSummary(BaseModel):
    """Summary response from manual cron job trigger."""
    success: bool
    checked_at: Optional[str] = None
    total_notifications: int = 0
    windows: List[Dict[str, Any]] = []
    error: Optional[str] = None

