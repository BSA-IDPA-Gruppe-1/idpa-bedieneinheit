#!/bin/bash
# Kamera-Mitte (Trimm) auf den Pi bringen (IDPA Gruppe 1, 21.12.2026)
# Aufruf auf dem Pi:  bash mitte.sh
set -u
cd /home/niklas || exit 1
curl -fsSL "https://raw.githubusercontent.com/BSA-IDPA-Gruppe-1/idpa-bedieneinheit/main/pi/kamera_mitte.py" -o /tmp/kamera_mitte.py \
  || { echo "FEHLER: Skript nicht geladen. Internet da?"; exit 1; }
SICH="sicherung_$(date +%Y%m%d_%H%M)_mitte"
mkdir -p "$SICH" && cp fahrzeug.py "$SICH/"
python3 /tmp/kamera_mitte.py fahrzeug.py; r=$?
[ $r -eq 2 ] && exit 0
[ $r -eq 0 ] || exit 1
python3 -m py_compile fahrzeug.py || { echo "FEHLER, stelle zurueck."; cp "$SICH/fahrzeug.py" .; exit 1; }
echo "OK. Sicherung in ~/$SICH  (zurueck: cp ~/$SICH/fahrzeug.py ~/)"
pkill -f "fahrzeug.py"; sleep 2
setsid nohup python3 fahrzeug.py > fahrzeug_start.log 2>&1 < /dev/null &
sleep 8; grep -E "Kameraservos|FEHLER|Error" fahrzeug_start.log
echo "Laeuft. App neu laden: Einstellungen > Kamera > Mitte Schwenken."
