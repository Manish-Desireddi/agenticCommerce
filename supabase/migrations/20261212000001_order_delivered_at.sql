-- Migration: 20261212000001_order_delivered_at.sql
-- Description: Delivery timestamp separate from order_date, so return/claim windows count from delivery.
ALTER TABLE public.orders ADD COLUMN IF NOT EXISTS delivered_at TIMESTAMPTZ;

-- Orders already marked delivered keep their historical clock: delivery is taken as the order date.
UPDATE public.orders SET delivered_at = order_date WHERE delivery_status = 'DELIVERED' AND delivered_at IS NULL;
