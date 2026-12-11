import os
import re
import logging
import threading
import calendar
import requests
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, Optional, Tuple
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

logger = logging.getLogger(__name__)

# ==========================================
# GEMINI LLM CONFIGURATION
# ==========================================

GEMINI_MODELS = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"]
GEMINI_MODEL = GEMINI_MODELS[0]

# ==========================================
# LOCAL SHELF-LIFE DATABASE (expanded fast lookup)
# ==========================================

CATEGORY_SHELF_LIFE: Dict[str, int] = {
    # Dairy & Alternatives
    "milk": 7,
    "dairy": 14,
    "yogurt": 14,
    "curd": 10,
    "cheese": 30,
    "butter": 45,
    "cream": 10,
    "paneer": 7,
    "tofu": 14,
    "soya": 30,
    "oat milk": 14,
    "almond milk": 14,
    # Bakery
    "bread": 5,
    "bakery": 5,
    "cake": 4,
    "pastry": 3,
    "tortilla": 14,
    "bagel": 7,
    # Meat, Poultry & Seafood
    "meat": 3,
    "beef": 3,
    "pork": 3,
    "lamb": 3,
    "fish": 2,
    "seafood": 2,
    "salmon": 2,
    "prawn": 2,
    "shrimp": 2,
    "chicken": 3,
    "poultry": 3,
    "bacon": 14,
    "sausage": 7,
    "ham": 7,
    "egg": 28,
    # Fresh Produce
    "berry": 5,
    "strawberry": 5,
    "banana": 5,
    "fruit": 7,
    "apple": 21,
    "citrus": 21,
    "orange": 21,
    "salad": 5,
    "lettuce": 5,
    "spinach": 5,
    "vegetable": 7,
    "herb": 7,
    "mushroom": 5,
    "potato": 60,
    "onion": 60,
    "garlic": 90,
    # Beverages
    "fresh juice": 7,
    "juice": 30,
    "soda": 180,
    "soft drink": 180,
    "beverage": 90,
    "energy drink": 180,
    "beer": 180,
    "wine": 730,
    "coffee": 180,
    "tea": 365,
    "water": 730,
    # Snacks & Confectionery
    "chips": 180,
    "crisps": 180,
    "snack": 180,
    "biscuit": 180,
    "cookie": 180,
    "cracker": 180,
    "popcorn": 180,
    "chocolate": 270,
    "candy": 365,
    "nuts": 180,
    "dry fruit": 180,
    # Pantry Staples & Canned
    "canned": 365,
    "soup": 180,
    "pasta": 365,
    "noodles": 180,
    "rice": 365,
    "flour": 180,
    "cereal": 180,
    "oats": 180,
    "sauce": 180,
    "ketchup": 180,
    "mustard": 365,
    "mayo": 90,
    "mayonnaise": 90,
    "salad dressing": 120,
    "jam": 365,
    "honey": 730,
    "oil": 365,
    "vinegar": 730,
    "spice": 365,
    "pickle": 365,
    # Frozen Items
    "ice cream": 90,
    "frozen": 180,
    # Health & Personal Care
    "medicine": 730,
    "pharma": 730,
    "tablet": 730,
    "capsule": 730,
    "vitamin": 730,
    "supplement": 730,
    "syrup": 365,
    "ointment": 365,
    "cosmetic": 365,
    "lotion": 365,
    "shampoo": 730,
    "soap": 730,
    "toothpaste": 730,
    "sunscreen": 365,
    # Default Fallback
    "general food": 30,
}

# Thread-safe in-memory caches
_cache_lock = threading.Lock()
_llm_cache: Dict[str, Tuple[int, float]] = {}
_barcode_cache: Dict[str, Tuple[Dict[str, Any], float]] = {}
_CACHE_MAX_ENTRIES = 2000
_LLM_CACHE_TTL = 86400       # 24 hours
_BARCODE_CACHE_TTL = 86400   # 24 hours


