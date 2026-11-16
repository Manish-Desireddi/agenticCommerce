-- Migration: 20261113000001_product_costs.sql
-- Description: Dedicated per-SKU unit cost ledger feeding the negotiation reservation floor.
-- Fail-closed by design: a SKU without a row here has NO negotiable floor (list price is held).
-- Costs are confidential merchant data: RLS is enabled and ONLY service_role may read or write.
-- anon/authenticated get no policy, so Supabase REST can never expose margin data.

CREATE TABLE IF NOT EXISTS public.product_costs (
    product_id VARCHAR(64) PRIMARY KEY REFERENCES public.products(id) ON DELETE CASCADE,
    cost_inr NUMERIC(12, 2) NOT NULL CHECK (cost_inr > 0),
    unit_cost_inr NUMERIC(12, 2),
    source VARCHAR(64) NOT NULL DEFAULT 'merchant_admin',
    updated_by VARCHAR(128),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE public.product_costs ENABLE ROW LEVEL SECURITY;

DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE tablename = 'product_costs'
        AND policyname = 'product_costs_service_role_all'
    ) THEN
        CREATE POLICY product_costs_service_role_all ON public.product_costs
            FOR ALL
            TO service_role
            USING (true)
            WITH CHECK (true);
    END IF;
END $$;
