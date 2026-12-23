"""Compare the schema the migration files declare with what the database actually has. Read-only.

Replays the DDL in supabase/migrations/ symbolically, in file order (create then drop leaves the object absent),
to get the final set of tables, columns, indexes, RLS flags, policies, functions, triggers and extensions the
files expect. Then reads the live catalog and reports, per migration file, which of its objects are missing or
which objects it dropped are still present. Data statements (UPDATE/DELETE/INSERT) cannot be checked from the
catalog and are listed so nobody re-runs them blindly.

Usage:
  python scripts/check_schema_drift.py            # report
  python scripts/check_schema_drift.py --json     # machine-readable

It also lists tables and columns the SQLAlchemy models use that the database lacks.

Exit codes: 0 no drift; 1 drift found; 3 cannot connect or read the catalog.
"""
import argparse
import json
import os
import re
import sys
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS_DIR = ROOT / "supabase" / "migrations"

Key = Tuple[str, ...]  # (kind, *identity)

_IDENT = r'(?:"[^"]+"|[\w$]+)'
_QNAME = rf'(?:{_IDENT}\.)?{_IDENT}'
_NOT_COLUMNS = {"constraint", "primary", "unique", "foreign", "check", "exclude", "like"}


def _name(raw: str) -> str:
    """Unqualified, unquoted, lower-cased identifier ("public.Foo" -> foo; '"My policy"' keeps its spaces)."""
    last = re.split(r'\.(?=(?:[^"]*"[^"]*")*[^"]*$)', raw.strip())[-1]
    return last[1:-1] if last.startswith('"') else last.lower()


def _schema(raw: str) -> str:
    parts = re.split(r'\.(?=(?:[^"]*"[^"]*")*[^"]*$)', raw.strip())
    return parts[0].strip('"').lower() if len(parts) > 1 else "public"


def _strip_comments(sql: str) -> str:
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.S)
    return re.sub(r"--[^\n]*", " ", sql)


def _split_top_level(body: str) -> List[str]:
    parts, depth, cur = [], 0, []
    for ch in body:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    return parts


def _table_body(sql: str, start: int) -> str:
    """Text between the parenthesis that opens at/after start and its matching close."""
    i = sql.index("(", start)
    depth = 0
    for j in range(i, len(sql)):
        if sql[j] == "(":
            depth += 1
        elif sql[j] == ")":
            depth -= 1
            if depth == 0:
                return sql[i + 1:j]
    return sql[i + 1:]


@dataclass
class Expected:
    """Final declared state: key -> (present?, file that last touched it)."""
    state: "OrderedDict[Key, Tuple[bool, str]]" = field(default_factory=OrderedDict)
    data_statements: Dict[str, List[str]] = field(default_factory=dict)

    def put(self, key: Key, present: bool, source: str) -> None:
        self.state.pop(key, None)
        self.state[key] = (present, source)


_PATTERNS = [
    ("create_table", re.compile(rf"\bCREATE\s+(?:UNLOGGED\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?({_QNAME})\s*\(", re.I)),
    ("drop_table", re.compile(rf"\bDROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?({_QNAME})", re.I)),
    ("alter_table", re.compile(rf"\bALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?({_QNAME})\s+(.*?);", re.I | re.S)),
    ("create_index", re.compile(rf"\bCREATE\s+(?:UNIQUE\s+)?INDEX\s+(?:CONCURRENTLY\s+)?(?:IF\s+NOT\s+EXISTS\s+)?({_IDENT})\s+ON\s+(?:ONLY\s+)?({_QNAME})", re.I)),
    ("drop_index", re.compile(rf"\bDROP\s+INDEX\s+(?:CONCURRENTLY\s+)?(?:IF\s+EXISTS\s+)?({_QNAME})", re.I)),
    ("create_policy", re.compile(rf"\bCREATE\s+POLICY\s+({_IDENT})\s+ON\s+({_QNAME})", re.I)),
    ("drop_policy", re.compile(rf"\bDROP\s+POLICY\s+(?:IF\s+EXISTS\s+)?({_IDENT})\s+ON\s+({_QNAME})", re.I)),
    ("create_function", re.compile(rf"\bCREATE\s+(?:OR\s+REPLACE\s+)?FUNCTION\s+({_QNAME})\s*\(", re.I)),
    ("drop_function", re.compile(rf"\bDROP\s+FUNCTION\s+(?:IF\s+EXISTS\s+)?({_QNAME})", re.I)),
    ("create_trigger", re.compile(rf"\bCREATE\s+(?:OR\s+REPLACE\s+)?(?:CONSTRAINT\s+)?TRIGGER\s+({_IDENT})\s+.*?\bON\s+({_QNAME})", re.I | re.S)),
    ("drop_trigger", re.compile(rf"\bDROP\s+TRIGGER\s+(?:IF\s+EXISTS\s+)?({_IDENT})\s+ON\s+({_QNAME})", re.I)),
    ("create_extension", re.compile(rf"\bCREATE\s+EXTENSION\s+(?:IF\s+NOT\s+EXISTS\s+)?({_IDENT})", re.I)),
    ("data", re.compile(r"\b(UPDATE\s+[\w.\"]+(?:\s+\w+)?\s+SET|DELETE\s+FROM\s+[\w.\"]+|INSERT\s+INTO\s+[\w.\"]+)", re.I)),
]


