import time
import pytest

def test_root_and_health(client):
    r_root = client.get("/")
    assert r_root.status_code == 200
    assert r_root.json()["status"] == "online"

    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "healthy"

def test_signup_validation(client):
    # Weak password (< 8 chars, missing number)
    r_weak = client.post("/signup", json={
        "name": "Weak User",
        "email": "weak@example.com",
        "password": "simple"
    })
    assert r_weak.status_code == 422

    # Missing both email and phone
    r_no_contact = client.post("/signup", json={
        "name": "No Contact User",
        "password": "Password123"
    })
    assert r_no_contact.status_code == 400

    # Whitespace only name
    r_bad_name = client.post("/signup", json={
        "name": "   ",
        "email": "valid@example.com",
        "password": "Password123"
    })
    assert r_bad_name.status_code == 422

def test_empty_string_normalization(client):
    ts = int(time.time())
    email = f"norm_{ts}@expirify.test"
    # Signup with empty string phone -> should be normalized to None
    r = client.post("/signup", json={
        "name": "Normalized User",
        "email": email,
        "phone": "",
        "password": "Password123"
    })
    assert r.status_code == 200
    user_data = r.json()["user"]
    assert user_data["phone"] is None

def test_signup_and_login_flow(client):
    ts = int(time.time())
    email = f"user_{ts}@expirify.test"
    phone = f"+1800555{ts % 10000:04d}"

    # Email Signup
    r_signup = client.post("/signup", json={
        "name": "Alice Email",
        "email": email,
        "password": "Password123"
    })
    assert r_signup.status_code == 200
    token = r_signup.json()["access_token"]
    assert token is not None

    # Profile (/me)
    r_me = client.get("/me", headers={"Authorization": f"Bearer {token}"})
    assert r_me.status_code == 200
    assert r_me.json()["email"] == email

    # Email Login
    r_login = client.post("/login", json={
        "identifier": email,
        "password": "Password123"
    })
    assert r_login.status_code == 200
    assert "access_token" in r_login.json()

    # Phone Signup
    r_signup_phone = client.post("/signup", json={
        "name": "Bob Phone",
        "phone": phone,
        "password": "Password123"
    })
    assert r_signup_phone.status_code == 200
    assert r_signup_phone.json()["user"]["phone"] == phone

    # Phone Login
    r_login_phone = client.post("/login", json={
        "identifier": phone,
        "password": "Password123"
    })
    assert r_login_phone.status_code == 200

def test_unauthorized_access(client):
    r_me = client.get("/me")
    assert r_me.status_code == 401
    assert "WWW-Authenticate" in r_me.headers
    assert r_me.headers["WWW-Authenticate"] == "Bearer"

    r_me_bad_token = client.get("/me", headers={"Authorization": "Bearer invalid_token_xyz"})
    assert r_me_bad_token.status_code == 401
    assert "WWW-Authenticate" in r_me_bad_token.headers

    # Bad login
    r_bad_login = client.post("/login", json={"identifier": "nonexistent@user.com", "password": "BadPassword123"})
    assert r_bad_login.status_code == 401
    assert "WWW-Authenticate" in r_bad_login.headers

