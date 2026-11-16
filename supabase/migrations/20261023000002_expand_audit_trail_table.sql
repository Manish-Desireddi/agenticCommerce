-- ====================================================================
-- Supabase Migration: 20261023000002_expand_audit_trail_table.sql
-- Unifies audit_trail to support both post-purchase claim evaluations
-- and pre-purchase checkout gating decisions.
-- ====================================================================

ALTER TABLE audit_trail ADD COLUMN IF NOT EXISTS action VARCHAR;
ALTER TABLE audit_trail ADD COLUMN IF NOT EXISTS gate_decision VARCHAR;
ALTER TABLE audit_trail ADD COLUMN IF NOT EXISTS policy_checks JSONB DEFAULT '{}'::jsonb;
ALTER TABLE audit_trail ADD COLUMN IF NOT EXISTS amount_inr FLOAT;

CREATE INDEX IF NOT EXISTS idx_audit_trail_customer_email ON audit_trail(customer_email);
CREATE INDEX IF NOT EXISTS idx_audit_trail_gate_decision ON audit_trail(gate_decision);
