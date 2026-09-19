"""
Supabase admin client singleton.

Uses the service role key to bypass RLS for server-side operations
(cron jobs, cross-user queries, notification writes).

SECURITY: This client must NEVER be exposed to frontend code.
"""

import os
import logging
from typing import Optional
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

logger = logging.getLogger(__name__)

_supabase_client = None


def get_supabase_admin_client():
    """
    Returns a singleton Supabase client initialized with the service role key.
    Lazily initialized on first call to avoid import-time failures in tests.
    """
    global _supabase_client

    if _supabase_client is not None:
        return _supabase_client

    supabase_url = os.getenv("SUPABASE_URL")
    service_role_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY")

    if supabase_url:
        # Sanitize if user entered the PostgreSQL host (https://db.xxx.supabase.co) instead of API URL
        supabase_url = supabase_url.replace("https://db.", "https://").replace("http://db.", "http://")

    if not supabase_url or not service_role_key:
        logger.warning(
            "SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY not set. "
            "Supabase admin client will not be available. "
            "Cron jobs and notification features will be disabled."
        )
        return None

    try:
        from supabase import create_client
        _supabase_client = create_client(supabase_url, service_role_key)
        logger.info("Supabase admin client initialized successfully.")
        return _supabase_client
    except Exception as e:
        logger.error(f"Failed to initialize Supabase admin client: {e}")
        return None
