"""
scripts/sync_order_prices.py

Generic database utility to synchronize order prices and list prices against the live product catalog.
Ensures:
1. Every order has a valid list_price_inr computed from product unit price * quantity.
2. Un-discounted demo seed orders reflect accurate catalog prices without altering negotiated discounts or credit checkout balances.
"""

import os
import sys
from dotenv import load_dotenv
from sqlalchemy import text

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from database.models import engine

is_sqlite = engine.dialect.name == "sqlite"

with engine.connect() as conn:
    if is_sqlite:
        # SQLite dialect
        # 1. Backfill list_price_inr
        conn.execute(
            text("""
                UPDATE orders
                SET list_price_inr = round((
                    SELECT p.price_inr * COALESCE(orders.quantity, 1) 
                    FROM products p 
                    WHERE p.id = orders.product_id
                ), 2)
                WHERE (list_price_inr IS NULL OR list_price_inr <= 0)
                  AND EXISTS (SELECT 1 FROM products p WHERE p.id = orders.product_id)
            """)
        )
        conn.commit()

        # 2. Synchronize ONLY un-discounted demo seed rows
        conn.execute(
            text("""
                UPDATE orders
                SET amount_inr = round((SELECT p.price_inr * COALESCE(orders.quantity, 1) FROM products p WHERE p.id = orders.product_id), 2),
                    total_amount_inr = round((SELECT p.price_inr * COALESCE(orders.quantity, 1) FROM products p WHERE p.id = orders.product_id), 2)
                WHERE order_id LIKE 'order_demo_%'
                  AND COALESCE(discount_source, 'NONE') = 'NONE'
                  AND EXISTS (SELECT 1 FROM products p WHERE p.id = orders.product_id)
            """)
        )
        conn.commit()
        print("SQLite: Order prices synchronized successfully.")
    else:
        # PostgreSQL dialect
        # 1. Backfill list_price_inr from products.price_inr * orders.quantity for all orders
        backfilled = conn.execute(
            text("""
                UPDATE public.orders o
                SET list_price_inr = round(CAST(p.price_inr * COALESCE(o.quantity, 1) AS numeric), 2)
                FROM public.products p
                WHERE o.product_id = p.id
                  AND (o.list_price_inr IS NULL OR o.list_price_inr <= 0)
            """)
        )
        conn.commit()
        print(f"Backfilled list_price_inr for {backfilled.rowcount} orders.")

        # 2. Synchronize ONLY un-discounted initial demo seed rows (NEVER overwrite negotiated/credit orders)
        updated = conn.execute(
            text("""
                UPDATE public.orders o
                SET amount_inr = round(CAST(p.price_inr * COALESCE(o.quantity, 1) AS numeric), 2),
                    total_amount_inr = round(CAST(p.price_inr * COALESCE(o.quantity, 1) AS numeric), 2)
                FROM public.products p
                WHERE o.product_id = p.id
                  AND o.order_id LIKE 'order_demo_%'
                  AND COALESCE(o.discount_source, 'NONE') = 'NONE'
                  AND (ABS(o.amount_inr - (p.price_inr * COALESCE(o.quantity, 1))) > 0.05
                       OR o.total_amount_inr IS NULL
                       OR ABS(COALESCE(o.total_amount_inr, 0) - (p.price_inr * COALESCE(o.quantity, 1))) > 0.05)
            """)
        )
        conn.commit()
        print(f"Synchronized un-discounted demo seed orders with catalog prices: {updated.rowcount} rows updated.")
