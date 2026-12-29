"""Independent product scope and non-destructive PostgreSQL upgrade regressions."""
import os
import unittest
from pathlib import Path
from unittest.mock import patch
from auctionhouse.config import load


class MarketScope(unittest.TestCase):
    def test_allowed_market_and_case_normalization(self):
        with patch.dict(os.environ, {"DATABASE_URL": "test", "WOW_REGION": "EU", "WOW_FACTION": "ALLIANCE", "WOW_RULESET_ID": "2", "WOW_AUCTION_HOUSE_ID": "111"}, clear=True):
            self.assertEqual(load().market, "eu:2:111")

    def test_other_markets_fail_closed(self):
        for name, value in [("WOW_REGION", "us"), ("WOW_REGION", "tw"), ("WOW_FACTION", "horde"), ("WOW_FACTION", "blackwater"), ("WOW_RULESET_ID", "1"), ("WOW_AUCTION_HOUSE_ID", "112")]:
            with self.subTest(name=name, value=value), patch.dict(os.environ, {"DATABASE_URL": "test", name: value}, clear=True):
                with self.assertRaises(ValueError):
                    load()


@unittest.skipUnless(os.getenv("RAIDWATCH_TEST_DATABASE_URL"), "Separate PostgreSQL test DB not configured")
class MigrationIntegration(unittest.TestCase):
    def test_upgrade_v019_history_idempotence_and_failed_migration(self):
        from hashlib import sha256
        from uuid import uuid4
        import psycopg
        from psycopg import sql
        from psycopg.rows import dict_row
        from auctionhouse.migrations import MIGRATIONS, migrate
        dsn = os.environ["RAIDWATCH_TEST_DATABASE_URL"]
        schema = sql.Identifier("upgrade_" + uuid4().hex)
        with psycopg.connect(dsn, row_factory=dict_row, autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
            try:
                conn.execute(sql.SQL("SET search_path TO {}").format(schema))
                with conn.transaction():
                    conn.execute((Path(__file__).parents[1] / "auctionhouse/schema.sql").read_text())
                    conn.execute("INSERT INTO snapshots(id,market,observed_at,source_at,fingerprint) VALUES(41,'eu:2:111','2026-12-01T10:00:00Z','2026-12-01T09:00:00Z','old')")
                    conn.execute("INSERT INTO prices(snapshot_id,item_id,units,listings,minimum,market,maximum,cheap_units) VALUES(41,20725,12,3,2000,3000,3500,2)")
                    conn.execute("INSERT INTO recipe_quotes(snapshot_id,item_id,recipe_signature,variants) VALUES(41,20725,'old-recipe','[]')")
                    original = conn.execute("SELECT * FROM snapshots").fetchall()
                    prices = conn.execute("SELECT * FROM prices").fetchall()
                    quotes = conn.execute("SELECT * FROM recipe_quotes").fetchall()
                with conn.transaction():
                    migrate(conn)
                with conn.transaction():
                    migrate(conn)
                self.assertEqual(conn.execute("SELECT id,market,observed_at,source_at,fingerprint FROM snapshots").fetchall(), original)
                self.assertEqual(conn.execute("SELECT * FROM prices").fetchall(), prices)
                self.assertEqual(conn.execute("SELECT * FROM recipe_quotes").fetchall(), quotes)
                self.assertEqual(conn.execute("SELECT coverage FROM snapshots").fetchone()["coverage"], "tracked_catalog")
                ledger = conn.execute("SELECT version,checksum FROM schema_migrations ORDER BY version").fetchall()
                self.assertEqual(ledger, [{"version": version, "checksum": sha256(statement.encode()).hexdigest()} for version,_,statement in MIGRATIONS])
                with patch("auctionhouse.migrations.MIGRATIONS", MIGRATIONS + ((len(MIGRATIONS)+1, "broken", "ALTER TABLE prices ADD COLUMN test_failure int; SELECT 1/0;"),)):
                    with self.assertRaises(psycopg.Error), conn.transaction():
                        migrate(conn)
                self.assertEqual(conn.execute("SELECT * FROM prices").fetchall(), prices)
                self.assertEqual(conn.execute("SELECT version,checksum FROM schema_migrations ORDER BY version").fetchall(), ledger)
                with patch("auctionhouse.migrations.MIGRATIONS", ((1, "changed", "SELECT 1"),) + MIGRATIONS[1:]):
                    with self.assertRaisesRegex(RuntimeError, "checksum mismatch"), conn.transaction():
                        migrate(conn)
                with conn.transaction():
                    conn.execute("INSERT INTO schema_migrations(version,name,checksum) VALUES(99,'future','test')")
                with self.assertRaisesRegex(RuntimeError, "newer"), conn.transaction():
                    migrate(conn)
            finally:
                conn.execute("SET search_path TO public")
                conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
