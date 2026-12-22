-- Migration: 20261222000001_webhook_events_and_gateway_order_id.sql
-- Description: Exactly-once Razorpay webhook processing, and the gateway order id on orders so a
-- payment.captured / payment.failed event can be matched to the local order it paid for.

ALTER TABLE public.orders ADD COLUMN IF NOT EXISTS razorpay_order_id VARCHAR;
CREATE INDEX IF NOT EXISTS ix_orders_razorpay_order_id ON public.orders (razorpay_order_id);

CREATE TABLE IF NOT EXISTS public.webhook_events (
    event_id            VARCHAR(128) PRIMARY KEY,
    event_type          VARCHAR(64)  NOT NULL,
    gateway_order_id    VARCHAR(64),
    gateway_payment_id  VARCHAR(64),
    order_id            VARCHAR,
    outcome             VARCHAR(32)  NOT NULL,
    received_at         TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_webhook_events_gateway_order_id ON public.webhook_events (gateway_order_id);
CREATE INDEX IF NOT EXISTS ix_webhook_events_gateway_payment_id ON public.webhook_events (gateway_payment_id);
CREATE INDEX IF NOT EXISTS ix_webhook_events_order_id ON public.webhook_events (order_id);
-- Partial index: reconciliation only ever scans the unmatched captures.
CREATE INDEX IF NOT EXISTS ix_webhook_events_unmatched ON public.webhook_events (received_at) WHERE outcome = 'UNMATCHED';

-- Written only by the backend service role; no client may read or forge gateway events.
ALTER TABLE public.webhook_events ENABLE ROW LEVEL SECURITY;
