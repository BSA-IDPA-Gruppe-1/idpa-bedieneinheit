#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ganzes Programm mit App in Echtzeit, statt am Fahrzeug in einem simulierten Raum (IDPA Gruppe 1, mit KI-Unterstützung).

  python3 pi/simulation/echtzeit.py ~/fahrzeug.py zimmer --port 8110      dann http://127.0.0.1:8110 öffnen

Fahrweise, Trägheit und LiDAR wie in sim_welt.py. Regelung, Rechenfäden, Webserver und App laufen wie auf dem Pi, nur ohne PIN.
Unter /sim/lage steht, wo das Fahrzeug wirklich ist, und wie oft es angestossen ist."""
import argparse
import json
import os
import sys
import tempfile
import threading
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sim_welt


class EchteUhr:
    """Statt der künstlichen Uhr der Simulation die echte Zeit."""
    warteschlange = ()
    t = property(lambda self: time.monotonic(), lambda self, wert: None)

    def __getattr__(self, name):
        return getattr(time, name)


class Faeden:
    """Echte Fäden, nur der künstliche LiDAR von --sim bleibt aus: Hier misst der simulierte Raum."""
    def __getattr__(self, name):
        return getattr(threading, name)

    @staticmethod
    def Thread(target=None, **mehr):
        return threading.Thread(target=(lambda: None) if getattr(target, "__qualname__", "").startswith("Lidar._lesen") else target, **mehr)


class Leer(list):
    """Die Fäden des Programms rechnen selbst, der Takt der Simulation muss sie nicht anstossen."""
    def append(self, wert):
        pass


def main():
    p = argparse.ArgumentParser()
    p.add_argument("datei")
    p.add_argument("welt", nargs="?", default="zimmer")
    p.add_argument("--port", type=int, default=8110)
    p.add_argument("--heim", default="")
    p.add_argument("--zufall", type=int, default=1)
    p.add_argument("--winkel", type=float, default=0.0, help="so weit ist der LiDAR verdreht")
    a = p.parse_args()
    sim_welt.Uhr = EchteUhr
    sys.path.insert(0, os.path.dirname(os.path.abspath(a.datei)))
    import erkundung

    def vorher(sim):
        sim.m.threading, sim.m.datetime = Faeden(), datetime
        sim.m.PIN_AKTIV = False
        erkundung.anschliessen(vars(sim.m))
    s = sim_welt.Simulation(a.datei, sim_welt.WELTEN[a.welt](), a.heim or tempfile.mkdtemp(prefix="echtzeit_"), vorher=vorher,
                            signal=lambda t: False, zufall=a.zufall, lidar_winkel=a.winkel)
    s.scans = Leer()
    basis = s.m.handler_erstellen(s.st)
    s.st.front_schaetzung_mm = erkundung.FRONT_MM

    class Handler(basis):
        def do_GET(self):
            if self.path != "/sim/lage":
                return basis.do_GET(self)
            wert = json.dumps({"x": round(s.x), "y": round(s.y), "grad": round(s.a * 57.29578, 1), "weg_m": round(s.weg / 1000, 2),
                               "start_cm": round(((s.x - s.welt.start[0]) ** 2 + (s.y - s.welt.start[1]) ** 2) ** 0.5 / 10, 1),
                               "kontakte": s.kontakte, "verzug_ms": round(verzug[0] * 1000), "laengster_takt_ms": round(verzug[1] * 1000),
                               "ohne_app": bool(s.st.signalverlust)}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(wert)))
            self.end_headers()
            self.wfile.write(wert)
    server = s.m.Webserver(("127.0.0.1", a.port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"Bereit: http://127.0.0.1:{a.port}  Welt {a.welt}", flush=True)
    verzug, naechster = [0.0, 0.0], time.monotonic()
    while True:
        naechster += sim_welt.TICK
        t0 = time.monotonic()
        s.tick()
        jetzt = time.monotonic()
        verzug[0], verzug[1] = jetzt - naechster, max(verzug[1], jetzt - t0)
        if naechster > jetzt:
            time.sleep(naechster - jetzt)
        elif jetzt - naechster > 0.5:                  # zu langsam: nicht stundenlang nachholen
            naechster = jetzt


if __name__ == "__main__":
    main()
