-- ====================================================================
-- Supabase Migration: 20261027000001_state_machine_and_rls_lockdown.sql
-- 1. Anti-Double-Dipping: Unique partial index on audit_trail settlements
-- 2. Schema Hardening: total_amount_inr, status, resolution_status, razorpay_payment_id on orders
-- 3. Dynamic Trigger: handle_new_auth_user joins authentic products.price_inr
-- 4. Backfill: Repair legacy demo orders with ₹85 milk
-- 5. RLS Lockdown: Remove default_user and null bypasses for authenticated users
-- ====================================================================

-- 1. Schema Hardening on Orders
ALTER TABLE IF EXISTS public.orders
    ADD COLUMN IF NOT EXISTS total_amount_inr DOUBLE PRECISION,
    ADD COLUMN IF NOT EXISTS status VARCHAR(32) DEFAULT 'SETTLED',
    ADD COLUMN IF NOT EXISTS resolution_status VARCHAR(64) DEFAULT 'UNRESOLVED',
    ADD COLUMN IF NOT EXISTS razorpay_payment_id VARCHAR(128);

UPDATE public.orders
SET total_amount_inr = amount_inr
WHERE total_amount_inr IS NULL;

UPDATE public.orders
SET status = 'SETTLED'
WHERE status IS NULL;

UPDATE public.orders
SET resolution_status = 'UNRESOLVED'
WHERE resolution_status IS NULL;

-- 2. Anti-Double-Dipping Unique Settlement Partial Index (including RETURNED and REPLACED state transitions)
DROP INDEX IF EXISTS idx_unique_order_settlement;
CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_order_settlement 
ON public.audit_trail (order_id) 
WHERE action_executed IN ('REFUND', 'STORE_CREDIT', 'UPSELL_EXCHANGE', 'RETURNED', 'REPLACED');

-- Sync existing audit settlements into orders.resolution_status
UPDATE public.orders o
SET resolution_status = 'RESOLVED_' || a.action_executed
FROM public.audit_trail a
WHERE o.order_id = a.order_id
  AND a.action_executed IN ('REFUND', 'STORE_CREDIT', 'UPSELL_EXCHANGE', 'RETURNED', 'REPLACED');

-- 3. Backfill Legacy Mispriced Dairy Demo Orders
UPDATE public.orders
SET amount_inr = 85.00,
    total_amount_inr = 85.00
WHERE (product_id ILIKE '%milk%' OR product_id = 'prod_dai_1122' OR product_id ILIKE '%dai%')
  AND amount_inr > 500.0;

-- 4. Dynamic Trigger Function for Authentic Starter Orders
CREATE OR REPLACE FUNCTION public.handle_new_auth_user()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    milk_price DOUBLE PRECISION;
    elec_price DOUBLE PRECISION;
    wear_price DOUBLE PRECISION;
    milk_sku VARCHAR(64);
BEGIN
    -- Query catalog for real milk SKU and price
    SELECT id, price_inr INTO milk_sku, milk_price 
    FROM public.products 
    WHERE category ILIKE '%dairy%' OR title ILIKE '%milk%' 
    ORDER BY id ASC LIMIT 1;

    IF milk_sku IS NULL THEN
        milk_sku := 'prod_dai_1122';
        milk_price := 85.00;
    END IF;

    SELECT COALESCE(price_inr, 33008.75) INTO elec_price 
    FROM public.products WHERE id = 'prod_ele_1000';
    IF elec_price IS NULL THEN elec_price := 33008.75; END IF;

    SELECT COALESCE(price_inr, 7691.85) INTO wear_price 
    FROM public.products WHERE id = 'prod_wea_1004';
    IF wear_price IS NULL THEN wear_price := 7691.85; END IF;

    INSERT INTO public.orders (order_id, customer_email, product_id, amount_inr, total_amount_inr, quantity, order_date, delivery_status, status, resolution_status, user_id)
    VALUES
        ('order_demo_' || substr(new.id::text, 1, 8) || '_01', new.email, 'prod_ele_1000', elec_price, elec_price, 1, NOW() - INTERVAL '3 days', 'DELIVERED', 'SETTLED', 'UNRESOLVED', new.id::text),
        ('order_demo_' || substr(new.id::text, 1, 8) || '_02', new.email, milk_sku, milk_price, milk_price, 1, NOW() - INTERVAL '10 days', 'DELIVERED', 'SETTLED', 'UNRESOLVED', new.id::text),
        ('order_demo_' || substr(new.id::text, 1, 8) || '_03', new.email, 'prod_wea_1004', wear_price, wear_price, 1, NOW() - INTERVAL '25 days', 'DELIVERED', 'SETTLED', 'UNRESOLVED', new.id::text)
    ON CONFLICT (order_id) DO NOTHING;

    RETURN new;
END;
$$;

DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW
    EXECUTE FUNCTION public.handle_new_auth_user();

-- 5. RLS Lockdown: Strict User ID Boundaries (Purge Default Bypass)
DROP POLICY IF EXISTS "Users can read own orders" ON public.orders;
DROP POLICY IF EXISTS "Users can insert own orders" ON public.orders;
DROP POLICY IF EXISTS "Users can update own orders" ON public.orders;
DROP POLICY IF EXISTS "Users can read own audit trail" ON public.audit_trail;
DROP POLICY IF EXISTS "Users can read and write own carts" ON public.carts;
DROP POLICY IF EXISTS "Users can read and write own settings" ON public.user_settings;

CREATE POLICY "Users can read own orders" ON public.orders
    FOR SELECT TO authenticated
    USING (auth.uid()::text = user_id);

CREATE POLICY "Users can insert own orders" ON public.orders
    FOR INSERT TO authenticated
    WITH CHECK (auth.uid()::text = user_id);

CREATE POLICY "Users can update own orders" ON public.orders
    FOR UPDATE TO authenticated
    USING (auth.uid()::text = user_id)
    WITH CHECK (auth.uid()::text = user_id);

CREATE POLICY "Users can read own audit trail" ON public.audit_trail
    FOR SELECT TO authenticated
    USING (auth.uid()::text = user_id);

CREATE POLICY "Users can read and write own carts" ON public.carts
    FOR ALL TO authenticated
    USING (auth.uid()::text = user_id)
    WITH CHECK (auth.uid()::text = user_id);

CREATE POLICY "Users can read and write own settings" ON public.user_settings
    FOR ALL TO authenticated
    USING (auth.uid()::text = user_id)
    WITH CHECK (auth.uid()::text = user_id);
