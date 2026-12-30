#!/bin/bash
# Neuster Stand der Software auf den Pi bringen (IDPA Gruppe 1, 30.12.2026):
# Abnahme mit Testprotokoll, Grundriss, Rückkehr mit LiDAR, Betriebsbuch mit Neustart, MP4, neue Oberfläche
# Bericht als PDF nach jeder Automation und Kollisionsschutz rundum, flüssig selbst fahren (auch ohne Verbindung zur App),
# Einsatzbericht mit Grundriss und Massen.
# Fehlen «Flüssiger fahren» oder «Automation» noch, kommen sie gleich mit.
# Aufruf auf dem Pi:  bash abnahme.sh        Zurück zum Stand vor dem letzten Einspielen:  bash zurueck.sh
set -u
QUELLE="${QUELLE:-https://raw.githubusercontent.com/BSA-IDPA-Gruppe-1/idpa-bedieneinheit/abnahme/pi}"
cd "${ZIEL:-/home/niklas}" || exit 1
HIER="$PWD"
MODULE="abnahme.py automation.py bericht.py berichtschrift.py betrieb.py einsatzkarte.py erkundung.py fahrer.py fahrspur.py glas.py heimweg.py logo.py navigation.py raumplan.py rundum.py videos.py waechter.py"
APP="app.js app.css index.html abnahme.js abnahme.css"
KONFIG="$HOME/erkundung/einstellungen.json"
halt() { echo "FEHLER: $1 Nichts geaendert."; exit 1; }

[ -f fahrzeug.py ] && [ -d static ] || halt "fahrzeug.py oder static/ fehlt hier."
python3 -c "import numpy" 2>/dev/null || halt "Paket fehlt. Zuerst:  sudo apt install -y python3-numpy  "
[ "$(df --output=avail -m . | tail -1)" -gt 200 ] || halt "Weniger als 200 MB frei auf der Speicherkarte."
if grep -q "automation.Automation(" fahrzeug.py && ! grep -q '"heim_akku"' fahrzeug.py; then
  halt "Aeltere Automation gefunden. Zuerst fahrzeug.py aus sicherung_*_automation zurueckkopieren."; fi
read -r -p "Alle Raeder frei in der Luft und Hauptschalter in Griffnaehe? Dann Enter (sonst Ctrl+C) "

echo "1/4 Laden ..."
NEU=$(mktemp -d) || exit 1
mkdir "$NEU/static"
for d in fluessig.py automation_einbau.py abnahme_einbau.py erkundung_einbau.py bericht_einbau.py rundum_einbau.py logo_einbau.py export_einbau.py selbstfahrt_einbau.py einsatz_einbau.py glas_einbau.py $MODULE; do
  curl -fsSL "$QUELLE/$d" -o "$NEU/$d" || halt "$d nicht geladen. Internet da?"
done
for d in $APP; do
  curl -fsSL "$QUELLE/$d" -o "$NEU/static/$d" || halt "$d nicht geladen. Internet da?"
done
curl -fsSL "$QUELLE/zurueck.sh" -o "$NEU/zurueck.sh" || halt "zurueck.sh nicht geladen. Internet da?"

[ -f static/sim.jpg ] || curl -fsSL "$QUELLE/sim.jpg" -o "$NEU/static/sim.jpg"    # nur fuer den Probelauf

