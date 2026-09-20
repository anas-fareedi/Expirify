"""
Google Cloud Vision OCR & AI Vision integration.

Sends product label images to:
  1. Google Cloud Vision API (via Service Account JSON or API Key)
  2. Fallback to Gemini 2.5 Flash Multimodal Vision if GCP billing/API is not enabled

Extracts raw OCR text and feeds into date parser (shelflife_engine.parse_date_from_ocr)
for structured output.
"""

import os
import re
import json
import base64
import logging
import requests
from typing import Optional, Dict
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

logger = logging.getLogger(__name__)

VISION_API_URL = "https://vision.googleapis.com/v1/images:annotate"
GEMINI_VISION_URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"

# Maximum image size: 10 MB
MAX_IMAGE_SIZE_BYTES = 10 * 1024 * 1024

# Accepted MIME types
ACCEPTED_IMAGE_TYPES = {
    "image/jpeg", "image/jpg", "image/png", "image/webp",
    "image/bmp", "image/gif", "image/tiff",
}

_service_account_creds = None
_service_account_source = None  # Track which source created the cached credentials


def _get_google_auth_headers() -> Optional[Dict[str, str]]:
    """
    Attempts to get authentication headers for Google Cloud Vision:
    1. In-memory Service Account JSON string from GOOGLE_APPLICATION_CREDENTIALS_JSON
    2. Service Account JSON file (e.g. expirify-*.json or GOOGLE_APPLICATION_CREDENTIALS path)
    3. API Key from GOOGLE_VISION_API_KEY
    """
    global _service_account_creds, _service_account_source

    # 1. Try in-memory Service Account JSON string (useful for Render/cloud env vars)
    creds_json_str = os.getenv("GOOGLE_APPLICATION_CREDENTIALS_JSON")
    if creds_json_str and creds_json_str.strip().startswith("{"):
        try:
            from google.oauth2 import service_account
            import google.auth.transport.requests

            creds_data = json.loads(creds_json_str.strip())
            if _service_account_creds is None or _service_account_source != "json_env":
                _service_account_creds = service_account.Credentials.from_service_account_info(
                    creds_data,
                    scopes=["https://www.googleapis.com/auth/cloud-platform"]
                )
                _service_account_source = "json_env"
            req = google.auth.transport.requests.Request()
            if not _service_account_creds.valid:
                _service_account_creds.refresh(req)
            return {
                "Authorization": f"Bearer {_service_account_creds.token}",
                "Content-Type": "application/json"
            }
        except Exception as e:
            logger.debug(f"In-memory service account credentials error: {e}")

    # 2. Try Service Account JSON file path
    json_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")

    if json_path and os.path.exists(json_path):
        try:
            from google.oauth2 import service_account
            import google.auth.transport.requests

            if _service_account_creds is None or _service_account_source != "json_file":
                _service_account_creds = service_account.Credentials.from_service_account_file(
                    json_path,
                    scopes=["https://www.googleapis.com/auth/cloud-platform"]
                )
                _service_account_source = "json_file"

            req = google.auth.transport.requests.Request()
            if not _service_account_creds.valid:
                _service_account_creds.refresh(req)

            return {
                "Authorization": f"Bearer {_service_account_creds.token}",
                "Content-Type": "application/json"
            }
        except Exception as e:
            logger.debug(f"Service account token generation skipped/failed: {e}")

    # 3. Try API Key
    api_key = os.getenv("GOOGLE_VISION_API_KEY")
    if api_key and (api_key.startswith("AIza") or len(api_key) >= 30):
        return {
            "Content-Type": "application/json",
            "X-Goog-Api-Key": api_key
        }

    return None


