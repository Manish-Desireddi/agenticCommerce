-- Migration: 20261223000001_converge_production_schema.sql
-- Description: Bring production in line with the migration files and the models. Production never received
-- 20261103000001 (order_tranches RLS, policies, indexes), 20261104000001 (carts policy consolidation) or
-- 20261111000001 (prompt_version_tag, due_date); scripts/check_schema_drift.py found them. The missing
-- audit_trail.prompt_version_tag made every audit insert fail from 2026-11-11 on.
-- DDL only and idempotent: the older files also carry data UPDATE/DELETE statements that must not be replayed.

-- 1. Columns the models write (20261111000001, plus episodic_memories which no migration ever added)
ALTER TABLE public.audit_trail          ADD COLUMN IF NOT EXISTS prompt_version_tag VARCHAR(64);
ALTER TABLE public.dpo_preference_pairs ADD COLUMN IF NOT EXISTS prompt_version_tag VARCHAR(64);
ALTER TABLE public.episodic_memories    ADD COLUMN IF NOT EXISTS prompt_version_tag VARCHAR(64);
ALTER TABLE public.order_tranches       ADD COLUMN IF NOT EXISTS due_date TIMESTAMPTZ;

-- 2. order_tranches lockdown (20261103000001). It had RLS off and full anon/authenticated grants, so the
-- public anon key could read and write it through the REST API. The backend role bypasses RLS.
CREATE INDEX IF NOT EXISTS idx_order_tranches_order_id ON public.order_tranches (order_id);
CREATE INDEX IF NOT EXISTS idx_order_tranches_status ON public.order_tranches (status);
ALTER TABLE public.order_tranches ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS order_tranches_service_role_all ON public.order_tranches;
CREATE POLICY order_tranches_service_role_all ON public.order_tranches
    FOR ALL TO service_role USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS order_tranches_select_policy ON public.order_tranches;
CREATE POLICY order_tranches_select_policy ON public.order_tranches
    FOR SELECT TO authenticated
    USING (EXISTS (SELECT 1 FROM public.orders o WHERE o.order_id = order_tranches.order_id AND o.user_id = auth.uid()::text));

DROP POLICY IF EXISTS order_tranches_insert_policy ON public.order_tranches;
CREATE POLICY order_tranches_insert_policy ON public.order_tranches
    FOR INSERT TO authenticated
    WITH CHECK (EXISTS (SELECT 1 FROM public.orders o WHERE o.order_id = order_tranches.order_id AND o.user_id = auth.uid()::text));

DROP POLICY IF EXISTS order_tranches_update_policy ON public.order_tranches;
CREATE POLICY order_tranches_update_policy ON public.order_tranches
    FOR UPDATE TO authenticated
    USING (EXISTS (SELECT 1 FROM public.orders o WHERE o.order_id = order_tranches.order_id AND o.user_id = auth.uid()::text))
    WITH CHECK (EXISTS (SELECT 1 FROM public.orders o WHERE o.order_id = order_tranches.order_id AND o.user_id = auth.uid()::text));

-- TRUNCATE is not governed by RLS; no client role needs it on a payment ledger.
REVOKE TRUNCATE ON public.order_tranches FROM anon, authenticated;

-- 3. carts policy consolidation (20261104000001). Same owner-only rule as the policy it replaces.
DROP POLICY IF EXISTS "Users can read and write own carts" ON public.carts;
DROP POLICY IF EXISTS "carts_service_role_all" ON public.carts;
CREATE POLICY "carts_service_role_all" ON public.carts
    FOR ALL USING (auth.role() = 'service_role') WITH CHECK (auth.role() = 'service_role');
DROP POLICY IF EXISTS "carts_authenticated_access" ON public.carts;
CREATE POLICY "carts_authenticated_access" ON public.carts
    FOR ALL USING (auth.uid()::text = user_id) WITH CHECK (auth.uid()::text = user_id);

-- 4. Tables created outside the migrations (retrieval/knowledge_graph.py at runtime, the migration runner's
-- tracking table) had RLS off with default anon grants: the anon key could rewrite the product graph or mark
-- migrations applied. Only the backend role, which bypasses RLS, uses them, so no policies are added.
ALTER TABLE IF EXISTS public.knowledge_graph_nodes ENABLE ROW LEVEL SECURITY;
ALTER TABLE IF EXISTS public.knowledge_graph_edges ENABLE ROW LEVEL SECURITY;
ALTER TABLE IF EXISTS public.schema_migrations ENABLE ROW LEVEL SECURITY;
