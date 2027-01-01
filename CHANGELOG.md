## 2.0.0rc26

- Group Blizzard news by canonical source topic, preserve each distinct post and existing event history, collapse identical captured text into alternative source links, and share the grouped display with the market dashboard. Separate source publication/edit timestamps from observation and historical event anchors. Revisit pinned/known official forum threads within a bounded scan; report empty verified forum results as incomplete instead of successful coverage. Exclude navigation/footer from article processing.

## 2.0.0rc25

- Category-led market workspace: horizontal module navigation, Blizzard class/subclass tree, snapshot counts, item-level filter and preserved list context. Item pages group live prices, price history and metadata, retain offer variants and sources, and show related catalog items with active listings. Local watchlist and local assets remain in place.

## 2.0.0rc24

- Prioritize commonly offered goods in scheduled full-market AI reports: rank by median buyable listing count (50%), median offered quantity (30%) and presence across observed hourly snapshots (20%). Reserve 20 places for the highest-ranked items and up to 10 for price deviations of at least 15% within the remainder of the top 200; fill unused places by activity. Preserve the 30-item cap, existing 7-day reference and daily quota, snapshot/model deduplication and user-requested item analysis. Clearly label offer activity as distinct from completed sales; historical reports retain their original selection labels.

## 2.0.0rc23

- Bound the optional full-market AI history to the latest observation per UTC hour across seven days, independent of poll frequency. Use the existing observation/item primary key for bounded historical reads, label the sampling method, and identify a historical-reference query timeout separately from provider transport errors. No increase to the KI daily budget or request frequency.

## 2.0.0rc22

- Direct recipe coverage diagnostic compares API-indexed and published IDs per profession, lists missing fields, quarantined recipe IDs and referenced item API gaps; source build and game-wide completeness remain explicitly unknown. Atomic publication audit records exact added/changed/missing IDs, including catalog reuse. Recover an abandoned running marker only after acquiring the exclusive database lock and waiting at least five minutes from the previous start; never bypass persisted rate-limit deadlines.

## 2.0.0rc21

- Optional AI reports now select from the direct full-market observation, not the legacy tracked catalog, and retain separate immutable snapshot/model history. At most 30 candidates with sufficient history and quantity per report; no call without fresh data or for already interpreted observation/model. Historical reports remain clearly identified. Bound input size before spending quota; safe fixed transport failure categories improve diagnosis without exposing connection details.

## 2.0.0rc20

- Browser-local watchlist: show source timestamp, market median, bounded 24h/7d comparison, reference deviation, sample count and signal. Hide temporal comparisons on stale data or exact-variant rows, preserve exact per-variant prices and alarm isolation. Verify missing-history, same-price, network failure and favorite reload behavior.

## 2.0.0rc19

- Independently resolve official item media when both localized item endpoints return 404, without claiming verified names or mechanics. Keep bounded retries and exact identity checking. Fall back to an already verified same-ID icon when official raster fetch fails; preserve previously cached images. Separate confirmed icon URLs from local cached images in system diagnostics.

## 2.0.0rc18

- Exact bounded whole-stack/commodity purchase selection up to 256 required units even when no merchant offer is verified. Reuse one bounded auction book per reagent item in ranking and profession portal; prune dominated equal-size stacks. Larger quantities retain the disclosed prefix heuristic. No market-wide optimization claim.

## 2.0.0rc17

- Use the same bounded direct-purchase quote for the profession portal and crafting ranking, including whole merchant packs and complete auction stacks. Show vendor usage in profession rows and documented merchant learning-item offers on recipe detail pages. Preserve unavailable/unknown costs.
- Preserve independently validated fields for quarantined direct Blizzard recipes, record fixed reason codes, and expose mechanic gaps through a dedicated profession filter linked from system diagnostics. Keep calculation blocked until consistent exact API mechanics are validated.

## 2.0.0rc16

- Merchant catalogue grows to 23 documented item IDs: 11 eligible for automatic costing. Separate stock/condition/price-unknown evidence and source links. Buy full documented merchant packs, reuse surplus in nested material plans; exact bounded stack/commodity/vendor quote up to 256 required units, heuristic beyond that. No complete catalogue or global optimum claim.

## 2.0.0rc15

