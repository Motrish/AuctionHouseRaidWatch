"""CI-only actual pg_dump/pg_restore of a disposable v0.1.9 database.

Uses the GitHub Actions PostgreSQL 17 service container, never the application's
configured database. Called only by the workflow with the service ID.
"""
import os
import re
import subprocess
import tempfile
from dataclasses import replace
from pathlib import Path
from uuid import uuid4
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from auctionhouse.config import load
from auctionhouse.db import initialize
from auctionhouse.migrations import MIGRATIONS


def main():
    container = os.environ.get("AH_CI_POSTGRES_CONTAINER", "")
    expected_dsn = "postgresql://raidwatch:test-only@localhost:5432/raidwatch_test"
    if (os.getenv("GITHUB_ACTIONS") != "true" or not re.fullmatch(r"[a-f0-9]{64}", container)
            or os.getenv("RAIDWATCH_TEST_DATABASE_URL") != expected_dsn):
        raise RuntimeError("Restore probe must run only with the disposable CI PostgreSQL service")
    source = "ah_old_" + uuid4().hex
    restored = "ah_restore_" + uuid4().hex
    def dsn(database):
        return make_conninfo(expected_dsn, dbname=database)
    def docker_pg(*command, **kwargs):
        return subprocess.run(["docker", "exec", "-i", "-e", "PGPASSWORD=test-only", container, *command], check=True, **kwargs)

    def compare(database):
        with psycopg.connect(dsn(database), row_factory=dict_row) as conn:
            return [conn.execute(query).fetchall() for query in (
                "SELECT id,market,observed_at,source_at,fingerprint FROM snapshots ORDER BY id",
                "SELECT * FROM prices ORDER BY snapshot_id,item_id",
                "SELECT * FROM recipe_quotes ORDER BY snapshot_id,item_id",
            )]
    with psycopg.connect(expected_dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(source)))
        try:
            admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(restored)))
            with psycopg.connect(dsn(source)) as conn:
                conn.execute((Path(__file__).parents[1] / "auctionhouse/schema.sql").read_text())
                conn.execute("INSERT INTO snapshots(market,observed_at,source_at,fingerprint) VALUES('eu:2:111','2026-12-01T10:00:00Z','2026-12-01T09:00:00Z','original')")
                conn.execute("INSERT INTO prices(snapshot_id,item_id,units,listings,minimum,market,maximum,cheap_units) VALUES(1,20725,12,3,2000,3000,3500,2)")
                conn.execute("INSERT INTO recipe_quotes(snapshot_id,item_id,recipe_signature,variants) VALUES(1,20725,'original-recipe','[]')")
            before = compare(source)
            with tempfile.TemporaryFile() as archive:
                docker_pg("pg_dump", "-h", "127.0.0.1", "-U", "raidwatch", "-Fc", source, stdout=archive)
                archive.seek(0)
                docker_pg("pg_restore", "-h", "127.0.0.1", "-U", "raidwatch", "--exit-on-error", "--no-owner", "--dbname", restored, stdin=archive)
            assert compare(restored) == before, "Restore changed historical values"
            settings = replace(load(), database_url=dsn(restored))
            initialize(settings)
            initialize(settings)
            assert compare(restored) == before, "Upgrade changed historical values"
            with psycopg.connect(dsn(restored), row_factory=dict_row) as conn:
                assert conn.execute("SELECT coverage FROM snapshots").fetchone()["coverage"] == "tracked_catalog"
                assert conn.execute("SELECT count(*) AS n FROM schema_migrations").fetchone()["n"] == len(MIGRATIONS)
            print("PostgreSQL 17 v0.1.9 pg_dump/pg_restore + two upgrade runs: historical snapshots, prices and recipe quotes unchanged")
        finally:
            for database in (restored, source):
                admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(database)))


if __name__ == "__main__":
    main()
