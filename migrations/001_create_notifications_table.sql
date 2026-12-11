-- =============================================
-- Expirify: Create notifications table
-- Run this in your Supabase SQL Editor
-- =============================================

-- Create the notifications table
CREATE TABLE IF NOT EXISTS public.notifications (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    item_id     uuid REFERENCES public.items(id) ON DELETE SET NULL,
    list_id     uuid REFERENCES public.lists(id) ON DELETE SET NULL,
    type        text NOT NULL DEFAULT 'expiry_warning',  -- expiry_warning, expired, info
    title       text NOT NULL,
    message     text NOT NULL,
    is_read     boolean NOT NULL DEFAULT false,
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- Index for fast user-specific queries (unread first, newest first)
CREATE INDEX IF NOT EXISTS idx_notifications_user_unread 
    ON public.notifications(user_id, is_read, created_at DESC);

-- Index for cron deduplication check (today's notifications)
CREATE INDEX IF NOT EXISTS idx_notifications_created_at
    ON public.notifications(created_at);

-- Enable Row Level Security
ALTER TABLE public.notifications ENABLE ROW LEVEL SECURITY;

-- RLS Policy: Users can only read their own notifications
CREATE POLICY "Users can read own notifications"
    ON public.notifications FOR SELECT
    USING (auth.uid() = user_id);

-- RLS Policy: Users can mark their own notifications as read
CREATE POLICY "Users can update own notifications"
    ON public.notifications FOR UPDATE
    USING (auth.uid() = user_id)
    WITH CHECK (auth.uid() = user_id);

-- RLS Policy: Only service role can insert notifications (bypasses RLS anyway;
-- scoped TO service_role so anon/authenticated roles can never forge records)
CREATE POLICY "Service role can insert notifications"
    ON public.notifications FOR INSERT
    TO service_role
    WITH CHECK (true);

-- Grant permissions to authenticated users
GRANT SELECT, UPDATE ON public.notifications TO authenticated;

-- =============================================
-- Cleanup: Run this to delete old notifications
-- (optional — run manually or via a separate cron)
-- =============================================
-- DELETE FROM public.notifications 
-- WHERE created_at < now() - INTERVAL '30 days';