- Local, explicitly attributed merchant purchase offers (initial five verified Forever materials). Compare AH and vendor reference unit prices on market/item pages and use bounded mixed AH/vendor purchase quotes in recipe and crafting profitability calculations. Merchant stock, faction and conditions must be verified; no inference from sell-to-vendor price. No complete vendor catalogue claim; personal reputation and actual inventory may differ.

## 2.0.0rc14

- Render exactly one framed recipe output item with local icon, rarity and available tooltip data. Exclude transmutations and explicitly cooldown-limited recipes from automatic intermediate crafting; single-craft conditional profit remains separate from the standard ranking. Preserve positively verified cooldown flags across secondary-locale repairs. No guessed cooldown duration.

## 2.0.0rc13

- Bound optional AI provider failures using worker-local backoff for network failures, rate limits and authorization errors, respecting Retry-After. Market and recipe imports remain independent; provider availability is not asserted.

## 2.0.0rc12

- Exclude quarantined recipes from direct and recursive crafting plans. Use validated unmodified output variants and quantity-weighted market median. Local watchlist refresh preserves changed or removed rules, prevents duplicate alerts and ignores stale or invalid responses.

## 2.0.0rc11

- Profession portal filters for recipe category, item output and locally documented learning sources; availability and validated price ranges in market search, with filter-preserving pagination. Skill filters and broader source coverage remain open.

## 2.0.0rc10

- Bounded transient Blizzard recipe GET retries with Retry-After and shared attempt budget; additional official second-locale repair of missing recipe fields. Preserve last published catalog on persistent failures. No claim of full game coverage.

## 2.0.0rc9

- One compact, clickable recipe row in Crafting & Gewinn, retaining the recipe tooltip and using the product rarity when confirmed. Shared item/recipe quality colors in both themes across local tooltips, list/detail pages, material trees and watchlist. Unknown qualities stay neutral; no data import or calculation changes.

## 2.0.0rc8

- Separate recipe/spell tooltip identities on every recipe surface, including non-item enchants; bounded background media cache, learning-item and output icon fallbacks. Rich localized item tooltip fields from Blizzard, one-time versioned metadata backfill, exact operator-provided visual examples marked separately. Missing upstream fields and generic symbols remain explicit. No direct browser cross-site resources or imported third-party recipe economics.

## 2.0.0rc7

- Local item tooltips on crafting, recipe lists/details, nested material trees, reagent usage and dynamic watchlist rows. Batch-load local metadata; no new external connections.

## 2.0.0rc6

- Local item acquisition notes with explicit Wowhead Forever links, recipe learning references and exact Blizzard reagent reverse lookup. No third-party requests from the page.

## 2.0.0rc5

- Recover transient direct Blizzard static GET connection failures with bounded retries; shorter recipe retry only for confirmed connection failures. Preserve successful media diagnostics when another concurrent request fails.

## 2.0.0rc4

- Local-only browser assets and tooltips; durable cached icon bytes, bounded background fetches.
- Faster configurable Blizzard import, parallel metadata/recipe batches and per-field coverage diagnostics.
- Crafting opportunity ranking by exact direct material purchases, modeled proceeds and ROI.

## 2.0.0rc3 — Item metadata progress and resilient recipe indexing

- Prioritize bounded direct Blizzard metadata refresh, reuse verified cached names, observe 429 retry delays, report coverage in System.
- Show discovered recipe inventory size and keep index-listed missing recipe details explicitly unknown; prior validated mechanics remain protected.

## 2.0.0rc2 — Direct import diagnostics

- Bounded operational log on /system and /system/diagnostics; more tolerant explicit recipe inventory shapes.

## 2.0.0rc1 — Full market and direct Blizzard professions

- Wire validated full-market collector, complete item/variant storage, paginated market and item pages, direct metadata queue.
- Atomic direct Blizzard recipe inventory/history, daily scheduler, profession portal and bounded material planner.
- Local watchlist and price alerts, full-market dashboard and diagnostics. Preserve historical market and quoted recipes; no third-party recipe fallback.
- Live-source completeness, in-game verification and performance/acceptance remain open.

# Changelog

## 0.1.9 — Compact two-column price history

- Show the selected item with original icon, linked recipe ingredients and quantities to the left of the three vertically stacked current quotes.
- Switch the item, recipe variants and all quotes together; stack the layout on narrow cards.

