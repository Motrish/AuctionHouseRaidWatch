# AuctionHouse 2.0 – Release Candidate 2

**Stand: 30.12.2026.** Eigenständiges WoW-Forever-Auktionshaus, EU PvE Allianz. Live-Daten ausschließlich direkt aus Blizzard; kein UmbralMarket-Datenfeed.

## Betrieb und Upgrade

Bestehende .env und PostgreSQL-Volumes unverändert behalten. `docker compose up -d --build` erstellt Web, Marktworker und separaten Rezeptworker. Migration 5 ist additiv; bisherige historische Tabellen bleiben erhalten. Vor einem Downgrade muss der ältere Code die neue Migration kennen oder eine separat gesicherte Datenbank wiederhergestellt werden. **Kein** unkontrolliertes Löschen eines Volumes. Die vorhandenen Blizzard-Zugangsdaten werden serverseitig wiederverwendet.

- Metadaten: bounded queue, höchstens 48 IDs pro Minute und 25 s Bearbeitungszeit pro Batch (ein bereits begonnener Item-Abruf kann länger dauern); 429-Retry-After wird gespeichert. /system zeigt Sprach-/Icon-Abdeckung und ungeprüfte IDs.
- `AH_FULL_MARKET_ENABLED=true` (Standard): vollständige EU-PvE-Allianz-Aufnahme mit beiden Routen und validiertem Index, bestehender Polling-Takt.
- `AH_RECIPES_ENABLED=true` (Standard): dedizierter Worker, initialer Abgleich und täglich 03:00 Europa/Berlin; sonntags Vollabgleich. Da kein verifizierter inkrementeller API-Endpunkt bekannt ist, wird auch beim täglichen Lauf das offizielle Inventar traversiert. `AH_RECIPE_REQUEST_BUDGET=5000` begrenzt Abrufe; 350 ms Mindestabstand; Fehler verzögern den nächsten Versuch. `docker compose exec recipe-worker python -m auctionhouse.cli recipe-sync` zeigt die Planung read-only; mit `--apply` wird nur ein tatsächlich fälliger Lauf gestartet (kein Umgehen von Lock/Retry-After).
- Beide Schalter können einzeln auf `false` gesetzt werden. Keine zusätzliche Quelle, keine erfundenen Daten. Bei Fehlern bleibt der letzte gültige Stand.
- `/system`: Abdeckung, Importstatus, letzter Erfolg, Retry-Zeit, Rezeptänderungen sowie begrenztes, sanitisiertes Direktimport-Protokoll (JSON: `/system/diagnostics`); `/items`, `/professions`, `/watchlist` und `/api/v2/items`, `/api/v2/recipes` (paginierte Daten), `/api/v2/items/<id>`, `/api/v2/recipes/<id>`. Watchlist lokal im Browser.
- Live-API-Verfügbarkeit und tatsächliche Spielabdeckung sind separat zu prüfen. Rezeptmechanik ohne offizielle Feldwerte bleibt unbekannt; keine Schätzung von Trainer-/Dropquellen. Rechner verwendet begrenzte Angebotsstaffel, unteilbare Auktionsstapel, konservative Ausbeute, konfigurierbare Gebührenannahme, begrenzte Rekursion (kein globaler Optimalitätsbeweis). Alte Rezepte sind nicht aktiv.

---

# AuctionHouse · v0.1.9 Preview

Eigenständiges WoW-Forever-Marktdashboard im Umbau zur vollständigen AuctionHouse-2.0-Plattform. Bis zur Abnahme der neuen Markterfassung bleibt die Erfassung auf den bisherigen Itemkatalog begrenzt. **EU PvE Allianz** (Ruleset 2, AH 111, Community-Dokumentation). Öffentliche Domain geplant: `https://ah.motrish.de`. Noch keine Authentifizierung: nur im vertrauenswürdigen Netz betreiben.

## Start