echo "2/4 Einbauen, in einer Kopie ..."
cp fahrzeug.py "$NEU/fahrzeug.py"
for d in static/*; do [ -e "$NEU/$d" ] || cp -r "$d" "$NEU/static/"; done
for s in fluessig automation_einbau abnahme_einbau erkundung_einbau bericht_einbau rundum_einbau logo_einbau export_einbau selbstfahrt_einbau einsatz_einbau glas_einbau; do
  python3 "$NEU/$s.py" "$NEU/fahrzeug.py"; r=$?
  [ $r -eq 0 ] || [ $r -eq 2 ] || halt "$s passt nicht zu diesem fahrzeug.py. Bitte die Meldung oben an Claude geben."
done
(cd "$NEU" && python3 -m py_compile fahrzeug.py $MODULE) || halt "Der neue Stand laesst sich nicht uebersetzen."

echo "3/4 Probelauf ohne Motoren ..."
PORT=8099
mkdir "$NEU/heim"
(cd "$NEU" && HOME="$NEU/heim" USERPROFILE="$NEU/heim" exec python3 fahrzeug.py --sim --ohne-pin --port $PORT) > "$NEU/probe.log" 2>&1 &
PROBE=$!
gut=""
for _ in $(seq 40); do
  sleep 0.5
  if curl -fs "http://127.0.0.1:$PORT/api/status" | grep -q '"rundum"' && curl -fs "http://127.0.0.1:$PORT/api/abnahme" | grep -q '"NF11"' \
     && curl -fs "http://127.0.0.1:$PORT/api/automation" | grep -q '"berichte"'; then gut=1; break; fi
  kill -0 $PROBE 2>/dev/null || break
done
kill $PROBE 2>/dev/null; wait $PROBE 2>/dev/null
grep -q "FEHLER: erkundung" "$NEU/probe.log" && gut=""
[ -n "$gut" ] || { tail -15 "$NEU/probe.log"; halt "Der Probelauf antwortet nicht. Bitte die Meldung oben an Claude geben."; }

echo "4/4 Sichern und kopieren ..."
SICH="sicherung_$(date +%Y%m%d_%H%M%S)_abnahme"
mkdir -p "$SICH/static" && cp fahrzeug.py "$SICH/" || halt "Sicherung nicht moeglich."
for d in $MODULE; do [ ! -f "$d" ] || cp "$d" "$SICH/" || halt "Sicherung nicht moeglich."; done
for d in $APP; do [ ! -f "static/$d" ] || cp "static/$d" "$SICH/static/" || halt "Sicherung nicht moeglich."; done
[ ! -f "$KONFIG" ] || cp -p "$KONFIG" "$SICH/einstellungen.json" || halt "Sicherung nicht moeglich."
for d in $MODULE; do [ -f "$d" ] || echo "$d"; done > "$SICH/neue_dateien.txt"       # raeumt zurueck.sh wieder weg
for d in $APP; do [ -f "static/$d" ] || echo "static/$d"; done >> "$SICH/neue_dateien.txt"
cp "$NEU/zurueck.sh" zurueck.sh || halt "Sicherung nicht moeglich."
zurueck() { cp "$SICH"/*.py . ; cp "$SICH"/static/* static/; }
for d in $MODULE; do cp "$NEU/$d" . || { zurueck; halt "Kopieren abgebrochen, alter Stand ist wieder da."; }; done
for d in $APP; do cp "$NEU/static/$d" static/ || { zurueck; halt "Kopieren abgebrochen, alter Stand ist wieder da."; }; done
cp "$NEU/fahrzeug.py" fahrzeug.py || { zurueck; halt "Kopieren abgebrochen, alter Stand ist wieder da."; }
rm -rf "$NEU"
echo "OK. Sicherung: $HIER/$SICH"
echo "Falls etwas nicht laeuft, zurueck zum alten Stand mit:  cd $HIER; bash zurueck.sh"
[ -n "${OHNE_START:-}" ] && exit 0

# Neustart nach einem Absturz: cron schaut jede Minute nach
if ! crontab -l 2>/dev/null | grep -q "waechter.py"; then
  (crontab -l 2>/dev/null; echo "* * * * * cd $HIER && python3 waechter.py > /dev/null 2>&1") | crontab - \
    && touch "$SICH/waechter_neu" && echo "Neustart nach Absturz eingerichtet (crontab)."
fi
# Knopf «Fahrzeug ausschalten»: dieser Benutzer darf nur herunterfahren und neu starten, sonst nichts
if ! sudo -n /usr/sbin/shutdown --help > /dev/null 2>&1; then
  read -r -p "Knopf «Fahrzeug ausschalten» einrichten? Fragt einmal nach dem Passwort des Pi. (j/n) " a
  if [ "$a" = "j" ]; then
    R=$(mktemp)
    echo "$(id -un) ALL=(root) NOPASSWD: /usr/sbin/shutdown -h now, /usr/sbin/shutdown -r now, /usr/sbin/shutdown --help" > "$R"
    sudo visudo -cqf "$R" && sudo install -m 440 -o root -g root "$R" /etc/sudoers.d/erkundungsfahrzeug && echo "Knopf eingerichtet."
    rm -f "$R"
  fi
fi
python3 -c "import av" 2>/dev/null || echo "Hinweis: Fuer MP4-Videos fehlt ein Paket:  sudo apt install -y python3-av"

pkill -f "waechter.py"                 # sonst startet er das Programm mitten im Wechsel, cron holt ihn wieder
pkill -f "fahrzeug.py"
for _ in $(seq 20); do pgrep -f "fahrzeug.py" > /dev/null || break; sleep 0.5; done
pkill -9 -f "fahrzeug.py" && sleep 1
# «Erkundung vom Startpunkt höchstens»: 20 m war bis am 29.12.2026 der Standard und ist nur darum gespeichert, neu sind es 30 m
python3 - "$KONFIG" <<'P'
import json, os, shutil, sys
p = sys.argv[1]
try:
    d = json.load(open(p, encoding="utf-8"))
    if d.get("erkunden_reichweite") == 20:
        del d["erkunden_reichweite"]
        with open(p + ".neu", "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
        shutil.copymode(p, p + ".neu")
        os.replace(p + ".neu", p)
        print("Reichweite der Erkundung: neu 30 m statt 20 m.")
except (OSError, ValueError, AttributeError):
    pass
P
setsid nohup python3 fahrzeug.py > fahrzeug_start.log 2>&1 < /dev/null &
laeuft=""
for _ in $(seq 30); do sleep 1; if curl -s -o /dev/null "http://127.0.0.1:8080/"; then laeuft=1; break; fi; done
sleep 2; grep -E "FEHLER|Error|Traceback|GESPERRT" fahrzeug_start.log
[ -n "$laeuft" ] || { echo "Das neue Programm antwortet nicht. Zurueck zum alten Stand mit:  cd $HIER; bash zurueck.sh"; exit 1; }
echo "Laeuft. App neu laden und zuerst mit den Raedern in der Luft testen. (Regler auf OFF? Dann jetzt einschalten.)"
