# RC18 – Abnahmestand 31.12.2026

**Release:** `2.0.0rc18`, technischer Merge `6e32b0df21729bed201a6a7f9af655f7f533d610`.

## Nachgewiesene Integrationen

| Paket | PR | Exact-head Push/PR | Main |
| --- | --- | --- | --- |
| RC16 Händlerpackungen und lokale Händlerbelege | [#59](https://github.com/Motrish/AuctionHouseRaidWatch/pull/59) | [CI #168](https://github.com/Motrish/AuctionHouseRaidWatch/actions/runs/52993505161), [#169](https://github.com/Motrish/AuctionHouseRaidWatch/actions/runs/52993510221), Security #123/#124 | [CI #170](https://github.com/Motrish/AuctionHouseRaidWatch/actions/runs/52994243240), [Security #125](https://github.com/Motrish/AuctionHouseRaidWatch/actions/runs/52994243210) |
| RC17 Berufsportal-Preise und Rezeptquarantäne | [#60](https://github.com/Motrish/AuctionHouseRaidWatch/pull/60) | [CI #171](https://github.com/Motrish/AuctionHouseRaidWatch/actions/runs/52994734452), [#172](https://github.com/Motrish/AuctionHouseRaidWatch/actions/runs/52994764173), Security #126/#127 | [CI #173](https://github.com/Motrish/AuctionHouseRaidWatch/actions/runs/52995101019), [Security #128](https://github.com/Motrish/AuctionHouseRaidWatch/actions/runs/52995100949) |
| RC18 exakte AH-only-Stapelauswahl | [#61](https://github.com/Motrish/AuctionHouseRaidWatch/pull/61) | [CI #174](https://github.com/Motrish/AuctionHouseRaidWatch/actions/runs/52995585264), [#175](https://github.com/Motrish/AuctionHouseRaidWatch/actions/runs/52995624730), Security #129/#130 | [CI #176](https://github.com/Motrish/AuctionHouseRaidWatch/actions/runs/52995929600), [Security #131](https://github.com/Motrish/AuctionHouseRaidWatch/actions/runs/52995929458) |

Alle acht Push-/PR-Checks und vier Main-Checks pro Paket erfolgreich. Vor jedem Merge direkter Rezeptimport `ok`, exact Head/Main, `behind_by=0`, mergeable, keine Reviewthreads. Vorhandene Repo-Regeln unverändert (GitHub meldete kein aktives Ruleset und `protected=false`); Prüfgates manuell eingehalten. Kein laufender Import erzwungen unterbrochen.

RC18 Push-CI #174: 130 Tests, u. a. `test_ah_only_selects_cheaper_whole_stacks_and_mixed_commodities` und `test_direct_purchase_quotes_choose_smaller_auction_stack` (native PostgreSQL) erfolgreich. Isolierter PostgreSQL-17-`pg_dump`/`pg_restore`-Nachweis aus v0.1.9 mit zwei Upgrade-Läufen: historische Snapshots, Preise und Rezeptquotes unverändert. Browser-/Compose-Prüfung erfolgreich. Keine Produktionsdatenbank geprüft; Recovery-Anwendung und Sicherungsbetrieb beim Betreiber bleiben separat.

## Kurze Live-Stichprobe

31.12.2026, Datenstand auf `/system` RC18 um 16:05 UTC / 17:05 MEZ:

- 7.640 AH-Item-IDs und 330.822 Angebote, direkte Blizzard-EU-PvE-Allianz-Quelle.
- 2.495 direkte Blizzard-API-Rezepte, 0 nicht unterstützte Berufe im inventarisierten API-Index, 30 unbekannte Rezeptmechaniken; Importstatus `ok`.
- 23 lokal belegte Händler-Item-IDs; davon 11 belegte, allgemein kalkulierbare Angebote. RC16 Item 3372 Verbleite Phiole: 1s80c / 5 Stück, 36c je Stück als Referenz, 56 Reagenzverwendungen sichtbar.
- RC17 `/professions?mechanics=1`: exakt 30 quarantänisierte Rezepte. Fehlercodes der neuen Capture-Version stehen erst nach der nächsten gültigen Veröffentlichung zur Verfügung.
- RC18 `/crafting`: 710 passende profitable Rezeptzeilen auf der Stichprobe; `/professions`: 2.495 Rezepte mit Händlerindikator bei entsprechendem Einkauf. Beide Seiten öffentlich abrufbar, keine vollständige Browser-/Lastabnahme daraus abgeleitet. Momentaufnahme, keine Zahl als dauerhaft garantiert.

## Offene Releasegrenzen und nächste Prüfungen

- #10/#16/#17: Vollständiges spielweites Rezeptinventar, bestätigter Build-/Hotfixabgleich, die konkret fehlenden API-Mechaniken sowie der erste neue RC17/18-Direktimport inklusive Fehlercodes sind nicht verifiziert. Keine Fremdrezepte als Ersatz; regulären Scheduler abwarten.
- #56/#42: Keine vollständige Händler-, Drop- oder Fundortdatenbank. Nur belegte unbeschränkte Angebote automatisch kalkulierbar. Fehlende Bezugsdaten nicht als Nichtverfügbarkeit interpretieren.
- #14: Lokale Assets/Tooltips vorhanden, fehlende nicht verifizierte Metadaten bleiben transparent; vollständige visuelle Abdeckung nicht nachgewiesen.
- #19/#20: Begrenzte Kaufstaffel und Rekursion, kein globaler Markt-/Craft-Optimalitätsbeweis. Tatsächlicher Verkauf, Rufrabatte, Cooldown-Bereitschaft, Procs, Bindung und Lernvoraussetzungen nicht garantiert. Vollständige Spielmechanik-/Responsivabnahme offen.
- #12/#13/#15/#18/#21/#22/#23: Ausstehende Betreiber-, Last-, Ingame-Vergleichs-, Quell-, Watchlist-/KI-Live- und Gesamtabnahmekriterien in den jeweiligen Issues. Bestehende CI, lokaler Restore-Fixture-Nachweis und einzelne Live-Stichproben ersetzen diese nicht. Keine neue öffentliche Freischaltung, kein Schutzabbau, keine Secrets oder direkter Produktions-DB-Zugriff.

Die Kriterien sind im [Epic #8](https://github.com/Motrish/AuctionHouseRaidWatch/issues/8) und den verlinkten Issues nachzuhalten; keine Issues allein aufgrund dieses Status pauschal schließen.
