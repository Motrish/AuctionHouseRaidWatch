# AuctionHouse 2.0 – Release Candidate 18

Eigenständiges, deutschsprachiges Auktionshaus für **WoW Forever, EU PvE Allianz** (Ruleset 2, Haus 111). [Live-Instanz](https://ah.motrish.de) · [Epic #8](https://github.com/Motrish/AuctionHouseRaidWatch/issues/8) · [Änderungen](CHANGELOG.md)

## Aktueller Funktionsumfang

- **Markt:** Beide offiziellen Blizzard-AH-Routen (regulär und Commodities), dynamische Item- und Variantenidentitäten, Suche, Filter, Angebotsstaffeln und Zeitreihen. Angebotspreise sind keine nachgewiesenen Verkaufspreise.
- **Berufe:** Direktes Blizzard-Forever-Rezeptinventar mit Revisionen, Reagenzmengen, Ausgabe, Ausbeute, Rezeptdetails und Rückwärtsverwendung. Keine UmbralMarket-Marktdaten oder Wowhead-Rezeptmechanik. Fehlende Felder und Quarantäne bleiben sichtbar; kein Anspruch auf vollständiges Spielinventar.
- **Crafting:** Materialkosten/Craft, Kosten/Stück, AH-Angebotspreis, modellierter Nettoerlös, Gewinn und ROI. Direkter Reagenzienkauf und begrenzte alternative Herstellung im Detailrechner. Abklingzeit-/Transmutationsrezepte nicht als unbegrenzt wiederholbare Zwischenprodukte behandeln.
- **Händler:** Separat lokal belegte, kleine Forever-Händlerliste mit NPC, Ort, Preis, Packungsgröße, Fraktion/Bestand, Einschränkung und Quelllink. Nur bestätigte frei zugängliche Angebote kalkulieren; unbekannter Bestand oder Preis bedeutet nicht Nichtverfügbarkeit. Preise sind Referenzen ohne persönliche Rufrabatte.
- **Bezugsquellen:** Separat gepflegte Fakten in `auctionhouse/data/acquisition.json` und `vendor_offers.json`. Wowhead Forever ist ein externer Link beim bewussten Klick und eine belegte Bezugs-/Medienreferenz, keine Markt- oder Rezeptmechanikquelle.
- **Beobachtung:** Browserlokale Watchlist mit Varianten und Preisgrenzen, frische Snapshot-Alarme; keine serverseitigen Benachrichtigungen. Blueposts/optionale KI sind von der Preis- und Rezeptberechnung getrennt.

### Lokale Icons und Tooltips

`asset-worker` und Metadaten-/Rezeptworker laden Medien serverseitig, prüfen die Identität und speichern lokale Binärdaten bzw. Metadaten in PostgreSQL. Die Website liefert Icons über `/assets/items/<id>` und `/assets/recipes/<id>` aus; fehlende Icons erhalten einen lokalen Platzhalter. Tooltip-Texte und Item-Vorschauen kommen aus lokal gespeicherten Daten, mit sichtbarer Unbekannt-Kennzeichnung bei fehlenden Feldern. Alte Wowhead-Widget- und CDN-Browser-Einbettungen sind entfernt. Ein Aufruf, Hover oder Fokus verursacht keine externen Ressourcenabrufe im Browser. Hintergrundworker nutzen erlaubte Upstreams, einschließlich lokal zwischengespeicherter Forever-Icon-Fallbacks. Externe Wowhead-Quellseiten werden ausschließlich bei aktivem Klick geöffnet.

### Preisberechnung

Brutto = niedrigster aktueller AH-Angebotspreis der unveränderten Produktvariante × garantierte minimale Ausbeute. Netto = Brutto abzüglich eingestellter AH-Gebühr, ganzzahlig in Kupfer. Gewinn = Netto − Materialkosten; ROI = Gewinn / Materialkosten, sofern positiv bepreist. Kaufkosten berücksichtigen komplette reguläre AH-Stapel, teilbare Commodities und ganze nachgewiesene Händlerpackungen. Bis 256 benötigte Einheiten pro Reagenz wird die günstigste Kombination innerhalb der begrenzten 250 AH-Angebote und eines belegten Händlerangebots ermittelt; für größere Mengen eine begrenzte Heuristik. Die Detailrechnung kann Restmengen in diesem Plan wiederverwenden. Rekursion und Markttiefe sind begrenzt; kein globaler Optimierungsbeweis. Fehlende, alte oder nicht verifizierte Mechanik darf nicht zu fiktiven Nullkosten/Erlösen führen. Gebühren, Gebührenhöhe, persönliche Rufrabatte, Deposit, Lernvoraussetzungen, Procs, Zeit und Verkaufserfolg sind keine pauschal garantierten Spielwerte.

## Installation und Upgrade

```bash
git clone https://github.com/Motrish/AuctionHouseRaidWatch.git
cd AuctionHouseRaidWatch
cp .env.example .env
chmod 600 .env
# In .env selbst POSTGRES_PASSWORD und eigene Blizzard-Anwendungsdaten setzen.
docker compose up -d --build
docker compose ps
docker compose logs -f worker recipe-worker asset-worker
```

Der Stack startet Web, Marktworker, Assetworker, Rezeptworker und PostgreSQL 17. **Bei Updates bestehende .env, Compose-Projektidentität und PostgreSQL-Volume erhalten.** Kein `docker compose down -v` an einer bestehenden Instanz. Additive, transaktionale Migrationen mit geprüftem Versionsledger; Sicherung/Restore und Upgrade siehe [Runbook](docs/architecture-2.0.md). Historische Altmarktreihen bleiben `tracked_catalog`, neue validierte Vollmarktbeobachtungen `full_market`.

Bei bestehendem Auto-Pull erst das Ende eines laufenden Rezeptimports abwarten (`/system`), um unnötige Unterbrechungen zu vermeiden. Keine Schlüssel in Git, Chat oder Browser. PostgreSQL hat keinen veröffentlichten Host-Port. Web lauscht standardmäßig auf Loopback (8091); bei externem Reverseproxy private Host-IP und ACL/Firewall, TLS und Rate-Limits setzen. Lesefreischaltung bleibt Betreiberentscheidung; die Leseseiten haben keinen allgemeinen Benutzerlogin. Geschützte Operator-Anleitung siehe [Operator-Sicherheit](docs/operator-security.md).

## Abrufe und Konfiguration

| Einstellung | Default | Zweck |
| --- | --- | --- |
| `AH_FULL_MARKET_ENABLED` | `true` | Direkter Vollmarkt nur EU PvE Allianz |
| `AH_MARKET_REFRESH_MINUTES` | 5 | Markt-Abrufintervall |
| `AH_METADATA_WORKERS` / `AH_METADATA_BATCH` / `AH_METADATA_RPS` | 8 / 160 / 8 | Begrenzte Item-Metadaten-Parallelität / IDs pro Runde / Abrufstarts je Sekunde |
| `AH_RECIPES_ENABLED` | `true` | Direkter Blizzard-Rezeptabgleich |
| `AH_RECIPE_WORKERS` / `AH_RECIPE_RPS` | 6 / 6 | Begrenzte Rezept-Parallelität und Abrufstarts je Sekunde |
| `AH_RECIPE_REFRESH_HOURS` | 6 | Zusätzlicher periodischer Abgleich |
| `AH_RECIPE_REQUEST_BUDGET` | 5000 | Maximaler Requestbudget je Capture |
| `WOW_ITEM_LOCALE` | `de_DE` | Lokalisierung, englische API-Metadaten getrennt |
| `AI_PROVIDER` | `none` | KI optional und nicht Voraussetzung |

Rezeptworker: initialer Abgleich, zusätzlicher periodischer Abgleich, täglicher Slot 03:00 Europe/Berlin und wöchentliche Vollabgleichplanung. Kein offiziell verifizierter inkrementeller Forever-Endpunkt; auch tägliche Läufe traversieren das API-Inventar. Fehler, Retry-After und Budgetgrenzen respektieren; letzte validierte Revision bleibt erhalten. Erhöhte Abrufrate garantiert keine häufigere Blizzard-Veröffentlichung. Details in [Rezeptimport](docs/recipe-import.md) und [Marktcollector](docs/full-market-collector.md).

```bash
# Read-only Planung (Operator auf eigener Instanz):
docker compose exec recipe-worker python -m auctionhouse.cli recipe-sync
# --apply startet ausschließlich einen tatsächlich fälligen Lauf unter bestehenden Gates.
```

## Seiten und API

| Seite | Zweck |
| --- | --- |
| `/items`, `/items/<id>` | Markt und Itemdetails, Varianten, Quellen, Reagenzverwendung |
| `/professions`, `/recipes/<id>` | Rezeptübersicht, Materialkosten, Detailrechner |
| `/professions?mechanics=1` | Quarantänisierte Rezeptmechaniken; Fehlergründe nach neuer gültiger API-Veröffentlichung |
| `/crafting` | Gewinnranking, Abklingzeiten getrennt |
| `/watchlist` | Lokal gespeicherte Beobachtungsliste |
| `/news`, `/events/<id>` | Blueposts und Ereignisstudien |
| `/system`, `/system/diagnostics` | Sanitisiertes Importprotokoll, Markt-/Rezeptstatus, Abdeckung, Version |
| `/healthz` | DB-/Schema-Healthcheck |

Read-only APIs: `GET /api/v2/items`, `/api/v2/items/<id>`, `/api/v2/recipes`, `/api/v2/recipes/<id>`, `/api/v2/watchlist`; die v1-Kompatibilitäts-APIs bleiben vorhanden. Manuelle Analyseanforderungen `POST /api/v1/items/<id>/analysis` sind nur nach authentifiziertem Operatorzugriff und Origin-/Body-Prüfung zulässig; kein automatischer kostenpflichtiger Aufruf durch bloßen Itemseitenbesuch.

### Optionale KI und Ereignisse

`AI_PROVIDER=none|nvidia|google|openai`, `AI_MODEL` und passender Key ausschließlich serverseitig. Tagesbudget (UTC), deduplizierte Queue, Modell-/Snapshot-Cache und Backoff. `docker compose exec worker python -m auctionhouse.cli ai-status` löst keinen Modellaufruf aus; `ai-test` ist ein echter, kostenpflichtiger Aufruf, nur bewusst durch einen Operator. Fehlende oder ausgefallene KI beeinträchtigt die numerischen Markt- und Rezeptansichten nicht.

Offizielle Forever-Blueposts und Hotfixes: begrenztes Polling, bestätigte Staff-Marker, Quelllinks und Revisionen; historische Prognosen und Checkpoints bleiben unverändert. Ereignisstudie ohne automatische Kausalbehauptung. Aktivierung muss durch bestätigte Quelle belegt sein.

## Qualität und Releasegrenze

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python -m unittest discover -s tests -v
# PostgreSQL-Integration ausschließlich gegen eigene isolierte Testdatenbank:
# RAIDWATCH_TEST_DATABASE_URL=postgresql://raidwatch:test@localhost:5432/raidwatch_test python -m unittest discover -s tests -v
```

GitHub Actions prüfen Push **und** Pull Request: Unit/PostgreSQL 17, isolierter Upgrade-/Restore-Nachweis, Browser-/Compose-Regression, Dependency-Audit, statische Sicherheitsprüfung, Secret-Scan. Vor Merge: exact Head/Main, hinter main=0, mergeable, Reviewthreads und vorhandene Regeln verifizieren; acht Push-/PR-Checks erfolgreich, anschließend Main-CI und kurzer Auto-Pull-Livenachweis. [CI-Gates](docs/ci-security-gates.md). Kein stilles Umgehen von Regeln; aktueller Branchschutz und vollständige Produktionsbetriebsabnahme separat prüfen.

Siehe [RC18 Status und offene Nachweise](docs/rc18-release-status.md). Spielweite Rezept-/Händlerabdeckung, bestätigte Build-/Hotfix-Zuordnung, persönliche Spiel-/Verkaufsmechaniken und alle offenen Epic-Abnahmekriterien sind nicht allein anhand einer API-Anzahl abgeschlossen.
