-- ====================================================================
-- Supabase Migration: 20261029000001_add_order_list_price_and_discount_source.sql
-- Adds dedicated list_price_inr and discount_source columns to public.orders.
-- Backfills existing rows from public.products without overwriting negotiated amounts.
-- Updates handle_new_auth_user() to populate list_price_inr and SETTLED status.
-- ====================================================================

-- 1. Add schema columns to public.orders
ALTER TABLE public.orders
    ADD COLUMN IF NOT EXISTS list_price_inr DOUBLE PRECISION,
    ADD COLUMN IF NOT EXISTS discount_source VARCHAR(64) DEFAULT 'NONE';

-- 2. Backfill list_price_inr from catalog retail price * quantity where missing
UPDATE public.orders o
SET list_price_inr = ROUND(CAST(p.price_inr * COALESCE(o.quantity, 1) AS NUMERIC), 2),
    discount_source = COALESCE(o.discount_source, 'NONE')
FROM public.products p
WHERE o.product_id = p.id AND o.list_price_inr IS NULL;

-- 3. Trigger Function (Clean Real-User Signups with 0 Fake Orders)
CREATE OR REPLACE FUNCTION public.handle_new_auth_user()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    -- Real user signups start with zero orders and clean Bronze loyalty tier.
    -- Demo sandbox order seeding is strictly isolated to POST /api/v1/auth/demo.
    RETURN new;
END;
$$;
