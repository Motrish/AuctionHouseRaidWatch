# AuctionHouse – Grundlagen und Upgrade (Arbeitspaket #9)

> **Aktueller Stand RC18:** Die folgenden Entscheidungen dokumentieren den ursprünglichen Architektur-/Migrationsstand. Die Vollmarkt- und Berufscollector sind inzwischen implementiert und live beobachtet; alte `tracked_catalog`-Reihen bleiben historisch korrekt. Das isolierte Upgrade-/Restore-Runbook bleibt gültig, jedoch ist der aktuelle Migrationsledger über den Code zu prüfen (nicht nur Version 1). Siehe [README](../README.md) und [RC18 Status](rc18-release-status.md).

## Abgrenzung

Eigenständige Anwendung, festes Marktprofil `eu:2:111` (EU PvE Allianz). Die Zuordnung muss vor einem Live-Abruf weiterhin anhand des Blizzard-Index bestätigt werden. Keine importierten Daten anderer Märkte; keine Integration in fremde Anwendungen. Altmarktreihen werden nicht gelöscht oder umgedeutet. Der bisherige begrenzte Katalog bleibt bis #13 aktiv, ohne vollständige Marktdeckung vorzutäuschen.

Bestandsaudit gegen `524be02a23b326676a13067eb6e2c4c5344f5692`:

| Komponente | Befund / Entscheidung |
| --- | --- |
| `config.py`, `.env.example`, `blizzard.py` | Nur EU/Ruleset 2/Haus 111/Allianz konfigurieren; bisheriges Marktformat beibehalten, Indexprüfung erhalten. Live-Abnahme in #13. |
| `catalog.py`, `data/`, `crafting.py` | Legacy-Rezeptdatei inkl. Quellenattribution ausschließlich historisch; aktive Quellen nur Blizzard direkt (#14/#16/#19); keine zweite Anwendungs-DB. |
| `db.py`, `schema.sql` | Bestehende Tabellen/FKs unverändert. Neue Migration wird transaktional versioniert. Snapshot-Abdeckung explizit. |
| `worker.py`, `app.py`, API/CLI | Eigenständige Schnittstellen; Produktname aktualisiert, bestehende Routen und Datenstand kompatibel. |
| Templates, CSS, JS | Aktives Branding AuctionHouse; Design-Neubau in #11, bestehende isolierte Tooltip-Schnittstelle unverändert. |
| `compose.yaml`, Dockerfile, CI | Identität des Compose-Projekts, Service-Name, DB-Rolle und Volume absichtlich unverändert: kein neues leeres Volume durch Umbenennung. Hardening in #12. |
| historische `raidwatch-*` JS Nachrichten/Storage-Keys, DB-Advisory-Locks, Testumgebungsvariablen | Interne Kompatibilitätsidentifikatoren, keine fremde Integration; bewahren Browser-/Upgrade-/Synchronisationsverhalten. |
| README/Changelog | Produktbeschreibung bereinigt, alte öffentl. Preview-Grenzen und Herkunft der Daten weiterhin benannt. |

## Datenmodell und weitere Pakete

`schema.sql` ist die bestehende, additive Baseline. In `migrations.py` versionierte append-only Migrationen; innerhalb einer Transaktion und unter demselben Advisory Lock für Web/Worker. Eine angewandte Migration darf nie nachträglich geändert werden. Versionsname und SHA-256 werden geprüft; unbekannte neuere Migrationen blockieren einen nicht unterstützten Start. Neue Datenmodellpakete werden nicht vorgetäuscht:

- #13: Variante/Angebotsscope, Route/Quellzeit und Markttiefe. Altdaten dürfen nicht nachträglich Varianten oder volle Marktdeckung erhalten.
- #14: dynamische Itemidentitäten, Lokalisierung, Medien-Provenienz und Kategorien.
- #16: Rezeptidentitäten, Version/Skill/Reagenzien/Outputs sowie Herkunft und Importläufe.
- #15/#19: stabile API und Quellen-/Rezeptrevision pro neuer Kalkulation; bisherige historische Quotes bleiben unverändert.

Migration 1 ergänzt `snapshots.coverage`: `tracked_catalog` ist der Default (auch für alte Beobachtungen und den gegenwärtigen Collector), `full_market` nur für neue tatsächlich vollständig aufgenommene Snapshots. Die aktuelle API gibt den Scope im Snapshot mit aus. Kein Update historischer Werte, IDs, Quellenzeit, Fingerprints oder Rezeptquotes.

## Isolierter Upgrade-/Restore-Nachweis (Operator)

Nicht gegen Produktivdaten testen. `docker compose` hier ausschließlich in dedizierter Testkopie mit eindeutigem Compose-Projektnamen, eigener DB, eigenem Volume, eigenem Bind-Port und ohne Live-Schlüssel verwenden. Für einen später freigegebenen Upgrade-Vorgang zunächst Worker stoppen und Schreibzugriffe sperren. Der bestehende Projektname und die beiden DB-Umgebungsvariablen müssen erhalten bleiben; niemals `down -v` für bestehende Daten verwenden.

1. Version/Commit und PostgreSQL-Version der isolierten Altinstanz protokollieren. Mit `pg_dump -Fc --dbname="$TEST_SOURCE_DSN" --file=pre-upgrade.dump` eine logische Sicherung erstellen. Zugangsdaten über geschützte Umgebung/`.pgpass`, nicht im Repository oder Shell-History. `pg_restore --list pre-upgrade.dump` prüfen, Archiv verschlüsselt schützen.
2. In einer *separaten leeren* Testdatenbank mit `pg_restore --exit-on-error --no-owner --dbname="$TEST_RESTORE_DSN" pre-upgrade.dump` wiederherstellen. Keine Produktions-DSN. Anzahl und sortierte Prüfsummen von `snapshots`, `prices`, `recipe_quotes`, `analyses`, `news`, `events`, `event_checks` und deren Identität/Zeiten dokumentieren; etwa `COPY (SELECT row_to_json(t) FROM prices t ORDER BY snapshot_id,item_id) TO STDOUT`. `snapshots` für den Vorher-/Nachher-Vergleich auf die alten fünf Spalten projizieren. Keine vertraulichen Zeilen veröffentlichen.
3. Auf der wiederhergestellten Testinstanz `python -m auctionhouse.cli init` zweimal ausführen; erwarteter Scope `tracked_catalog`, eine Ledger-Zeile Version 1 und identische historische Zeilen. Tests und Read-only-Compose-Smoke prüfen.
4. In einer wegwerfbaren Testkopie den Fehlermigrationsfall aus der PostgreSQL-Regression ausführen: DDL-Änderung und Ledger-Eintrag müssen zurückgerollt werden. Der eigentliche Backup-Restore wird zusätzlich anhand einer separaten frisch restaurierten Testdatenbank nachgewiesen; Ergebnis und Zeit festhalten.
5. Rollback nach bereits veröffentlichter Migration: keine Schema-Spalten manuell löschen, keine unbekannte neuere Schema-Version überschreiben. Auf passende Altanwendung und isoliert verifizierte Sicherung wechseln; neue Beobachtungen seit Sicherung nur nach bewusstem, dokumentiertem Recovery-Entscheid. Der bisherige v0.1.9-Collector schreibt weiterhin mit expliziter Spaltenliste, daher ist die neue Scope-Spalte mit Default kompatibel.

Erst nach erfolgreicher CI und separatem Restore-Nachweis darf die Migration als technisch abgenommen gelten. Produktivfreigabe bleibt dem Operator vorbehalten.
