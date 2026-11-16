-- Migration: 20261029000002_purge_signup_trigger_and_lock_rls.sql
-- Description: Drop signup-poisoning trigger and restrict DPO/Shadow comparisons strictly to service_role

-- 1. Purge Signup Poisoning Trigger & Function
DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
DROP FUNCTION IF EXISTS public.handle_new_auth_user();

-- 2. Lock Down DPO Preference Pairs RLS Policy strictly to service_role
ALTER TABLE IF EXISTS public.dpo_preference_pairs ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS dpo_pairs_admin_isolation ON public.dpo_preference_pairs;
DROP POLICY IF EXISTS dpo_pairs_service_role_only ON public.dpo_preference_pairs;

CREATE POLICY dpo_pairs_service_role_only ON public.dpo_preference_pairs
    FOR ALL
    USING (auth.role() = 'service_role')
    WITH CHECK (auth.role() = 'service_role');

-- 3. Lock Down Shadow Comparisons RLS Policy strictly to service_role
ALTER TABLE IF EXISTS public.shadow_comparisons ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS shadow_comp_admin_isolation ON public.shadow_comparisons;
DROP POLICY IF EXISTS shadow_comp_service_role_only ON public.shadow_comparisons;

CREATE POLICY shadow_comp_service_role_only ON public.shadow_comparisons
    FOR ALL
    USING (auth.role() = 'service_role')
    WITH CHECK (auth.role() = 'service_role');
