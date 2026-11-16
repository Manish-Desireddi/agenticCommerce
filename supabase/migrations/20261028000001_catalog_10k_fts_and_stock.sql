-- ============================================================================
-- Migration: 20261028000001_catalog_10k_fts_and_stock.sql
-- Description: Add stock_quantity, tsvector FTS generated column with GIN index,
--              and pg_trgm trigram index on public.products.
-- ============================================================================

-- 1. Enable pg_trgm extension for fuzzy trigram text similarity
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- 2. Add stock_quantity column to products if not exists
ALTER TABLE public.products 
ADD COLUMN IF NOT EXISTS stock_quantity INTEGER NOT NULL DEFAULT 15;

-- 3. Add generated search_vector column for Full-Text Search
DO $$ 
BEGIN
    IF NOT EXISTS (
        SELECT 1 
        FROM information_schema.columns 
        WHERE table_name='products' AND column_name='search_vector'
    ) THEN
        ALTER TABLE public.products 
        ADD COLUMN search_vector TSVECTOR GENERATED ALWAYS AS (
            setweight(to_tsvector('english', coalesce(title, '')), 'A') ||
            setweight(to_tsvector('english', coalesce(category, '')), 'B') ||
            setweight(to_tsvector('english', coalesce(description, '')), 'C')
        ) STORED;
    END IF;
END $$;

-- 4. Create GIN index on search_vector for fast full-text search
CREATE INDEX IF NOT EXISTS idx_products_search_gin 
ON public.products USING gin(search_vector);

-- 5. Create GIN trigram index on title for fuzzy substring matching and typo tolerance
CREATE INDEX IF NOT EXISTS idx_products_title_trgm 
ON public.products USING gin(title gin_trgm_ops);

-- 6. Create composite index for filtering in-stock catalog queries
CREATE INDEX IF NOT EXISTS idx_products_cat_stock 
ON public.products (category, in_stock, stock_quantity);
