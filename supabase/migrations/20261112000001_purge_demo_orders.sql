-- Migration: Purge pre-seeded demo orders
-- Description: Removes all synthetic ord_demo_% and order_demo_% records to ensure clean empty states and authentic purchased orders only.

DO $$
BEGIN
    DELETE FROM public.order_tranches 
    WHERE order_id LIKE 'ord_demo_%' 
       OR order_id LIKE 'order_demo_%';

    DELETE FROM public.audit_trail 
    WHERE order_id LIKE 'ord_demo_%' 
       OR order_id LIKE 'order_demo_%';

    DELETE FROM public.orders 
    WHERE order_id LIKE 'ord_demo_%' 
       OR order_id LIKE 'order_demo_%';
END $$;
