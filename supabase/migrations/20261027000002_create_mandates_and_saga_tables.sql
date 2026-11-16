-- Migration: 20261027000002_create_mandates_and_saga_tables.sql
-- Description: Provision persistent mandates and saga_states tables for distributed standing instructions and saga rollback coordination.

-- 1. Create saga_states table
CREATE TABLE IF NOT EXISTS public.saga_states (
    saga_id VARCHAR(64) PRIMARY KEY,
    order_id VARCHAR(64),
    user_id VARCHAR(128),
    status VARCHAR(32) NOT NULL DEFAULT 'PENDING',
    current_step VARCHAR(64),
    steps_json TEXT DEFAULT '[]',
    receipt_json TEXT DEFAULT '{}',
    error TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_saga_states_order_id ON public.saga_states (order_id);
CREATE INDEX IF NOT EXISTS idx_saga_states_user_id ON public.saga_states (user_id);
CREATE INDEX IF NOT EXISTS idx_saga_states_status ON public.saga_states (status);

-- 2. Create mandates table
CREATE TABLE IF NOT EXISTS public.mandates (
    mandate_id VARCHAR(64) PRIMARY KEY,
    user_id VARCHAR(128) NOT NULL,
    product_id VARCHAR(64) NOT NULL,
    product_title VARCHAR(255),
    quantity INTEGER NOT NULL DEFAULT 1,
    frequency_days INTEGER NOT NULL DEFAULT 30,
    unit_price_inr FLOAT NOT NULL,
    discount_pct FLOAT NOT NULL DEFAULT 10.0,
    max_amount_inr FLOAT NOT NULL,
    razorpay_token_id VARCHAR(128),
    idempotency_hash VARCHAR(128) UNIQUE NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'ACTIVE',
    next_execution_at TIMESTAMPTZ NOT NULL,
    last_executed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_mandates_user_id ON public.mandates (user_id);
CREATE INDEX IF NOT EXISTS idx_mandates_status_next_exec ON public.mandates (status, next_execution_at);

-- 3. Row Level Security (RLS) Lockdown
ALTER TABLE public.saga_states ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.mandates ENABLE ROW LEVEL SECURITY;

DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies WHERE tablename = 'saga_states' AND policyname = 'saga_states_user_isolation'
    ) THEN
        CREATE POLICY saga_states_user_isolation ON public.saga_states
            FOR ALL
            USING (auth.uid()::text = user_id OR auth.role() = 'service_role');
    END IF;
END $$;

DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies WHERE tablename = 'mandates' AND policyname = 'mandates_user_isolation'
    ) THEN
        CREATE POLICY mandates_user_isolation ON public.mandates
            FOR ALL
            USING (auth.uid()::text = user_id OR auth.role() = 'service_role');
    END IF;
END $$;
