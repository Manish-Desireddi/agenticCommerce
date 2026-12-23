"""The drift checker reads the real migration files; these pin what it derives from them, with no database."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_schema_drift as drift  # noqa: E402

FILES = sorted(drift.MIGRATIONS_DIR.glob("*.sql"))
EXPECTED = drift.parse_migrations(FILES)


def _present(key):
    return EXPECTED.state.get(key, (None, None))[0]


def test_order_tranches_lockdown_is_expected():
    assert _present(("rls", "order_tranches")) is True
    for policy in ("order_tranches_service_role_all", "order_tranches_select_policy",
                   "order_tranches_insert_policy", "order_tranches_update_policy"):
        assert _present(("policy", "order_tranches", policy)) is True
    assert _present(("column", "order_tranches", "due_date")) is True


def test_a_later_drop_wins_over_an_earlier_create():
    # 20261104000001 drops the original carts policy and recreates the consolidated pair.
    assert _present(("policy", "carts", "Users can read and write own carts")) is False
    assert _present(("policy", "carts", "carts_authenticated_access")) is True
    # The signup trigger that inserted starter orders is created early and dropped later.
    assert _present(("trigger", "auth", "users", "on_auth_user_created")) is False


def test_create_table_columns_are_read_but_constraints_are_not():
    assert _present(("column", "webhook_events", "gateway_payment_id")) is True
    assert ("column", "order_tranches", "constraint") not in EXPECTED.state


def test_row_changing_files_are_flagged_for_the_runner():
    flagged = set(EXPECTED.data_statements)
    assert "20261112000001_purge_demo_orders.sql" in flagged
    assert "20261113000002_seed_costs_and_purge_orphaned_orders.sql" in flagged
    assert "20261223000001_converge_production_schema.sql" not in flagged
    assert "20261222000001_webhook_events_and_gateway_order_id.sql" not in flagged


def test_diff_reports_missing_and_stale_objects_against_their_file():
    have = {("table", "order_tranches"), ("policy", "carts", "Users can read and write own carts")}
    report = drift.diff(EXPECTED, have)
    converge = report["20261223000001_converge_production_schema.sql"]
    assert "rls:order_tranches" in converge["missing"]
    assert "policy:carts:Users can read and write own carts" in converge["still_present"]


def test_models_and_migrations_agree_on_every_model_column():
    # A model column no migration creates is a column production will not have: that broke audit writes.
    declared = {k for k, (present, _) in EXPECTED.state.items() if present}
    sys.path.insert(0, str(ROOT))
    from database.models import Base
    missing = [
        f"{t.name}.{c.name}" for t in Base.metadata.sorted_tables
        for c in t.columns
        if ("table", t.name) in declared and ("column", t.name, c.name) not in declared
    ]
    assert missing == [], missing


def test_every_public_table_the_app_creates_has_rls_expected():
    for table in ("order_tranches", "webhook_events", "knowledge_graph_nodes", "knowledge_graph_edges", "schema_migrations"):
        assert _present(("rls", table)) is True, table
