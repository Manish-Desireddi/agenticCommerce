-- Migration: 20261103000001_order_tranches_table.sql
-- Description: Provision dedicated order_tranches ledger table for multi-milestone high-ticket payments, enforcing UNIQUE(order_id, tranche_index) and FK cascade.

CREATE TABLE IF NOT EXISTS public.order_tranches (
    id VARCHAR(64) PRIMARY KEY,
    order_id VARCHAR(64) NOT NULL REFERENCES public.orders(order_id) ON DELETE CASCADE,
    tranche_index INTEGER NOT NULL,
    amount_inr FLOAT NOT NULL,
    razorpay_order_id VARCHAR(128),
    razorpay_payment_id VARCHAR(128),
    status VARCHAR(32) NOT NULL DEFAULT 'SETTLED',
    verified_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT uq_order_tranche_index UNIQUE(order_id, tranche_index)
);

CREATE INDEX IF NOT EXISTS idx_order_tranches_order_id ON public.order_tranches (order_id);
CREATE INDEX IF NOT EXISTS idx_order_tranches_status ON public.order_tranches (status);

-- Enable Row Level Security
ALTER TABLE public.order_tranches ENABLE ROW LEVEL SECURITY;

-- 1. Service role has full unrestricted access
DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies 
        WHERE tablename = 'order_tranches' 
        AND policyname = 'order_tranches_service_role_all'
    ) THEN
        CREATE POLICY order_tranches_service_role_all ON public.order_tranches
            FOR ALL
            TO service_role
            USING (true)
            WITH CHECK (true);
    END IF;
END $$;

-- 2. Authenticated users SELECT policy scoped to owned orders
DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies 
        WHERE tablename = 'order_tranches' 
        AND policyname = 'order_tranches_select_policy'
    ) THEN
        CREATE POLICY order_tranches_select_policy ON public.order_tranches
            FOR SELECT
            TO authenticated
            USING (
                EXISTS (
                    SELECT 1 FROM public.orders o
                    WHERE o.order_id = order_tranches.order_id
                    AND o.user_id = auth.uid()::text
                )
            );
    END IF;
END $$;

-- 3. Authenticated users INSERT policy scoped to owned orders
DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies 
        WHERE tablename = 'order_tranches' 
        AND policyname = 'order_tranches_insert_policy'
    ) THEN
        CREATE POLICY order_tranches_insert_policy ON public.order_tranches
            FOR INSERT
            TO authenticated
            WITH CHECK (
                EXISTS (
                    SELECT 1 FROM public.orders o
                    WHERE o.order_id = order_tranches.order_id
                    AND o.user_id = auth.uid()::text
                )
            );
    END IF;
END $$;

-- 4. Authenticated users UPDATE policy scoped to owned orders
DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies 
        WHERE tablename = 'order_tranches' 
        AND policyname = 'order_tranches_update_policy'
    ) THEN
        CREATE POLICY order_tranches_update_policy ON public.order_tranches
            FOR UPDATE
            TO authenticated
            USING (
                EXISTS (
                    SELECT 1 FROM public.orders o
                    WHERE o.order_id = order_tranches.order_id
                    AND o.user_id = auth.uid()::text
                )
            )
            WITH CHECK (
                EXISTS (
                    SELECT 1 FROM public.orders o
                    WHERE o.order_id = order_tranches.order_id
                    AND o.user_id = auth.uid()::text
                )
            );
    END IF;
END $$;
