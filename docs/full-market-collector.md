# Vollständiger Collector – Normalisierung (#13, Teil 1)

Dieser erste Teil ist eine rein deterministische Datenmodell-/Parser-Schicht.
Der bestehende Worker ruft ihn bewusst noch nicht auf. Die alte Markthistorie,
Katalog-Statistik und bestehende Datenerfassung ändern sich dadurch nicht.

* Jede valide Item-ID aus beiden Antwortlisten ist zulässig, auch wenn sie
  nicht im bisherigen 85-Item-Katalog vorhanden ist. Positive IDs, Mengen
  und Preise werden geprüft. Item-Attribute bleiben im kanonischen
  Variantenschlüssel erhalten.
* Regulärer Buyout bleibt der exakte Stack-Gesamtpreis. Commodities speichern
  den upstream-Stückpreis und dessen Gesamtbetrag. Der gerundete Stückpreis
  dient nur der Statistik; der spätere Crafting-Rechner muss reguläre
  unteilbare Stacks mit dem Gesamtbetrag berücksichtigen. Gebot-only bleibt
  erhalten, ist aber keine kaufbare Preisbeobachtung.
* Routen bilden getrennte Auktions-ID-Namensräume. Doppel-ID innerhalb einer
  Route wird abgewiesen. Identität/Menge/Gesamtpreis gleicher Listings mit
  übereinstimmender ID in beiden Routen sind ein Sicherheitskonflikt, der
  zu keiner neuen Beobachtung führen darf. Andere routeübergreifende ID-
  Kollisionen bleiben getrennt. Das Verhalten ist bewusst konservativ,
  bis reale Upstream-Namensräume und Overlap nachgewiesen sind.
* Bonuslisten und Modifier werden als vorläufige reihenfolgeunabhängige
  Identitätsbestandteile kanonisiert. Unbekannte Attribute bleiben vollständig
  erhalten; unbekannte Arrays bleiben geordnet. Die genaue Semantik wird mit
  echten, autorisierten Forever-Responses geprüft, bevor diese Daten für
  Variantenaggregation oder Live-Aufnahme verwendet werden.
* Der Fingerprint umfasst auch exakte Stackpreise und Gebote, Variantenschlüssel
  und Routen; er ist unabhängig von der Reihenfolge der Angebote. Fehlende
  oder fehlerhafte Listen lösen Fehler aus, nicht eine leere Marktbeobachtung.

Reproduzierbare lokale synthetische Messung (100.000 Angebote, 9.000 verschiedene
Item-IDs, Tracemalloc aktiv): 2,769 s Normalisierung; 2,475 s Fingerprint;
28,27 MiB zusätzliche Peak-Allokation (Fixture-JSON vor Messbeginn aufgebaut).
`PYTHONPATH=. python tests/benchmark_full_market.py --offers 100000`.
Das ist kein Live-Volumen-, End-to-End-, Netzwerk- oder Datenbankbenchmark.

**Ausstehend in #13:** Quellzeit je Route und Abrufzeit, sichere Haus-/
Fraktionsverifikation, Token-/429-/5xx-/Backoff-Tests, persistente
Full-Market-Snapshots und Angebotsstaffeln mit Retention, atomare Übernahme
unter Sperre, Performance-Messung mit autorisierter repräsentativer
Vollantwort und Ingame-Vergleich. Kein Live- oder produktiver Schalter in diesem PR.

## Teil 2: getrennte Quellzeiten und additive Persistenz

`full_capture.fetch_full_market` erzwingt EU / 2 / 111 / Alliance, ruft
bei jedem Vollmarkt-Abruf den konfigurierten Forever-Index ab und prüft
eindeutige Haus-ID und englische Fraktionsbezeichnung. Immer beide Routen;
HTTP Last-Modified wird pro Route getrennt vom lokalen Abrufzeitpunkt
gespeichert. Fehlende/ungültige Zeitstempel, Zeit in der Zukunft (über
5 Minuten Toleranz), falsche Haus-ID und unvollständige/malformed Payloads
werden abgewiesen. Ein HTTP 401 führt höchstens einmal zur Token-Erneuerung;
429/5xx/Transportfehler werden ohne aggressive Wiederholungen weitergegeben.
Live-Hauszuordnung und realer Payload bleiben noch separat nachzuweisen;
ein persistenter Backoff des Workers gehört zum späteren Integrations-Teil.

Migration 2 führt vier unabhängige Vollmarkt-Tabellen ein:

