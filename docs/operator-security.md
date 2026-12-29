# Operator-Zugang (Sicherheitsarbeitspaket #12, Teil 1)

Die HTTP-Schnittstelle für manuelle KI-Analysen ist standardmäßig gesperrt:
`AH_OPERATOR_TOKEN` bleibt leer, solange kein Operator eingerichtet ist.
Erst nach lokaler Konfiguration eines unabhängigen, zufälligen URL-sicheren
Tokens (z. B. Ausgabe von `python -c 'import secrets; print(secrets.token_urlsafe(32))'`)
ist die Anmeldung unter `/operator` möglich. Benutzername ist `operator`, Passwort
der Token. Verwende hierfür eine private Browsersitzung und HTTPS hinter einem
vertrauenswürdigen Reverseproxy oder einen abgesicherten lokalen Zugang.
API-Clients senden entweder HTTP Basic oder den Bearer-Token im Authorization-
Header sowie den exakten konfigurierten Origin und JSON-Body `{}`. Der Token
wird niemals in HTML, Browser-JavaScript, URLs, Logs oder Git gespeichert.
Die bestehenden automatischen Worker-Auswertungen sind davon getrennt und
unterliegen unverändert dem transaktionalen KI-Tagesbudget.

Öffentliche Lesefreischaltung ist nicht Teil dieses PR. Der Reverseproxy muss
vor einer Freigabe den Zugriff weiterhin auf VPN/private Netze beschränken,
TLS erzwingen und Rate-Limits setzen. HTTP Basic besitzt keinen zuverlässigen
serverseitigen Logout; die Operator-Sitzung über ein privates Browserfenster
beenden oder den Token rotieren. Die App akzeptiert keine vom Client behaupteten
Proxy-Identitäten. Manuelle Analyseaufträge werden erst bei einem expliziten
Klick gesendet, nie durch bloßes Aufrufen einer Itemseite. Anfragen mit
falschem/fehlendem Origin oder Schlüssel werden vor DB-Zugriff verworfen;
zulässige Eingaben sind beschränkt und die Body-Größenbegrenzung wird beim
JSON-Lesen tatsächlich erzwungen.

Die serverseitige HTTP-Transportklasse akzeptiert ausschließlich die fest
verdrahteten HTTPS-Upstream-Hosts und Standardport 443 und folgt keinen
Weiterleitungen. Beliebige URLs, eingebettete Credentials, andere Ports,
HTTP und lokale Ziele werden abgewiesen. DNS/Netzwerkzugriff auf den
erlaubten Host muss zusätzlich durch die betreibende Infrastruktur abgesichert
sein. Spätere Quellenimporte erfordern eine explizite, geprüfte Erweiterung
dieser Allowlist.
