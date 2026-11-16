"""
scripts/seed_catalog_10k.py

Unified entrypoint for seeding 10,000+ unique, deduplicated real-world e-commerce SKUs
with 384-dimensional vector embeddings and database-level unique title constraints.
Delegates to scripts/ingest_real_catalog_10k.py to eliminate combinatorial clones.
"""

import os
import sys
import asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from database.models import init_db
from scripts.ingest_real_catalog_10k import run_ingestion


def main():
    try:
        init_db()
    except Exception as e:
        print(f"Database init notice: {e}")

    asyncio.run(run_ingestion())


if __name__ == '__main__':
    main()
