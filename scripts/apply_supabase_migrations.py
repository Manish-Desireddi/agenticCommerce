"""Apply pending supabase/migrations/*.sql files to the database in DATABASE_URL, one transaction per file.

Dry-run by default: lists what is pending. Tracking lives in public.schema_migrations(filename, applied_at),
the table the first runner created in production.

  python scripts/apply_supabase_migrations.py                    # list pending files
  python scripts/apply_supabase_migrations.py --apply            # apply pending DDL-only files
  python scripts/apply_supabase_migrations.py --apply --allow-data 20261112000001_purge_demo_orders.sql
  python scripts/apply_supabase_migrations.py --baseline         # record files whose objects already exist
  python scripts/apply_supabase_migrations.py --apply --only 20261223000001_converge_production_schema.sql

A pending file that updates, deletes or inserts rows is refused unless named in --allow-data: several older
files purge or rewrite orders and must never run again by accident. --baseline records a file as applied only when
scripts/check_schema_drift.py finds every object it declares in the database.

Exit codes: 0 done (or nothing pending); 1 a file was refused or failed; 2 DATABASE_URL missing; 3 drift blocks baseline.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from sqlalchemy import text  # noqa: E402

import check_schema_drift as drift  # noqa: E402

TRACKING_DDL = """
CREATE TABLE IF NOT EXISTS public.schema_migrations (
    filename VARCHAR(255) PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE public.schema_migrations ENABLE ROW LEVEL SECURITY;
"""


def _applied(conn) -> set:
    conn.execute(text(TRACKING_DDL))
    return {r[0] for r in conn.execute(text("SELECT filename FROM public.schema_migrations"))}


def _record(conn, filename: str) -> None:
    conn.execute(text("INSERT INTO public.schema_migrations (filename) VALUES (:f) ON CONFLICT (filename) DO NOTHING"), {"f": filename})


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="apply pending files")
    mode.add_argument("--baseline", action="store_true", help="record already-present files as applied")
    ap.add_argument("--allow-data", nargs="*", default=[], metavar="FILE", help="pending files allowed to change rows")
    ap.add_argument("--only", nargs="*", default=[], metavar="FILE", help="restrict to these pending files")
    args = ap.parse_args()

    files = sorted(drift.MIGRATIONS_DIR.glob("*.sql"))
    expected = drift.parse_migrations(files)
    try:
        engine = drift._engine()
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 2

    with engine.connect() as conn:
        with conn.begin():
            applied = _applied(conn)
        pending = [f for f in files if f.name not in applied and (not args.only or f.name in args.only)]
        unknown = set(args.only) - {f.name for f in files}
        if unknown:
            print(f"Not in supabase/migrations: {', '.join(sorted(unknown))}", file=sys.stderr)
            return 1
        if not pending:
            print("No pending migrations.")
            return 0

        if args.baseline:
            with conn.begin():
                report = drift.diff(expected, drift.read_catalog(conn))
            blocked = [f.name for f in pending if report.get(f.name, {}).get("missing") or report.get(f.name, {}).get("still_present")]
            with conn.begin():
                for f in pending:
                    if f.name not in blocked:
                        _record(conn, f.name)
            for f in pending:
                print(f"{'blocked ' if f.name in blocked else 'recorded'} {f.name}")
            return 3 if blocked else 0

        for f in pending:
            data = expected.data_statements.get(f.name, [])
            if not args.apply:
                note = f"  (changes rows: {'; '.join(data)})" if data else ""
                print(f"pending  {f.name}{note}")
                continue
            if data and f.name not in args.allow_data:
                print(f"refused  {f.name}: changes rows ({'; '.join(data)}); pass --allow-data {f.name} to run it", file=sys.stderr)
                return 1
            try:
                with conn.begin():
                    conn.execute(text("SET LOCAL lock_timeout = '5s'"))
                    conn.execute(text(f.read_text(encoding="utf-8")))
                    _record(conn, f.name)
            except Exception as exc:
                print(f"failed   {f.name}: {type(exc).__name__}: {exc}", file=sys.stderr)
                return 1
            print(f"applied  {f.name}")
        if not args.apply:
            print("Dry run; re-run with --apply to apply, or --baseline to record files already present.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
