"""
scripts/apply_supabase_migrations.py

Sequentially applies all Supabase PostgreSQL migrations in sorted version order
using the configured DATABASE_URL with idempotent tracking and execution.
"""

import os
import sys
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv()

def apply_migrations():
    db_url = os.environ.get("DATABASE_URL") or os.environ.get("SUPABASE_DATABASE_URL")
    if not db_url:
        print("[MIGRATION ERROR] DATABASE_URL is not set.")
        sys.exit(1)

    # Normalize driver to sync postgresql+psycopg2
    if "postgresql+asyncpg://" in db_url:
        db_url = db_url.replace("postgresql+asyncpg://", "postgresql+psycopg2://")
    elif "postgres://" in db_url:
        db_url = db_url.replace("postgres://", "postgresql+psycopg2://")
    elif "postgresql+psycopg://" in db_url:
        db_url = db_url.replace("postgresql+psycopg://", "postgresql+psycopg2://")
    elif db_url.startswith("postgresql://"):
        db_url = db_url.replace("postgresql://", "postgresql+psycopg2://")

    migrations_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "supabase", "migrations"))
    if not os.path.isdir(migrations_dir):
        print(f"[MIGRATION ERROR] Migrations directory not found: {migrations_dir}")
        sys.exit(1)

    migration_files = sorted([f for f in os.listdir(migrations_dir) if f.endswith(".sql")])
    if not migration_files:
        print("[MIGRATION NOTICE] No migration SQL files found.")
        return

    print(f"[MIGRATION] Discovered {len(migration_files)} migration files in {migrations_dir}")
    print("[MIGRATION] Connecting to PostgreSQL database...")
    try:
        engine = create_engine(db_url, connect_args={"connect_timeout": 15})
        with engine.connect() as conn:
            # Create schema migrations tracking table if not exists
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS public._schema_migrations (
                    version VARCHAR(255) PRIMARY KEY,
                    applied_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
                );
            """))
            conn.commit()

            # Query already applied migrations
            res = conn.execute(text("SELECT version FROM public._schema_migrations;"))
            applied_versions = {row[0] for row in res.fetchall()}

            for filename in migration_files:
                if filename in applied_versions:
                    print(f"[MIGRATION SKIP] {filename} (already tracked in _schema_migrations)")
                    continue

                filepath = os.path.join(migrations_dir, filename)
                print(f"[MIGRATION APPLYING] {filename}...")
                with open(filepath, "r", encoding="utf-8") as f:
                    sql_content = f.read()

                try:
                    conn.execute(text(sql_content))
                    conn.execute(text("INSERT INTO public._schema_migrations (version) VALUES (:v);"), {"v": filename})
                    conn.commit()
                    print(f"[MIGRATION SUCCESS] {filename} applied.")
                except Exception as ex:
                    conn.rollback()
                    print(f"[MIGRATION FAILURE] Error in {filename}: {ex}")
                    raise ex

        print("[MIGRATION] All database migrations applied successfully.")
    except Exception as e:
        print(f"[MIGRATION FATAL] Migration pipeline failed: {e}")
        sys.exit(1)

if __name__ == "__main__":
    apply_migrations()
