#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""«Raum selbst erfassen» am Computer testen, ohne Fahrzeug (IDPA Gruppe 1, 23.12.2026).

    python3 testfahrt.py ~/fahrzeug.py zimmer                    eine Fahrt, Karte als Bild testfahrt.png
    python3 testfahrt.py ~/fahrzeug.py zimmer lidar_winkel=-21   LiDAR um 21 Grad verdreht montiert
    python3 testfahrt.py ~/fahrzeug.py langgang zug=-0.2         langer Gang, zieht nach links
    python3 testfahrt.py ~/fahrzeug.py --faelle [Suchwort]       schwierige Fälle
    python3 testfahrt.py ~/fahrzeug.py --zufall 30 [Saat]        Zufallsfahrten in verschiedenen Räumen

Lädt die echte fahrzeug.py mit künstlicher Uhr. sim_welt.py bewegt das Fahrzeug nach den Reglersignalen und liefert
die LiDAR-Punkte, mit Rauschen, Aussetzern und Mischpunkten an Kanten. Wände halten das Fahrzeug auf, jeder Kontakt
wird gezählt. Räume: siehe WELTEN in sim_welt.py. Die Motoren verhalten sich wie in der Aufzeichnung vom 29.12.2026
(echt=1). Mit echt=0 lassen sich andere Motoren vorgeben: vmax, dreh, schwelle, seite. Braucht numpy und pillow, läuft
nicht auf dem Fahrzeug selbst.
"""
import concurrent.futures
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HIER, os.path.dirname(HIER)]

FAELLE = {
    "Verbindung alle 6 s für 0,8 s weg": ["zimmer", "vmax=700", "zufall=1", "lidar_winkel=-21", "aussetzer=[6,0.8]"],
    "Verbindung alle 25 s für 4 s weg": ["testraum", "vmax=700", "zufall=2", "aussetzer=[25,4]"],
    "Verbindung länger als 10 s weg": ["testraum", "vmax=700", "zufall=2", "aussetzer=[20,14]"],
    "LiDAR alle 9 s für 1,5 s weg": ["zimmer", "vmax=700", "zufall=3", "lidar_aussetzer=[9,1.5]"],
    "LiDAR fällt ganz aus": ["testraum", "vmax=700", "zufall=3", "lidar_aussetzer=[30,20]"],
    "LiDAR rutscht nach 15 s um 25 Grad": ["zimmer", "vmax=700", "zufall=201", "verdreht_ab=[15,25]"],
    "Person läuft durch das Zimmer": ["zimmer", "vmax=1100", "zufall=5", "person=1", "lidar_winkel=-21"],
    "Schwarze Möbel, schlechter LiDAR": ["schwarz", "vmax=1100", "zufall=7", "ungueltig=0.45", "lidar_winkel=-44"],
    "Vollgestellt": ["eng", "vmax=700", "zufall=8"],
    "Start quer in einer 45-cm-Lücke": ["eng", "vmax=700", "zufall=82", "start=[-183,628,-1.521]", "gemessen=1"],
    "Teppich, braucht viel Kraft": ["zimmer", "vmax=500", "zufall=10", "schwelle=0.5", "dreh=0.6", "echt=0"],
    "Motoren sehr langsam": ["testraum", "vmax=150", "zufall=11", "echt=0"],
    "Motoren sehr schnell": ["zimmer", "vmax=4000", "zufall=12", "schwelle=0.12", "echt=0"],
    "Eine Seite 25 % schwächer": ["zimmer", "vmax=700", "zufall=13", "seite=0.75", "echt=0"],
    "Glastür": ["glas", "vmax=900", "zufall=14", "lidar_winkel=-21"],
    "Glastür in der Wand eines Gangs": ["glasgang", "zufall=1"],
    "Glastür quer im Gang": ["glastuer", "zufall=2"],
    "Eine ganze Wand aus Glas": ["glasfront", "zufall=4"],
    "Dinge unter der LiDAR-Ebene": ["niedrig", "vmax=900", "zufall=15"],
    "Langer Gang, 31 m": ["langgang", "zufall=1"],
    "Langer Gang, zieht stark nach links": ["langgang", "zufall=19", "zug=-0.2"],
    "Langer Gang, LiDAR rutscht nach 40 s um 17 Grad": ["langgang", "zufall=18", "verdreht_ab=[40,17]"],
    "Rechenverzug 0,25 s": ["zimmer", "vmax=1100", "zufall=17", "verzug=0.25"],
}


def person(t):
    """Geht nach 25 s durch den Raum, bleibt 8 s stehen, geht weiter."""
    u = t - 25
    if u < 0 or u >= 22:
        return None
    return (1500 - 200 * u, 400) if u < 6 else (300, 400) if u < 14 else (300 - 220 * (u - 14), 400)


def fahrt(datei, welt, start=None, bild=None, dauer=900, **o):
    import erkundung
    import sim_welt
    erkundung.SYNCHRON = True
    for name in ("fahrspur", "navigation"):          # in älteren Ständen gibt es sie nicht
        try:
            __import__(name).SYNCHRON = True
        except ImportError:
            pass
    heim = tempfile.mkdtemp(prefix="sim_")
    w = sim_welt.WELTEN[welt](start=start) if start else sim_welt.WELTEN[welt]()
    if o.pop("person", 0):
        w.personen.append(person)
    halter = {}
    if "aussetzer" in o:                             # Verbindung zur App: alle x s für y s weg
        x, y = o.pop("aussetzer")
        o["signal"] = lambda t: t < 8 or (t % x) > y
    if "lidar_aussetzer" in o:
        u, v = o.pop("lidar_aussetzer")
        o["lidar_an"] = lambda t: t < 8 or (t % u) > v
    if "verdreht_ab" in o:                           # LiDAR rutscht nach t Sekunden auf einen neuen Winkel
        ab, neu = o.pop("verdreht_ab")

        def signal(t):
            if t > ab and halter:
                halter["s"].lidar_winkel = neu
            return True
        o["signal"] = signal
    gemessen = o.pop("gemessen", 0)
    s = sim_welt.Simulation(datei, w, heim, vorher=lambda sim: erkundung.anschliessen(vars(sim.m)), **o)
    halter["s"] = s
    if gemessen:                                     # wie nach einer früheren Erkundung
        erkundung.GEMESSEN.update(t=s.uhr.t, eigen=None)
    b = s.lauf(dauer)
    if bild:
        sim_welt.bild(s, bild, f"{welt}: {b['standorte']} Standorte, Deckung {b['deckung']} %, {len(b['kontakte'])} Kontakte, {b['zeit']} s")
    shutil.rmtree(heim, ignore_errors=True)
    return b


def optionen(liste):
    o = {}
    for k in liste:
        name, wert = k.split("=", 1)
        try:
            wert = json.loads(wert)
        except ValueError:
            pass
        o[name] = wert
    return o


def zeile(b):
    k = [(z, phase, art, f"{v} mm/s") for z, v, phase, art, *_ in b["kontakte"]]
    return (f"{b['standorte']} Standorte, Deckung {b['deckung']} %, Kontakte {k or 'keine'}, Kartenfehler {b['kartenfehler_mm']} mm, "
            f"{b['abstand_start_cm']} cm vom Start, {b['zeit']} s" + (f", {b['glas']} Glasscheiben" if b.get("glas") else "") + f"\n      {b['schluss']}")


def einzeln(datei, args):
    """Eine Fahrt im eigenen Prozess, damit sie parallel laufen können."""
    r = subprocess.run([sys.executable, os.path.abspath(__file__), datei, "--json", *args], capture_output=True, text=True)
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"absturz": (r.stdout + r.stderr)[-1500:]}


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return
    datei, art, rest = os.path.abspath(os.path.expanduser(sys.argv[1])), sys.argv[2], sys.argv[3:]
    if art == "--json":
        print(json.dumps(fahrt(datei, rest[0], **optionen(rest[1:]))))
        return
    if art == "--faelle":
        liste = [(n, a) for n, a in FAELLE.items() if not rest or any(w.lower() in n.lower() for w in rest)]
    elif art == "--zufall":
        z = random.Random(int(rest[1]) if len(rest) > 1 else 1)
        welten = ("zimmer", "testraum", "schulzimmer", "wohnung", "gang", "eng", "langgang")
        liste = []
        for i in range(int(rest[0]) if rest else 12):
            echt = z.choice([1, 1, 0])               # gemessene Motoren, halb bis doppelt so stark (700 = gemessen), oder erfundene
            liste.append((f"Nr. {i + 1}", [
                welten[i % 7], f"vmax={z.choice([350, 500, 700, 700, 1000, 1400] if echt else [260, 400, 700, 1100, 1800, 2600])}", f"zufall={z.randrange(10000)}",
                f"dreh={z.uniform(.45, 1.1):.2f}", f"schwelle={z.uniform(.08, .33):.2f}", f"seite={z.uniform(.86, 1.06):.2f}",
                f"ungueltig={z.choice([.1, .2, .35, .5])}", f"rauschen={z.randint(5, 14)}",
                f"lidar_winkel={z.choice([0, -21, -44, 13, 90, 180, -7])}", f"verzug={z.uniform(.04, .16):.2f}",
                f"echt={echt}", f"zug={z.uniform(-.16, .16):.2f}", f"zug_rueck={z.uniform(-.12, .12):.2f}"]))
    else:
        b = fahrt(datei, art, bild="testfahrt.png", **optionen(rest))
        print(zeile(b), "\n      Bild: testfahrt.png")
        return
    gut = 0
    with concurrent.futures.ThreadPoolExecutor(max(1, (os.cpu_count() or 2))) as ex:
        for (name, a), b in zip(liste, ex.map(lambda f: einzeln(datei, f[1]), liste)):
            if "absturz" in b:
                print("ABSTURZ", name, a, b["absturz"], flush=True)
                continue
            ok = ("Wieder am Startpunkt" in b["schluss"] and not b["kontakte"] and b["deckung"] >= 82
                  and (a[0].startswith("glas") or not b.get("glas")))              # wo kein Glas ist, darf es keines finden
            gut += ok
            if art == "--faelle" or not ok:
                print(f"{name} ({' '.join(a)}):\n      {zeile(b)}", flush=True)
    print(f"{gut} von {len(liste)} ohne Kontakt, vollständig und wieder am Start")


if __name__ == "__main__":
    main()