def _extract_text_via_gemini_vision(image_bytes: bytes, mime_type: str = "image/jpeg") -> Optional[str]:
    """
    Fallback: Uses Gemini 2.5 Flash Multimodal Vision to read text from product label image.
    """
    gemini_key = os.getenv("GEMINI_API_KEY")
    if not gemini_key:
        return None

    b64_data = base64.b64encode(image_bytes).decode("utf-8")
    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "text": (
                            "Extract all visible text from this product label packaging, "
                            "especially the product name, brand, MFG date, EXP date, and batch number. "
                            "Output the exact detected lines of text verbatim."
                        )
                    },
                    {
                        "inline_data": {
                            "mime_type": mime_type,
                            "data": b64_data
                        }
                    }
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.1,
            "maxOutputTokens": 500
        }
    }

    try:
        res = requests.post(
            GEMINI_VISION_URL,
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": gemini_key
            },
            json=payload,
            timeout=12
        )
        if res.status_code == 200:
            data = res.json()
            candidates = data.get("candidates", [])
            if candidates:
                parts = candidates[0].get("content", {}).get("parts", [])
                if parts:
                    extracted_text = parts[0].get("text", "").strip()
                    logger.info(f"Gemini Vision extracted {len(extracted_text)} chars from label image.")
                    return extracted_text
    except Exception as e:
        logger.warning(f"Gemini Vision fallback failed: {e}")

    return None


def extract_text_from_image(image_bytes: bytes, mime_type: str = "image/jpeg") -> Optional[str]:
    """
    Send image bytes to Google Cloud Vision TEXT_DETECTION or Gemini 2.5 Flash Vision.
    Returns full extracted text, or None if OCR fails.
    """
    if not image_bytes:
        logger.warning("Empty image bytes provided to OCR.")
        return None

    if len(image_bytes) > MAX_IMAGE_SIZE_BYTES:
        logger.warning(f"Image too large for OCR: {len(image_bytes)} bytes (max {MAX_IMAGE_SIZE_BYTES} bytes)")
        return None

    # Step 1: Try Google Cloud Vision API
    auth_headers = _get_google_auth_headers()
    if auth_headers:
        b64_image = base64.b64encode(image_bytes).decode("utf-8")
        payload = {
            "requests": [
                {
                    "image": {"content": b64_image},
                    "features": [{"type": "TEXT_DETECTION"}],
                }
            ]
        }

        try:
            response = requests.post(
                VISION_API_URL,
                headers=auth_headers,
                json=payload,
                timeout=10,
            )

            if response.status_code == 200:
                data = response.json()
                responses = data.get("responses", [])
                if responses:
                    text_annotations = responses[0].get("textAnnotations", [])
                    if text_annotations:
                        full_text = text_annotations[0].get("description", "").strip()
                        logger.info(f"Vision OCR extracted {len(full_text)} chars from image.")
                        return full_text
            else:
                logger.info(f"Vision API returned {response.status_code}, falling back to Gemini Vision.")
        except Exception as e:
            logger.info(f"Vision API request error: {e}, falling back to Gemini Vision.")

    # Step 2: Fallback to Gemini 2.5 Flash Multimodal Vision
    return _extract_text_via_gemini_vision(image_bytes, mime_type=mime_type)


def extract_product_name_from_ocr(raw_text: str) -> Optional[str]:
    """
    Attempt to extract a product name from raw OCR text.

    Heuristics:
    - The product name is usually the first line or the largest/boldest text
    - Skip lines that look like dates, batch numbers, or regulatory text
    - Clean up and return the best candidate
    """
    if not raw_text:
        return None

    lines = [line.strip() for line in raw_text.split("\n") if line.strip()]

    skip_patterns = [
        r"^\d{1,2}[/\-\.]\d{1,2}[/\-\.]\d{2,4}$",  # Pure date
        r"^(?:MFG|EXP|BATCH|LOT|B\.?NO|PKD|MDF|PROD|NET|BEST|USE)\b",  # Keywords
        r"^\d+\s*(?:g|kg|ml|l|oz|lb|ct)\b",  # Weight/volume
        r"^(?:MRP|RS|INR|\₹|\$)\b",  # Price
        r"^\d{8,}$",  # Long number (barcode)
        r"^[A-Z0-9]{2,4}\d{4,}$",  # Batch codes
        r"^FSSAI\b",  # Regulatory
        r"^\*+$",  # Decorative
    ]
    compiled_skip = [re.compile(p, re.IGNORECASE) for p in skip_patterns]

    for line in lines[:5]:  # Check first 5 lines
        if len(line) < 3 or len(line) > 80:
            continue

        if any(pat.search(line) for pat in compiled_skip):
            continue

        digit_ratio = sum(c.isdigit() for c in line) / len(line)
        if digit_ratio > 0.5:
            continue

        cleaned = line.strip("*•·- ").title()
        if cleaned:
            return cleaned

    return None
