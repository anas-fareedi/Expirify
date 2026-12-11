"""
Notification engine — daily expiry check cron job.

Queries the Supabase `items` table (via service role key, bypassing RLS)
for products expiring in 1, 3, and 7 days, then creates notification
records in the `notifications` table for each affected user.

Triggered by APScheduler at 6:00 AM UTC daily.
"""

import logging
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any

logger = logging.getLogger(__name__)


# Notification window definitions
EXPIRY_WINDOWS = [
    {
        "days": 0,
        "type": "expired",
        "icon": "⚫",
        "title_template": "Expired Today",
        "message_template": "{item_name} in {list_name} expired today ({date})",
    },
    {
        "days": 1,
        "type": "expiry_warning",
        "icon": "🔴",
        "title_template": "Expires Tomorrow",
        "message_template": "{item_name} in {list_name} expires tomorrow ({date})!",
    },
    {
        "days": 3,
        "type": "expiry_warning",
        "icon": "🟠",
        "title_template": "Expiring in 3 Days",
        "message_template": "{item_name} in {list_name} expires in 3 days ({date})",
    },
    {
        "days": 7,
        "type": "expiry_warning",
        "icon": "🟡",
        "title_template": "Expiring in 7 Days",
        "message_template": "{item_name} in {list_name} expires in 7 days ({date})",
    },
]


def run_daily_expiry_check():
    """
    Main cron job entry point.

    1. Queries Supabase for items expiring at each window (0, 1, 3, 7 days)
    2. Finds all users who should be notified (via list_members)
    3. Batch inserts notification records
    """
    from .supabase_client import get_supabase_admin_client

    supabase = get_supabase_admin_client()
    if not supabase:
        logger.warning("Supabase admin client not available — skipping expiry check.")
        return

    logger.info("Starting daily expiry check...")
    today = datetime.now(timezone.utc).date()
    total_notifications = 0

    for window in EXPIRY_WINDOWS:
        target_date = today + timedelta(days=window["days"])
        target_date_str = target_date.strftime("%Y-%m-%d")

        try:
            notifications = _check_window(supabase, window, target_date_str)
            if notifications:
                _batch_insert_notifications(supabase, notifications)
                total_notifications += len(notifications)
                logger.info(
                    f"  {window['icon']} {window['title_template']}: "
                    f"{len(notifications)} notifications created for {target_date_str}"
                )
            else:
                logger.debug(
                    f"  {window['title_template']}: No items expiring on {target_date_str}"
                )
        except Exception as e:
            logger.error(
                f"Error processing {window['title_template']} window "
                f"for {target_date_str}: {e}",
                exc_info=True,
            )

    logger.info(
        f"Daily expiry check completed — {total_notifications} total notifications created."
    )


def _fetch_all_rows(build_query, page_size: int = 1000) -> List[Dict[str, Any]]:
    """Paginate through Supabase PostgREST queries so >1,000 rows are never truncated."""
    rows: List[Dict[str, Any]] = []
    offset = 0
    while True:
        resp = build_query().range(offset, offset + page_size - 1).execute()
        batch = resp.data or []
        rows.extend(batch)
        if len(batch) < page_size:
            break
        offset += page_size
    return rows