def _compile_category_pattern(key: str) -> re.Pattern:
    """Compile a word-boundary regex for a category keyword, supporting simple English plurals."""
    if key.endswith("y") and len(key) > 2 and key[-2] not in "aeiou":
        return re.compile(rf"\b{re.escape(key[:-1])}(?:y|ies)\b")
    return re.compile(rf"\b{re.escape(key)}(?:s|es)?\b")


# Sort longest keys first so specific phrases ("oat milk", "ice cream", "dry fruit",
# "salad dressing") match before generic substrings ("milk", "cream", "fruit", "salad").
_CATEGORY_MATCHERS: list[Tuple[str, re.Pattern, int]] = [
    (key, _compile_category_pattern(key), days)
    for key, days in sorted(CATEGORY_SHELF_LIFE.items(), key=lambda kv: len(kv[0]), reverse=True)
]


def _prune_cache(cache: Dict[str, Tuple[Any, float]], ttl: int, now_ts: float) -> None:
    """Evict expired entries first, then oldest 25% if still at capacity. Caller must hold _cache_lock."""
    expired_keys = [k for k, (_, ts) in cache.items() if (now_ts - ts) >= ttl]
    for k in expired_keys:
        del cache[k]
    if len(cache) >= _CACHE_MAX_ENTRIES:
        evict_count = max(1, len(cache) // 4)
        oldest = sorted(cache.items(), key=lambda kv: kv[1][1])[:evict_count]
        for k, _ in oldest:
            del cache[k]


def match_category_shelf_life(product_name: str = "", category: str = "") -> Optional[Tuple[str, int]]:
    """Match product name/category against CATEGORY_SHELF_LIFE using longest-first word boundaries."""
    search_str = f"{product_name.strip()} {category.strip()}".lower().strip()
    if not search_str:
        return None
    for key, pattern, days in _CATEGORY_MATCHERS:
        if pattern.search(search_str):
            return key, days
    return None


# ==========================================
# GEMINI LLM SHELF LIFE LOOKUP
# ==========================================

def ask_gemini_shelf_life(product_name: str, category: str = "") -> Optional[int]:
    """
    Ask Gemini 2.5 Flash for the shelf life of a specific product.
    Returns the number of days, or None if the lookup fails.
    Results are cached in-memory with thread-safety and TTL.
    """
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        logger.debug("GEMINI_API_KEY not set, skipping LLM shelf life lookup.")
        return None

    if not product_name or len(product_name.strip()) < 2:
        return None

    cache_key = f"{product_name.strip().lower()}|{category.strip().lower()}"
    now_ts = datetime.now(timezone.utc).timestamp()

    # Check cache first
    with _cache_lock:
        if cache_key in _llm_cache:
            cached_days, cached_time = _llm_cache[cache_key]
            if (now_ts - cached_time) < _LLM_CACHE_TTL:
                logger.debug(f"Gemini cache hit for '{product_name}': {cached_days} days")
                return cached_days
            else:
                del _llm_cache[cache_key]

    category_hint = f" (category: {category})" if category else ""
    prompt = (
        f"What is the typical shelf life of \"{product_name}\"{category_hint} "
        f"after purchase, stored under normal recommended conditions? "
        f"Respond with ONLY a single integer representing the number of days. "
        f"Do not include any other text, units, or explanation. "
        f"If the product is perishable (like fresh milk), give the unopened shelf life. "
        f"Example: 7"
    )

    for model_name in GEMINI_MODELS:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
            response = requests.post(
                url,
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": api_key,
                },
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {
                        "temperature": 0.1,
                        "maxOutputTokens": 128,
                    },
                },
                timeout=2.5,
            )

            if response.status_code == 200:
                data = response.json()
                candidates = data.get("candidates", [])
                if candidates:
                    parts = candidates[0].get("content", {}).get("parts", [])
                    if parts:
                        answer_text = parts[0].get("text", "").strip()
                        match = re.search(r"(\d+)", answer_text)
                        if match:
                            days = int(match.group(1))
                            if 1 <= days <= 3650:  # Sanity check: 1 day to 10 years
                                with _cache_lock:
                                    _prune_cache(_llm_cache, _LLM_CACHE_TTL, now_ts)
                                    _llm_cache[cache_key] = (days, now_ts)
                                logger.info(f"Gemini ({model_name}) shelf life for '{product_name}': {days} days")
                                return days
                            else:
                                logger.warning(f"Gemini returned out-of-range value {days} for '{product_name}'")
            elif response.status_code in (404, 400):
                logger.debug(f"Gemini model '{model_name}' returned {response.status_code}, trying next model...")
                continue
            else:
                logger.warning(
                    f"Gemini API returned {response.status_code} for '{product_name}': "
                    f"{response.text[:200]}"
                )

        except requests.exceptions.Timeout:
            logger.warning(f"Gemini API timed out on model '{model_name}' for '{product_name}'")
        except requests.exceptions.RequestException as e:
            logger.warning(f"Gemini API network error on model '{model_name}' for '{product_name}': {e}")
        except Exception as e:
            logger.error(f"Unexpected error in Gemini shelf life lookup for '{product_name}': {e}")
            break

    return None


