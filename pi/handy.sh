#!/bin/bash
# Neue Bedienoberfläche (Handy-Ansicht) auf den Pi bringen (IDPA Gruppe 1, 23.12.2026). Vorher muss automation.sh eingespielt sein.
# Ersetzt nur app.js, app.css und index.html in static/, fahrzeug.py bleibt unverändert.
# Aufruf auf dem Pi:  bash handy.sh          Zurück zum alten Stand: siehe Meldung am Schluss
set -u
QUELLE="${QUELLE:-https://raw.githubusercontent.com/BSA-IDPA-Gruppe-1/idpa-bedieneinheit/handy-ui/pi}"
cd "${ZIEL:-/home/niklas}" || exit 1
[ -f fahrzeug.py ] && [ -d static ] || { echo "FEHLER: fahrzeug.py oder static/ fehlt hier."; exit 1; }
grep -q '"heim_akku"' fahrzeug.py && [ -f automation.py ] || { echo "Zuerst automation.sh einspielen und testen. Nichts geaendert."; exit 1; }
NEU=$(mktemp -d) || exit 1
for d in app.js app.css index.html; do
  curl -fsSL "$QUELLE/$d" -o "$NEU/$d" || { echo "FEHLER: $d nicht geladen. Internet da? Nichts geaendert."; exit 1; }
done
grep -q "mehrdialog" "$NEU/index.html" && grep -q "statusblattOeffnen" "$NEU/app.js" && grep -q "Handy hoch" "$NEU/app.css" \
  || { echo "FEHLER: Dateien unvollstaendig. Nichts geaendert."; exit 1; }
SICH="sicherung_$(date +%Y%m%d_%H%M%S)_handy"
mkdir -p "$SICH/static" && cp static/app.js static/app.css static/index.html "$SICH/static/" \
  || { echo "FEHLER: Sicherung nicht moeglich, nichts geaendert."; exit 1; }
cp "$NEU/app.js" "$NEU/app.css" "$NEU/index.html" static/ \
  || { echo "FEHLER beim Kopieren, stelle zurueck."; cp "$SICH"/static/* static/; exit 1; }
echo "OK. Sicherung: $PWD/$SICH"
echo "Zurueck:  cp $SICH/static/* static/   und die App neu laden"
echo "Kein Neustart noetig. App auf dem Handy neu laden und zuerst aufgebockt testen: Joystick, Loslassen, Not-Stopp."
