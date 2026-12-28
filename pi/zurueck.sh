#!/bin/bash
# Holt den Stand von vor dem letzten Einspielen (abnahme.sh) zurueck: Programm, App, Einstellungen und Autostart.
# Braucht kein Internet. IDPA Gruppe 1, 24.12.2026, mit KI-Unterstuetzung.
#   bash zurueck.sh                          letzte Sicherung
#   bash zurueck.sh sicherung_..._abnahme    eine bestimmte Sicherung
# Es geht nichts verloren: Der neue Stand liegt danach in der Sicherung im Ordner «neu».
set -u
cd "$(dirname "$(readlink -f "$0")")" || exit 1
HIER="$PWD"
KONFIG="$HOME/erkundung/einstellungen.json"
halt() { echo "FEHLER: $1"; exit 1; }

SICH="${1:-}"
if [ -z "$SICH" ]; then
  for d in sicherung_*_abnahme; do                      # der Name enthaelt das Datum, der letzte ist der neuste
    [ -f "$d/fahrzeug.py" ] && [ ! -e "$d/zurueckgeholt" ] && SICH="$d"
  done
fi
SICH="${SICH%/}"
[ -n "$SICH" ] && [ -f "$SICH/fahrzeug.py" ] || halt "Keine Sicherung gefunden. Nichts geaendert."
python3 -m py_compile "$SICH/fahrzeug.py" || halt "Die Sicherung $SICH ist beschaedigt. Nichts geaendert."
echo "Zurueck zum Stand aus $SICH. Der Pi startet dabei nicht neu, nur das Programm."
read -r -p "Alle Raeder frei in der Luft und Hauptschalter in Griffnaehe? Dann Enter (sonst Ctrl+C) "

# 1. Zuerst den neuen Stand zur Seite legen
NEU="$SICH/neu"
if [ ! -f "$NEU/fertig" ]; then                         # beim zweiten Anlauf liegt er schon dort
  mkdir -p "$NEU/static" || halt "Speicherkarte nicht beschreibbar. Nichts geaendert."
  for d in *.py static/*; do [ ! -f "$d" ] || cp -p "$d" "$NEU/$d" || halt "Speicherkarte voll? Nichts geaendert."; done
  [ ! -f "$KONFIG" ] || cp -p "$KONFIG" "$NEU/einstellungen.json" || halt "Speicherkarte voll? Nichts geaendert."
  touch "$NEU/fertig"
fi

# 2. Programm beenden, den Waechter vorher, sonst startet er es wieder
if [ -z "${OHNE_START:-}" ]; then
  if [ -f "$SICH/waechter_neu" ] && crontab -l > "$NEU/crontab.txt" 2>/dev/null; then
    grep -v "waechter.py" "$NEU/crontab.txt" | crontab -          # die uebrigen Eintraege bleiben, auch der Autostart
  fi
  pkill -f "waechter.py"
  pkill -f "fahrzeug.py"
  for _ in $(seq 20); do pgrep -f "fahrzeug.py" > /dev/null || break; sleep 0.5; done
  pkill -9 -f "fahrzeug.py" && sleep 1
fi

# 3. Alten Stand zurueckkopieren
gut=1
for d in "$SICH"/*.py; do cp -p "$d" . || gut=""; done
for d in "$SICH"/static/*; do [ ! -f "$d" ] || cp -p "$d" static/ || gut=""; done
if [ -f "$SICH/neue_dateien.txt" ]; then                # gab es vorher nicht, liegen jetzt in «neu»
  while read -r d; do [ ! -f "$NEU/$d" ] || rm -f "$d"; done < "$SICH/neue_dateien.txt"
fi
[ ! -f "$SICH/einstellungen.json" ] || cp -p "$SICH/einstellungen.json" "$KONFIG" || gut=""
[ -n "$gut" ] || halt "Nicht alles kopiert. Bitte nochmals:  bash zurueck.sh $SICH"
touch "$SICH/zurueckgeholt"
echo "OK, der alte Stand ist wieder da. Der neue liegt in $HIER/$NEU"
[ -n "${OHNE_START:-}" ] && exit 0

# 4. Starten
setsid nohup python3 fahrzeug.py > fahrzeug_start.log 2>&1 < /dev/null &
for _ in $(seq 30); do
  sleep 1
  if curl -s -o /dev/null "http://127.0.0.1:8080/"; then
    echo "Laeuft. App neu laden. (Regler auf OFF? Dann jetzt einschalten.)"
    exit 0
  fi
done
tail -15 fahrzeug_start.log
echo "Das Programm antwortet nicht. Den Pi neu starten. Hilft das nicht, die Meldung oben an Claude geben."
exit 1
