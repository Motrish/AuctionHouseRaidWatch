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