## 0.1.8 — Recipe quotes and related blueposts

- 85 tracked items, 49 pinned Forever recipe variants for 47 products, quantity-aware direct AH material quotes and alternative recipes.
- Current market and minimum prices and crafting comparison in dashboard chart, market table, item detail and event views.
- Link forum topics, revisions and repeated hotfix statements; analyze only novel statements and retain original source history.

## 0.1.7 — Compact market filters

- Market and dashboard share the same compact category and item filter sizing (26 px category icons, 32 px item icons, 12 px labels on desktop).
- Reduce the market item-list viewport to 132 px, preserve scrolling, category/item selection, original icons and tooltips.
- Browser tests compare computed desktop/mobile dimensions between both pages and capture the all-items market and dashboard layouts.

## 0.1.6 — Original Forever item filters

- Versioned Forever icon mapping for all 70 tracked items (plus bag icon for reset), verified against the item-ID tooltip responses.
- Bare icon/name item selectors: selected items in full color, other choices desaturated; all items full color in the unfiltered market view.
- Real category representative icons, identical item images throughout the UI, optional Blizzard image fallback, no pseudo-symbols.
- Preserve isolated Wowhead tooltips and filter navigation; browser checks and screenshot proof.

## 0.1.5 — Standalone Wowhead tooltips

- Display the original Wowhead tooltip and its icon directly on a transparent, independently positioned sandbox frame; no surrounding RaidWatch card, duplicated price or footer.
- Display local item details only if Wowhead is unavailable or disabled; no temporary local card during successful loading.
- Verify mutually exclusive surfaces, intrinsic tooltip sizing, viewport placement and live rendering in Chromium.

## 0.1.4 — Wowhead Forever tooltips

- Official Wowhead Forever tooltips as primary source, German with English fallback, retaining existing local tooltip and icon filters.
- Opaque-origin sandbox with independent CSP; no third-party code in the main document and no application data shared with the widget.
- Optional environment switch, deterministic browser regressions and external live probe.

## 0.1.3 — Icon navigation and item tooltips

- Two-level, icon-led category and individual item filters; no dropdown in the market overview or dashboard chart picker.
- Validated localized item metadata and official icon URLs, persisted separately; neutral fallback for unavailable assets.
- Accessible hover/focus tooltips on market, dashboard, item and event views; strict media allowlist.
- UI route, selection, metadata URL and PostgreSQL cache regression coverage.

## 0.1.2 — German item names and AI diagnostics

- German display names and categories by default; local catalog translations are explicitly distinguished from Blizzard API-confirmed names. English aliases remain searchable.
- Persistent localized item-name cache in PostgreSQL (bounded background refresh; no impact on the AH collector or historical IDs).
- German task, event and status labels; explicit missing API-key/model diagnostics and last successful analysis.
- Operator-only AI status and quota-accounted live connection test; no credentials printed or transmitted to the browser.

## 0.1.1 — startup and news collector fix

- Disable unused Gunicorn control socket to preserve the read-only, non-root container.
- Return the official rolling hotfix article in the same list format as forum posts; verify insertion and revision deduplication.
- Better collector diagnostics, including successful captures, without logging credentials or article text.
- CI Compose smoke test: start the hardened stack, verify web/DB health and check startup logs, no production credentials.

## 0.1.0 — initial preview

- Standalone Docker stack, PostgreSQL and Flask dashboard using a dark palette and compact spacing.
- Forever EU PvE Alliance collector (community-documented house 111/ruleset 2), configurable other market scopes.
- Curated versioned starter catalog, quantity-aware median/MAD, bid-only exclusion, separate lowest price, market depth, seven-day reference, duplicate suppression.
- Configurable NVIDIA, Google Gemini and OpenAI provider adapters with structured result validation and shared daily request budget.
- Bluepost ingestion, immutable article revisions and forecasts, event checkpoints, outcome history, similar-event retrieval and AI assessments.
- Read-only browsing without authentication, network-restricted standalone defaults.
- Unit and PostgreSQL integration tests.

Preview limitations: no authenticated production Blizzard/AI smoke test yet; the catalog is not exhaustive and some IDs are provisional. Official forum/news parsers require live validation. Effective dates without exact confirmed timestamps remain unresolved until the operator confirms them. No public deployment is performed.
