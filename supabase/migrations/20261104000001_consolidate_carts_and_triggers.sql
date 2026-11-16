-- Migration: 20261104000001_consolidate_carts_and_triggers.sql
-- Description: Consolidate carts table column parity, ensure idempotent triggers, and lock RLS policies

-- 1. Ensure public.carts exists with canonical items JSONB column
CREATE TABLE IF NOT EXISTS public.carts (
    id VARCHAR PRIMARY KEY,
    user_id VARCHAR(128) NOT NULL,
    items JSONB DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns 
        WHERE table_schema = 'public' AND table_name = 'carts' AND column_name = 'items'
    ) THEN
        ALTER TABLE public.carts ADD COLUMN items JSONB DEFAULT '[]'::jsonb;
    END IF;

    -- Migrate existing data from items_json to items if items_json column exists, then drop items_json
    IF EXISTS (
        SELECT 1 FROM information_schema.columns 
        WHERE table_schema = 'public' AND table_name = 'carts' AND column_name = 'items_json'
    ) THEN
        UPDATE public.carts 
        SET items = items_json::jsonb 
        WHERE (items IS NULL OR items = '[]'::jsonb) AND items_json IS NOT NULL AND items_json != '';
        
        ALTER TABLE public.carts DROP COLUMN items_json;
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_carts_user_id ON public.carts(user_id);

-- 2. Consolidate RLS policies for public.carts
ALTER TABLE public.carts ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Users can read and write own carts" ON public.carts;
DROP POLICY IF EXISTS "carts_authenticated_access" ON public.carts;
DROP POLICY IF EXISTS "carts_service_role_all" ON public.carts;

CREATE POLICY "carts_service_role_all" ON public.carts
    FOR ALL
    USING (auth.role() = 'service_role')
    WITH CHECK (auth.role() = 'service_role');

CREATE POLICY "carts_authenticated_access" ON public.carts
    FOR ALL
    USING (
        auth.uid()::text = user_id
    )
    WITH CHECK (
        auth.uid()::text = user_id
    );

-- 3. Idempotently manage handle_new_auth_user trigger
-- Suppress conflicting signup trigger to prevent auth race conditions
DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
DROP FUNCTION IF EXISTS public.handle_new_auth_user();
