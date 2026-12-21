# Akku-Schätzung auf den Pi bringen (21.12.2026)

Auf dem Pi (Remote Shell) tippen:

    cd ~
    curl -fsSLO https://raw.githubusercontent.com/BSA-IDPA-Gruppe-1/idpa-bedieneinheit/main/pi/akku.sh
    bash akku.sh

Sicherung in `~/sicherung_<Datum>_akku`. Ändert fahrzeug.py, static/app.js und static/index.html nur,
wenn alle Stellen passen (die Pi-Einstellungen wie Lenkdämpfung bleiben erhalten).

Anzeige: Statusleiste oben «Akku ~73 % · 45 min» und Kachel Antrieb. Unter System > Akku die
Annahmen (Kapazität, Spannung, nutzbar, Grundlast, Motoren bei Vollgas) und der Knopf
«Akku geladen (100 %)». Stand in ~/erkundung/akku.json, übersteht Neustarts.

Rechnung: Leistung = Grundlast 10 W + 40 W x mittleres Gas der Regler (Drehen auf der Stelle x 1,5).
Nutzbar 2400 mAh x 11,1 V x 80 % = 21,3 Wh. Stehen ca. 2 h, Dauerfahrt 60 % Tempo ca. 37 min,
Vollgas ca. 25 min. Kein Messwert: am Testtag (NF11) Laufzeit messen und Werte anpassen.
