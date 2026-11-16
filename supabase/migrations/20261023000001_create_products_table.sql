-- ====================================================================
-- Supabase Migration: 20261023000001_create_products_table.sql
-- Provisions products table with pgvector support for catalog items.
-- ====================================================================

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS products (
    id VARCHAR PRIMARY KEY,
    sku VARCHAR,
    title VARCHAR NOT NULL,
    category VARCHAR NOT NULL,
    price_inr FLOAT NOT NULL,
    description TEXT,
    in_stock BOOLEAN DEFAULT TRUE,
    embedding VECTOR(384),
    metadata JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_products_category ON products(category);
CREATE INDEX IF NOT EXISTS idx_products_in_stock ON products(in_stock);

CREATE INDEX IF NOT EXISTS idx_products_hnsw
ON products
USING hnsw (embedding vector_cosine_ops)
WITH (m = 16, ef_construction = 64);
