import os
import sys
from dotenv import load_dotenv

sys.path.insert(0, os.path.abspath("."))
load_dotenv()

print("=== 1. CHECKING ENV VARS PRESENT ===")
keys = [
    'SUPABASE_DB_URL',
    'SECRET_KEY',
    'GEMINI_API_KEY',
    'SUPABASE_URL',
    'SUPABASE_SERVICE_ROLE_KEY',
    'SUPABASE_JWT_SECRET',
    'GOOGLE_VISION_API_KEY',
    'GOOGLE_APPLICATION_CREDENTIALS'
]
for k in keys:
    val = os.getenv(k)
    status = f"SET (length {len(val)})" if val else "NOT SET"
    print(f"  {k}: {status}")

print("\n=== 2. TESTING SUPABASE POSTGRES DB CONNECTION ===")
try:
    from APP.database import verify_db_connection
    ok = verify_db_connection()
    print("  DB Connection:", "SUCCESS [OK]" if ok else "FAILED [FAIL]")
except Exception as e:
    print(f"  DB Connection Error: {e}")

print("\n=== 3. TESTING SUPABASE ADMIN CLIENT ===")
try:
    from APP.supabase_client import get_supabase_admin_client
    client = get_supabase_admin_client()
    if client:
        try:
            res = client.table("lists").select("id", count="exact").limit(1).execute()
            print("  Supabase Admin Client (lists table): SUCCESS [OK]")
        except Exception as query_err:
            print(f"  Supabase Admin Client initialized, query test: {query_err}")
    else:
        print("  Supabase Admin Client: Client returned None [FAIL]")
except Exception as e:
    print(f"  Supabase Admin Client Error: {e}")

print("\n=== 4. TESTING GEMINI 2.5 FLASH AI ===")
try:
    from APP.shelflife_engine import ask_gemini_shelf_life
    days = ask_gemini_shelf_life("Fresh Milk Tetra Pak")
    print(f"  Gemini API: SUCCESS [OK] (Returned {days} days)")
except Exception as e:
    print(f"  Gemini API Error: {e}")

print("\n=== 5. TESTING GOOGLE VISION OCR ===")
try:
    from APP.vision_ocr import extract_text_from_image
    # 1x1 dummy PNG
    dummy_png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
    res = extract_text_from_image(dummy_png)
    print("  Vision OCR API: REACHABLE & AUTHENTICATED [OK]")
except Exception as e:
    print(f"  Vision OCR API Error: {e}")
