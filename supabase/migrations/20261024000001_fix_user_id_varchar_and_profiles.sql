-- ====================================================================
-- Supabase Migration: 20261024000001_fix_user_id_varchar_and_profiles.sql
-- Converts user_id from UUID to VARCHAR(128) across orders, audit_trail,
-- carts, and user_settings to support flexible external IDs and demo sessions.
-- Adds explicit profile columns to user_settings table.
-- ====================================================================

-- 1. Drop existing RLS policies that rely on UUID comparisons
DROP POLICY IF EXISTS "Users can read own orders" ON orders;
DROP POLICY IF EXISTS "Users can insert own orders" ON orders;
DROP POLICY IF EXISTS "Users can read own audit trail" ON audit_trail;
DROP POLICY IF EXISTS "Users can read and write own carts" ON carts;
DROP POLICY IF EXISTS "Users can read and write own settings" ON user_settings;

-- 2. Alter column types to VARCHAR(128)
ALTER TABLE IF EXISTS orders 
    ALTER COLUMN user_id TYPE VARCHAR(128) USING user_id::VARCHAR;

ALTER TABLE IF EXISTS audit_trail 
    ALTER COLUMN user_id TYPE VARCHAR(128) USING user_id::VARCHAR;

ALTER TABLE IF EXISTS carts 
    ALTER COLUMN user_id TYPE VARCHAR(128) USING user_id::VARCHAR;

ALTER TABLE IF EXISTS user_settings 
    ALTER COLUMN user_id TYPE VARCHAR(128) USING user_id::VARCHAR;

-- 3. Add Profile & Settings Columns to user_settings
ALTER TABLE IF EXISTS user_settings 
    ADD COLUMN IF NOT EXISTS full_name VARCHAR(255),
    ADD COLUMN IF NOT EXISTS phone VARCHAR(32),
    ADD COLUMN IF NOT EXISTS shipping_address VARCHAR(512),
    ADD COLUMN IF NOT EXISTS loyalty_tier VARCHAR(32) DEFAULT 'standard',
    ADD COLUMN IF NOT EXISTS openrouter_api_key VARCHAR(255),
    ADD COLUMN IF NOT EXISTS single_limit_inr DOUBLE PRECISION DEFAULT 250000.0,
    ADD COLUMN IF NOT EXISTS daily_cap_inr DOUBLE PRECISION DEFAULT 500000.0;

-- 4. Re-create RLS Policies with text-casted auth.uid() comparisons
CREATE POLICY "Users can read own orders" ON orders
    FOR SELECT TO authenticated
    USING (auth.uid()::text = user_id OR user_id IS NULL OR user_id = 'default_user');

CREATE POLICY "Users can insert own orders" ON orders
    FOR INSERT TO authenticated
    WITH CHECK (auth.uid()::text = user_id OR user_id IS NULL OR user_id = 'default_user');

CREATE POLICY "Users can read own audit trail" ON audit_trail
    FOR SELECT TO authenticated
    USING (auth.uid()::text = user_id OR user_id IS NULL OR user_id = 'default_user');

CREATE POLICY "Users can read and write own carts" ON carts
    FOR ALL TO authenticated
    USING (auth.uid()::text = user_id OR user_id = 'default_user')
    WITH CHECK (auth.uid()::text = user_id OR user_id = 'default_user');

CREATE POLICY "Users can read and write own settings" ON user_settings
    FOR ALL TO authenticated
    USING (auth.uid()::text = user_id OR user_id = 'default_user')
    WITH CHECK (auth.uid()::text = user_id OR user_id = 'default_user');

-- 5. Update Trigger Function to Seed Authentic Catalog SKUs
CREATE OR REPLACE FUNCTION public.handle_new_auth_user()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    INSERT INTO public.orders (order_id, customer_email, product_id, amount_inr, quantity, order_date, delivery_status, user_id)
    VALUES
        ('order_demo_' || substr(new.id::text, 1, 8) || '_01', new.email, 'prod_ele_1000', 33008.75, 1, NOW() - INTERVAL '3 days', 'DELIVERED', new.id::text),
        ('order_demo_' || substr(new.id::text, 1, 8) || '_02', new.email, 'prod_app_1001', 2246.72, 1, NOW() - INTERVAL '10 days', 'DELIVERED', new.id::text),
        ('order_demo_' || substr(new.id::text, 1, 8) || '_03', new.email, 'prod_wea_1004', 7691.85, 1, NOW() - INTERVAL '25 days', 'DELIVERED', new.id::text)
    ON CONFLICT (order_id) DO NOTHING;

    RETURN new;
END;
$$;

DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW
    EXECUTE FUNCTION public.handle_new_auth_user();
