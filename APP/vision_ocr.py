"""
Gemini Multimodal Vision OCR integration.

Sends product label images directly to Google Gemini Multimodal models
(e.g. gemini-2.5-flash with automatic model fallback) using GEMINI_API_KEY
to extract raw label text, then feeds it into the date parser
(shelflife_engine.parse_date_from_ocr) for structured output.
"""

import os
import re
import base64
import logging
import requests
from typing import Optional
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

logger = logging.getLogger(__name__)

GEMINI_MODELS = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"]

# Maximum image size: 10 MB
MAX_IMAGE_SIZE_BYTES = 10 * 1024 * 1024

# Accepted MIME types
ACCEPTED_IMAGE_TYPES = {
    "image/jpeg", "image/jpg", "image/png", "image/webp",
    "image/bmp", "image/gif", "image/tiff",
}


def _normalize_mime_type(mime_type: str) -> str:
    """Normalize common image MIME aliases for Gemini inline_data."""
    ct = (mime_type or "image/jpeg").lower().strip()
    if ct in ("image/jpg", "image/pjpeg"):
        return "image/jpeg"
    if ct in ACCEPTED_IMAGE_TYPES:
        return ct
    return "image/jpeg"


def extract_text_from_image(image_bytes: bytes, mime_type: str = "image/jpeg") -> Optional[str]:
    """
    Send image bytes to Gemini Multimodal Vision to extract product label text.
    Returns full extracted text, or None if OCR fails.
    """
    if not image_bytes:
        logger.warning("Empty image bytes provided to OCR.")
        return None

    if len(image_bytes) > MAX_IMAGE_SIZE_BYTES:
        logger.warning(f"Image too large for OCR: {len(image_bytes)} bytes (max {MAX_IMAGE_SIZE_BYTES} bytes)")
        return None

    gemini_key = os.getenv("GEMINI_API_KEY")
    if not gemini_key:
        logger.warning("GEMINI_API_KEY not set — Gemini OCR cannot run.")
        return None

    clean_mime = _normalize_mime_type(mime_type)
    b64_data = base64.b64encode(image_bytes).decode("utf-8")
    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "text": (
                            "Extract all visible text from this product label packaging, "
                            "especially the product name, brand, barcode digits, MFG date, "
                            "EXP / best-before date, and batch number. "
                            "Output only the exact detected lines of text verbatim without commentary. "
                            "If no text is visible, output nothing."
                        )
                    },
                    {
                        "inline_data": {
                            "mime_type": clean_mime,
                            "data": b64_data
                        }
                    }
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.1,
            "maxOutputTokens": 1024
        }
    }

    for model_name in GEMINI_MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
        try:
            res = requests.post(
                url,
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
                        if extracted_text and extracted_text.lower().rstrip(".") not in {
                            "no text detected",
                            "no visible text",
                            "no text found",
                            "none",
                        }:
                            logger.info(f"Gemini ({model_name}) extracted {len(extracted_text)} chars from label image.")
                            return extracted_text
                        return None
            elif res.status_code in (400, 404):
                logger.debug(f"Gemini model '{model_name}' returned {res.status_code}, trying next model...")
                continue
            else:
                logger.warning(
                    f"Gemini Vision ({model_name}) returned {res.status_code}: {res.text[:200]}"
                )
        except Exception as e:
            logger.warning(f"Gemini Vision ({model_name}) request failed: {e}")

    return None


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
        r"^(?:MRP|RS|INR)\b|^[₹$]",  # Price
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
