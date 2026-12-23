#!/bin/bash
# «Raum selbst erfassen», Version 2.1, auf den Pi bringen (IDPA Gruppe 1, 23.12.2026)
# Aufruf auf dem Pi:   bash erkundung.sh             einbauen oder aktualisieren
#                      bash erkundung.sh zurueck     wieder ausbauen
# Ändert an fahrzeug.py nur einen Block in main(). Einstellungen, PIN, Akku und Karten bleiben.
set -u
cd "${ORDNER:-/home/niklas}" || exit 1
ZWEIG="${ZWEIG:-erkundung-2}"
BASIS="${BASIS:-https://raw.githubusercontent.com/BSA-IDPA-Gruppe-1/idpa-bedieneinheit}"
[ -f fahrzeug.py ] || { echo "FEHLER: Hier liegt keine fahrzeug.py ($(pwd))."; exit 1; }
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
cp ./*.py "$TMP/"                       # auch eigene Module wie automation.py, die fahrzeug.py lädt
hole() {   # zuerst aus dem eigenen Zweig, nach dem Zusammenführen aus main
  curl -fsSL "$BASIS/$ZWEIG/pi/$1" -o "$TMP/$1" 2>/dev/null || curl -fsSL "$BASIS/main/pi/$1" -o "$TMP/$1" \
    || { echo "FEHLER: $1 nicht geladen. Internet da?"; exit 1; }
}
neustart() {
  pkill -f "fahrzeug.py"; sleep 2
  setsid nohup python3 fahrzeug.py > fahrzeug_start.log 2>&1 < /dev/null &
  sleep 8
  grep -E "FEHLER|Error|Traceback" fahrzeug_start.log
  pgrep -f "python3 fahrzeug.py" > /dev/null
}
hole erkundung_einbau.py
SICH="sicherung_$(date +%Y%m%d_%H%M%S)_erkundung"

if [ "${1:-}" = "zurueck" ]; then
  mkdir -p "$SICH" && cp fahrzeug.py "$SICH/"
  python3 "$TMP/erkundung_einbau.py" --zurueck fahrzeug.py || exit 1
  neustart && echo "Läuft wieder ohne Version 2." || echo "FEHLER: Programm läuft nicht, siehe fahrzeug_start.log"
  exit 0
fi

hole erkundung.py
# Zuerst an einer Kopie einbauen und prüfen. Klappt etwas nicht, ist am Fahrzeug nichts geändert.
ln -s "$(pwd)/static" "$TMP/static"; mkdir "$TMP/home"
python3 "$TMP/erkundung_einbau.py" "$TMP/fahrzeug.py"; r=$?
[ $r -eq 1 ] && exit 1
HOME="$TMP/home" python3 "$TMP/erkundung_einbau.py" --test "$TMP/fahrzeug.py" || { echo "Nichts geändert."; exit 1; }

mkdir -p "$SICH" && cp fahrzeug.py "$SICH/"; [ -f erkundung.py ] && cp erkundung.py "$SICH/"
cp "$TMP/erkundung.py" erkundung.py.neu && mv erkundung.py.neu erkundung.py
cp "$TMP/fahrzeug.py" fahrzeug.py.neu && chmod --reference=fahrzeug.py fahrzeug.py.neu && mv fahrzeug.py.neu fahrzeug.py
echo "Eingebaut. Sicherung in $(pwd)/$SICH"
if neustart; then
  echo "Läuft. App neu laden, freigeben, dann «Raum selbst erfassen» (Radar-Knopf)."
else
  echo "FEHLER: Programm startet nicht. Stelle die Sicherung wieder her."
  cp "$SICH/fahrzeug.py" fahrzeug.py
  neustart && echo "Alte Version läuft wieder." || echo "Auch die alte Version startet nicht, siehe fahrzeug_start.log"
  exit 1
fi
