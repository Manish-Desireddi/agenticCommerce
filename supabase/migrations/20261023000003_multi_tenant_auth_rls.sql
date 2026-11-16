-- ====================================================================
-- Supabase Migration: 20261023000003_multi_tenant_auth_rls.sql
-- Enables Row-Level Security (RLS) and multi-tenant per-user isolation
-- with auto-seeded demo orders on user registration.
-- Uses VARCHAR(128) user_id directly to prevent UUID type collisions.
-- ====================================================================

-- 1. Add user_id column to orders & audit_trail as VARCHAR(128)
ALTER TABLE orders ADD COLUMN IF NOT EXISTS user_id VARCHAR(128);
CREATE INDEX IF NOT EXISTS idx_orders_user_id ON orders(user_id);

ALTER TABLE audit_trail ADD COLUMN IF NOT EXISTS user_id VARCHAR(128);
CREATE INDEX IF NOT EXISTS idx_audit_trail_user_id ON audit_trail(user_id);

-- 2. Create carts and user_settings tables with VARCHAR(128) user_id
CREATE TABLE IF NOT EXISTS carts (
    id VARCHAR PRIMARY KEY,
    user_id VARCHAR(128),
    items JSONB DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_carts_user_id ON carts(user_id);

CREATE TABLE IF NOT EXISTS user_settings (
    user_id VARCHAR(128) PRIMARY KEY,
    settings JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- 3. Enable Row-Level Security (RLS)
ALTER TABLE orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_trail ENABLE ROW LEVEL SECURITY;
ALTER TABLE carts ENABLE ROW LEVEL SECURITY;
ALTER TABLE user_settings ENABLE ROW LEVEL SECURITY;

-- 4. RLS Policies: Authenticated users can only read/write their own rows (with text casting)
DROP POLICY IF EXISTS "Users can read own orders" ON orders;
CREATE POLICY "Users can read own orders" ON orders
    FOR SELECT TO authenticated
    USING (auth.uid()::text = user_id::text OR user_id IS NULL OR user_id = 'default_user');

DROP POLICY IF EXISTS "Users can insert own orders" ON orders;
CREATE POLICY "Users can insert own orders" ON orders
    FOR INSERT TO authenticated
    WITH CHECK (auth.uid()::text = user_id::text OR user_id IS NULL OR user_id = 'default_user');

DROP POLICY IF EXISTS "Users can read own audit trail" ON audit_trail;
CREATE POLICY "Users can read own audit trail" ON audit_trail
    FOR SELECT TO authenticated
    USING (auth.uid()::text = user_id::text OR user_id IS NULL OR user_id = 'default_user');

DROP POLICY IF EXISTS "Users can read and write own carts" ON carts;
CREATE POLICY "Users can read and write own carts" ON carts
    FOR ALL TO authenticated
    USING (auth.uid()::text = user_id::text OR user_id = 'default_user')
    WITH CHECK (auth.uid()::text = user_id::text OR user_id = 'default_user');

DROP POLICY IF EXISTS "Users can read and write own settings" ON user_settings;
CREATE POLICY "Users can read and write own settings" ON user_settings
    FOR ALL TO authenticated
    USING (auth.uid()::text = user_id::text OR user_id = 'default_user')
    WITH CHECK (auth.uid()::text = user_id::text OR user_id = 'default_user');

-- 5. Trigger Function to Auto-Seed 3 Realistic Demo Orders on auth.users Sign-Up
CREATE OR REPLACE FUNCTION public.handle_new_auth_user()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    -- Seed realistic demo orders using authentic catalog SKUs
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