def parse_migrations(files: List[Path]) -> Expected:
    exp = Expected()
    for path in files:
        src = path.name
        sql = _strip_comments(path.read_text(encoding="utf-8"))
        events = []
        for kind, pat in _PATTERNS:
            for m in pat.finditer(sql):
                events.append((m.start(), kind, m))
        for _, kind, m in sorted(events, key=lambda e: e[0]):
            if kind == "create_table":
                t = _name(m.group(1))
                exp.put(("table", t), True, src)
                for part in _split_top_level(_table_body(sql, m.end() - 1)):
                    tok = part.strip().split()
                    if tok and tok[0].lower() not in _NOT_COLUMNS:
                        exp.put(("column", t, _name(tok[0])), True, src)
            elif kind == "drop_table":
                exp.put(("table", _name(m.group(1))), False, src)
            elif kind == "alter_table":
                t, clause = _name(m.group(1)), m.group(2)
                for c in re.finditer(rf"\bADD\s+(?:COLUMN\s+)?(?:IF\s+NOT\s+EXISTS\s+)?({_IDENT})", clause, re.I):
                    if c.group(1).lower() not in _NOT_COLUMNS:
                        exp.put(("column", t, _name(c.group(1))), True, src)
                for c in re.finditer(rf"\bDROP\s+COLUMN\s+(?:IF\s+EXISTS\s+)?({_IDENT})", clause, re.I):
                    exp.put(("column", t, _name(c.group(1))), False, src)
                if re.search(r"\bENABLE\s+ROW\s+LEVEL\s+SECURITY\b", clause, re.I):
                    exp.put(("rls", t), True, src)
                if re.search(r"\bDISABLE\s+ROW\s+LEVEL\s+SECURITY\b", clause, re.I):
                    exp.put(("rls", t), False, src)
            elif kind == "create_index":
                exp.put(("index", _name(m.group(1))), True, src)
            elif kind == "drop_index":
                exp.put(("index", _name(m.group(1))), False, src)
            elif kind == "create_policy":
                exp.put(("policy", _name(m.group(2)), _name(m.group(1))), True, src)
            elif kind == "drop_policy":
                exp.put(("policy", _name(m.group(2)), _name(m.group(1))), False, src)
            elif kind == "create_function":
                exp.put(("function", _schema(m.group(1)), _name(m.group(1))), True, src)
            elif kind == "drop_function":
                exp.put(("function", _schema(m.group(1)), _name(m.group(1))), False, src)
            elif kind == "create_trigger":
                exp.put(("trigger", _schema(m.group(2)), _name(m.group(2)), _name(m.group(1))), True, src)
            elif kind == "drop_trigger":
                exp.put(("trigger", _schema(m.group(2)), _name(m.group(2)), _name(m.group(1))), False, src)
            elif kind == "create_extension":
                exp.put(("extension", _name(m.group(1))), True, src)
            elif kind == "data":
                exp.data_statements.setdefault(src, []).append(" ".join(m.group(1).split()))
    return exp


