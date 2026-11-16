-- Idempotent Migration: Add prompt_version_tag and tranche due_date
-- Description: Supports SHA-256 prompt registry tracking and autonomous tranche settlement scheduling.

DO $$
BEGIN
    -- 1. Add prompt_version_tag to audit_trail
    IF NOT EXISTS (
        SELECT 1 
        FROM information_schema.columns 
        WHERE table_schema = 'public' 
          AND table_name = 'audit_trail' 
          AND column_name = 'prompt_version_tag'
    ) THEN
        ALTER TABLE public.audit_trail ADD COLUMN prompt_version_tag VARCHAR(64) NULL;
    END IF;

    -- 2. Add prompt_version_tag to dpo_preference_pairs
    IF EXISTS (
        SELECT 1 
        FROM information_schema.tables 
        WHERE table_schema = 'public' 
          AND table_name = 'dpo_preference_pairs'
    ) THEN
        IF NOT EXISTS (
            SELECT 1 
            FROM information_schema.columns 
            WHERE table_schema = 'public' 
              AND table_name = 'dpo_preference_pairs' 
              AND column_name = 'prompt_version_tag'
        ) THEN
            ALTER TABLE public.dpo_preference_pairs ADD COLUMN prompt_version_tag VARCHAR(64) NULL;
        END IF;
    END IF;

    -- 3. Add due_date to order_tranches
    IF EXISTS (
        SELECT 1 
        FROM information_schema.tables 
        WHERE table_schema = 'public' 
          AND table_name = 'order_tranches'
    ) THEN
        IF NOT EXISTS (
            SELECT 1 
            FROM information_schema.columns 
            WHERE table_schema = 'public' 
              AND table_name = 'order_tranches' 
              AND column_name = 'due_date'
        ) THEN
            ALTER TABLE public.order_tranches ADD COLUMN due_date TIMESTAMPTZ NULL;
        END IF;
    END IF;
END $$;
