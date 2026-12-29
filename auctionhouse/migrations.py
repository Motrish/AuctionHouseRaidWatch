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
    (2, "isolated_full_market_storage", """
        CREATE TABLE full_market_observations (
            id bigserial PRIMARY KEY,
            market text NOT NULL CHECK(market='eu:2:111'),
            observed_at timestamptz NOT NULL,
            regular_source_at timestamptz NOT NULL, commodity_source_at timestamptz NOT NULL,
            regular_fetched_at timestamptz NOT NULL, commodity_fetched_at timestamptz NOT NULL,
            regular_fingerprint text NOT NULL, commodity_fingerprint text NOT NULL,
            listing_count bigint NOT NULL CHECK(listing_count>=0),
            item_count bigint NOT NULL CHECK(item_count>=0),
            variant_count bigint NOT NULL CHECK(variant_count>=0)
        );
        CREATE INDEX full_market_observations_time ON full_market_observations(market,observed_at DESC,id DESC);
        CREATE TABLE full_market_variant_history (
            observation_id bigint NOT NULL REFERENCES full_market_observations(id) ON DELETE CASCADE,
            item_id integer NOT NULL CHECK(item_id>0),
            variant_key text NOT NULL CHECK(length(variant_key)=64),
            variant text NOT NULL CHECK(octet_length(variant)<=8192),
            listing_count bigint NOT NULL CHECK(listing_count>0),
            buyable_listings bigint NOT NULL CHECK(buyable_listings>=0),
            buyable_units numeric(30,0) NOT NULL CHECK(buyable_units>=0),
            bid_only_listings bigint NOT NULL CHECK(bid_only_listings>=0),
            bid_only_units numeric(30,0) NOT NULL CHECK(bid_only_units>=0),
            minimum_unit_price bigint CHECK(minimum_unit_price>0),
            CHECK(listing_count=buyable_listings+bid_only_listings),
            PRIMARY KEY(observation_id,item_id,variant_key)
        );
        CREATE INDEX full_market_variant_item_history ON full_market_variant_history(item_id,variant_key,observation_id);
        CREATE TABLE full_market_offers (
            observation_id bigint NOT NULL,
            route text NOT NULL CHECK(route IN ('auction','commodity')),
            auction_id bigint NOT NULL CHECK(auction_id>0),
            item_id integer NOT NULL,
            variant_key text NOT NULL,
            quantity bigint NOT NULL CHECK(quantity BETWEEN 1 AND 1000000000000000),
            buyout_total bigint CHECK(buyout_total BETWEEN 1 AND 1000000000000000),
            unit_price bigint CHECK(unit_price BETWEEN 1 AND 1000000000000000),
            bid_total bigint CHECK(bid_total BETWEEN 1 AND 1000000000000000),
            CHECK((route='auction' AND unit_price IS NULL AND (buyout_total IS NOT NULL OR bid_total IS NOT NULL))
                OR (route='commodity' AND unit_price IS NOT NULL AND buyout_total IS NOT NULL
                    AND buyout_total::numeric=unit_price::numeric*quantity AND bid_total IS NULL)),
            PRIMARY KEY(observation_id,route,auction_id),
            FOREIGN KEY(observation_id,item_id,variant_key)
                REFERENCES full_market_variant_history(observation_id,item_id,variant_key) ON DELETE CASCADE
        );
        CREATE INDEX full_market_offers_item ON full_market_offers(observation_id,item_id,variant_key);
        CREATE TABLE full_market_state (
            market text PRIMARY KEY CHECK(market='eu:2:111'),
            observation_id bigint NOT NULL REFERENCES full_market_observations(id),
            regular_source_at timestamptz NOT NULL, commodity_source_at timestamptz NOT NULL,
            regular_fetched_at timestamptz NOT NULL, commodity_fetched_at timestamptz NOT NULL,
            checked_at timestamptz NOT NULL,
            regular_fingerprint text NOT NULL, commodity_fingerprint text NOT NULL
        );
    """),
    (3, "full_market_job_schedule", """
        CREATE TABLE full_market_job (
            market text PRIMARY KEY CHECK(market='eu:2:111'),
            last_started timestamptz NOT NULL,
            last_completed timestamptz, last_success timestamptz,
            next_attempt timestamptz NOT NULL,
            status text NOT NULL CHECK(status IN ('running','ok','error')),
            failures integer NOT NULL CHECK(failures>=0),
            detail text NOT NULL
        );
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
