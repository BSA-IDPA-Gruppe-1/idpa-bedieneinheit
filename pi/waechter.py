#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Startet das Fahrzeug-Programm nach einem Absturz neu (NF05). IDPA Gruppe 1, mit KI-Unterstützung.

Wird jede Minute von cron gestartet und schaut dann alle 10 s nach:
  - Läuft das Programm und antwortet es? Dann ist nichts zu tun.
  - Ist es abgestürzt oder antwortet es dreimal nacheinander nicht? Dann startet es neu.
  - Wurde es gewollt beendet (Ctrl+C, Einspielen, Ausschalten) oder ist der Pi neu gestartet? Dann nicht:
    Für den Start beim Einschalten sorgt weiterhin der Eintrag @reboot in crontab.
Nach einem Neustart steht das Fahrzeug und muss in der App neu freigegeben werden.
Meldungen stehen in ~/erkundung/waechter.log.

  python3 waechter.py          eine Minute überwachen (für cron)
  python3 waechter.py --einmal  einmal prüfen und das Ergebnis anzeigen
"""
import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ORDNER = Path.home() / "erkundung"
BETRIEB, LOG, STAND = ORDNER / "betrieb.json", ORDNER / "waechter.log", ORDNER / "waechter.json"
ABSTAND_S = 10
MAX_NEUSTARTS = 5            # innert 10 Minuten, danach wartet der Wächter (Fehler liegt tiefer)
FENSTER_S = 600


def notieren(text):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(datetime.now().isoformat(timespec="seconds") + "  " + text + "\n")


def letzter_lauf():
    try:
        laeufe = json.loads(BETRIEB.read_text(encoding="utf-8"))["laeufe"]
        return laeufe[-1] if laeufe else None
    except (OSError, ValueError, KeyError, IndexError):
        return None


def lebt(lauf):
    """Läuft der Prozess noch, und ist es wirklich unser Programm?"""
    try:
        zeile = Path(f"/proc/{int(lauf['pid'])}/cmdline").read_bytes().decode("utf-8", "replace")
        zustand = Path(f"/proc/{int(lauf['pid'])}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except (OSError, ValueError, KeyError):
        return False
    return "fahrzeug.py" in zeile and zustand != "Z"


def antwortet(lauf):
    befehl = lauf.get("befehl", [])
    port = befehl[befehl.index("--port") + 1] if "--port" in befehl[:-1] else "8080"
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/pin", timeout=4) as a:
            return a.status == 200
    except urllib.error.HTTPError:
        return True
    except (OSError, ValueError):
        return False


def neustarts():
    try:
        return [t for t in json.loads(STAND.read_text(encoding="utf-8")) if time.time() - t < FENSTER_S]
    except (OSError, ValueError, TypeError):
        return []


def starten(lauf, grund):
    bisher = neustarts()
    if len(bisher) >= MAX_NEUSTARTS:
        if len(bisher) == MAX_NEUSTARTS:
            notieren(f"{grund}. Schon {MAX_NEUSTARTS} Neustarts in 10 Minuten, warte.")
            STAND.write_text(json.dumps(bisher + [time.time()]), encoding="utf-8")
        return "wartet"
    STAND.write_text(json.dumps(bisher + [time.time()]), encoding="utf-8")
    ausgabe = open(ORDNER / "fahrzeug_ausgabe.log", "ab")
    p = subprocess.Popen(lauf["befehl"], cwd=lauf["ordner"], stdout=ausgabe, stderr=ausgabe, stdin=subprocess.DEVNULL,
                         start_new_session=True)
    notieren(f"{grund}. Programm neu gestartet, Prozess {p.pid}.")
    return "neu gestartet"


def pruefen(taub):
    """Gibt (Ergebnis, wie oft nacheinander keine Antwort) zurück."""
    lauf = letzter_lauf()
    if not lauf or lauf.get("art") != "laeuft" or not lauf.get("befehl"):
        return "nichts zu tun, Programm wurde gewollt beendet oder lief noch nie", 0
    try:
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        boot = ""
    if lauf.get("boot") != boot:
        return "nichts zu tun, der Pi ist neu gestartet", 0
    if not lebt(lauf):
        return starten(lauf, "Programm abgestürzt"), 0
    if antwortet(lauf):
        return "läuft", 0
    if taub < 2:
        return f"keine Antwort ({taub + 1})", taub + 1
    os.kill(int(lauf["pid"]), signal.SIGTERM)        # zuerst sauber, damit die Regler Neutral bekommen
    for _ in range(50):
        if not lebt(lauf):
            break
        time.sleep(0.1)
    else:
        os.kill(int(lauf["pid"]), signal.SIGKILL)
        time.sleep(0.5)
    return starten(lauf, "Programm antwortete 30 s nicht"), 0


def main():
    if "--einmal" in sys.argv:
        print(pruefen(0)[0])
        return
    try:
        import fcntl
        sperre = open(ORDNER / ".waechter.lock", "w")
        fcntl.flock(sperre, fcntl.LOCK_EX | fcntl.LOCK_NB)      # nie zwei Wächter gleichzeitig
    except (ImportError, OSError):
        return
    taub, ende = 0, time.monotonic() + 55
    while time.monotonic() < ende:
        ergebnis, taub = pruefen(taub)
        if ergebnis in ("neu gestartet", "wartet"):
            return                                    # dem Programm Zeit zum Starten geben
        time.sleep(ABSTAND_S)


if __name__ == "__main__":
    main()
