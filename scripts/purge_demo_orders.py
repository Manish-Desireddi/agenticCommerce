"""One-off operator script: delete legacy demo orders and orders whose SKU no longer exists.

Moved out of the app lifespan because a restart must never delete ledger and audit rows.
Dry-run by default; pass --apply to delete.
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text

from database.models import AsyncSessionLocal

DEMO_FILTER = "order_id LIKE 'ord_demo_%' OR order_id LIKE 'order_demo_%'"
ORPHAN_FILTER = "order_id IN (SELECT order_id FROM orders WHERE product_id NOT IN (SELECT id FROM products))"


async def run(apply: bool) -> int:
    if AsyncSessionLocal is None:
        print("No database session factory configured.", file=sys.stderr)
        return 1
    async with AsyncSessionLocal() as session:
        for label, flt in (("demo", DEMO_FILTER), ("orphaned", ORPHAN_FILTER)):
            count = (await session.execute(text(f"SELECT COUNT(*) FROM orders WHERE {flt}"))).scalar_one()
            print(f"{label} orders matched: {count}")
            if apply and count:
                for table in ("order_tranches", "audit_trail", "orders"):
                    await session.execute(text(f"DELETE FROM {table} WHERE {flt}"))
        if apply:
            await session.commit()
            print("Deleted.")
        else:
            await session.rollback()
            print("Dry run; re-run with --apply to delete.")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    sys.exit(asyncio.run(run(parser.parse_args().apply)))