# ==========================================
# BARCODE LOOKUP (Open Food Facts)
# ==========================================

def lookup_barcode(barcode: str) -> Dict[str, Any]:
    """
    Fetch product information from Open Food Facts API with payload optimization and caching.
    Ensures name and brand are None when product is not found so frontends do not overwrite user input.
    """
    # Sanitize barcode: remove non-alphanumerics, spaces, hyphens
    clean_barcode = re.sub(r"[^A-Za-z0-9]", "", str(barcode).strip()) if barcode else ""
    if not clean_barcode:
        return {
            "found": False,
            "barcode": barcode or "",
            "name": None,
            "brand": None,
            "category": "General Food",
            "default_shelf_life_days": 30,
            "image_url": None,
            "source": "Invalid Barcode",
        }

    now_ts = datetime.now(timezone.utc).timestamp()

    # Check cache first
    with _cache_lock:
        if clean_barcode in _barcode_cache:
            cached_data, cached_time = _barcode_cache[clean_barcode]
            if (now_ts - cached_time) < _BARCODE_CACHE_TTL:
                return cached_data
            else:
                del _barcode_cache[clean_barcode]

    url = f"https://world.openfoodfacts.org/api/v0/product/{clean_barcode}.json"
    params = {
        "fields": "product_name,product_name_en,generic_name,generic_name_en,brands,brand_owner,categories_tags,image_front_url,image_url,status"
    }

    transient_error = False
    try:
        response = requests.get(
            url,
            params=params,
            timeout=2.5,
            headers={"User-Agent": "Expirify/1.0 (contact@expirify.app)"}
        )
        if response.status_code == 200:
            data = response.json()
            if data.get("status") == 1 and "product" in data:
                prod = data["product"]
                product_name = (
                    prod.get("product_name")
                    or prod.get("product_name_en")
                    or prod.get("generic_name")
                    or prod.get("generic_name_en")
                )
                if product_name:
                    product_name = product_name.strip()

                brand = prod.get("brands") or prod.get("brand_owner") or None
                if brand:
                    brand = brand.split(",")[0].strip()

                categories_tags = prod.get("categories_tags")
                if categories_tags and len(categories_tags) > 0:
                    category = categories_tags[0].replace("en:", "").replace("-", " ")
                else:
                    category = "General Food"

                image_url = prod.get("image_front_url") or prod.get("image_url")
                shelf_life = estimate_shelf_life_from_text(product_name or "", category)

                result = {
                    "found": True,
                    "barcode": clean_barcode,
                    "name": product_name or "Scanned Product",
                    "brand": brand,
                    "category": category.title(),
                    "default_shelf_life_days": shelf_life,
                    "image_url": image_url,
                    "source": "Open Food Facts API"
                }

                with _cache_lock:
                    _prune_cache(_barcode_cache, _BARCODE_CACHE_TTL, now_ts)
                    _barcode_cache[clean_barcode] = (result, now_ts)

                return result
        elif response.status_code >= 500:
            transient_error = True
    except requests.exceptions.Timeout:
        transient_error = True
        logger.warning(f"Barcode lookup timed out for {clean_barcode}")
    except requests.exceptions.RequestException as e:
        transient_error = True
        logger.warning(f"Barcode lookup network error for {clean_barcode}: {e}")
    except Exception as e:
        transient_error = True
        logger.error(f"Unexpected barcode lookup error for {clean_barcode}: {e}")

    # Fallback response for unlisted barcodes — name is None so frontend does not overwrite user input
    fallback_result = {
        "found": False,
        "barcode": clean_barcode,
        "name": None,
        "brand": None,
        "category": "General Food",
        "default_shelf_life_days": 30,
        "image_url": None,
        "source": "Default Expirify Fallback"
    }

    # Only cache definitive misses (not transient timeouts / network / 5xx failures)
    if not transient_error:
        with _cache_lock:
            _prune_cache(_barcode_cache, _BARCODE_CACHE_TTL, now_ts)
            _barcode_cache[clean_barcode] = (fallback_result, now_ts)

    return fallback_result


