"""Append-only PostgreSQL migrations, run in the initialize() transaction.

The original schema.sql remains the baseline for new installations and v0.1.9
upgrades. Do not edit an applied migration; append a new migration instead.
"""
from hashlib import sha256

MIGRATIONS = (
    (1, "snapshot_coverage", """
        ALTER TABLE snapshots ADD COLUMN coverage text NOT NULL DEFAULT 'tracked_catalog';
        ALTER TABLE snapshots ADD CONSTRAINT snapshots_coverage_check
            CHECK (coverage IN ('tracked_catalog', 'full_market'));
    """),
)


def migrate(conn):
    # Reentrant with initialize's lock; both app and worker use the same gate.
    conn.execute("SELECT pg_advisory_xact_lock(31874012)")
    conn.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
        version integer PRIMARY KEY,
        name text NOT NULL,
        checksum text NOT NULL,
        applied_at timestamptz NOT NULL DEFAULT now()
    )""")
    applied = {row["version"]: row for row in conn.execute(
        "SELECT version,name,checksum FROM schema_migrations")}
    expected = {version for version, _, _ in MIGRATIONS}
    if applied.keys() - expected:
        raise RuntimeError("Database contains newer, unsupported schema migrations")
    for version, name, statement in MIGRATIONS:
        checksum = sha256(statement.encode()).hexdigest()
        if version in applied:
            if applied[version]["checksum"] != checksum or applied[version]["name"] != name:
                raise RuntimeError(f"Schema migration {version} checksum mismatch")
            continue
        conn.execute(statement)
        conn.execute("INSERT INTO schema_migrations(version,name,checksum) VALUES(%s,%s,%s)",
                     (version, name, checksum))
