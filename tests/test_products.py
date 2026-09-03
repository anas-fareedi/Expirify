import time
from datetime import datetime, timezone, timedelta
import pytest

def test_product_crud_and_idor(client):
    ts = int(time.time())
    owner_email = f"prod_owner_{ts}@expirify.test"
    outsider_email = f"prod_outsider_{ts}@expirify.test"

    # Signups
    r_owner = client.post("/signup", json={"name": "Prod Owner", "email": owner_email, "password": "Password123"})
    token_owner = r_owner.json()["access_token"]
    headers_owner = {"Authorization": f"Bearer {token_owner}"}

    r_outsider = client.post("/signup", json={"name": "Prod Outsider", "email": outsider_email, "password": "Password123"})
    token_outsider = r_outsider.json()["access_token"]
    headers_outsider = {"Authorization": f"Bearer {token_outsider}"}

    # Invalid Date Format
    r_bad_date = client.post("/products", json={"name": "Bad Item", "expiry_date": "invalid-date"}, headers=headers_owner)
    assert r_bad_date.status_code == 422

    # Invalid Date Order: mfg_date after expiry_date
    r_bad_order = client.post("/products", json={
        "name": "Time Traveler Milk",
        "mfg_date": "2026-10-01",
        "expiry_date": "2026-09-01"
    }, headers=headers_owner)
    assert r_bad_order.status_code == 422

    # Create Product
    now = datetime.now(timezone.utc)
    exp_soon_date = (now + timedelta(days=2)).strftime("%Y-%m-%d")
    r_create = client.post("/products", json={
        "name": "Almond Milk",
        "brand": "Silk",
        "category": "Dairy",
        "mfg_date": "2026-09-01",
        "expiry_date": exp_soon_date,
        "quantity": 2,
        "storage_location": "Fridge"
    }, headers=headers_owner)
    assert r_create.status_code == 200
    prod = r_create.json()
    prod_id = prod["id"]
    assert prod["name"] == "Almond Milk"
    assert prod["status"] == "expiring_soon"

    # Create Expired Product
    past_date = (now - timedelta(days=10)).strftime("%Y-%m-%d")
    r_exp = client.post("/products", json={
        "name": "Old Cheese",
        "expiry_date": past_date,
        "storage_location": "Fridge"
    }, headers=headers_owner)
    assert r_exp.status_code == 200

    # Summary Dashboard Endpoint
    r_sum = client.get("/products/summary", headers=headers_owner)
    assert r_sum.status_code == 200
    summary = r_sum.json()
    assert summary["total_products"] >= 2
    assert summary["expired_count"] >= 1
    assert "Fridge" in summary["by_storage_location"]

    # Expiring Soon vs Expired Filtering
    r_soon = client.get("/products/expiring-soon", headers=headers_owner)
    assert r_soon.status_code == 200
    for item in r_soon.json():
        assert item["days_left"] >= 0

    r_expired = client.get("/products/expired", headers=headers_owner)
    assert r_expired.status_code == 200
    for item in r_expired.json():
        assert item["days_left"] < 0

    # List Products with Search & Escaped Wildcards
    r_search = client.get("/products?search=Almond%20Milk", headers=headers_owner)
    assert r_search.status_code == 200
    assert len(r_search.json()) >= 1

    r_wildcard = client.get("/products?search=%25", headers=headers_owner)
    assert r_wildcard.status_code == 200

    # Pagination
    r_page = client.get("/products?limit=1&offset=0", headers=headers_owner)
    assert r_page.status_code == 200
    assert len(r_page.json()) == 1

    # Get Single Product
    r_get = client.get(f"/products/{prod_id}", headers=headers_owner)
    assert r_get.status_code == 200
    assert r_get.json()["id"] == prod_id

    # Update Product (Updating expiry date syncs status)
    future_date = (now + timedelta(days=60)).strftime("%Y-%m-%d")
    r_update = client.put(f"/products/{prod_id}", json={"quantity": 4, "expiry_date": future_date}, headers=headers_owner)
    assert r_update.status_code == 200
    assert r_update.json()["quantity"] == 4
    assert r_update.json()["status"] == "fresh"

    # IDOR Check: Outsider trying to GET/PUT/DELETE owner's product
    assert client.get(f"/products/{prod_id}", headers=headers_outsider).status_code == 403
    assert client.put(f"/products/{prod_id}", json={"quantity": 99}, headers=headers_outsider).status_code == 403
    assert client.delete(f"/products/{prod_id}", headers=headers_outsider).status_code == 403

    # Delete Product (Authorized)
    r_del = client.delete(f"/products/{prod_id}", headers=headers_owner)
    assert r_del.status_code == 200
    assert r_del.json()["id"] == prod_id

