from contextlib import closing

from finance_analytics.db import connect, migrate
from finance_analytics.db.migrate import available_migrations, current_version


def test_migrations_apply_once_and_are_idempotent(tmp_path):
    with closing(connect(tmp_path / "test.db")) as conn:
        applied = migrate(conn)
        assert applied == [name for _, name, _ in available_migrations()]
        assert current_version(conn) == len(applied)
        assert migrate(conn) == []

        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert {"source_files", "accounts"} <= tables


def test_accounts_reject_unknown_kind_and_wrapper(tmp_path):
    with closing(connect(tmp_path / "test.db")) as conn:
        migrate(conn)
        conn.execute(
            "INSERT INTO accounts (id, alias, institution, kind, currency, tax_wrapper) "
            "VALUES ('xtb-ike', 'IKE', 'xtb', 'broker', 'PLN', 'IKE')"
        )
        for kind, wrapper in (("savings", None), ("broker", "PPK")):
            try:
                conn.execute(
                    "INSERT INTO accounts (id, alias, institution, kind, currency, tax_wrapper) "
                    "VALUES ('bad', 'x', 'x', ?, 'PLN', ?)",
                    (kind, wrapper),
                )
            except Exception as exc:  # sqlite3.IntegrityError
                assert "CHECK" in str(exc)
            else:
                raise AssertionError(f"accepted kind={kind} wrapper={wrapper}")


def test_wealth_tables_are_made_anew_whatever_columns_they_had(tmp_path):
    """0019: the two tables are a projection of files, so an older shape of them is replaced, not altered."""
    with closing(connect(tmp_path / "a.db")) as conn:
        migrate(conn)
        columns = [row[1] for row in conn.execute("PRAGMA table_info(wealth_items)")]
        for column in ("soil", "grams", "yearly_loss"):
            conn.execute(f"ALTER TABLE wealth_items DROP COLUMN {column}")
        conn.execute("INSERT INTO wealth_items (id, side, name, currency, share) VALUES ('a', 'asset', 'x', 'PLN', 1)")
        conn.execute("INSERT INTO wealth_amounts (item_id, date, amount, row_no) VALUES ('a', '2024-01-01', 1, 1)")
        conn.execute("PRAGMA user_version = 18")
        conn.commit()
        migrate(conn)
        assert [row[1] for row in conn.execute("PRAGMA table_info(wealth_items)")] == columns
        assert conn.execute("SELECT COUNT(*) FROM wealth_amounts").fetchone()[0] == 0