# ==========================================
# SHELF LIFE ESTIMATION
# ==========================================

def estimate_shelf_life_from_text(product_name: str = "", category: str = "") -> int:
    """
    Determine shelf life in days using a tiered approach:
      1. Fast local category keyword database lookup (0ms, longest-first word-boundary match)
      2. Gemini LLM for specific product lookup
      3. Default 30 days fallback
    """
    clean_name = product_name.strip() if product_name else ""

    # Tier 1: Fast local category keyword match (instant, offline)
    matched = match_category_shelf_life(clean_name, category)
    if matched is not None:
        return matched[1]

    # Tier 2: LLM lookup via Gemini if product name is specific and not matched locally
    if clean_name:
        gemini_days = ask_gemini_shelf_life(clean_name, category)
        if gemini_days is not None:
            return gemini_days

    # Tier 3: Default fallback
    return 30


# ==========================================
# DATE CALCULATIONS
# ==========================================

def calculate_expiry_from_mfg(mfg_date_str: str, shelf_life_days: int) -> Tuple[str, str]:
    """
    Takes YYYY-MM-DD or DD/MM/YYYY or DD.MM.YYYY mfg_date and shelf life days -> returns (mfg_date, expiry_date)
    """
    try:
        clean_str = mfg_date_str.strip()
        if "-" in clean_str:
            mfg_dt = datetime.strptime(clean_str, "%Y-%m-%d")
        elif "/" in clean_str:
            parts = clean_str.split("/")
            if len(parts) == 3 and len(parts[0]) == 4:
                mfg_dt = datetime.strptime(clean_str, "%Y/%m/%d")
            elif len(parts) == 3:
                mfg_dt = datetime.strptime(clean_str, "%d/%m/%Y")
            else:
                mfg_dt = datetime.now(timezone.utc)
        elif "." in clean_str:
            parts = clean_str.split(".")
            if len(parts) == 3 and len(parts[0]) == 4:
                mfg_dt = datetime.strptime(clean_str, "%Y.%m.%d")
            elif len(parts) == 3:
                mfg_dt = datetime.strptime(clean_str, "%d.%m.%Y")
            else:
                mfg_dt = datetime.now(timezone.utc)
        else:
            mfg_dt = datetime.now(timezone.utc)
    except (ValueError, TypeError):
        mfg_dt = datetime.now(timezone.utc)

    exp_dt = mfg_dt + timedelta(days=shelf_life_days)
    return mfg_dt.strftime("%Y-%m-%d"), exp_dt.strftime("%Y-%m-%d")


