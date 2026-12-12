#!/bin/bash
# Kamera-Joystick und ruhige Servos auf den Pi bringen (IDPA Gruppe 1, 12.12.2026)
# Aufruf auf dem Pi:  bash einspielen.sh
# Macht zuerst eine Sicherung. Ändert nichts, wenn der Patch nicht sauber passt.
set -u
QUELLE="https://raw.githubusercontent.com/BSA-IDPA-Gruppe-1/idpa-bedieneinheit/main/pi"
cd /home/niklas || exit 1
NEU=$(mktemp -d)
echo "Lade Dateien ..."
for d in kamera_joystick.patch app.js app.css index.html; do
  curl -fsSL "$QUELLE/$d" -o "$NEU/$d" || { echo "FEHLER: $d nicht geladen. Internet da?"; exit 1; }
done

# Probelauf: passt der Patch auf das fahrzeug.py auf dem Pi (mit den Änderungen von heute)?
if command -v patch >/dev/null; then
  PRUEFEN="patch -p1 --dry-run -s -i $NEU/kamera_joystick.patch"; ANWENDEN="patch -p1 -s -i $NEU/kamera_joystick.patch"
else
  PRUEFEN="git apply --check $NEU/kamera_joystick.patch"; ANWENDEN="git apply $NEU/kamera_joystick.patch"
fi
if ! $PRUEFEN; then
  echo "FEHLER: Der Patch passt nicht auf dieses fahrzeug.py. Nichts geändert."
  exit 1
fi
echo "Patch passt."

read -r -p "fahrzeug.py und static/ jetzt ersetzen (Sicherung wird angelegt)? [j/n] " a
[ "$a" = "j" ] || { echo "Abgebrochen, nichts geändert."; exit 0; }
SICH="sicherung_$(date +%Y%m%d_%H%M)_kamjoy"
mkdir -p "$SICH/static"
cp fahrzeug.py "$SICH/" && cp static/app.js static/app.css static/index.html "$SICH/static/"
$ANWENDEN || { echo "FEHLER beim Patchen, stelle zurück."; cp "$SICH/fahrzeug.py" .; exit 1; }
cp "$NEU/app.js" "$NEU/app.css" "$NEU/index.html" static/
python3 -m py_compile fahrzeug.py || { echo "FEHLER: fahrzeug.py fehlerhaft, stelle zurück."; cp "$SICH/fahrzeug.py" .; cp "$SICH"/static/* static/; exit 1; }
echo "OK. Sicherung in ~/$SICH  (zurück: cp ~/$SICH/fahrzeug.py ~/ && cp ~/$SICH/static/* ~/static/)"

# Hardware-PWM für die Kameraservos (GPIO18/19), wirkt erst nach Neustart
if ! grep -q "^dtoverlay=pwm-2chan" /boot/firmware/config.txt; then
  read -r -p "Hardware-PWM für ruhige Servos einschalten (config.txt, Neustart nötig)? [j/n] " a
  if [ "$a" = "j" ]; then
    sudo cp /boot/firmware/config.txt "/home/niklas/$SICH/config.txt"
    echo "dtoverlay=pwm-2chan,pin=18,func=2,pin2=19,func2=2" | sudo tee -a /boot/firmware/config.txt >/dev/null
    echo "Eingetragen. Neustart mit: sudo reboot  (Autostart startet das Programm wieder)"
    exit 0
  fi
fi

read -r -p "Programm jetzt neu starten? [j/n] " a
if [ "$a" = "j" ]; then
  pkill -f "fahrzeug.py"; sleep 2
  setsid nohup python3 fahrzeug.py > fahrzeug_start.log 2>&1 < /dev/null &
  sleep 8; grep -E "Kameraservos|FEHLER|Error" fahrzeug_start.log
  echo "Läuft. App neu laden."
fi
