import pytest
from APP.shelflife_engine import (
    estimate_shelf_life_from_text,
    ask_gemini_shelf_life,
    parse_date_from_ocr,
    calculate_expiry_from_mfg,
    lookup_barcode,
    CATEGORY_SHELF_LIFE
)

def test_barcode_scan_endpoint(client):
    r_scan = client.post("/products/scan-barcode", json={"barcode": "5449000000996"})
    assert r_scan.status_code == 200
    res = r_scan.json()
    assert "found" in res
    assert "default_shelf_life_days" in res

def test_estimate_expiry_endpoint(client):
    r_est = client.post("/products/estimate-expiry", json={
        "mfg_date": "2026-09-01",
        "product_name": "Organic Whole Milk Tetra Pak",
        "category": "Dairy"
    })
    assert r_est.status_code == 200
    res = r_est.json()
    assert res["mfg_date"] == "2026-09-01"
    assert "calculated_expiry_date" in res
    assert res["estimated_shelf_life_days"] > 0

def test_extract_label_endpoint(client):
    r_ocr = client.post("/products/extract-label", json={
        "text": "MFG: 01/09/2026 EXP: 15/09/2026 BATCH 402"
    })
    assert r_ocr.status_code == 200
    res = r_ocr.json()
    assert res["mfg_date"] == "2026-09-01"
    assert res["expiry_date"] == "2026-09-15"

def test_gemini_direct_product_shelf_life(monkeypatch):
    days = estimate_shelf_life_from_text("Tetra Pak UHT Milk")
    assert isinstance(days, int)
    assert days > 0

    def mock_post(*args, **kwargs):
        class MockResponse:
            status_code = 200
            def json(self):
                return {"candidates": [{"content": {"parts": [{"text": "180"}]}}]}
        return MockResponse()

    monkeypatch.setattr("requests.post", mock_post)
    llm_days = ask_gemini_shelf_life("Tetra Pak UHT Milk")
    assert llm_days == 180

def test_parse_date_ocr_formats():
    # Standard ISO
    mfg, exp = parse_date_from_ocr("MFG 2026-05-10 EXP 2026-11-10")
    assert mfg == "2026-05-10"
    assert exp == "2026-11-10"

    # Month Names (e.g. 01 SEP 2026)
    mfg_m, exp_m = parse_date_from_ocr("MFG: 01 SEP 2026 USE BY: 15 SEP 2026")
    assert mfg_m == "2026-09-01"
    assert exp_m == "2026-09-15"

    # Month-Year format (e.g. EXP 09/2026)
    _, exp_my = parse_date_from_ocr("BEST BEFORE 09/2026")
    assert exp_my == "2026-09-30"

def test_calculate_expiry_from_mfg():
    mfg, exp = calculate_expiry_from_mfg("2026-09-01", 10)
    assert mfg == "2026-09-01"
    assert exp == "2026-09-11"

    # Dot delimiter support
    mfg_dot, exp_dot = calculate_expiry_from_mfg("01.09.2026", 10)
    assert mfg_dot == "2026-09-01"
    assert exp_dot == "2026-09-11"

def test_ocr_bno_exclusion_and_date_clamping():
    # B.NO should not be confused with EXP
    text = "B.NO: 442A MFG: 01/09/2026 EXP: 15/09/2026"
    mfg, exp = parse_date_from_ocr(text)
    assert mfg == "2026-09-01"
    assert exp == "2026-09-15"

    # Safe day clamping for invalid calendar days (e.g. Feb 31 -> Feb 28)
    from APP.shelflife_engine import format_matched_date
    clamped_feb = format_matched_date("31/02/2026", is_expiry=True)
    assert clamped_feb == "2026-02-28"

def test_expanded_categories(monkeypatch):
    assert "tofu" in CATEGORY_SHELF_LIFE
    assert "oat milk" in CATEGORY_SHELF_LIFE
    assert "salmon" in CATEGORY_SHELF_LIFE
    assert "honey" in CATEGORY_SHELF_LIFE
    # Ensure local database lookup is exercised directly
    monkeypatch.setattr("APP.shelflife_engine.ask_gemini_shelf_life", lambda name, cat="": None)
    assert estimate_shelf_life_from_text("Honey Jar") == 730
    assert estimate_shelf_life_from_text("Fresh Salmon Fillet") == 2
    # Regression checks for longest-first word-boundary matching
    assert estimate_shelf_life_from_text("Organic Oat Milk") == 14
    assert estimate_shelf_life_from_text("Unsweetened Almond Milk") == 14
    assert estimate_shelf_life_from_text("Vanilla Ice Cream") == 90
    assert estimate_shelf_life_from_text("Mixed Dry Fruit") == 180
    assert estimate_shelf_life_from_text("Ranch Salad Dressing") == 120
    assert estimate_shelf_life_from_text("Herbal Shampoo") == 730


def test_ocr_invalid_dates_and_multiline():
    from APP.shelflife_engine import format_matched_date

    # Unparseable dates should return None instead of silently substituting today's date
    assert format_matched_date("SEE BOTTOM", is_expiry=True) is None
    assert format_matched_date("15/26", is_expiry=True) is None

    # Multi-line keyword labels should still extract dates
    mfg, exp = parse_date_from_ocr("MFG DATE:\n01/09/2026\nEXPIRY DATE:\n09/2026")
    assert mfg == "2026-09-01"
    assert exp == "2026-09-30"


def test_auth_and_supabase_security_helpers(monkeypatch):
    from unittest.mock import MagicMock
    from fastapi import HTTPException
    from APP.auth import _is_verified_supabase_identity
    import APP.supabase_auth as sa

    assert _is_verified_supabase_identity({"sub": "u1", "email": "a@b.com"}) is True
    assert _is_verified_supabase_identity({"sub": "u1", "email": "a@b.com", "email_verified": False}) is False
    assert _is_verified_supabase_identity({"sub": "u1", "email": "a@b.com", "is_anonymous": True}) is False
    assert _is_verified_supabase_identity({"sub": "u1", "email": "a@b.com", "email_confirmed_at": None}) is False

    # When SUPABASE_JWT_SECRET is unset and Supabase API rejects the token, return 401 (not 503)
    monkeypatch.setattr(sa, "SUPABASE_JWT_SECRET", None)
    mock_admin = MagicMock()
    mock_admin.auth.get_user.side_effect = Exception("invalid token")
    monkeypatch.setattr("APP.supabase_client.get_supabase_admin_client", lambda: mock_admin)
    with pytest.raises(HTTPException) as exc_info:
        sa._decode_supabase_jwt("bad.jwt.token")
    assert exc_info.value.status_code == 401