# ==========================================
# OCR DATE EXTRACTION
# ==========================================

_MONTH_NAMES = {
    "JAN": 1, "JANUARY": 1,
    "FEB": 2, "FEBRUARY": 2,
    "MAR": 3, "MARCH": 3,
    "APR": 4, "APRIL": 4,
    "MAY": 5,
    "JUN": 6, "JUNE": 6,
    "JUL": 7, "JULY": 7,
    "AUG": 8, "AUGUST": 8,
    "SEP": 9, "SEPTEMBER": 9, "SEPT": 9,
    "OCT": 10, "OCTOBER": 10,
    "NOV": 11, "NOVEMBER": 11,
    "DEC": 12, "DECEMBER": 12,
}

_OCR_DATE_REGEX = re.compile(
    r'(\d{4}[-/\.]\d{1,2}[-/\.]\d{1,2}'                 # 2026-09-01
    r'|\d{1,2}[-/\.]\d{1,2}[-/\.]\d{2,4}'               # 01/09/2026 or 01.09.26
    r'|\d{1,2}[-\s](?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)[A-Z]*[-\s]\d{2,4}'  # 01 SEP 2026
    r'|(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)[A-Z]*[-\s]\d{1,2}[,\s]+(?:\d{4}|\d{2})'  # SEP 01, 2026
    r'|\d{1,2}[-/\.]\d{2,4}'                            # 09/2026 or 09/26 (Month/Year)
    r'|(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)[A-Z]*[-\s]+(?:\d{4}|\d{2}))',  # SEP 2026
    re.IGNORECASE
)


def parse_date_from_ocr(raw_text: str) -> Tuple[Optional[str], Optional[str]]:
    """
    Extracts MFG date and EXP date from raw OCR text using robust regex and month name recognition.
    """
    if not raw_text:
        return None, None

    text = raw_text.strip()
    mfg_date: Optional[str] = None
    exp_date: Optional[str] = None

    # Search EXP / BEST BEFORE keyword lines (allow optional newline before date, exclude B.NO / batch numbers)
    exp_match = re.search(
        r'(?:EXPIRY(?:\s*DATE)?|EXPIRES|EXPIRE|EXP|BEST\s*BEFORE|USE\s*BY|USE\s*BEFORE|BB|B/B)[\s:]*(?:\r?\n)?([^\n\r,]+)',
        text,
        re.IGNORECASE
    )
    if exp_match:
        matched_chunk = exp_match.group(1)
        sub_date = _OCR_DATE_REGEX.search(matched_chunk)
        if sub_date:
            exp_date = format_matched_date(sub_date.group(0), is_expiry=True)

    # Search MFG / PACKED keyword lines
    mfg_match = re.search(
        r'(?:MFG(?:\s*DATE)?|MANUFACTURED|PACKED|PKD|MDF|PROD)[\s:]*(?:\r?\n)?([^\n\r,]+)',
        text,
        re.IGNORECASE
    )
    if mfg_match:
        matched_chunk = mfg_match.group(1)
        sub_date = _OCR_DATE_REGEX.search(matched_chunk)
        if sub_date:
            mfg_date = format_matched_date(sub_date.group(0), is_expiry=False)

    # Fallback: Find standalone dates if both or exp_date are missing
    if not exp_date and not mfg_date:
        parsed_dates = [
            d for raw in _OCR_DATE_REGEX.findall(text)
            if (d := format_matched_date(raw, is_expiry=True)) is not None
        ]
        if len(parsed_dates) >= 2:
            raw_matches = _OCR_DATE_REGEX.findall(text)
            first_mfg = format_matched_date(raw_matches[0], is_expiry=False)
            second_exp = format_matched_date(raw_matches[1], is_expiry=True)
            if first_mfg and second_exp:
                if first_mfg <= second_exp:
                    mfg_date, exp_date = first_mfg, second_exp
                else:
                    mfg_date, exp_date = second_exp, first_mfg
            else:
                exp_date = parsed_dates[0]
        elif len(parsed_dates) == 1:
            exp_date = parsed_dates[0]
    elif not exp_date and mfg_date:
        for raw in _OCR_DATE_REGEX.findall(text):
            cand = format_matched_date(raw, is_expiry=True)
            if cand and cand != mfg_date and cand > mfg_date:
                exp_date = cand
                break

    return mfg_date, exp_date


