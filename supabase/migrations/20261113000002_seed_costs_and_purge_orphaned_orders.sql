-- Migration: 20261113000002_seed_costs_and_purge_orphaned_orders.sql
-- Description: Backfill product_costs for all non-perishable catalog SKUs (72% of MRP)
-- and purge legacy orphaned orders referencing non-existent products.

-- 1. Idempotently backfill costs for non-perishable SKUs
INSERT INTO public.product_costs (product_id, cost_inr, unit_cost_inr, source, updated_by, updated_at)
SELECT id, ROUND((price_inr * 0.72)::numeric, 2), ROUND((price_inr * 0.72)::numeric, 2), 'catalog_seed', 'system', NOW()
FROM public.products
WHERE category NOT IN ('Dairy', 'Bakery')
ON CONFLICT (product_id) DO NOTHING;

-- 2. Clean up foreign keys and orphaned orders not present in public.products
DELETE FROM public.order_tranches WHERE order_id IN (
    SELECT order_id FROM public.orders WHERE product_id NOT IN (SELECT id FROM public.products)
);

DELETE FROM public.audit_trail WHERE order_id IN (
    SELECT order_id FROM public.orders WHERE product_id NOT IN (SELECT id FROM public.products)
);

DELETE FROM public.orders WHERE product_id NOT IN (SELECT id FROM public.products);