def _check_window(
    supabase, window: Dict[str, Any], target_date_str: str
) -> List[Dict[str, Any]]:
    """
    Query Supabase for items expiring on target_date, join with list_members
    to find all users who need to be notified, and build notification records.
    """
    # Step 1: Find items expiring on this date (not soft-deleted)
    items = _fetch_all_rows(
        lambda: supabase.table("items")
        .select("id, name, expiry_date, list_id")
        .eq("expiry_date", target_date_str)
        .is_("deleted_at", "null")
    )

    if not items:
        return []

    # Step 2: Get unique list_ids from the matched items
    list_ids = list(set(item["list_id"] for item in items if item.get("list_id")))
    if not list_ids:
        return []

    # Step 3: Fetch list names and owner_ids
    lists_response = (
        supabase.table("lists")
        .select("id, name, owner_id")
        .in_("id", list_ids)
        .execute()
    )
    list_name_map = {lst["id"]: lst["name"] for lst in (lists_response.data or [])}
    list_owner_map = {lst["id"]: lst["owner_id"] for lst in (lists_response.data or []) if lst.get("owner_id")}

    # Step 4: Fetch all members of these lists
    members_data = _fetch_all_rows(
        lambda: supabase.table("list_members")
        .select("list_id, user_id")
        .in_("list_id", list_ids)
    )

    # Build list_id -> [user_ids] mapping (ensure both owner and members receive alerts)
    list_members_map: Dict[str, List[str]] = {}
    for lid, owner_id in list_owner_map.items():
        list_members_map[lid] = [owner_id]

    for member in members_data:
        lid = member["list_id"]
        uid = member["user_id"]
        if lid not in list_members_map:
            list_members_map[lid] = []
        if uid not in list_members_map[lid]:
            list_members_map[lid].append(uid)

    # Step 5: Check for existing notifications today to avoid duplicates
    existing = _get_existing_notifications_today(supabase, target_date_str)
    if existing is None:
        logger.warning("Skipping window %s because existing-notification check failed.", window["title_template"])
        return []

    # Step 6: Build notification records
    notifications = []
    formatted_date = _format_date_display(target_date_str)

    for item in items:
        item_id = item["id"]
        item_name = item.get("name", "Unknown Item")
        list_id = item.get("list_id")
        list_name = list_name_map.get(list_id, "My List")

        user_ids = list_members_map.get(list_id, [])

        for user_id in user_ids:
            # Skip if we already sent this exact notification today
            dedup_key = f"{user_id}|{item_id}|{window['days']}"
            if dedup_key in existing:
                continue

            message = window["message_template"].format(
                item_name=item_name,
                list_name=list_name,
                date=formatted_date,
            )

            notifications.append({
                "user_id": user_id,
                "item_id": item_id,
                "list_id": list_id,
                "type": window["type"],
                "title": f"{window['icon']} {window['title_template']}",
                "message": message,
                "is_read": False,
            })

    return notifications


def _get_existing_notifications_today(supabase, target_date_str: str) -> set | None:
    """
    Check for notifications already created today to avoid duplicates.
    Returns a set of dedup keys: "user_id|item_id|window_days", or None on failure.
    """
    try:
        today_start = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        ).isoformat()

        rows = _fetch_all_rows(
            lambda: supabase.table("notifications")
            .select("user_id, item_id, title")
            .gte("created_at", today_start)
        )

        existing_keys = set()
        for notif in rows:
            # Reconstruct a rough dedup key from existing data
            uid = notif.get("user_id", "")
            iid = notif.get("item_id", "")
            title = notif.get("title", "")

            # Map title back to window days for dedup
            for window in EXPIRY_WINDOWS:
                if window["title_template"] in title:
                    existing_keys.add(f"{uid}|{iid}|{window['days']}")
                    break

        return existing_keys

    except Exception as e:
        logger.warning(f"Could not check existing notifications: {e}")
        return None


def _batch_insert_notifications(supabase, notifications: List[Dict[str, Any]]):
    """Insert notifications in batches of 100."""
    batch_size = 100
    for i in range(0, len(notifications), batch_size):
        batch = notifications[i : i + batch_size]
        try:
            supabase.table("notifications").insert(batch).execute()
        except Exception as e:
            logger.error(f"Failed to insert notification batch {i}-{i+len(batch)}: {e}")


def _format_date_display(date_str: str) -> str:
    """Format YYYY-MM-DD to a human-readable string like 'Sep 10'."""
    try:
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        return dt.strftime("%b %d")
    except (ValueError, TypeError):
        return date_str


def run_expiry_check_manual():
    """
    Manual trigger for the expiry check — same logic as the cron job.
    Returns a summary dict for the API response.
    """
    from .supabase_client import get_supabase_admin_client

    supabase = get_supabase_admin_client()
    if not supabase:
        return {
            "success": False,
            "error": "Supabase admin client not available.",
        }

    today = datetime.now(timezone.utc).date()
    summary = {"success": True, "checked_at": datetime.now(timezone.utc).isoformat(), "windows": []}

    for window in EXPIRY_WINDOWS:
        target_date = today + timedelta(days=window["days"])
        target_date_str = target_date.strftime("%Y-%m-%d")

        try:
            notifications = _check_window(supabase, window, target_date_str)
            count = 0
            if notifications:
                _batch_insert_notifications(supabase, notifications)
                count = len(notifications)

            summary["windows"].append({
                "window": window["title_template"],
                "target_date": target_date_str,
                "notifications_created": count,
            })
        except Exception as e:
            summary["windows"].append({
                "window": window["title_template"],
                "target_date": target_date_str,
                "error": str(e),
            })

    total = sum(w.get("notifications_created", 0) for w in summary["windows"])
    summary["total_notifications"] = total
    return summary
