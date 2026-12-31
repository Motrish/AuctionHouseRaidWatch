# Forever recipe ingestion (#10, #16, #17)

> **Aktueller Stand RC18 (31.12.2026):** Der aktive Katalog wird ausschließlich direkt aus der offiziellen Blizzard-Forever-API erzeugt. Historische Quellenaudits, Converter und staging commands in diesem Dokument sind historische/isolierte Nachweise, keine freigegebenen aktiven Rezeptquellen. Aktuell gab es 2.495 direkte API-Rezepte und 30 quarantänisierte Mechaniklücken; der Bestand ist keine Spielvollständigkeitsgarantie. `/system` und `/professions?mechanics=1` zeigen den aktuellen Stand. Siehe [README](../README.md) und [RC18 Status](rc18-release-status.md). Fehlende Mechanik bleibt unbekannt; der Import hält einzeln validierte Felder und Fehlercodes bei Quarantäne fest. Kein Wowhead-/UmbralMarket-Rezeptfallback.

## Current decision — direct Blizzard only (29 December 2026)

The active recipe source is exclusively the official Blizzard Game Data API in `static-forever-eu`. No UmbralMarket, Profit, Wowhead or client-export fallback or merge is permitted for the active recipe catalog. The older source-bundle commands and reports below are archived staging/audit tooling only, not the current publication contract. The 49 previous variants are only available via the explicit historical loader for tests/quote reproduction; the web app and worker use the item-only bootstrap until verified direct recipe publication exists. Historical database quotes are not deleted or rewritten.

Start with the four-request sample below, then (only with a dedicated registered test application and authorized source access) use the isolated direct collector:

```sh
python -m auctionhouse.recipe_blizzard --execute-test-collect --locale en_GB --request-budget 5000 > blizzard-recipes.json
```

Supply credentials via a secure local environment using `AH_RECIPE_PROBE_CLIENT_ID` and `AH_RECIPE_PROBE_CLIENT_SECRET`. Do not share secrets or raw export files in GitHub or chat. The collector walks the official profession index, every returned profession and tier, and each unique recipe ID; it preserves tier/category memberships and separate API recipe and spell identities (unknown spell IDs remain null). Request budget, minimum spacing (250 ms), fixed EU host, exact namespace and stop-on-error prevent unbounded or cross-source requests. Unknown quantities, missing reagents/effects, and faction-specific crafted items remain explicit. A successfully enumerated API inventory is not proof of all in-game recipes or exact build/hotfix coverage; publication remains false. An error produces no successful JSON export. Do not overwrite any last-known-good inventory with a failed command; use a new temporary filename when capturing. This output is intentionally not accepted by the older spell-keyed multi-source staging format. A distinct versioned direct store, verified atomic publication and daily/weekly job wiring are remaining work.

## Historical source contract (superseded for active publication)

The existing catalog (`auctionhouse/data/recipes.json`) is a **49-variant legacy catalog**, not the set of all Forever recipes. No external mass download is enabled by this change. Source approval and real inventory/field evidence remain open in #10. No new real recipe is claimed merely because a synthetic test passes.

## Operator export contract (version 1)

Use authorized local files, one per source: `wowhead_forever`, `forever_client`, `blizzard_api`. These names refer to the sources of data, **not** preexisting remote APIs. An exporter must map actual authorized source fields to this schema. In particular client Spell/SkillLine/Reagent/Effect relationships must be resolved from an exact version including hotfix state; never substitute Classic or Retail. Each file has:

- `schema_version`: 1; `dataset`: `forever`; `source`: one of the source keys; `build`: identical exact client build + hotfix key across the bundle; `locale`: `en_US` (locale reconciliation is separate).
- `dataset_revision` (optional): individual immutable source pin; `captured_at`: ISO 8601 timestamp with timezone; `authorization_ref`: reference to relevant access/storage authorization (no credentials or secrets); `complete`: whether the exporter proved complete scope; this declaration alone does not establish authorization or completeness.
- `inventory`: list of objects `profession_id` (stable positive SkillLine ID), `spell_ids` (positive unique IDs). Every record must match the independent inventory exactly. Distinguish source-level partial from complete exports; never mark failed paginated fetch as complete.
- `records`: list keyed by positive `spell_id`, each with `profession_id`; optional `name`, `blizzard_recipe_id` (distinct from spell ID), `recipe_item_ids` (list of learning items, not crafted products), `profession_name`, `skill`, `specialization_id`, `cooldown_seconds`, `binding` (`boe`, `bop`, `unbound`, `account`), `reagents` (`item_id`, `quantity`), `outputs` (`item_id`, `min_quantity`, `max_quantity`), `non_item_result` (`effect_id`), and `learn_sources` (`type`, `id`; trainer/drop/vendor/reputation/quest/specialization/other). Use null or omit unknown fields, never manufacture a quantity or a trainer source. Empty reagent/output arrays mean explicitly known empty; non-item outputs must have a corroborated effect ID. Optional source or spell fields that cannot be resolved are visibly unknown.

