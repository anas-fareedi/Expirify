import requests
import json
import time

BASE = "https://expirify-ecru.vercel.app"
FRONTEND_ORIGIN = "https://expirify-ui.vercel.app"

def test_endpoint(name, method, url, **kwargs):
    start = time.perf_counter()
    try:
        r = requests.request(method, url, timeout=10, **kwargs)
        elapsed = time.perf_counter() - start
        print(f"[{name}] {method} {url} -> {r.status_code} ({elapsed:.2f}s)")
        try:
            parsed = r.json()
            print("  JSON:", json.dumps(parsed, indent=2)[:300])
        except Exception:
            print("  Text snippet:", r.text[:150])
        return r
    except Exception as e:
        print(f"[{name}] FAILED: {e}")
        return None

print("=== VERIFYING LIVE VERCEL BACKEND ===")
r_root = test_endpoint("Root", "GET", f"{BASE}/")
r_health = test_endpoint("Health", "GET", f"{BASE}/health")
r_docs = test_endpoint("Docs", "GET", f"{BASE}/docs")

# Test Scan Barcode
r_scan = test_endpoint(
    "Scan Barcode (Known Coca Cola)",
    "POST",
    f"{BASE}/products/scan-barcode",
    json={"barcode": "5449000000996"}
)

# Test GET Scan Barcode (Frontend parity)
r_get_scan = test_endpoint(
    "Scan Barcode GET Query Parity",
    "GET",
    f"{BASE}/products/scan-barcode?barcode=5449000000996"
)

# Test CORS from Frontend Origin
headers = {
    "Origin": FRONTEND_ORIGIN,
    "Access-Control-Request-Method": "POST",
    "Access-Control-Request-Headers": "content-type,authorization"
}
r_cors = test_endpoint("CORS Preflight", "OPTIONS", f"{BASE}/products/scan-barcode", headers=headers)
if r_cors is not None:
    print("  Access-Control-Allow-Origin:", r_cors.headers.get("access-control-allow-origin"))
    print("  Access-Control-Allow-Credentials:", r_cors.headers.get("access-control-allow-credentials"))
    print("  Access-Control-Allow-Methods:", r_cors.headers.get("access-control-allow-methods"))