def format_matched_date(date_str: str, is_expiry: bool = False) -> Optional[str]:
    """
    Normalizes a date string to a validated YYYY-MM-DD calendar date.
    Handles numeric, month names, and Month-Year packaging formats with safe day clamping.
    Returns None if the string cannot be parsed into a valid calendar date.
    """
    clean_str = date_str.strip().upper()

    # 1. Check for Month Name formats (e.g. 01 SEP 2026, SEP 2026, SEP 01 2026)
    for m_name, m_num in _MONTH_NAMES.items():
        if m_name in clean_str:
            numbers = [int(n) for n in re.findall(r'\d+', clean_str)]
            if len(numbers) == 2:
                day_or_year_1, year_or_day_2 = numbers[0], numbers[1]
                if day_or_year_1 > 31:
                    year = day_or_year_1
                    day = year_or_day_2
                elif year_or_day_2 > 31:
                    year = year_or_day_2
                    day = day_or_year_1
                else:
                    year = 2000 + year_or_day_2 if year_or_day_2 < 100 else year_or_day_2
                    day = day_or_year_1

                if year < 100:
                    year += 2000

                try:
                    max_days = calendar.monthrange(year, m_num)[1]
                    day = max(1, min(day, max_days))
                    dt = datetime(year, m_num, day)
                    return dt.strftime("%Y-%m-%d")
                except ValueError:
                    pass
            elif len(numbers) == 1:
                # Month-Year format: SEP 2026
                year = numbers[0]
                if year < 100:
                    year += 2000
                try:
                    day = calendar.monthrange(year, m_num)[1] if is_expiry else 1
                    return datetime(year, m_num, day).strftime("%Y-%m-%d")
                except ValueError:
                    pass

    # 2. Check for numeric formats
    parts = [p.strip() for p in re.split(r'[/.\-\s]', clean_str) if p.strip().isdigit()]

    try:
        if len(parts) == 3:
            p1, p2, p3 = int(parts[0]), int(parts[1]), int(parts[2])
            if p1 > 1000:  # YYYY-MM-DD
                year, month, day = p1, p2, p3
            else:  # DD-MM-YYYY or MM-DD-YYYY
                year = p3 if p3 > 100 else (2000 + p3)
                if 1 <= p2 <= 12 and 1 <= p1 <= 31:
                    month, day = p2, p1
                elif 1 <= p1 <= 12 and 1 <= p2 <= 31:
                    month, day = p1, p2
                else:
                    return None

            if not (1 <= month <= 12):
                return None
            max_days = calendar.monthrange(year, month)[1]
            day = max(1, min(day, max_days))
            dt = datetime(year, month, day)
            return dt.strftime("%Y-%m-%d")

        elif len(parts) == 2:
            # Month/Year: e.g. 09/2026 or 09/26
            p1, p2 = int(parts[0]), int(parts[1])
            if 1 <= p1 <= 12:
                month = p1
                year = p2 if p2 > 100 else (2000 + p2)
            elif 1 <= p2 <= 12 and p1 > 1000:
                month = p2
                year = p1
            else:
                return None

            day = calendar.monthrange(year, month)[1] if is_expiry else 1
            dt = datetime(year, month, day)
            return dt.strftime("%Y-%m-%d")

    except (ValueError, TypeError):
        pass

    return None