def read_catalog(conn) -> Set[Key]:
    from sqlalchemy import text
    q = lambda sql: conn.execute(text(sql)).fetchall()  # noqa: E731
    have: Set[Key] = set()
    have |= {("table", r[0]) for r in q("SELECT tablename FROM pg_tables WHERE schemaname='public'")}
    have |= {("column", r[0], r[1]) for r in q("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema='public'")}
    have |= {("index", r[0]) for r in q("SELECT indexname FROM pg_indexes WHERE schemaname='public'")}
    have |= {("rls", r[0]) for r in q("SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind='r' AND c.relrowsecurity")}
    have |= {("policy", r[0], r[1]) for r in q("SELECT tablename, policyname FROM pg_policies WHERE schemaname='public'")}
    have |= {("function", r[0], r[1]) for r in q("SELECT n.nspname, p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema')")}
    have |= {("trigger", r[0], r[1], r[2]) for r in q("SELECT n.nspname, c.relname, t.tgname FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE NOT t.tgisinternal")}
    have |= {("extension", r[0]) for r in q("SELECT extname FROM pg_extension")}
    return have


def diff(exp: Expected, have: Set[Key]) -> Dict[str, Dict[str, List[str]]]:
    """Per migration file: objects it declares that are missing, and objects it dropped that still exist."""
    report: Dict[str, Dict[str, List[str]]] = OrderedDict()
    tables_expected_absent = {k[1] for k, (present, _) in exp.state.items() if k[0] == "table" and not present}
    for key, (present, src) in exp.state.items():
        if key[0] == "column" and key[1] in tables_expected_absent:
            continue
        entry = report.setdefault(src, {"missing": [], "still_present": []})
        if present and key not in have:
            entry["missing"].append(":".join(key))
        elif not present and key in have:
            entry["still_present"].append(":".join(key))
    return report


def orm_drift(have: Set[Key]) -> List[str]:
    """Tables and columns the SQLAlchemy models write that the database lacks: each one is an insert or query that
    fails at runtime (a missing audit_trail column silently stopped every audit write)."""
    sys.path.insert(0, str(ROOT))
    from database.models import Base
    out = []
    for table in Base.metadata.sorted_tables:
        if ("table", table.name) not in have:
            out.append(f"table:{table.name}")
            continue
        out.extend(f"column:{table.name}:{col.name}" for col in table.columns if ("column", table.name, col.name) not in have)
    return out


def _engine():
    from dotenv import load_dotenv
    from sqlalchemy import create_engine
    load_dotenv(ROOT / ".env")
    url = os.environ.get("DATABASE_URL") or os.environ.get("SUPABASE_DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set")
    for a in ("postgresql+asyncpg://", "postgresql+psycopg://", "postgres://"):
        url = url.replace(a, "postgresql+psycopg2://")
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg2://", 1)
    return create_engine(url, connect_args={"connect_timeout": 15})


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    exp = parse_migrations(files)
    try:
        with _engine().connect() as conn:
            have = read_catalog(conn)
    except Exception as exc:
        print(f"Cannot read the database catalog: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 3

    report = diff(exp, have)
    drifted = {f: r for f, r in report.items() if r["missing"] or r["still_present"]}
    orm_missing = orm_drift(have)
    if args.json:
        print(json.dumps({"drift": drifted, "orm_missing": orm_missing, "data_statements": exp.data_statements,
                          "in_sync": [f.name for f in files if f.name not in drifted]}, indent=2))
        return 1 if drifted or orm_missing else 0

    for f in files:
        r = drifted.get(f.name)
        print(f"{'DRIFT ' if r else 'ok    '} {f.name}")
        for item in (r or {}).get("missing", []):
            print(f"         missing        {item}")
        for item in (r or {}).get("still_present", []):
            print(f"         still present  {item}")
        for stmt in exp.data_statements.get(f.name, []):
            print(f"         data (unchecked) {stmt}")
    print(f"\n{len(drifted)} of {len(files)} migration files have drift.")
    print(f"Model objects missing from the database: {len(orm_missing)}")
    for item in orm_missing:
        print(f"         missing        {item}")
    return 1 if drifted or orm_missing else 0


if __name__ == "__main__":
    sys.exit(main())
