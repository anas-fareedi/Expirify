import os
import sys
import time

# Isolate database for tests
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SUPABASE_DB_URL"] = "sqlite:///:memory:"

# Add workspace to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi.testclient import TestClient
from APP.main import app


def run_tests():
    # Use context manager to trigger lifespan startup (creates tables)
    with TestClient(app, raise_server_exceptions=True) as client:
        _run_test_suite(client)


def _run_test_suite(client: TestClient):
    print("=== 1. Testing Health & Root Endpoints ===")
    r_root = client.get("/")
    assert r_root.status_code == 200, f"Root failed: {r_root.text}"
    print("Root response:", r_root.json()["status"])

    r_health = client.get("/health")
    assert r_health.status_code == 200
    print("Health response:", r_health.json()["status"])

    print("\n=== 2. Testing Registration Validation ===")
    # Test weak password rejection
    r_weak = client.post("/signup", json={
        "name": "Weak User",
        "email": "weak@test.com",
        "password": "1234"  # Too short, no letters
    })
    assert r_weak.status_code == 422, f"Weak password should be rejected: {r_weak.text}"
    print("Weak password correctly rejected (422)")

    # Test missing email+phone rejection
    r_no_contact = client.post("/signup", json={
        "name": "No Contact",
        "password": "Secure@123"
    })
    assert r_no_contact.status_code == 400, f"Missing contact should be rejected: {r_no_contact.text}"
    print("Missing email+phone correctly rejected (400)")

    print("\n=== 3. Testing Registration (Email & Phone) ===")
    ts = int(time.time())
    email_user = f"test_{ts}@expirify.app"
    phone_user = f"+1999888{ts % 10000:04d}"

    # Email Registration
    r_signup1 = client.post("/signup", json={
        "name": "Alex Email",
        "email": email_user,
        "password": "Password123"
    })
    assert r_signup1.status_code == 200, f"Email Signup failed: {r_signup1.text}"
    token_email = r_signup1.json()["access_token"]
    print("Email Signup successful! Token:", token_email[:20] + "...")

    # Phone Registration
    r_signup2 = client.post("/signup", json={
        "name": "Sam Phone",
        "phone": phone_user,
        "password": "Password123"
    })
    assert r_signup2.status_code == 200, f"Phone Signup failed: {r_signup2.text}"
    token_phone = r_signup2.json()["access_token"]
    print("Phone Signup successful! Token:", token_phone[:20] + "...")

    print("\n=== 4. Testing Login (Email & Phone) ===")
    r_login1 = client.post("/login", json={
        "identifier": email_user,
        "password": "Password123"
    })
    assert r_login1.status_code == 200, f"Email Login failed: {r_login1.text}"
    print("Email Login success for:", r_login1.json()["user"]["email"])

    r_login2 = client.post("/login", json={
        "identifier": phone_user,
        "password": "Password123"
    })
    assert r_login2.status_code == 200, f"Phone Login failed: {r_login2.text}"
    print("Phone Login success for:", r_login2.json()["user"]["phone"])

    headers_email = {"Authorization": f"Bearer {token_email}"}
    headers_phone = {"Authorization": f"Bearer {token_phone}"}

    print("\n=== 5. Testing Profile (/me) ===")
    r_me = client.get("/me", headers=headers_email)
    assert r_me.status_code == 200
    print("Profile:", r_me.json()["name"])

    print("\n=== 6. Testing Group Creation & Joining ===")
    r_grp_create = client.post("/groups/create", json={
        "name": "Tech Office Pantry",
        "group_type": "Office"
    }, headers=headers_email)
    assert r_grp_create.status_code == 200, f"Group creation failed: {r_grp_create.text}"
    grp = r_grp_create.json()
    invite_code = grp["invite_code"]
    print(f"Created Group '{grp['name']}' with Invite Code: {invite_code}")

    r_grp_join = client.post("/groups/join", json={
        "invite_code": invite_code
    }, headers=headers_phone)
    assert r_grp_join.status_code == 200, f"Group join failed: {r_grp_join.text}"
    print("User Sam Phone joined group:", r_grp_join.json()["name"])

    # Test /lists aliases
    print("\n=== 6b. Testing /lists and /lists/join Endpoints ===")
    r_list_create = client.post("/lists", json={
        "name": "Home Fridge List",
        "group_type": "Home"
    }, headers=headers_email)
    assert r_list_create.status_code == 200, f"/lists create failed: {r_list_create.text}"
    created_list = r_list_create.json()
    assert "join_code" in created_list
    assert created_list["join_code"] == created_list["invite_code"]
    print(f"Created List '{created_list['name']}' with join_code: {created_list['join_code']}")

    r_list_join = client.post("/lists/join", json={
        "join_code": created_list["join_code"]
    }, headers=headers_phone)
    assert r_list_join.status_code == 200, f"/lists/join failed: {r_list_join.text}"
    print("User joined list using join_code successfully!")

    r_lists = client.get("/lists", headers=headers_email)
    assert r_lists.status_code == 200
    assert len(r_lists.json()) >= 2
    print(f"User retrieved {len(r_lists.json())} shared lists via /lists")

    print("\n=== 7. Testing IDOR Protection on Group Members ===")
    # User who is a member CAN list members
    r_members = client.get(f"/groups/{grp['id']}/members", headers=headers_email)
    assert r_members.status_code == 200, f"Member listing failed: {r_members.text}"
    print(f"Group has {len(r_members.json())} members (authorized)")

    print("\n=== 8. Testing Barcode Scanner API ===")
    r_scan = client.post("/products/scan-barcode", json={
        "barcode": "5449000000996"
    })
    assert r_scan.status_code == 200
    print("Barcode Scan Result:", r_scan.json()["name"])

    print("\n=== 9. Testing Expiry Estimation API ===")
    r_est = client.post("/products/estimate-expiry", json={
        "mfg_date": "2026-09-01",
        "product_name": "Organic Fresh Milk",
        "category": "Dairy"
    })
    assert r_est.status_code == 200
    print("Estimate Expiry Result:", r_est.json()["calculated_expiry_date"])

    print("\n=== 10. Testing Product CRUD ===")
    # Add Product
    r_add_prod = client.post("/products", json={
        "group_id": grp["id"],
        "name": "Organic Whole Milk",
        "brand": "Dairy Fresh",
        "barcode": "890123456789",
        "category": "Dairy",
        "mfg_date": "2026-09-01",
        "expiry_date": "2026-09-08",
        "shelf_life_days": 7,
        "quantity": 3,
        "storage_location": "Fridge",
        "notes": "Keep below 4 degrees"
    }, headers=headers_email)
    assert r_add_prod.status_code == 200, f"Add product failed: {r_add_prod.text}"
    prod_obj = r_add_prod.json()
    print("Product Added:", prod_obj["name"], "| Days Left:", prod_obj["days_left"], "| Status:", prod_obj["status"])

    # Test invalid date rejection
    r_bad_date = client.post("/products", json={
        "name": "Bad Date Item",
        "expiry_date": "not-a-date"
    }, headers=headers_email)
    assert r_bad_date.status_code == 422, f"Invalid date should be rejected: {r_bad_date.text}"
    print("Invalid expiry_date correctly rejected (422)")

    # List Products
    r_list_prods = client.get("/products", headers=headers_email)
    assert r_list_prods.status_code == 200
    print(f"Total Products in list: {len(r_list_prods.json())}")

    # Expiring Soon
    r_expiring = client.get("/products/expiring-soon", headers=headers_email)
    assert r_expiring.status_code == 200
    print(f"Expiring Soon items: {len(r_expiring.json())}")

    # Get single product (authorized)
    r_get = client.get(f"/products/{prod_obj['id']}", headers=headers_email)
    assert r_get.status_code == 200
    print(f"Get product by ID: {r_get.json()['name']}")

    # Update product
    r_update = client.put(f"/products/{prod_obj['id']}", json={
        "quantity": 5,
        "notes": "Updated notes"
    }, headers=headers_email)
    assert r_update.status_code == 200
    print(f"Updated product quantity to: {r_update.json()['quantity']}")

    # Delete product
    r_delete = client.delete(f"/products/{prod_obj['id']}", headers=headers_email)
    assert r_delete.status_code == 200
    print(f"Deleted product: {r_delete.json()['message']}")

    print("\n=== 11. Testing IDOR Protection on Products ===")
    # Create a product as user1, try to access as a third user (not in the group)
    ts2 = int(time.time()) + 1
    r_signup3 = client.post("/signup", json={
        "name": "Outsider User",
        "email": f"outsider_{ts2}@expirify.app",
        "password": "Password123"
    })
    assert r_signup3.status_code == 200
    headers_outsider = {"Authorization": f"Bearer {r_signup3.json()['access_token']}"}

    # Create product in group
    r_add2 = client.post("/products", json={
        "group_id": grp["id"],
        "name": "Secret Milk",
        "expiry_date": "2026-12-01"
    }, headers=headers_email)
    assert r_add2.status_code == 200
    secret_prod_id = r_add2.json()["id"]

    # Outsider tries to read it
    r_idor = client.get(f"/products/{secret_prod_id}", headers=headers_outsider)
    assert r_idor.status_code == 403, f"IDOR should be blocked: {r_idor.status_code}"
    print("IDOR GET blocked correctly (403)")

    # Outsider tries to delete it
    r_idor_del = client.delete(f"/products/{secret_prod_id}", headers=headers_outsider)
    assert r_idor_del.status_code == 403, f"IDOR DELETE should be blocked: {r_idor_del.status_code}"
    print("IDOR DELETE blocked correctly (403)")

    print("\n[SUCCESS] ALL BACKEND TESTS PASSED SUCCESSFULLY!")


if __name__ == "__main__":
    run_tests()
