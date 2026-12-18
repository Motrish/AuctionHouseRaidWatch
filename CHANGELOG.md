# Changelog

## 0.1.1 — startup and news collector fix

- Disable unused Gunicorn control socket to preserve the read-only, non-root container.
- Return the official rolling hotfix article in the same list format as forum posts; verify insertion and revision deduplication.
- Better collector diagnostics, including successful captures, without logging credentials or article text.
- CI Compose smoke test: start the hardened stack, verify web/DB health and check startup logs, no production credentials.

## 0.1.0 — initial preview

- Standalone Docker stack, PostgreSQL and Flask dashboard using Guildwatch palette and spacing.
- Forever EU PvE Alliance collector (community-documented house 111/ruleset 2), configurable other market scopes.
- Curated versioned starter catalog, quantity-aware median/MAD, bid-only exclusion, separate lowest price, market depth, seven-day reference, duplicate suppression.
- Configurable NVIDIA, Google Gemini and OpenAI provider adapters with structured result validation and shared daily request budget.
- Bluepost ingestion, immutable article revisions and forecasts, event checkpoints, outcome history, similar-event retrieval and AI assessments.
- Read-only browsing without authentication, network-restricted standalone defaults.
- Unit and PostgreSQL integration tests.

Preview limitations: no authenticated production Blizzard/AI smoke test yet; the catalog is not exhaustive and some IDs are provisional. Official forum/news parsers require live validation. Effective dates without exact confirmed timestamps remain unresolved until the operator confirms them. No public deployment or Guildwatch activation is performed.