```bash
git clone https://github.com/Motrish/AuctionHouseRaidWatch.git
cd AuctionHouseRaidWatch
cp .env.example .env
chmod 600 .env
# POSTGRES_PASSWORD sowie BLIZZARD_CLIENT_ID / BLIZZARD_CLIENT_SECRET setzen
# optional AI_PROVIDER (nvidia/google/openai), AI_MODEL und passenden API-Key setzen
docker compose up -d --build
docker compose ps
docker compose logs -f worker
```

Der Stack startet Web-App, Worker und PostgreSQL 17 mit persistentem Volume. Ohne Blizzard-API-Key sind die Datenansichten leer; ohne KI-Key funktioniert die Statistik unabhängig. Kein Demo-Datenbestand wird eingeschleust.

Web-App: Port 8091, standardmäßig ausschließlich Loopback. Falls Nginx Proxy Manager auf einem anderen Host läuft, `APP_BIND_ADDRESS` auf die interne Host-IP setzen und Firewall/ACL auf das Proxy-/VPN-Netz begrenzen. NPM: HTTP-Backend <interne Host-IP>:8091, TLS für ah.motrish.de, Access List/Firewall **vor** einer öffentlichen Freigabe. Die Web-App ist ohne Login und der Item-KI-Endpunkt ist absichtlich nur aus einer gleich-originären Webseite aufrufbar; dies ersetzt keine Authentifizierung. `APP_PUBLIC_ORIGIN` muss exakt der Browser-Origin entsprechen (für lokalen Test z. B. http://localhost:8091). PostgreSQL wird nicht veröffentlicht. Keine Schlüssel in Git oder Frontend.

## Markt / Daten

- Abruf standardmäßig 15 Minuten, beide Forever-AH-Routen (regulär + commodities). OAuth Client Credentials, Indexprüfung gegen Fraktion. Der Marktscope ist fest auf EU PvE Allianz begrenzt; abweichende Umgebungswerte werden beim Laden abgelehnt. Die Zuordnung wird vor dem Abruf gegen den Forever-Index geprüft.
- Preise in ganzzahligen Kupferbeträgen; Buyout/Stack wird auf Kupfer je Stück aufgerundet; Gebote ohne Buyout werden ignoriert. Angebotspreis, kein Verkaufspreis.
- Mengen-gewichteter Median als Marktpreis; MAD und 50%-Untergrenze kennzeichnen außergewöhnlich günstige Einheiten separat. Ein Kaufziel mit nennenswerter Marktmenge wird nicht anhand des Minimalpreises bewertet.
- Keine neue Beobachtung bei unverändertem Fingerprint (außer bei neuen Katalog-/Rezeptdaten) oder rückläufigem bekannten Source-Timestamp; Quellenzeit und Abrufzeit getrennt. Keine neuen Empfehlungen bei alten Beobachtungen. Daten bleiben langfristig in PostgreSQL.
- 7-Tage-Referenz und Mindeststichprobe gegen Fehlinterpretation; Rohauktionen werden nicht dauerhaft archiviert.
- Versionierter Bootstrap-Katalog mit 85 beobachteten Items; Preise ausschließlich aus eigenen Blizzard-AH-Snapshots (EU PvE Allianz). Der alte UmbralMarket-Rezeptbestand bleibt ausschließlich für reproduzierbare historische Signaturen und Tests erhalten und ist aus aktiven Ansichten und neuen Herstellungskosten entfernt.
- Rezeptdaten künftig ausschließlich aus Blizzards offizieller Forever Game Data API. Der isolierte Direktabruf ist vorbereitet; echte Forever-Verfügbarkeit, Feldumfang und vollständiger Import müssen mit einer registrierten Testanwendung nachgewiesen werden. Kein Drittanbieter-Fallback, keine erfundenen Rezepte oder Herstellungskosten. Siehe [Rezeptquellen und Direktabruf](docs/recipe-import.md).
- Community-API-Referenzen: [Hauszuordnung](https://us.forums.blizzard.com/en/blizzard/t/wow-forever-auction-api-what-do-the-5-sets-of-auction-house/60822), [AH-Routen](https://blizzard.pinta.land/forever/auctions/), [NIST MAD](https://www.itl.nist.gov/div898/software/dataplot/refman2/auxillar/mad.htm).

## Sprache

Die Oberfläche und KI-Berichte sind deutsch. `WOW_ITEM_LOCALE=de_DE` ist der Standard; `en_GB` zeigt englische Gegenstandsnamen. Deutsche Kataloganzeigen sind als nicht API-verifizierte Übersetzungen gekennzeichnet, bis der Worker den entsprechenden Namen aus der lokalisierten statischen Forever-API bestätigt hat. Der Worker lädt bis zu acht Namen alle 15 Minuten, speichert sie separat in PostgreSQL und behält bei 404/fehlender Übersetzung den Katalog oder einen früher bestätigten Namen. Die Item-ID und die gesamte Preis- bzw. Ereignishistorie bleiben unverändert. Englische Originalnamen bleiben durchsuchbar. Original-Bluepost-Titel werden nicht als offizielle deutsche Übersetzungen ausgegeben.

## Marktfilter und Item-Tooltips

Marktübersicht: Kategorien und Gegenstände als Icon-Buttons mit deutschen Namen, einzeln auswählbar. Suche, Kategorie und Item lassen sich kombinieren; „Alle Gegenstände“ hebt den Itemfilter auf. Die Gegenstandsdetailseite bleibt über den Item-Link erreichbar. Der Preisverlauf im Dashboard verwendet ebenfalls Kategorie- und Item-Buttons statt Dropdowns.

Alle 85 beobachteten Item-IDs sind im versionierten Katalog `auctionhouse/data/forever_icons.json` den originalen Forever-Icon-Dateinamen zugeordnet (Wowhead Tooltip-API, `dataEnv=16`, englischer Name und ID geprüft). Grafiken werden direkt von Wowheads Bild-CDN geladen, ohne Skripte oder Zugangsdaten. Die Kategorie-Icons sind echte repräsentative Gegenstände, die Reset-Optionen verwenden das Icon eines kleinen braunen Beutels. Der Worker lädt weiterhin verifizierte Blizzard-Medien als Alternative und lokalisiert Beschreibungen/Qualität. Fehlgeschlagene Bilder werden ausgeblendet statt durch falsche Symbole ersetzt. Die Icon-Auswahl ist unabhängig vom Wowhead-Tooltip-Schalter; die Thumbnail-Abfragen teilen nur Icon-Dateinamen und IP-Adresse mit dem CDN, ohne Referrer. Keine Datenbankmigration erforderlich.

### Wowhead Forever (primär)

Standardmäßig zeigt die App beim Überfahren oder Tastaturfokus ausschließlich den originalen Wowhead-Tooltip mit WoW-Icon in einer transparenten, frei positionierten Sandbox. Die Datenumgebung wird explizit auf Forever (16) gesetzt. Bei `WOW_ITEM_LOCALE=de_DE` wird zuerst Deutsch, dann Englisch innerhalb derselben Forever-Datenbank versucht. Der lokale Tooltip erscheint ausschließlich bei deaktiviertem Wowhead, nicht geladenem Skript, unbekannten IDs, blockiertem Netzwerk oder Widget-Fehler (spätestens nach 10 Sekunden Ladezeit). Es gibt keinen zusätzlichen Anwendungsrahmen oder Marktpreis im originalen Tooltip. Item-Icons und Filter bleiben eigenständig; kein API- oder KI-Aufruf wird durch Hover ausgelöst.

Icons werden serverseitig durch den separaten `asset-worker` abgerufen und in PostgreSQL dauerhaft gespeichert. Die Website liefert ausschließlich lokale Ressourcen über `/assets/items/<id>` aus. Fehlende Bilder erhalten einen lokalen Platzhalter; der HTTP-Aufruf löst keinen externen Abruf aus. Item-Tooltips verwenden nur vorhandene lokale Blizzard-Metadaten. Die frühere Wowhead-Widget-Option hat keine Wirkung mehr. Bereits verifizierte Forever-Katalogicons dienen als serverseitiger Fallback, nicht als Rezeptdatenquelle.

`AH_MARKET_REFRESH_MINUTES` (Standard 5) ersetzt den alten Standard von 15 Minuten; abweichende alte `AH_POLL_INTERVAL_MINUTES`-Werte werden weiterhin berücksichtigt. Metadaten: 8 Worker, bis 160 IDs pro Runde und 8 Requeststarts/s; Rezepte: 6 Worker, 6 Starts/s, alle 6 Stunden plus täglicher Slot. Konfigurierbar über .env, mit begrenzten Parallelbatches und Retry-After. Eine häufigere Abfrage garantiert keine häufigere Veröffentlichung durch Blizzard. `/crafting` vergleicht direkt gekaufte Reagenzien, Einzelstückkosten, AH-Angebotspreise, Netto-Modellerlös, Gewinn und ROI je Craft. Unvollständige Mechaniken und fehlende Preise bleiben erkennbar.

Der optionale Live-Browsertest prüft einen klassischen Verbrauchsgegenstand und einen Forever-spezifischen Verbrauchsgegenstand; die deterministischen CI-Tests prüfen die Einbettung und Fallbacks auch ohne Netzwerk. Der externe Widget-Renderer ist nicht unter unserer Kontrolle; bei Änderungen bleibt der lokale Tooltip erhalten.

## KI

`AI_PROVIDER=none|nvidia|google|openai`, `AI_MODEL` entsprechend dem eigenen API-Zugang; alle Keys bleiben serverseitig. Modellwechsel hat eigene Analyse-Caches. Gemeinsames tägliches Aufruflimit (UTC, nicht Tokenlimit); Aufrufe zählen auch bei Fehlern. Marktintervall 30 Minuten, identische Snapshots werden nicht erneut kostenpflichtig analysiert. Itemanalysen werden beim Öffnen in die persistent deduplizierte Queue gestellt, wenn aktuelle Daten und KI vorhanden sind. Antworten werden validiert; keine frei formulierten Nutzerprompts, kein KI-Toolzugriff auf DB oder Netzwerk. Nicht unterstützte Modelle/ungültige JSON-Antworten werden in Diagnose sichtbar.

Die Systemdiagnose zeigt fehlendes Modell bzw. fehlenden Anbieter-Key, ohne Zugangsdaten offenzulegen. Prüfen (ohne einen KI-Aufruf auszulösen):

```bash
docker compose exec worker python -m auctionhouse.cli ai-status
```

Echter API-Verbindungstest (zählt als ein Aufruf des konfigurierten Anbieters; kein Marktbericht):

```bash
docker compose exec worker python -m auctionhouse.cli ai-test
```

## Blueposts / Marktgedächtnis

Offizielle Forever-US-Forum-Kategorie und offizieller rollender Hotfix-Artikel. Nur Posts mit explizitem Staff-Marker. Bounded polling (12 Themen und bis zu 20 letzte Beiträge): kein Anspruch auf eine vollständige Historie. Quelle wird verlinkt; Beitragstext bleibt im Backend. Inhaltsänderungen erzeugen neue Revisionen. Gleiche Themen und wiederholte Textabschnitte werden quellenübergreifend verknüpft; die KI erhält nur neue Abschnitte. Wortlautbasierter Abgleich ignoriert Formatierung, nicht geänderte Zahlen oder andere Formulierungen. Originalquellen, vorherige Prognosen und Checkpoints bleiben erhalten. Klassifizierte Ereignisse erhalten unveränderte Prognosen; Datenlage und nachträgliche Prognosen werden gekennzeichnet. Ähnliche abgeschlossene Ereignisse, auch Null-Effekte, dienen dem späteren KI-Kontext.

Checkpoints: 1h vor Ankündigung und +1h/+6h/+24h. Erst bei verifiziertem Inkrafttreten zusätzlich 1h davor sowie +1h/+6h/+24h/+72h/+7T. Ausschließlich historische Daten bis zur jeweiligen Zeitgrenze. Fehlt ein bestätigter exakter Zeitpunkt, bleibt die Aktivierung offen. Als vertrauenswürdiger Operator kannst du ihn aus einer bestätigten Quelle nachtragen:

```bash
docker compose exec worker python -m auctionhouse.cli confirm-effective EVENT_ID 2026-12-17T22:00:00Z
```

KI-Auswertungen sind getrennt von der numerischen Ereignisstudie persistent; bei erschöpftem Budget bleiben Reviews ausstehend. Marktreaktionen werden nicht automatisch als kausal belegt. Bereits vergangene Ereignisse und Prognosen sind sichtbar, werden nicht als Live-Vorhersagen ausgegeben.

## Eigenständige API

- `GET /api/v1/items`: aktuellste normalisierte Preise, Herstellungsschätzungen je Rezept, Markt- und Datenstand
- `GET /api/v1/items/{id}/history?days=7`: Zeitreihe, 1/7/30/90/365 Tage
- `POST /api/v1/items/{id}/analysis`: gleich-originäre Queue, kein Nutzerprompt
- `GET /healthz`: DB/Schema-Prüfung

Config, Collector, Analyse, Datenbank und Webadapter sind getrennt. Die Anwendung nutzt ausschließlich ihre eigene Konfiguration und PostgreSQL-Datenbank.

## Upgrade und Datenabdeckung

[Upgrade-/Restore-Runbook und Architektur](docs/architecture-2.0.md). Alte und weiterhin katalogbegrenzte Snapshots werden als `tracked_catalog` markiert. Erst ein nachgewiesener vollständiger Import darf den neuen Status `full_market` setzen. Compose-Projektname, Dienstname, Datenbankbenutzer und persistentes Volume bleiben aus Upgrade-Kompatibilitätsgründen unverändert.

## Tests / Releasegrenze

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python -m unittest discover -s tests -v
# Integrationstests nur gegen separate Testdatenbank:
# RAIDWATCH_TEST_DATABASE_URL=postgresql://raidwatch:test@localhost:5432/raidwatch_test python -m unittest discover -s tests -v
```

CI startet eine separate PostgreSQL-17-Testdatenbank, baut das Docker-Image und prüft den Read-only-Compose-Start. Dieser erste Release ist ein entwicklungsfähiger Preview-Stand: kein authentifizierter Live-Test mit deinem Blizzard/AI-Zugang, keine Live-Überprüfung von ah.motrish.de, kein vollständiger Forever-Itemkatalog und keine produktive Freigabe. Die Live-API-Quellen sind community-dokumentiert; ein Fehler wird sichtbar, nicht durch simulierte Preise maskiert.

### Bezugsquellen & Reagenzverwendung

Itemdetails verlinken die deutsche Wowhead-Forever-Seite per Item-ID. Rezeptseiten nutzen eine bestätigte Zauber-ID bzw. die Suche nach Rezeptname, niemals die Blizzard-Rezept-ID als Zauber-ID. Die lokal gepflegten, kleinen und belegten Bezugsnotizen in `auctionhouse/data/acquisition.json` sind von Blizzard-Rezeptmechanik getrennt; sie enthalten keine kopierten Loot-Tabellen, Preise oder Zutaten. Fehlende Quellen werden ausdrücklich gekennzeichnet. Die Rückwärtssuche nutzt die letzte erfolgreich publizierte Blizzard-Rezeptrevision und zeigt jede exakte Reagenzmenge getrennt von hergestellten Items. Kein Scraping, kein Cross-Site-Loading, keine Aussage vollständiger Spielabdeckung.
