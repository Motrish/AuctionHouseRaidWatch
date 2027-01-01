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
    (4, "recipe_import_staging", """
        CREATE TABLE recipe_import_runs (
            id bigserial PRIMARY KEY,
            bundle_hash text NOT NULL UNIQUE CHECK(length(bundle_hash)=64),
            build text NOT NULL,
            staged_at timestamptz NOT NULL DEFAULT now(),
            source_coverage jsonb NOT NULL,
            discovered integer NOT NULL CHECK(discovered>=0),
            validated integer NOT NULL CHECK(validated>=0),
            quarantined integer NOT NULL CHECK(quarantined>=0),
            complete_candidate boolean NOT NULL,
            CHECK(discovered=validated+quarantined)
        );
        CREATE TABLE profession_catalog (
            id integer PRIMARY KEY CHECK(id>0)
        );
        CREATE TABLE recipe_catalog (
            spell_id integer PRIMARY KEY CHECK(spell_id>0)
        );
        CREATE TABLE recipe_revisions (
            id bigserial PRIMARY KEY,
            spell_id integer NOT NULL REFERENCES recipe_catalog(spell_id),
            profession_id integer NOT NULL REFERENCES profession_catalog(id),
            build text NOT NULL, content_hash text NOT NULL CHECK(length(content_hash)=64),
            definition jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE(spell_id,build,content_hash), UNIQUE(id,spell_id)
        );
        CREATE INDEX recipe_revisions_profession ON recipe_revisions(profession_id,spell_id);
        CREATE TABLE recipe_reagents (
            revision_id bigint NOT NULL REFERENCES recipe_revisions(id),
            item_id integer NOT NULL CHECK(item_id>0), quantity integer NOT NULL CHECK(quantity>0),
            PRIMARY KEY(revision_id,item_id)
        );
        CREATE TABLE recipe_outputs (
            revision_id bigint NOT NULL REFERENCES recipe_revisions(id),
            item_id integer NOT NULL CHECK(item_id>0), min_quantity integer NOT NULL CHECK(min_quantity>0),
            max_quantity integer NOT NULL CHECK(max_quantity>=min_quantity), PRIMARY KEY(revision_id,item_id)
        );
        CREATE INDEX recipe_outputs_item ON recipe_outputs(item_id,revision_id);
        CREATE TABLE recipe_learn_sources (
            revision_id bigint NOT NULL REFERENCES recipe_revisions(id),
            kind text NOT NULL CHECK(kind IN ('trainer','drop','vendor','reputation','quest','specialization','other')),
            source_id integer NOT NULL CHECK(source_id>0), PRIMARY KEY(revision_id,kind,source_id)
        );
        CREATE TABLE recipe_import_entries (
            run_id bigint NOT NULL REFERENCES recipe_import_runs(id),
            spell_id integer NOT NULL CHECK(spell_id>0),
            status text NOT NULL CHECK(status IN ('validated','quarantined')),
            revision_id bigint,
            evidence jsonb NOT NULL,
            api_core_verified boolean NOT NULL,
            CHECK((status='validated' AND revision_id IS NOT NULL) OR
                  (status='quarantined' AND revision_id IS NULL AND NOT api_core_verified)),
            FOREIGN KEY(revision_id,spell_id) REFERENCES recipe_revisions(id,spell_id),
            PRIMARY KEY(run_id,spell_id)
        );
    """),
    (5, "live_market_and_blizzard_recipe_catalog", """
        CREATE TABLE market_items (
            item_id integer PRIMARY KEY CHECK(item_id>0),
            first_seen timestamptz NOT NULL DEFAULT now(),
            name_de text, name_en text,
            category text, subclass text, quality text, item_level integer,
            binding text, icon_url text, tooltip jsonb,
            last_attempt timestamptz, last_success timestamptz,
            status text NOT NULL DEFAULT 'pending'
        );
        CREATE INDEX market_items_names_de ON market_items(lower(name_de));
        CREATE INDEX market_items_names_en ON market_items(lower(name_en));
        CREATE INDEX market_items_retry ON market_items(last_attempt NULLS FIRST,item_id);
        CREATE TABLE full_market_item_history (
            observation_id bigint NOT NULL REFERENCES full_market_observations(id) ON DELETE CASCADE,
            item_id integer NOT NULL REFERENCES market_items(item_id),
            units numeric(30,0) NOT NULL, listings bigint NOT NULL,
            bid_only_listings bigint NOT NULL, minimum bigint, market bigint, maximum bigint,
            p10 bigint, p90 bigint, cheap_units numeric(30,0) NOT NULL, depth20 bigint,
            PRIMARY KEY(observation_id,item_id)
        );
        CREATE INDEX full_market_item_time ON full_market_item_history(item_id,observation_id);
        CREATE TABLE blizzard_recipe_runs (
            id bigserial PRIMARY KEY, digest text NOT NULL UNIQUE CHECK(length(digest)=64),
            captured_at timestamptz NOT NULL, locale text NOT NULL,
            inventory jsonb NOT NULL, recipe_count integer NOT NULL CHECK(recipe_count>0),
            requests integer NOT NULL CHECK(requests>0)
        );
        CREATE TABLE blizzard_recipe_records (
            run_id bigint NOT NULL REFERENCES blizzard_recipe_runs(id),
            recipe_id integer NOT NULL CHECK(recipe_id>0),
            definition jsonb NOT NULL, digest text NOT NULL CHECK(length(digest)=64),
            profession_ids integer[] NOT NULL, item_ids integer[] NOT NULL, output_ids integer[] NOT NULL,
            PRIMARY KEY(run_id,recipe_id)
        );
        CREATE INDEX blizzard_recipe_prof ON blizzard_recipe_records USING gin(profession_ids);
        CREATE INDEX blizzard_recipe_items ON blizzard_recipe_records USING gin(item_ids);
        CREATE INDEX blizzard_recipe_outputs ON blizzard_recipe_records USING gin(output_ids);
        CREATE TABLE blizzard_recipe_state (
            singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
            run_id bigint REFERENCES blizzard_recipe_runs(id),
            last_started timestamptz, last_success timestamptz,
            daily_slot timestamptz, weekly_slot timestamptz,
            next_attempt timestamptz NOT NULL DEFAULT now(),
            status text NOT NULL, detail text NOT NULL,
            added integer NOT NULL DEFAULT 0, changed integer NOT NULL DEFAULT 0,
            missing integer NOT NULL DEFAULT 0, failures integer NOT NULL DEFAULT 0
        );
    """),
    (6, "bounded_runtime_diagnostics", """
        CREATE TABLE runtime_diagnostics (
            id bigserial PRIMARY KEY,
            recorded_at timestamptz NOT NULL DEFAULT now(),
            market text NOT NULL CHECK(market='eu:2:111'),
            component text NOT NULL CHECK(component IN ('market','recipes','metadata','worker')),
            phase text NOT NULL CHECK(length(phase)<=40),
            status text NOT NULL CHECK(status IN ('start','ok','error','progress','skip')),
            reason text CHECK(length(reason)<=40),
            http_status integer CHECK(http_status BETWEEN 100 AND 599),
            count bigint CHECK(count>=0),
            elapsed_ms bigint CHECK(elapsed_ms>=0),
            retry_after_seconds integer CHECK(retry_after_seconds>=0)
        );
        CREATE INDEX runtime_diagnostics_recent ON runtime_diagnostics(market,id DESC);
        -- Retry a prior unclassified schema failure once after adding diagnostics.
        -- Do not accelerate rate-limited/transport failures.
        UPDATE blizzard_recipe_state SET next_attempt=now()
          WHERE status='error' AND detail='API schema or database rejected';
    """),
    (7, "local_item_assets", """
        CREATE TABLE local_item_assets (
            item_id integer PRIMARY KEY REFERENCES market_items(item_id),
            source_url text NOT NULL,
            body bytea CHECK(octet_length(body)<=262144),
            mime text CHECK(mime IN ('image/jpeg','image/png','image/webp')),
            digest text CHECK(length(digest)=64),
            last_attempt timestamptz NOT NULL DEFAULT now(),
            CHECK((body IS NULL AND mime IS NULL AND digest IS NULL) OR
                  (body IS NOT NULL AND mime IS NOT NULL AND digest IS NOT NULL))
        );
        -- On upgrade recheck incomplete published recipes, not a running import
        -- or a failed attempt with a server-directed delay.
        UPDATE blizzard_recipe_state SET next_attempt=now()
          WHERE status='ok' AND detail LIKE 'Partial Blizzard inventory:%';
    """),
    (8, "retry_confirmed_recipe_connection_failure", """
        -- RC4's first post-upgrade scan failed before inventory enumeration.
        -- Retry only an explicit connection failure; never alter a running
        -- import, rate limit, authentication/schema error, or prior catalog.
        UPDATE blizzard_recipe_state SET next_attempt=least(next_attempt,now())
          WHERE status='error' AND detail='connection' AND failures=1;
    """),
    (9, "blizzard_recipe_visual_cache", """
        CREATE TABLE blizzard_recipe_visuals (
            recipe_id integer PRIMARY KEY CHECK(recipe_id>0),
            spell_id integer CHECK(spell_id>0),
            lines jsonb NOT NULL DEFAULT '[]',
            source_url text,
            body bytea CHECK(octet_length(body)<=262144),
            mime text CHECK(mime IN ('image/jpeg','image/png','image/webp')),
            digest text CHECK(length(digest)=64),
            last_attempt timestamptz NOT NULL DEFAULT now(),
            CHECK((body IS NULL AND mime IS NULL AND digest IS NULL) OR
                  (body IS NOT NULL AND mime IS NOT NULL AND digest IS NOT NULL))
        );
    """),
    (10, "full_market_ai_reports", """
        CREATE TABLE full_market_ai_reports (
            market text NOT NULL CHECK(market='eu:2:111'),
            observation_id bigint NOT NULL REFERENCES full_market_observations(id),
            provider text NOT NULL, model text NOT NULL,
            source_at timestamptz NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
            eligible_count bigint NOT NULL CHECK(eligible_count>0),
            selected_count integer NOT NULL CHECK(selected_count BETWEEN 1 AND 30 AND selected_count<=eligible_count),
            payload jsonb NOT NULL,
            PRIMARY KEY(market,observation_id,provider,model)
        );
        CREATE INDEX full_market_ai_recent ON full_market_ai_reports(market,created_at DESC);
    """),
    (11, "direct_recipe_publication_history", """
        CREATE TABLE blizzard_recipe_publications (
            id bigserial PRIMARY KEY,
            published_at timestamptz NOT NULL DEFAULT now(),
            previous_run_id bigint REFERENCES blizzard_recipe_runs(id),
            run_id bigint NOT NULL REFERENCES blizzard_recipe_runs(id),
            schedule_kind text NOT NULL CHECK(schedule_kind IN ('delta','full')),
            request_count integer NOT NULL CHECK(request_count>0),
            added_ids integer[] NOT NULL,
            changed_ids integer[] NOT NULL,
            missing_ids integer[] NOT NULL,
            incomplete_professions integer[] NOT NULL,
            unknown_mechanics integer[] NOT NULL
        );
        CREATE INDEX blizzard_recipe_publications_recent ON blizzard_recipe_publications(id DESC);
    """),
    (12, "news_source_dates", """
        ALTER TABLE news ADD COLUMN source_created_at timestamptz;
        ALTER TABLE news ADD COLUMN source_updated_at timestamptz;
        CREATE INDEX news_topic_recent ON news(topic, observed_at DESC);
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
