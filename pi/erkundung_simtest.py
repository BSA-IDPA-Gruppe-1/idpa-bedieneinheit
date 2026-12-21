#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Simulationstest «Raum selbst erfassen», läuft auf dem Pi neben dem echten Programm.

Startet eine Kopie von fahrzeug.py mit --sim auf Port 8099: ohne GPIO (Regler und Servos
simuliert), ohne Kamera, mit simuliertem LiDAR (Raum 4 x 3 m mit drei Kisten). Eigener Ordner
unter /tmp, darum bleiben Einstellungen, PIN, Karten und Fahrprotokoll des Fahrzeugs unberührt.
Der simulierte LiDAR folgt der Fahrspur, so «fährt» das Fahrzeug durch den Testraum.

Aufruf:  python3 erkundung_simtest.py            (dauert etwa 4 min)
         python3 erkundung_simtest.py --fehler   wie am echten Boden: Das Fahrzeug dreht nur 70 %
                                                 und fährt nur 85 % von dem, was die Fahrspur schätzt
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
QUELLE = Path(ARGS[0]) if ARGS else Path.home() / "fahrzeug.py"
FEHLER = "--fehler" in sys.argv
DREH, WEG = (0.70, 0.85) if FEHLER else (1.0, 1.0)
ORDNER = Path("/tmp/erkundung_sim")
B = "http://127.0.0.1:8099"
C = "simtest"


def post(pfad, daten=None):
    r = urllib.request.Request(B + pfad, data=json.dumps(dict(daten or {}, client=C)).encode(),
                               headers={"Content-Type": "application/json"})
    try:
        return json.loads(urllib.request.urlopen(r, timeout=5).read())
    except urllib.error.HTTPError as e:
        return {"fehler": e.read().decode(errors="replace")[:200]}


def status():
    return json.loads(urllib.request.urlopen(f"{B}/api/status?client={C}", timeout=5).read())


def vorbereiten():
    shutil.rmtree(ORDNER, ignore_errors=True)
    (ORDNER / "home").mkdir(parents=True)
    shutil.copy2(QUELLE, ORDNER / "fahrzeug.py")
    shutil.copytree(QUELLE.parent / "static", ORDNER / "static")
    if not (ORDNER / "static" / "sim.jpg").exists():
        from PIL import Image
        Image.new("RGB", (640, 480), (60, 60, 60)).save(ORDNER / "static" / "sim.jpg")


def main():
    vorbereiten()
    umgebung = dict(os.environ, HOME=str(ORDNER / "home"))
    log = open(ORDNER / "sim.log", "w")
    prozess = subprocess.Popen([sys.executable, "fahrzeug.py", "--sim", "--ohne-pin", "--port", "8099"],
                               cwd=ORDNER, env=umgebung, stdout=log, stderr=subprocess.STDOUT)
    try:
        for _ in range(60):
            time.sleep(0.5)
            try:
                status()
                break
            except Exception:
                if prozess.poll() is not None:
                    sys.exit("Simulation startet nicht, siehe " + str(ORDNER / "sim.log"))
        else:
            sys.exit("Simulation antwortet nicht, siehe " + str(ORDNER / "sim.log"))
        laeuft = [True]

        wahr = [0.0, 0.0, 0.0]          # wirkliche Lage im Testraum (mm, mm, Grad im Uhrzeigersinn)
        letzte = [None]

        def koppeln():
            import math
            while laeuft[0]:
                try:
                    p = status()["fahrspur"]["pose"]
                    if letzte[0] is not None and p != [0.0, 0.0, 0.0]:
                        a = letzte[0]
                        ddreh = (p[2] - a[2] + 180) % 360 - 180
                        weg = math.hypot(p[0] - a[0], p[1] - a[1])
                        rueck = math.cos(math.atan2(p[0] - a[0], p[1] - a[1]) - math.radians(a[2])) < 0
                        wahr[2] += DREH * ddreh
                        w = math.radians(wahr[2])
                        wahr[0] += (-1 if rueck else 1) * WEG * weg * math.sin(w)
                        wahr[1] += (-1 if rueck else 1) * WEG * weg * math.cos(w)
                    elif p == [0.0, 0.0, 0.0] and letzte[0] not in (None, [0.0, 0.0, 0.0]):
                        pass        # Fahrspur am Startpunkt gelöscht: wirkliche Lage bleibt
                    letzte[0] = p
                    post("/api/sim", {"standort": [wahr[0] / 1000, wahr[1] / 1000, wahr[2]]})
                    post("/api/herzschlag")
                except Exception:
                    pass
                time.sleep(0.05)

        threading.Thread(target=koppeln, daemon=True).start()
        post("/api/freigabe", {"ohne_schutz": True})
        time.sleep(2)
        print("Start:", post("/api/erkunden", {"aktion": "start"}).get("meldung"))
        t0, alt = time.time(), None
        while time.time() - t0 < 600:
            s = status()
            e = s.get("erkundung")
            jetzt = (e or {}).get("text") or s.get("zustand")
            if jetzt != alt:
                p = s["fahrspur"]["pose"]
                print(f"{time.time() - t0:6.1f} s  x {p[0] / 10:6.0f} cm  y {p[1] / 10:6.0f} cm  {jetzt}", flush=True)
                alt = jetzt
            if not e and not s.get("rueckkehr") and time.time() - t0 > 5:
                break
            time.sleep(0.3)
        laeuft[0] = False
        s = status()
        print("\nEnde:", s.get("meldung"))
        print("Gesamtkarte:", s["gesamtkarte"]["standorte"], "Standorte,", s["gesamtkarte"]["punkte"], "Punkte")
        p = s["fahrspur"]["pose"]
        print(f"Abstand zum Startpunkt laut Fahrspur: {(p[0] ** 2 + p[1] ** 2) ** 0.5 / 10:.0f} cm, "
              f"wirklich: {(wahr[0] ** 2 + wahr[1] ** 2) ** 0.5 / 10:.0f} cm")
        print("\nProtokoll:")
        for datei in sorted((ORDNER / "home").rglob("fahrprotokoll_*.csv")):
            for zeile in datei.read_text(encoding="utf-8-sig").splitlines():
                if "Erkundung" in zeile or "Rückkehr" in zeile or "Startpunkt" in zeile:
                    teile = zeile.split(";")
                    print(" ", teile[0][11:19], teile[1])
        print("\nKarte als Bild:", next((ORDNER / "home").rglob("lidar_gesamtkarte.svg"), "keine"))
    finally:
        prozess.terminate()
        prozess.wait(timeout=10)


if __name__ == "__main__":
    main()
