#!/bin/bash
# Akku-Schätzung (Restlaufzeit) auf den Pi bringen (IDPA Gruppe 1, 21.12.2026)
# Aufruf auf dem Pi:  bash akku.sh
set -u
cd /home/niklas || exit 1
curl -fsSL "https://raw.githubusercontent.com/BSA-IDPA-Gruppe-1/idpa-bedieneinheit/main/pi/akku.py" -o /tmp/akku.py \
  || { echo "FEHLER: Skript nicht geladen. Internet da?"; exit 1; }
SICH="sicherung_$(date +%Y%m%d_%H%M)_akku"
mkdir -p "$SICH/static" && cp fahrzeug.py "$SICH/" && cp static/app.js static/index.html "$SICH/static/"
python3 /tmp/akku.py fahrzeug.py static/app.js static/index.html; r=$?
[ $r -eq 2 ] && exit 0
[ $r -eq 0 ] || exit 1
python3 -m py_compile fahrzeug.py || { echo "FEHLER, stelle zurueck."; cp "$SICH/fahrzeug.py" .; cp "$SICH"/static/* static/; exit 1; }
echo "OK. Sicherung in ~/$SICH  (zurueck: cp ~/$SICH/fahrzeug.py ~/ && cp ~/$SICH/static/* ~/static/)"
pkill -f "fahrzeug.py"; sleep 2
setsid nohup python3 fahrzeug.py > fahrzeug_start.log 2>&1 < /dev/null &
sleep 8; grep -E "FEHLER|Error|Traceback" fahrzeug_start.log
echo "Laeuft. App neu laden, nach dem Laden: System > Akku > «Akku geladen (100 %)»."
