-- ====================================================================
-- Supabase Migration: 20261016000001_enable_pgvector.sql
-- Enables pgvector extension, provisions core relational commerce models,
-- and creates high-performance HNSW vector indices for 384-dim embeddings.
-- ====================================================================

-- 1. Enable pgvector extension
CREATE EXTENSION IF NOT EXISTS vector;

-- 2. Core Relational Models

-- Orders Table
CREATE TABLE IF NOT EXISTS orders (
    order_id VARCHAR PRIMARY KEY,
    customer_email VARCHAR,
    product_id VARCHAR,
    amount_inr FLOAT,
    quantity INTEGER,
    order_date TIMESTAMPTZ,
    delivery_status VARCHAR
);

CREATE INDEX IF NOT EXISTS idx_orders_customer_email ON orders(customer_email);

-- Audit Trail Table
CREATE TABLE IF NOT EXISTS audit_trail (
    audit_id VARCHAR PRIMARY KEY,
    order_id VARCHAR,
    timestamp VARCHAR,
    product_id VARCHAR,
    customer_email VARCHAR,
    claim_type VARCHAR,
    claim_reason VARCHAR,
    days_since_delivery INTEGER,
    matched_policy_id VARCHAR,
    policy_title VARCHAR,
    decision VARCHAR,
    action_executed VARCHAR,
    financial_amount_inr FLOAT,
    agentic_commerce_reference_id VARCHAR,
    reasoning_summary VARCHAR
);

CREATE INDEX IF NOT EXISTS idx_audit_trail_order_id ON audit_trail(order_id);

-- 3. Vector Embeddings & Semantic Search Tables

-- Knowledge Base Embeddings Table (Dimension: 384 for all-MiniLM-L6-v2)
CREATE TABLE IF NOT EXISTS knowledge_embeddings (
    id VARCHAR PRIMARY KEY,
    content TEXT NOT NULL,
    metadata JSONB DEFAULT '{}'::jsonb,
    embedding VECTOR(384),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- HNSW Vector Index for Knowledge Base with Cosine Distance
CREATE INDEX IF NOT EXISTS idx_knowledge_embeddings_hnsw
ON knowledge_embeddings
USING hnsw (embedding vector_cosine_ops)
WITH (m = 16, ef_construction = 64);

-- Policy Vector Embeddings Table
CREATE TABLE IF NOT EXISTS policy_embeddings (
    id VARCHAR PRIMARY KEY,
    policy_id VARCHAR NOT NULL,
    title VARCHAR NOT NULL,
    rule_text TEXT NOT NULL,
    metadata JSONB DEFAULT '{}'::jsonb,
    embedding VECTOR(384),
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- HNSW Vector Index for Policy Embeddings with Cosine Distance
CREATE INDEX IF NOT EXISTS idx_policy_embeddings_hnsw
ON policy_embeddings
USING hnsw (embedding vector_cosine_ops)
WITH (m = 16, ef_construction = 64);
