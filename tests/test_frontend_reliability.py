import io
import base64
import jwt as pyjwt
from datetime import datetime, timezone, timedelta
from unittest.mock import patch, MagicMock
import pytest


TEST_JWT_SECRET = "test_supabase_jwt_secret_key_frontend_test_12345"


@pytest.fixture(autouse=True)
def setup_test_jwt(monkeypatch):
    monkeypatch.setenv("SUPABASE_JWT_SECRET", TEST_JWT_SECRET)
    import APP.supabase_auth
    monkeypatch.setattr(APP.supabase_auth, "SUPABASE_JWT_SECRET", TEST_JWT_SECRET)


def create_test_supabase_token(user_id: str, expired: bool = False):
    exp = datetime.now(timezone.utc) + (timedelta(hours=-1) if expired else timedelta(hours=1))
    payload = {
        "sub": user_id,
        "aud": "authenticated",
        "exp": exp.timestamp(),
        "email": "lovable_user@example.com",
    }
    return pyjwt.encode(payload, TEST_JWT_SECRET, algorithm="HS256")


# ==========================================
# 1. BARCODE LOOKUP TESTS (Lovable Contract)
# ==========================================

def test_barcode_lookup_found(client):
    """Test that found barcodes return complete metadata matching Lovable's BarcodeLookupResult."""
    mock_prod = {
        "found": True,
        "barcode": "5449000000996",
        "name": "Coca-Cola Original Taste",
        "brand": "Coca-Cola",
        "category": "Soft Drink",
        "default_shelf_life_days": 180,
        "image_url": "https://images.openfoodfacts.org/images/products/544/900/000/0996/front_en.jpg",
        "source": "Open Food Facts API",
    }
    with patch("APP.main.lookup_barcode", return_value=mock_prod):
        response = client.post(
            "/products/scan-barcode",
            json={"barcode": "5449000000996"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["found"] is True
        assert data["barcode"] == "5449000000996"
        assert data["name"] == "Coca-Cola Original Taste"
        assert data["brand"] == "Coca-Cola"
        assert data["category"] == "Soft Drink"
        assert data["default_shelf_life_days"] == 180
        assert data["estimated_expiry_date"] is not None
        assert data["image_url"] is not None


def test_barcode_lookup_not_found_has_null_name(client):
    """
    CRITICAL FOR LOVABLE FRONTEND:
    When a barcode is NOT found, 'name' and 'brand' must be None (null),
    so that frontend 'result.name || current.name' preserves user input.
    """
    mock_not_found = {
        "found": False,
        "barcode": "9999999999999",
        "name": None,
        "brand": None,
        "category": "General Food",
        "default_shelf_life_days": 30,
        "image_url": None,
        "source": "Default Expirify Fallback",
    }
    with patch("APP.main.lookup_barcode", return_value=mock_not_found):
        response = client.post(
            "/products/scan-barcode",
            json={"barcode": "9999999999999"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["found"] is False
        assert data["barcode"] == "9999999999999"
        # Must be None / null in JSON
        assert data["name"] is None
        assert data["brand"] is None
        assert data["image_url"] is None
        # Default shelf life and estimated date are provided as helpful defaults
        assert data["default_shelf_life_days"] == 30
        assert data["estimated_expiry_date"] is not None


def test_barcode_endpoint_get_and_post_parity(client):
    """Verify that POST, GET with path param, and GET with query param all work identically."""
    mock_result = {
        "found": True,
        "barcode": "8901234567890",
        "name": "Organic Oat Milk",
        "brand": "Oatly",
        "category": "Dairy",
        "default_shelf_life_days": 14,
        "image_url": None,
        "source": "Open Food Facts API",
    }
    with patch("APP.main.lookup_barcode", return_value=mock_result):
        # 1. POST body (as used in Lovable expirify-api.ts)
        r_post = client.post("/products/scan-barcode", json={"barcode": "8901234567890"})
        assert r_post.status_code == 200

        # 2. GET path parameter
        r_get_path = client.get("/products/scan-barcode/8901234567890")
        assert r_get_path.status_code == 200
        assert r_get_path.json()["name"] == "Organic Oat Milk"

        # 3. GET query parameter
        r_get_query = client.get("/products/scan-barcode?barcode=8901234567890")
        assert r_get_query.status_code == 200
        assert r_get_query.json()["name"] == "Organic Oat Milk"


def test_barcode_input_sanitization():
    """Verify shelflife_engine.lookup_barcode sanitizes inputs with whitespace or hyphens."""
    from APP.shelflife_engine import lookup_barcode

    with patch("requests.get") as mock_get:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "status": 1,
            "product": {
                "product_name": "Test Snack",
                "brands": "BrandX",
                "categories_tags": ["en:snacks"],
            }
        }
        mock_get.return_value = mock_resp

        # Barcode with whitespace and hyphens
        res = lookup_barcode(" 890-1234-567890 ")
        assert res["found"] is True
        assert res["barcode"] == "8901234567890"
        assert res["name"] == "Test Snack"


# ==========================================
# 2. CORS PREFLIGHT & HEADERS TESTS
# ==========================================

def test_cors_headers_for_lovable_and_localhost(client):
    """Verify CORS headers are returned for localhost and Lovable preview domains."""
    test_origins = [
        "http://localhost:5173",
        "http://localhost:3000",
        "https://preview-123.lovableproject.com",
        "https://my-app.lovable.app",
        "https://expirify.vercel.app",
        "https://expirify.anasfareedi.in",
    ]

    for origin in test_origins:
        # Preflight OPTIONS request
        res = client.options(
            "/products/scan-barcode",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type, Authorization",
            },
        )
        assert res.status_code == 200, f"Failed for origin: {origin}"
        assert res.headers.get("access-control-allow-origin") == origin
        assert res.headers.get("access-control-allow-credentials") == "true"


# ==========================================
# 3. IMAGE OCR SCANNING TESTS
# ==========================================

def test_image_ocr_mobile_formats(client):
    """Verify image scanning handles image/jpeg, image/jpg, and octet-stream with .jpg."""
    mock_ocr = "ORGANIC ALMOND MILK\nMFG: 01/09/2026\nEXP: 20/09/2026"

    with patch("APP.main.extract_text_from_image", return_value=mock_ocr):
        # 1. image/jpeg
        r_jpeg = client.post(
            "/api/v1/scan",
            files={"image": ("photo.jpg", io.BytesIO(b"fake_jpeg_bytes"), "image/jpeg")},
        )
        assert r_jpeg.status_code == 200
        assert r_jpeg.json()["success"] is True
        assert r_jpeg.json()["expiry_date"] == "2026-09-20"

        # 2. image/jpg (common mobile variant)
        r_jpg = client.post(
            "/api/v1/scan",
            files={"image": ("photo.jpg", io.BytesIO(b"fake_jpg_bytes"), "image/jpg")},
        )
        assert r_jpg.status_code == 200
        assert r_jpg.json()["success"] is True

        # 3. application/octet-stream with .png filename (common camera capture on some mobile browsers)
        r_octet = client.post(
            "/api/v1/scan",
            files={"image": ("camera_snap.png", io.BytesIO(b"fake_png_bytes"), "application/octet-stream")},
        )
        assert r_octet.status_code == 200
        assert r_octet.json()["success"] is True


def test_image_ocr_base64_endpoint(client):
    """Test POST /api/v1/scan-base64 for canvas/dataURL captures."""
    mock_ocr = "PARLE-G BISCUITS\nMFG: 15/08/2026\nEXP: 15/02/2027"
    raw_b64 = base64.b64encode(b"fake_image_bytes").decode("utf-8")
    data_url = f"data:image/jpeg;base64,{raw_b64}"

    with patch("APP.main.extract_text_from_image", return_value=mock_ocr):
        res = client.post(
            "/api/v1/scan-base64",
            json={"image_base64": data_url},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["success"] is True
        assert data["mfg_date"] == "2026-08-15"
        assert data["expiry_date"] == "2027-02-15"


# ==========================================
# 4. SUPABASE JWT DUAL-MODE AUTH TESTS
# ==========================================

def test_supabase_jwt_local_verification(client):
    """Valid local token succeeds."""
    token = create_test_supabase_token("user-uuid-lovable-1")
    with patch("APP.supabase_client.get_supabase_admin_client") as mock_admin:
        # Mock supabase table query to verify token is authenticated
        mock_client = MagicMock()
        mock_query = MagicMock()
        mock_query.eq.return_value = mock_query
        mock_query.order.return_value = mock_query
        mock_query.range.return_value = mock_query
        mock_query.execute.return_value = MagicMock(data=[])
        mock_client.table.return_value.select.return_value = mock_query
        mock_admin.return_value = mock_client

        res = client.get(
            "/api/v1/notifications",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert res.status_code == 200


def test_supabase_jwt_fallback_to_api(client, monkeypatch):
    """When local JWT verification fails (e.g. secret mismatch), fallback to Supabase API."""
    # Unset local secret
    import APP.supabase_auth
    monkeypatch.setattr(APP.supabase_auth, "SUPABASE_JWT_SECRET", None)

    mock_user = MagicMock()
    mock_user.id = "user-uuid-from-api"
    mock_user.email = "api_user@example.com"
    mock_response = MagicMock(user=mock_user)

    mock_admin = MagicMock()
    mock_admin.auth.get_user.return_value = mock_response

    mock_query = MagicMock()
    mock_query.eq.return_value = mock_query
    mock_query.order.return_value = mock_query
    mock_query.range.return_value = mock_query
    mock_query.execute.return_value = MagicMock(data=[])
    mock_admin.table.return_value.select.return_value = mock_query

    with patch("APP.supabase_client.get_supabase_admin_client", return_value=mock_admin):
        res = client.get(
            "/api/v1/notifications",
            headers={"Authorization": "Bearer any_token_verified_by_api"},
        )
        assert res.status_code == 200


# ==========================================
# 5. HEALTH CHECK ENDPOINTS
# ==========================================

def test_health_endpoints(client):
    """Verify both /health and /api/health return live status."""
    r1 = client.get("/health")
    assert r1.status_code == 200
    assert "status" in r1.json()

    r2 = client.get("/api/health")
    assert r2.status_code == 200
    assert "status" in r2.json()