- `full_market_observations`: tatsächliche Änderungen mit getrennten
  Source-/Fetch-Zeiten, Routenfingerprints und vollständigen Inventarzahlen.
- `full_market_state`: letzter gültiger Stand und je Route persistente
  Watermarks. Auch unveränderte spätere Quellen bestätigen den Stand,
  ohne einen neuen Preispunkt zu erzeugen. Rückläufige Zeitstempel werden
  ignoriert; widersprüchliche Inhalte bei gleicher Quellzeit abgelehnt.
- `full_market_variant_history`: Variantenhistorie einschließlich
  kaufbarer Menge, Gebots-only-Menge, Listings und minimalem gerundetem
  Stückpreis. Noch keine vollständige Zeitreihen-/Marktstatistik (#15).
- `full_market_offers`: exakt ein zuletzt akzeptiertes vollständiges
  Rohangebotsbuch (unveränderte exakte Stack-Buyouts und Commodity-Stückpreise).
  Historische Variantenaggregate bleiben erhalten. Aufbewahrung weiterer
  Tage Rohdaten ist nicht nötig; der nächste Crafting-Rechner verwendet
  den letzten vollständigen Stand.

Alle Änderungen laufen gemeinsam unter PostgreSQL-Transaktion und dem
marktweiten Advisory Lock. COPY schreibt Aggregate und Rohdaten ohne
Expansion der Mengen; Raw-Retention wird erst nach vollständiger Übernahme
im selben Commit durchgeführt. Fehler führen zu einem Rollback auf den
vorherigen Stand. Neue IDs erfordern keine Metadaten. Altes Tabellenmodell,
Legacy-Worker und aktuelle Web-Ansichten bleiben unverändert.

Die neue Funktion wird **nicht automatisch von Worker/UI aufgerufen**.
Damit führen ein Code-Upgrade und der neue Tabellenbestand zu keiner
Live-Vollmarkterfassung. Nächster Teil: atomar geplante Aktivierung nach
Index-/Fraktions-/Live-Nachweisen, Worker-Scheduling/Retry und lesende
Integration mit dynamischem Katalog, ohne leeren oder alten Stand als
aktuelle Nullmenge auszugeben.

## Teil 3: persistente Jobplanung (weiterhin deaktiviert)

Migration 3 führt `full_market_job` für den isolierten Vollmarkt ein.
`run_full_job` verlangt ausdrücklich `approved=True`; ohne separate
Freigabe öffnet es weder die Datenbank noch eine HTTP-Verbindung.
Es wird **nicht** vom vorhandenen Worker aufgerufen. Ein zukünftiger
freigegebener Worker kann den Runner periodisch aufrufen; er entscheidet
anhand des persistenten `next_attempt`, ob ein Abruf fällig ist.

- Session-Advisory-Lock verhindert doppelte parallele Abrufe, auch während
  HTTP-Aufrufen, ohne eine offene DB-Transaktion zu halten.
- Vor der ersten Anfrage wird ein Running-Marker mit konservativer
  Wiederanlaufzeit (mindestens zehn Minuten bzw. Pollintervall)
  committed. Ein Prozess-/Verbindungsabbruch löst die Session-Sperre,
  aber nicht dieses Lease auf. Neustarts erzwingen also keinen Sofortabruf.
- Vollständige Speicherung und Erfolg/Watermarks werden atomar committed.
  Rückläufige Daten, ungültige Capture und Transportfehler markieren nur
  den Jobzustand; eine letzte gültige Marktbeobachtung bleibt erhalten.
- Standard-Erfolgsintervall wie bestehende Konfiguration 15 Minuten.
  Fehler-Backoff exponentiell bis sechs Stunden, nie schneller als das
  konfigurierte Intervall. 429 startet mindestens bei 30 Minuten;
  valides Retry-After (Sekunden oder HTTP-Datum) verlängert die Wartezeit
  konservativ bis sieben Tage. Kein unmittelbarer Retry bei 429/5xx.
- Diagnosedaten enthalten nur feste Fehlerkategorien und Zeitpunkte,
  keine API-Antworten, URLs, Schlüssel oder Exception-Bodies.

Native PostgreSQL-Regressionen testen 429-/5xx-Backoff und Reset, mehrere
Aufrufe vor Fälligkeit, Parallelaufrufe und Neustart nach simuliertem
Abbruch. Ein doppelt gesperrter bzw. ungeplanter Job darf keinen
Transport ausführen. Die bestehende Legacy-Erfassung bleibt unberührt;
für die spätere Aktivierung gilt das Live-Abnahmegate aus #13 weiterhin.
