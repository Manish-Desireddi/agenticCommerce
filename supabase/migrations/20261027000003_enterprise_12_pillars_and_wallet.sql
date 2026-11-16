-- Migration: 20261027000003_enterprise_12_pillars_and_wallet.sql
-- Description: Provision Store Credit Wallet ledger, Agent Checkpoints, 3-Tier Episodic/Semantic Memory, DPO Flywheel Pairs, and Shadow Comparisons.

-- 1. Add store_credit_balance_inr to user_settings if not present
DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns 
        WHERE table_name = 'user_settings' AND column_name = 'store_credit_balance_inr'
    ) THEN
        ALTER TABLE public.user_settings ADD COLUMN store_credit_balance_inr FLOAT NOT NULL DEFAULT 0.0;
    END IF;
END $$;

-- 2. Store Credit Ledger
CREATE TABLE IF NOT EXISTS public.store_credit_ledger (
    id VARCHAR(64) PRIMARY KEY,
    user_id VARCHAR(128) NOT NULL,
    amount_inr FLOAT NOT NULL,
    transaction_type VARCHAR(32) NOT NULL, -- 'CREDIT', 'DEBIT'
    reference_id VARCHAR(128),
    notes VARCHAR(512),
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_store_credit_ledger_user ON public.store_credit_ledger (user_id);
CREATE INDEX IF NOT EXISTS idx_store_credit_ledger_created ON public.store_credit_ledger (created_at);

-- 3. Agent Checkpoints (Pillar 2: Checkpointed ReAct State Machine)
CREATE TABLE IF NOT EXISTS public.agent_checkpoints (
    checkpoint_id VARCHAR(64) PRIMARY KEY,
    task_id VARCHAR(64) NOT NULL,
    user_id VARCHAR(128) NOT NULL,
    step INTEGER NOT NULL,
    state_json TEXT DEFAULT '{}',
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_agent_checkpoints_task ON public.agent_checkpoints (task_id);
CREATE INDEX IF NOT EXISTS idx_agent_checkpoints_user ON public.agent_checkpoints (user_id);

-- 4. Episodic Memories (Pillar 6: 3-Tier Memory Engine)
CREATE TABLE IF NOT EXISTS public.episodic_memories (
    id VARCHAR(64) PRIMARY KEY,
    user_id VARCHAR(128) NOT NULL,
    session_id VARCHAR(64),
    interaction_type VARCHAR(64) NOT NULL,
    content TEXT NOT NULL,
    metadata_json TEXT DEFAULT '{}',
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_episodic_memories_user ON public.episodic_memories (user_id);
CREATE INDEX IF NOT EXISTS idx_episodic_memories_session ON public.episodic_memories (session_id);

-- 5. Semantic Memories (Pillar 6: 3-Tier Memory Engine)
CREATE TABLE IF NOT EXISTS public.semantic_memories (
    id VARCHAR(64) PRIMARY KEY,
    concept VARCHAR(255) NOT NULL,
    user_id VARCHAR(128) NOT NULL,
    fact TEXT NOT NULL,
    confidence FLOAT DEFAULT 1.0,
    embedding vector(384),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_semantic_memories_user ON public.semantic_memories (user_id);
CREATE INDEX IF NOT EXISTS idx_semantic_memories_concept ON public.semantic_memories (concept);

-- 6. DPO Preference Pairs (Pillar 8: DPO Flywheel)
CREATE TABLE IF NOT EXISTS public.dpo_preference_pairs (
    id VARCHAR(64) PRIMARY KEY,
    task_type VARCHAR(64) NOT NULL,
    prompt TEXT NOT NULL,
    chosen_response TEXT NOT NULL,
    rejected_response TEXT NOT NULL,
    user_feedback VARCHAR(64),
    metadata_json TEXT DEFAULT '{}',
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_dpo_pairs_task_type ON public.dpo_preference_pairs (task_type);

-- 7. Shadow Comparisons (Pillar 10: Shadow Router)
CREATE TABLE IF NOT EXISTS public.shadow_comparisons (
    id VARCHAR(64) PRIMARY KEY,
    request_id VARCHAR(64) NOT NULL,
    primary_model VARCHAR(64) NOT NULL,
    shadow_model VARCHAR(64) NOT NULL,
    prompt TEXT NOT NULL,
    primary_output TEXT NOT NULL,
    shadow_output TEXT NOT NULL,
    primary_latency_ms FLOAT NOT NULL,
    shadow_latency_ms FLOAT NOT NULL,
    similarity_score FLOAT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_shadow_comparisons_request ON public.shadow_comparisons (request_id);

-- 8. Row Level Security (RLS) Lockdown
ALTER TABLE public.store_credit_ledger ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.agent_checkpoints ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.episodic_memories ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.semantic_memories ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.dpo_preference_pairs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.shadow_comparisons ENABLE ROW LEVEL SECURITY;

DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies WHERE tablename = 'store_credit_ledger' AND policyname = 'store_credit_user_isolation'
    ) THEN
        CREATE POLICY store_credit_user_isolation ON public.store_credit_ledger
            FOR ALL
            USING (auth.uid()::text = user_id OR auth.role() = 'service_role');
    END IF;
END $$;

DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies WHERE tablename = 'agent_checkpoints' AND policyname = 'checkpoints_user_isolation'
    ) THEN
        CREATE POLICY checkpoints_user_isolation ON public.agent_checkpoints
            FOR ALL
            USING (auth.uid()::text = user_id OR auth.role() = 'service_role');
    END IF;
END $$;

DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies WHERE tablename = 'episodic_memories' AND policyname = 'episodic_user_isolation'
    ) THEN
        CREATE POLICY episodic_user_isolation ON public.episodic_memories
            FOR ALL
            USING (auth.uid()::text = user_id OR auth.role() = 'service_role');
    END IF;
END $$;

DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies WHERE tablename = 'semantic_memories' AND policyname = 'semantic_user_isolation'
    ) THEN
        CREATE POLICY semantic_user_isolation ON public.semantic_memories
            FOR ALL
            USING (auth.uid()::text = user_id OR auth.role() = 'service_role');
    END IF;
END $$;

DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies WHERE tablename = 'dpo_preference_pairs' AND policyname = 'dpo_pairs_admin_isolation'
    ) THEN
        CREATE POLICY dpo_pairs_admin_isolation ON public.dpo_preference_pairs
            FOR ALL
            USING (auth.role() = 'service_role' OR auth.role() = 'authenticated');
    END IF;
END $$;

DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies WHERE tablename = 'shadow_comparisons' AND policyname = 'shadow_comp_admin_isolation'
    ) THEN
        CREATE POLICY shadow_comp_admin_isolation ON public.shadow_comparisons
            FOR ALL
            USING (auth.role() = 'service_role' OR auth.role() = 'authenticated');
    END IF;
END $$;