```sh
python -m auctionhouse.cli recipe-audit /authorized-exports/wowhead.json /authorized-exports/client.json /authorized-exports/api.json > recipe-report.json
```

This command does not read settings, require a database, contact any remote service, or publish recipes. It enforces file-size and shape limits, rejects duplicate IDs/keys, inconsistent inventory, mixed builds and wrong datasets, joins the **union** of source spell IDs (not the legacy item allowlist), and reports per-source profession counts, missing IDs, source hashes and capture metadata. Core mechanics must match in Wowhead and client evidence; the independent API check must match before `complete_candidate` can be true. Unknown/absent evidence is explicit; known disagreements are quarantined. Field provenance retains all agreeing sources and a selected source; canonical recipe hashes ignore input reagent/record ordering. `authorization_verified` is always false until the independent source audit is completed.

The current command is validation/reporting only. Subsequent isolated work must persist import runs, revisions, normalized child rows, quarantine/diagnosis and publication, then connect to the portal and recipe scheduler. Existing market quotes remain pinned to their historical recipe signatures. Do not copy synthetic fixture data into real catalogs or use this contract to bypass source access restrictions.

## Additional client-data path identified

[Warcraft Forever public game data](https://warcraftforever.com/developers/data/) documents cursor-bounded recipe/profession search, independent dataset pins and caller storage. Its [public discovery manifest](https://warcraftforever.com/api/data/v1/manifest) currently reports `wowf` build `1.60.1.71427`, recipe dataset `gamedata-b126061cc85b2d52a3cf` (29 December 2026). This is a candidate for a client-derived source adapter, not an independent Blizzard API or Wowhead export. The published corpus is maintained and explicitly does not guarantee every in-game availability or learn source. Preserve actual build and pin, source/coverage envelope, missing IDs, cursor chain and data attribution; request only documented bounded pages with `includeUnknown` according to coverage requirements. Verify storage/redistribution terms and actual field mapping before production use. No remote recipe corpus was downloaded by this slice.

## Staging into PostgreSQL (second slice)

Once an isolated/test database is initialized and the operator has verified source storage permission, run:

```sh
python -m auctionhouse.cli recipe-stage --confirm-authorized-staging /authorized-exports/wowhead.json /authorized-exports/client.json /authorized-exports/api.json
```

This explicit flag authorizes **staging only**, not production publishing or external source access. Without it no settings or database access occurs. A single transaction with an advisory lock stores source coverage and immutable run entries, deduplicates identical source bundles by hash and recipe revisions by spell/build/content hash, and writes normalized reagent, output and learn-source rows. Quarantined recipes retain conflict details but have no active revision. Identical recipe content from a new observation points to the same revision; a changed recipe has a new revision. Unavailable or partial sources do not delete, overwrite or publish prior data. `staged_run` reads one run and its evidence; it never reports published or externally authorized. The legacy tables, catalog and historical quotes are unchanged. At that earlier stage the production portal was legacy-only; this is superseded by the direct-Blizzard-only decision above.

## Offline converter for the client-derived Profit export (third slice)

The public [Profit addon source](https://github.com/ExcEssIv3/profit) publishes a DB2-derived `export/recipes.json`. Its [MIT software license](https://github.com/ExcEssIv3/profit/blob/main/LICENSE) permits code reuse; it does not by itself establish rights to redistribute content from other sources used in its data preparation. The independent converter does not copy external source narratives, inferred trainer classification, blended skill requirements, item images or third-party API data. Use a locally authorized copy, not a network scraping job:

```sh
python -m auctionhouse.cli recipe-convert-profit /authorized-exports/profit-recipes.json \
  --captured-at '2026-12-29T15:00:00Z' --authorization-ref 'operator-approved source reference' > client-candidate.json
python -m auctionhouse.cli recipe-audit client-candidate.json > candidate-report.json
```

The converter always marks this source as partial. Its exporter covers nine crafting professions and omits some no-reagent spells; fixed quantity, item presence, skill and learning sources need validation. The converter keeps mechanical IDs and known reported quantities, never fills in an unknown enchantment effect, records source issues, deduplicates identical projections, and explicitly quarantines conflicting/multi-profession spell records instead of discarding their identity. A build without verified hotfix revision carries a content-derived unverified marker so it cannot accidentally match a different snapshot. Use `--build-key` only when the exact underlying build+hotfix state is independently established. The report retains candidate mechanics and provenance even when only one source is present; these are **not validated or active recipes**. Staging evidence format version 2 permits restaging the same bundle without overwriting prior evidence.

Observed public source snapshot (read-only audit, 29 December 2026): client build `1.60.1.71346`, 2,487 rows, 2,485 distinct spell IDs, 49 overlapping existing legacy IDs and 2,436 additional IDs. 110 source rows flag an unnamed reagent, 184 rows do not provide an item output, and two duplicate spell IDs occur; one appears in two professions, the other is identical. A read-only local run on the projection of that export confirmed 2,484 retained candidate records, 1 distinct excluded multi-profession spell, 2 duplicate rows, 2,485 discovered IDs and 0 eligible validated recipes without an independent source. 289 retained candidates carried source/output-effect issues. Temporary input was deleted; no database write. No public external catalog data is committed in this repository. This build is older than the current public Warcraft Forever discovery manifest, and coverage of all professions, all hotfixes, and availability cannot be claimed. Follow #10 for actual source approval, #16 for the versioned import, #17 for automatic discovery and #20 for UI publication.

## Bounded independent Blizzard API audit (#10)

[Blizzard's original profession/recipe route documentation](https://us.forums.blizzard.com/en/blizzard/t/world-of-warcraft-api-patch-notes-20200414/5680) describes the 2020 Retail API and does not establish Forever availability. The standalone audit module probes the same route sequence in the existing `static-forever-eu` namespace: profession index → specified profession → one returned skill tier → one returned recipe. It uses at most four data GETs, never follows returned URLs, stops on transport/shape failures and never treats them as a missing recipe catalog. It reads no database or application configuration. A dedicated registered test application must supply `AH_RECIPE_PROBE_CLIENT_ID` and `AH_RECIPE_PROBE_CLIENT_SECRET` through the operator's secure local environment; do not share these values in GitHub or chat. Then:

```sh
python -m auctionhouse.recipe_api_probe --execute-test-probe --profession-id 171
```

Optional `--tier-id` and `--recipe-id` must exist in the received index. The sanitized report records route, status, IDs returned by the sample index/tier, presence of expected fields and Retry-After (when relevant); no token or raw payload. The `en_GB` EU sample locale is not automatically equated to an `en_US` source export. A successful response proves only the chosen sample; spell-vs-recipe ID, exact build/hotfix, quantities and cross-source field mapping need actual independent validation. No live query has been made by the implementation or test fixtures.

## Discovery planning and staged diff (#17, offline foundation)

The pure discovery planner calculates a daily slot at 03:00 Europe/Berlin, with weekly full reconciliation on Sunday at 03:00 (weekday configurable). It operates on aware UTC instants and local calendar dates, computes the most recent missed slot rather than replaying a downtime backlog, and detects a build change after the day's prior success. Full reconciliation takes precedence if a weekly slot was missed. Successful slot/build watermarks must be persisted by a later protected scheduler; the planner itself does not make requests or publish. `compare_runs` classifies new, changed, unchanged, previously quarantined/resolved, currently quarantined, and missing IDs separately. An absence is always a review candidate even with a complete-candidate source report, never a deletion or archive. No actual periodic job is registered by this slice. Operators may run `python -m auctionhouse.cli recipe-diff 12 --previous-run 11` against their initialized staging database; the command uses a PostgreSQL read-only transaction and never applies changes.
