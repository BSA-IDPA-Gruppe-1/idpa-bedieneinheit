#!/bin/bash
# Bereich «Automation» auf den Pi bringen (IDPA Gruppe 1, 21.12.2026). Vorher muss fluessig.sh eingespielt sein.
# Aufruf auf dem Pi:  bash automation.sh          Zurück zum alten Stand: siehe Meldung am Schluss
set -u
QUELLE="${QUELLE:-https://raw.githubusercontent.com/BSA-IDPA-Gruppe-1/idpa-bedieneinheit/automation/pi}"
cd "${ZIEL:-/home/niklas}" || exit 1
[ -f fahrzeug.py ] && [ -d static ] || { echo "FEHLER: fahrzeug.py oder static/ fehlt hier."; exit 1; }
grep -q '"bremsrampe"' fahrzeug.py || { echo "Zuerst fluessig.sh einspielen und testen. Nichts geaendert."; exit 1; }
python3 -c "import numpy" 2>/dev/null || { echo "Paket fehlt. Zuerst:  sudo apt install -y python3-numpy   Nichts geaendert."; exit 1; }
if grep -q "automation.Automation(" fahrzeug.py && ! grep -q '"heim_akku"' fahrzeug.py; then
  echo "Aeltere Automation gefunden. Zuerst fahrzeug.py aus sicherung_*_automation zurueckkopieren. Nichts geaendert."; exit 1; fi
read -r -p "Fahrzeug aufgebockt und BEIDE Regler ausgeschaltet? Dann Enter (sonst Ctrl+C) "
NEU=$(mktemp -d) || exit 1
for d in automation.py navigation.py automation_einbau.py app.js app.css index.html; do
  curl -fsSL "$QUELLE/$d" -o "$NEU/$d" || { echo "FEHLER: $d nicht geladen. Internet da? Nichts geaendert."; exit 1; }
done
cp fahrzeug.py "$NEU/fahrzeug.py"
python3 "$NEU/automation_einbau.py" "$NEU/fahrzeug.py"; r=$?
[ $r -eq 0 ] || [ $r -eq 2 ] || exit 1
python3 -m py_compile "$NEU/fahrzeug.py" "$NEU/automation.py" "$NEU/navigation.py" || { echo "FEHLER, nichts geaendert."; exit 1; }
SICH="sicherung_$(date +%Y%m%d_%H%M%S)_automation"
mkdir -p "$SICH/static" && cp fahrzeug.py "$SICH/" && cp static/app.js static/app.css static/index.html "$SICH/static/" \
  || { echo "FEHLER: Sicherung nicht moeglich, nichts geaendert."; exit 1; }
cp "$NEU/automation.py" "$NEU/navigation.py" . && cp "$NEU/fahrzeug.py" fahrzeug.py && cp "$NEU/app.js" "$NEU/app.css" "$NEU/index.html" static/ \
  || { echo "FEHLER beim Kopieren, stelle zurueck."; cp "$SICH/fahrzeug.py" .; cp "$SICH"/static/* static/; exit 1; }
echo "OK. Sicherung: $PWD/$SICH"
echo "Zurueck:  cp $SICH/fahrzeug.py . && cp $SICH/static/* static/   und den Pi neu starten"
[ -n "${OHNE_START:-}" ] && exit 0
pkill -f "fahrzeug.py"; sleep 2
setsid nohup python3 fahrzeug.py > fahrzeug_start.log 2>&1 < /dev/null &
sleep 8; grep -E "FEHLER|Error|Traceback" fahrzeug_start.log
echo "Laeuft. Jetzt Regler einschalten, Piepsen abwarten, App neu laden und aufgebockt testen."
