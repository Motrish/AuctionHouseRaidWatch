# AuctionHouse – Designsystem (Issue #11)

Die eigenständige Markt-Oberfläche verbindet eine globale Suche und den einzigen
erfassten Markt mit einer seitlichen Inhaltsnavigation. Navy/Slate, Gold für
Währung und aktive Navigation, beschriftete Signale mit Vorzeichen, kompakte
Tabellen und bestehende Diagramme bleiben auf Desktop und Mobilgeräten gleichartig.
Die Anwendung erhält keine Guildwatch-Abhängigkeit, keinen Marktwechsel und
keine neuen externen Skripte. Das isolierte Tooltip-Dokument bleibt unverändert.

- 1920 px maximale Layoutbreite; bei 820 px oder darunter wird die Navigation
  umgebrochen. Tabellen dürfen innerhalb ihrer eigenen Container scrollen.
- Alle Navigationsziele sind funktionale Links; die Berufeseite zeigt ausschließlich
  verifizierte direkte Blizzard-Rezepte; bis zum ersten validierten Direktimport einen Leerzustand.
  Der vollständige Berufskatalog und der neue Rechner sind #16–#20 vorbehalten.
- Die unabhängige Browser-Regressionsprüfung erzeugt Screenshots der Marktübersicht,
  einer vorhandenen Itemdetailseite und der Berufeseite bei 390, 1280 und 1920 px.
  Sie prüft Seitenüberläufe, aktive Navigation, Kontrast, Tastatursprungmarke,
  ID-Suche, Rezept-Suche und Leerzustände. Die vorhandenen Tooltip- und Icon-Tests
  bleiben unverändert.
- Nexuskristall (20725) fehlt im bisherigen Raid-Katalog. Eine isolierte
  Designfixture mit genau diesem Namen/ID und **keinen Marktpreisen** erzeugt
  dessen drei Screenshot-Größen. Sie ist kein Import und keine Live-Abnahme.
  Die produktive Itemabdeckung entsteht in #13/#14; Screenshots nutzen
  Icon-Testplatzhalter, nicht ungeprüfte Live-Assets. Live-Icon-Probes bleiben
  getrennt und dürfen nicht als Beweis kompletter Itemabdeckung gelten.
- Die Screenshots werden im CI-Artefakt `icon-visuals` veröffentlicht.
