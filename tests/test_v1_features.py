import io
import jwt as pyjwt
from datetime import datetime, timezone, timedelta
import pytest
from unittest.mock import patch
from APP.vision_ocr import extract_product_name_from_ocr

TEST_JWT_SECRET = "test_supabase_jwt_secret_key_1234567890"

@pytest.fixture(autouse=True)
def setup_test_jwt_secret(monkeypatch):
    monkeypatch.setenv("SUPABASE_JWT_SECRET", TEST_JWT_SECRET)
    import APP.supabase_auth
    monkeypatch.setattr(APP.supabase_auth, "SUPABASE_JWT_SECRET", TEST_JWT_SECRET)

def create_mock_supabase_token(user_id: str, expired: bool = False):
    exp = datetime.now(timezone.utc) + (timedelta(hours=-1) if expired else timedelta(hours=1))
    payload = {
        "sub": user_id,
        "aud": "authenticated",
        "exp": exp.timestamp(),
        "email": "testuser@example.com"
    }
    return pyjwt.encode(payload, TEST_JWT_SECRET, algorithm="HS256")

def test_product_name_heuristic():
    sample_text = """
    AMUL TAAZA FRESH TONED MILK
    MFG: 01/09/2026
    EXP: 10/09/2026
    BATCH NO: 442A
    MRP Rs 30
    """
    prod_name = extract_product_name_from_ocr(sample_text)
    assert prod_name is not None
    assert "Amul Taaza" in prod_name

def test_v1_scan_image_endpoint(client):
    mock_ocr_text = "NESTLE SLIM MILK\nMFG: 01/09/2026\nEXP: 15/09/2026\nBATCH 891"
    
    with patch("APP.main.extract_text_from_image", return_value=mock_ocr_text):
        file_content = b"fake_image_bytes"
        file_obj = io.BytesIO(file_content)
        
        response = client.post(
            "/api/v1/scan",
            files={"image": ("label.jpg", file_obj, "image/jpeg")}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["mfg_date"] == "2026-09-01"
        assert data["expiry_date"] == "2026-09-15"
        assert data["confidence"] == "high"
        assert "Nestle Slim Milk" in data["product_name"]

def test_v1_scan_unsupported_image(client):
    file_content = b"fake_text_file"
    file_obj = io.BytesIO(file_content)
    
    response = client.post(
        "/api/v1/scan",
        files={"image": ("test.txt", file_obj, "text/plain")}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is False
    assert "Unsupported image type" in data["error"]

def test_supabase_jwt_auth_protected_endpoints(client):
    # Unauthenticated request to notifications endpoint
    r_unauth = client.get("/api/v1/notifications")
    assert r_unauth.status_code == 401
    
    # Invalid token
    r_invalid = client.get("/api/v1/notifications", headers={"Authorization": "Bearer badtoken"})
    assert r_invalid.status_code == 401

    # Expired token
    expired_token = create_mock_supabase_token("user-uuid-123", expired=True)
    r_expired = client.get("/api/v1/notifications", headers={"Authorization": f"Bearer {expired_token}"})
    assert r_expired.status_code == 401

    # Valid token with mocked supabase client
    valid_token = create_mock_supabase_token("user-uuid-123", expired=False)
    with patch("APP.supabase_client.get_supabase_admin_client", return_value=None):
        r_valid_no_db = client.get("/api/v1/notifications", headers={"Authorization": f"Bearer {valid_token}"})
        # Passes auth, but reaches service check
        assert r_valid_no_db.status_code == 503


def test_gemini_only_ocr_without_vision_api(monkeypatch):
    from unittest.mock import MagicMock
    from APP.vision_ocr import extract_text_from_image

    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    called_urls = []

    def mock_post(url, headers=None, json=None, timeout=None):
        called_urls.append((url, json["contents"][0]["parts"][1]["inline_data"]["mime_type"]))
        if "gemini-2.5-flash" in url:
            resp = MagicMock(status_code=404, text="not found")
            return resp
        resp = MagicMock(status_code=200)
        resp.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": "AMUL MILK\nEXP: 10/10/2026"}]}}]
        }
        return resp

    monkeypatch.setattr("APP.vision_ocr.requests.post", mock_post)
    text = extract_text_from_image(b"fake-jpg-bytes", mime_type="image/jpg")
    assert text == "AMUL MILK\nEXP: 10/10/2026"
    assert all("vision.googleapis.com" not in u for u, _ in called_urls)
    assert called_urls[0][1] == "image/jpeg"
    assert len(called_urls) == 2
