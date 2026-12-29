#!/bin/bash
# Spielt abnahme.sh in einem nachgebauten Pi ein und holt mit zurueck.sh den alten Stand zurueck (nur Linux, ohne Motoren).
#   bash test_einspielen.sh <altes fahrzeug.py> [Ordner mit weiteren alten Modulen]
# Laeuft in einem eigenen Prozessraum: pkill in den Skripten trifft so nur die Programme von hier.
if [ -z "${INNEN:-}" ]; then INNEN=1 exec unshare --user --map-root-user --pid --fork --mount-proc bash "$0" "$@"; fi
set -u
PI="$(cd "$(dirname "$0")/.." && pwd)"; ALT="$(readlink -f "$1")"; MODULE="${2:-}"
W=$(mktemp -d); export HOME="$W/heim" ZIEL="$W/heim" QUELLE="file://$PI"; mkdir -p "$HOME/static" "$HOME/erkundung" "$W/bin"
schlecht=0; pruef() { if eval "$2"; then echo "OK   $1"; else echo "FAIL $1"; schlecht=1; fi; }
ECHT=$(command -v python3)
cat > "$W/bin/python3" <<E
#!/bin/bash
if [ "\$1" = fahrzeug.py ] && [ \$# -eq 1 ]; then exec $ECHT fahrzeug.py --sim --ohne-pin; fi
exec $ECHT "\$@"
E
cat > "$W/bin/crontab" <<E
#!/bin/bash
if [ "\$1" = -l ]; then [ -f $W/cron ] && cat $W/cron; else cat > $W/cron.neu; mv $W/cron.neu $W/cron; fi
E
printf '#!/bin/bash\nexit 0\n' > "$W/bin/sudo"; chmod +x "$W"/bin/*; export PATH="$W/bin:$PATH"
echo "@reboot sleep 20 && cd $HOME && python3 fahrzeug.py" > "$W/cron"; cp "$W/cron" "$W/cron.alt"
cp "$ALT" "$HOME/fahrzeug.py"
# wie auf dem echten Pi (12.12.): Kamera um 180 Grad gedreht
grep -q "hflip=1" "$HOME/fahrzeug.py" || sed -i 's/main={"size": self.groesse},/main={"size": self.groesse}, transform=__import__("libcamera").Transform(hflip=1, vflip=1),/' "$HOME/fahrzeug.py"
[ -z "$MODULE" ] || cp "$MODULE"/*.py "$HOME/"
for d in app.js app.css index.html; do echo "alt $d" > "$HOME/static/$d"; done; cp "$PI/sim.jpg" "$HOME/static/"
echo '{"lidar_offset": 7, "tempo_max": 0.6, "erkunden_reichweite": 20}' > "$HOME/erkundung/einstellungen.json"
cd "$HOME"; (setsid python3 fahrzeug.py > alt.log 2>&1 &); sleep 5
stand() { curl -s http://127.0.0.1:8080/api/status; }
pruef "Altes Programm laeuft" 'stand | grep -q "\"freigegeben\"" && ! stand | grep -q "\"abnahme\""'
(ls *.py static/*; cat *.py static/* erkundung/einstellungen.json) | sha256sum > "$W/vorher"
cp "$PI/abnahme.sh" . && yes "" | bash abnahme.sh > "$W/ein.log" 2>&1; r=$?; cat "$W/ein.log" | sed 's/^/     /'
pruef "Einspielen ohne Fehler" "[ $r -eq 0 ]"
pruef "Neues Programm laeuft" 'stand | grep -q "\"abnahme\""'
pruef "Genau ein Programm" '[ "$(pgrep -fc "fahrzeug.py --sim")" = 1 ]'
pruef "Reichweite der Erkundung vom alten auf den neuen Standard, andere Einstellungen bleiben" '! grep -q erkunden_reichweite erkundung/einstellungen.json && grep -q "\"lidar_offset\": 7" erkundung/einstellungen.json && curl -s http://127.0.0.1:8080/api/konfig | tr -d " \n" | grep -q "\"erkunden_reichweite\":{*[^}]*30"'
pruef "Waechter eingetragen, Autostart noch da" 'grep -q waechter.py $W/cron && grep -q @reboot $W/cron'
curl -s -H "Content-Type: application/json" -d '{"client":"t","werte":{"lidar_offset":-44}}' http://127.0.0.1:8080/api/konfig > /dev/null; sleep 1
pruef "Einstellung unterwegs geaendert" 'grep -q "\"lidar_offset\": -44" erkundung/einstellungen.json'
rm abnahme.sh; echo | bash zurueck.sh > "$W/zur.log" 2>&1; r=$?; sed 's/^/     /' "$W/zur.log"
pruef "Zurueckholen ohne Fehler" "[ $r -eq 0 ]"
pruef "Altes Programm laeuft wieder" 'stand | grep -q "\"freigegeben\"" && ! stand | grep -q "\"abnahme\""'
pruef "Genau ein Programm" '[ "$(pgrep -fc "fahrzeug.py --sim")" = 1 ]'
(ls *.py static/*; cat *.py static/* erkundung/einstellungen.json) | sha256sum > "$W/nachher"
pruef "Programm, App und Einstellungen genau wie vorher" 'cmp -s $W/vorher $W/nachher'
pruef "Crontab genau wie vorher" 'cmp -s $W/cron $W/cron.alt'
pruef "Der neue Stand liegt noch in der Sicherung" '[ -f sicherung_*_abnahme/neu/abnahme.py ]'
echo | bash zurueck.sh > "$W/zur2.log" 2>&1; pruef "Zweites Mal: nichts mehr zu holen, nichts geaendert" 'grep -q "Keine Sicherung" $W/zur2.log && stand | grep -q "\"freigegeben\""'
cp "$PI/abnahme.sh" . && yes "" | bash abnahme.sh > "$W/ein2.log" 2>&1; pruef "Danach nochmals einspielen geht" 'stand | grep -q "\"abnahme\""'
pkill -9 -f "fahrzeug.py --sim"; sleep 1; echo | bash zurueck.sh > "$W/zur3.log" 2>&1; pruef "Zurueck auch, wenn das neue Programm abgestuerzt ist" 'stand | grep -q "\"freigegeben\"" && ! stand | grep -q "\"abnahme\""'
# Vom Stand davor (VOR=Ordner pi des alten Standes) auf den neuen und schrittweise zurueck
if [ -n "${VOR:-}" ]; then
  neu() { grep -q "_faehrt_ohne_app" fahrzeug.py && [ -f fahrer.py ] && [ -f einsatzkarte.py ]; }
  yes "" | QUELLE="file://$VOR" bash "$VOR/abnahme.sh" > "$W/a.log" 2>&1; pruef "Stand davor laeuft, noch ohne «Fluessig selbst fahren»" 'stand | grep -q "\"rundum\"" && ! neu'
  yes "" | bash abnahme.sh > "$W/b.log" 2>&1; pruef "Neuer Stand darueber, mit «Fluessig selbst fahren»" 'stand | grep -q "\"rundum\"" && neu'
  pruef "PDF oeffnet als PDF" 'mkdir -p erkundung/daten; echo x > erkundung/daten/t.pdf; curl -sI -X GET "http://127.0.0.1:8080/daten/t.pdf?ansicht=1" | grep -qi "application/pdf"'
  echo | bash zurueck.sh > "$W/c.log" 2>&1; pruef "Zurueck auf den Stand davor" 'stand | grep -q "\"abnahme\"" && ! neu'
  echo | bash zurueck.sh > "$W/d.log" 2>&1; pruef "Nochmals zurueck auf den ganz alten Stand" 'stand | grep -q "\"freigegeben\"" && ! stand | grep -q "\"abnahme\""'
fi
pkill -f "fahrzeug.py"; sleep 1; rm -rf "$W"; [ $schlecht = 0 ] && echo "FEHLER: keine" || echo "FEHLER: siehe oben"; exit $schlecht
