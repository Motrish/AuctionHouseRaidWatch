# CI- und Sicherheitsgates (#12, Teil 2)

Ausgangsbestand vor diesem Arbeitspaket: öffentliche Repository-Sichtbarkeit,
`main` ohne aktiven Branchschutz/Ruleset, bestehende CI prüft Unit-Tests, native
PostgreSQL-17-Tests, Upgrade/Backup-Restore, Node-Syntax, Docker-Compose und
deterministische Browser-Fixtures. Separate Live-Probes sind optional und
stellen **keine** Live-Abnahme dar.

Zusätzlich zum unveränderten CI-Workflow werden auf **Push und Pull Request**
drei unabhängige Fehler-blockierende Checks ausgeführt:

| Check | Werkzeug | Abnahmekriterium |
|---|---|---|
| security-static | Bandit 1.9.4 | Keine Findings mit mindestens mittlerer Schwere und mittlerer Konfidenz in `auctionhouse/` |
| dependency-audit | pip-audit 2.10.1 | Keine bekannten Advisories der aufgelösten Laufzeitabhängigkeiten einschließlich Transitiven; Fehler bei Auflösung/Audit werden nicht ignoriert |
| secret-scan | Gitleaks CLI 8.30.1 | Kein Secret-Finding in erreichbarer Historie und Checkout; vollständige Redaktion der gefundenen Werte |

Die Scanner werden in isolierten, kurzlebigen Actions-Jobs ohne
Produktionsgeheimnisse ausgeführt. Checkout- und Python-Actions sind auf
verifizierte Commit-SHAs gepinnt; Gitleaks ist auf Release und SHA-256 des
offiziellen Linux-x64-Archivs gepinnt. Keine automatischen Ausnahmen,
kein `continue-on-error`, keine globalen Suppressions, keine Secret-Reports
mit vollständigen Werten oder Upload solcher Reports als Artefakt. Bei
einem echten Secret muss dieses widerrufen/rotiert werden; eine gezielt
dokumentierte False-Positive-Freigabe darf nur anhand belegter Fixture-
Identität erfolgen. Dependency-Advisory-Ausnahmen benötigen eine
ausdrückliche, zeitlich begrenzte Entscheidung – keine automatische Ausnahme.

Die Scans ergänzen die Sicherheitsregressionen; sie sind keine Zusicherung
vollständiger Sicherheitsfreiheit. Die Advisory-Datenbank und die
Beschaffung der Scanner sind externe CI-Abhängigkeiten; ohne erfolgreich
abgeschlossenen Audit kein grünes Gate. Live-Blizzard-/Wowhead-Verfügbarkeit
ist weiterhin kein Build-Input.

Vorgesehene Pflichtchecks nach erfolgreicher erstmaliger Registrierung:
`tests`, `security-static`, `dependency-audit`, `secret-scan`.
Branchschutz streng auf aktuellen `main`, CI-Checks exakt von GitHub
Actions, kein Bypass, PR statt direkter Main-Push. Vor Aktivierung den tatsächlichen
Statuscheck-Namen aus erfolgreichen Runs verifizieren; bis dahin sind
die Checks über das dokumentierte Merge-Verfahren verbindlich zu prüfen.
Dieser PR allein aktiviert keinen serverseitigen Branchschutz und keine
öffentliche Freischaltung.

Referenzen: [Bandit](https://bandit.readthedocs.io/),
[pip-audit](https://github.com/pypa/pip-audit),
[Gitleaks Release 8.30.1](https://github.com/gitleaks/gitleaks/releases/tag/v8.30.1).
