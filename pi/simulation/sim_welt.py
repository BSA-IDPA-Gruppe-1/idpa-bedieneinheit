# -*- coding: utf-8 -*-
"""Realistische Simulation des Erkundungsfahrzeugs (nur zum Testen, läuft nicht auf dem Pi).

Lädt eine fahrzeug.py mit künstlicher Uhr, bewegt das Fahrzeug nach den Reglersignalen und liefert dem
Programm LiDAR-Umdrehungen. Wände halten das Fahrzeug auf, jeder Kontakt wird gezählt.

Masse aus Fotos und Journal: Achsabstand 91 mm, Räder 65 mm, Breite 206 mm, Kameraspitze 171 mm vor der
mittleren Achse, Heck 155 mm dahinter, LiDAR 43 mm hinter der mittleren Achse, 23 cm über dem Boden.
"""
import importlib.util
import json
import math
import os
import random
import sys
import time as echte_zeit
from datetime import datetime as echtes_datum, timedelta
from pathlib import Path

import numpy as np

TICK = 0.02
LIDAR_HZ = 9.9
PUNKTE = 504

# ---------------------------------------------------------------- Welten


def kasten(x0, y0, x1, y1):
    return [(x0, y0, x1, y0), (x1, y0, x1, y1), (x1, y1, x0, y1), (x0, y1, x0, y0)]


def zug(*p):
    return [(p[i][0], p[i][1], p[i + 1][0], p[i + 1][1]) for i in range(len(p) - 1)]


def bein(x, y, r=20):
    return kasten(x - r, y - r, x + r, y + r)


GLAS_MM, GLAS_JE_GRAD = 680.0, 9.0      # Fahrt vom 30.12.2026: Senkrecht sieht der LiDAR Glas ab 68 cm, 30 Grad schräg ab 41 cm
if os.environ.get("GLAS") == "schmal":  # sauberes Glas: nur auf 12 Grad genau senkrecht
    GLAS_MM, GLAS_JE_GRAD = 1200.0, 50.0


class Welt:
    """sichtbar: sieht der LiDAR. fest: hält das Fahrzeug auf. glas: fest, der LiDAR sieht es nur aus der Nähe und fast senkrecht."""

    def __init__(self, name, start=(0.0, 0.0, 0.0)):
        self.name, self.start = name, start
        self.teile = []                 # (segmente, sichtbar, fest)
        self.personen = []              # Funktion t -> (x, y) oder None

    def dazu(self, segmente, sichtbar=True, fest=True, echo=1.0, glas=False):
        """echo: Anteil der Strahlen, die zurückkommen (schwarze Möbel: wenig)."""
        sichtbar = sichtbar and not glas
        self.teile.append((list(segmente), sichtbar, fest, glas))
        self.echo = getattr(self, "echo", []) + [echo] * (len(segmente) if sichtbar else 0)
        return self

    def fertig(self):
        def sammeln(i):
            s = [q for t in self.teile if t[i] for q in t[0]]
            return np.array(s, float).reshape(-1, 4)
        self.sicht, self.fest, self.glas = sammeln(1), sammeln(2), sammeln(3)
        self.echo = np.array(self.echo, float)
        return self


def gedreht(segmente, grad):
    """Segmente um den Startpunkt drehen, damit nicht alles parallel zum Fahrzeug steht."""
    c, k = math.cos(math.radians(grad)), math.sin(math.radians(grad))
    return [(x0 * c + y0 * k, -x0 * k + y0 * c, x1 * c + y1 * k, -x1 * k + y1 * c) for x0, y0, x1, y1 in segmente]


def welt_zimmer(start=(0.0, 0.0, 0.0)):
    """Erfundenes Zimmer 4,4 x 3,8 m mit Nische, Bett, Schreibtisch, Drehstuhl, Regal und Kleinkram."""
    w = Welt("Zimmer", start)
    s = zug((-1900, -1300), (1500, -1300), (1500, -700), (2500, -700), (2500, 2500), (-1900, 2500), (-1900, -1300))
    s += kasten(-1900, 1500, 100, 2500)                    # Bett
    s += kasten(2150, 300, 2500, 1500)                     # Regal
    for x, y in ((900, 1950), (2000, 1950)):               # Schreibtisch: nur die vorderen Beine stehen frei
        s += bein(x, y, 25)
    s += kasten(1300, 1500, 1330, 1530) + kasten(1560, 1480, 1590, 1510) + kasten(1430, 1700, 1460, 1730)      # Stuhl
    s += kasten(-1500, -300, -1250, -60) + kasten(700, -1300, 1050, -1050) + kasten(1750, -480, 1950, -300)
    return w.dazu(gedreht(s, 40)).fertig()


def welt_testraum(start=(0.0, 0.0, 0.0)):
    """Der eingebaute Simulationsraum 4 x 3 m mit drei Kisten."""
    w = Welt("Testraum", start)
    w.dazu(kasten(-2000, -1000, 2000, 2000))
    for x0, x1, y0, y1 in ((0.1, 0.5, 0.9, 1.1), (-1.6, -1.0, -0.8, -0.2), (1.2, 2.0, -1.0, -0.4)):
        w.dazu(kasten(x0 * 1000, y0 * 1000, x1 * 1000, y1 * 1000))
    return w.fertig()


def welt_schulzimmer(start=(0.0, 0.0, 0.0)):
    """8 x 7 m, Tische und Stühle: Der LiDAR sieht nur die Beine."""
    w = Welt("Schulzimmer", start)
    w.dazu(kasten(-1000, -1200, 7000, 5800))
    z = random.Random(5)
    for r in range(3):
        for c in range(3):
            x, y = 600 + c * 2100, 700 + r * 1500
            for dx in (0, 1200):
                for dy in (0, 500):
                    w.dazu(bein(x + dx, y + dy))
            for k in (300, 900):
                sx, sy = x + k + z.uniform(-80, 80), y - 350 + z.uniform(-60, 60)
                for dx in (-190, 190):
                    for dy in (-190, 190):
                        w.dazu(bein(sx + dx, sy + dy, 12))
    w.dazu(kasten(5600, -1200, 7000, -700))
    return w.fertig()


def welt_wohnung(start=(0.0, 0.0, 0.0)):
    """Zwei Zimmer und ein Gang, Türen 80 cm."""
    w = Welt("Wohnung", start)
    w.dazu(kasten(-1500, -1200, 5500, 4600))
    w.dazu(zug((-1500, 1800), (200, 1800)) + zug((1000, 1800), (3300, 1800)) + zug((4100, 1800), (5500, 1800)))
    w.dazu(zug((-1500, 1900), (200, 1900), (200, 1800)) + zug((1000, 1800), (1000, 1900), (3300, 1900), (3300, 1800))
           + zug((4100, 1800), (4100, 1900), (5500, 1900)))
    w.dazu(zug((2000, -1200), (2000, 1800)) + zug((2100, -1200), (2100, 1800)))
    w.dazu(kasten(-1500, 1200, -900, 1800) + kasten(1200, -1200, 2000, -600) + kasten(4500, -1200, 5500, -200))
    w.dazu(kasten(2600, 200, 3000, 700))
    return w.fertig()


def welt_gang(start=(0.0, 0.0, 0.0)):
    """Gang 9 m x 1,6 m mit zwei Nischen und einer Kiste."""
    w = Welt("Gang", start)
    w.dazu(zug((-800, -700), (-800, 2500), (-1500, 2500), (-1500, 3300), (-800, 3300), (-800, 8300), (800, 8300),
               (800, 5600), (1400, 5600), (1400, 4800), (800, 4800), (800, -700), (-800, -700)))
    w.dazu(kasten(350, 3600, 800, 4100))
    return w.fertig()


def welt_langgang(start=(0.0, 0.0, 0.0)):
    """Langer Gang 31 m x 3 m, schräg zum Fahrzeug, mit Türnischen, Seitengang, offener Tür und etwas Kleinkram."""
    w = Welt("Langer Gang", start)
    l, r, u, o = -1500, 1500, -16500, 14500
    s = zug((l, u), (l, -9000), (l - 250, -9000), (l - 250, -8000), (l, -8000), (l, -3300), (-6000, -3300), (-6000, -400), (l, -400),
            (l, 5000), (l - 250, 5000), (l - 250, 6000), (l, 6000), (l, o))
    s += zug((l, o), (r, o), (r, 9000), (r + 250, 9000), (r + 250, 8000), (r, 8000), (r, 700), (4500, 700), (4500, -1300), (r, -1300),
             (r, -6000), (r + 250, -6000), (r + 250, -7000), (r, -7000), (r, u), (l, u))
    s += kasten(r - 350, -5900, r, -5300) + kasten(l, 9000, l + 300, 9800) + kasten(-3600, -700, -3200, -400)
    for x, y in ((-900, 2300), (-900, 2700), (-1300, 2300), (-1300, 2700)):
        s += bein(x, y, 14)
    return w.dazu(gedreht(s, -14)).fertig()


def welt_keller(start=(0.0, 0.0, 0.0)):
    """Erfundener Kellergang 30 m x 2,8 m: links alle 1,6 m ein Mauerpfeiler, rechts glatter Beton mit Türnischen, am Ende eine Tür."""
    w = Welt("Keller", start)
    l, r, u, o = -1300, 1500, -23000, 7000
    links, y = [(l, u)], u + 900
    while y < o - 900:
        links += [(l, y), (l + 160, y), (l + 160, y + 800), (l, y + 800)]
        y += 1600
    s = zug(*links, (l, o)) + zug((l, o), (r, o))
    s += zug((r, o), (r, 2500), (r + 120, 2500), (r + 120, 1500), (r, 1500), (r, -11000), (r + 120, -11000), (r + 120, -12000), (r, -12000), (r, u), (l, u))
    s += bein(l + 230, 5600, 55) + kasten(r - 260, -17500, r, -17100)
    return w.dazu(gedreht(s, 12)).fertig()


def welt_glas(start=(0.0, 0.0, 0.0)):
    """Zimmer 4 x 3,6 m mit Glastür, dahinter Terrasse mit Geländer."""
    w = Welt("Glas", start)
    w.dazu(zug((-1800, -1200), (2200, -1200), (2200, 400)) + zug((2200, 1600), (2200, 2400), (-1800, 2400), (-1800, -1200)))
    w.dazu(zug((2200, 400), (2200, 1600)), sichtbar=False)
    w.dazu(zug((2300, -600), (4200, -600), (4200, 2600), (2300, 2600)), fest=False)
    w.dazu(kasten(-600, 1300, 0, 1800))
    return w.fertig()


def welt_glasgang(start=(0.0, 0.0, 0.0)):
    """Gang 16 x 1,9 m, schräg zum Fahrzeug, in der linken Wand eine 1,1 m breite Glastür in einer Nische. Dahinter ein Zimmer."""
    w = Welt("Glasgang", start)
    waende = zug((-900, 6000), (-900, -1500), (1000, -1500), (1000, 14500), (-900, 14500), (-900, 7100))
    waende += zug((-900, 6000), (-1020, 6000)) + zug((-900, 7100), (-1020, 7100))
    waende += zug((-1020, 6000), (-1120, 6000), (-1120, 3600), (-5200, 3600), (-5200, 9000), (-1120, 9000), (-1120, 7100), (-1020, 7100))
    w.dazu(gedreht(waende + kasten(-3900, 5200, -3200, 6300), 24))
    w.dazu(gedreht(zug((-1020, 6000), (-1020, 7100)), 24), glas=True)
    return w.fertig()


def welt_glastuer(start=(0.0, 0.0, 0.0)):
    """Gang 9 x 2,2 m mit einer zweiflügligen Glastür quer im Gang, in der Mitte ein Pfosten. Dahinter geht der Gang weiter."""
    w = Welt("Glastür im Gang", start)
    waende = zug((-1100, -2000), (1100, -2000), (1100, 13000), (-1100, 13000), (-1100, -2000))
    waende += kasten(-30, 6975, 30, 7025) + kasten(-1100, 6960, -1050, 7040) + kasten(1050, 6960, 1100, 7040)
    w.dazu(gedreht(waende, -13))
    w.dazu(gedreht(zug((-1050, 7000), (-30, 7000)) + zug((30, 7000), (1050, 7000)), -13), glas=True)
    return w.fertig()


def welt_glasfront(start=(0.0, 0.0, 0.0)):
    """Zimmer 5,2 x 4,4 m, eine ganze Seite aus Glas, draussen Bäume und eine Mauer."""
    w = Welt("Glasfront", start)
    w.dazu(gedreht(zug((2700, 2600), (-2500, 2600), (-2500, -1800), (2700, -1800)) + kasten(2660, 380, 2740, 460)
                   + kasten(-700, 1200, 300, 1900) + kasten(-2500, -1800, -1700, -900), 8))
    w.dazu(gedreht(zug((2700, -1800), (2700, 380)) + zug((2700, 460), (2700, 2600)), 8), glas=True)
    w.dazu(gedreht(bein(4200, -700, 130) + bein(5100, 1500, 160) + zug((7400, -4000), (7400, 5000)), 8), fest=False)
    return w.fertig()


def welt_niedrig(start=(0.0, 0.0, 0.0)):
    """Zimmer mit Dingen, die unter der LiDAR-Ebene liegen: Schuhe, Teppichrolle, Kiste."""
    w = Welt("Niedrig", start)
    w.dazu(kasten(-1900, -1300, 2100, 2300))
    w.dazu(kasten(900, 1100, 1400, 1500))
    w.dazu(kasten(-350, 900, 100, 1050) + kasten(900, -200, 1100, 300) + kasten(-1300, -300, -900, -150), sichtbar=False)
    return w.fertig()


def welt_schwarz(start=(0.0, 0.0, 0.0)):
    """Wohnzimmer mit schwarzem Sofa und schwarzem Möbel: fast kein Echo."""
    w = Welt("Schwarz", start)
    w.dazu(kasten(-2100, -1400, 2500, 2900))
    w.dazu(kasten(-2100, 900, -1200, 2700), echo=0.12)
    w.dazu(kasten(1300, 900, 1800, 1700), echo=0.06)
    w.dazu(kasten(200, 1500, 700, 1900))
    for x, y in ((1500, -900), (1900, -900), (1500, -500), (1900, -500)):
        w.dazu(bein(x, y, 14), echo=0.35)
    return w.fertig()


def welt_eng(start=(0.0, 0.0, 0.0)):
    """Vollgestelltes Zimmer mit Lücken von 35 bis 60 cm."""
    w = Welt("Eng", start)
    w.dazu(kasten(-1500, -900, 2300, 2500))
    w.dazu(kasten(-1500, 700, -400, 1100) + kasten(50, 700, 900, 1100) + kasten(1300, 300, 1700, 1500))
    w.dazu(kasten(-900, 1650, -300, 2000) + kasten(300, 1500, 700, 2050) + kasten(900, -900, 1500, -300))
    return w.fertig()


WELTEN = {"schwarz": welt_schwarz, "eng": welt_eng, "zimmer": welt_zimmer, "testraum": welt_testraum, "langgang": welt_langgang, "keller": welt_keller, "schulzimmer": welt_schulzimmer, "wohnung": welt_wohnung,
          "gang": welt_gang, "glas": welt_glas, "glasgang": welt_glasgang, "glastuer": welt_glastuer, "glasfront": welt_glasfront,
          "niedrig": welt_niedrig}

# ---------------------------------------------------------------- Geometrie

# Umriss um die mittlere Achse: x rechts, y vorne (x0, y0, x1, y1)
UMRISS = ((-103, -124, 103, 124), (-45, -155, 45, 125), (-50, 125, 50, 171))
GROESSER = float(os.environ.get("GROESSER", 0))     # mm: Fahrzeug auf allen Seiten grösser, als das Programm annimmt
UMRISS = tuple((a - GROESSER, b - GROESSER, c + GROESSER, d + GROESSER) for a, b, c, d in UMRISS)
ACHSE = 43.0                       # mittlere Achse vor dem LiDAR


def in_achse(seg, m):
    """Segmente aus der Welt in das Koordinatensystem der mittleren Achse. m = (x, y, Winkel)."""
    c, s = math.cos(m[2]), math.sin(m[2])
    dx0, dy0, dx1, dy1 = seg[:, 0] - m[0], seg[:, 1] - m[1], seg[:, 2] - m[0], seg[:, 3] - m[1]
    return np.column_stack((dx0 * c - dy0 * s, dx0 * s + dy0 * c, dx1 * c - dy1 * s, dx1 * s + dy1 * c))


def beruehrt(seg_lokal, rand=0.0):
    """Schneidet ein Segment eines der Rechtecke des Umrisses?"""
    if not len(seg_lokal):
        return False
    x0, y0, x1, y1 = seg_lokal.T
    dx, dy = x1 - x0, y1 - y0
    for a, b, c, d in UMRISS:
        a, b, c, d = a - rand, b - rand, c + rand, d + rand
        t0, t1 = np.zeros(len(x0)), np.ones(len(x0))
        ok = np.ones(len(x0), bool)
        for p, q in ((-dx, x0 - a), (dx, c - x0), (-dy, y0 - b), (dy, d - y0)):
            with np.errstate(divide="ignore", invalid="ignore"):
                r = q / p
            parallel = np.abs(p) < 1e-9
            ok &= ~(parallel & (q < 0))
            t0 = np.where((p < 0) & ~parallel, np.maximum(t0, r), t0)
            t1 = np.where((p > 0) & ~parallel, np.minimum(t1, r), t1)
        if (ok & (t0 <= t1)).any():
            return True
    return False


def strahlen(seg, x, y, winkel, nummer=False):
    """Distanz bis zum ersten Segment für jeden Winkel (rad, im Uhrzeigersinn ab +y). inf ohne Treffer."""
    if not len(seg):
        return np.full(len(winkel), np.inf)
    ux, uy = np.sin(winkel)[:, None], np.cos(winkel)[:, None]
    ax, ay = seg[:, 0] - x, seg[:, 1] - y
    ex, ey = seg[:, 2] - seg[:, 0], seg[:, 3] - seg[:, 1]
    nenner = ux * ey - uy * ex
    with np.errstate(divide="ignore", invalid="ignore"):
        t = (ax * ey - ay * ex) / nenner
        u = (ax * uy - ay * ux) / nenner
    t = np.where((np.abs(nenner) > 1e-9) & (t > 0) & (u >= 0) & (u <= 1), t, np.inf)
    return (t.min(axis=1), t.argmin(axis=1)) if nummer else t.min(axis=1)


# ---------------------------------------------------------------- künstliche Uhr und Fäden

class Uhr:
    kuenstlich = True

    def __init__(self):
        self.t = 1000.0
        self.warteschlange = []

    def monotonic(self):
        return self.t

    def time(self):
        return 1.8e9 + self.t

    def perf_counter(self):
        return self.t

    def sleep(self, s):
        pass

    def __getattr__(self, name):
        return getattr(echte_zeit, name)


RECHENZEIT = {"_abgleichen": 1.2, "rechnen": 0.4, "_mittel_speichern": 0.1}


def faeden(uhr):
    import threading as echt

    class Faden:
        def __init__(self, target=None, args=(), kwargs=None, daemon=None, name=None):
            self.target, self.args, self.kwargs = target, args, kwargs or {}

        def start(self):
            n = getattr(self.target, "__name__", "")
            if n in RECHENZEIT:
                uhr.warteschlange.append((uhr.t + RECHENZEIT[n], self))

        def join(self, *a):
            pass

        def is_alive(self):
            return False

    class Modul:
        Thread = Faden

        def __getattr__(self, name):
            return getattr(echt, name)
    return Modul()


# So ist das Fahrzeug seit dem 29.12.2026 eingestellt. Dafür gilt das Motormodell in echter_motor()
EINSTELLUNGEN = dict(regler_voll=1.0, anlauf=0.0, doppeltipp=False, dreh_tempo_min=0.35, lidar_front_mm=190, lidar_heck_mm=160,
                     geradeaus=0.1, geradeaus_rueck=-0.02)


class Simulation:
    def __init__(self, datei, welt, heim, vmax=700.0, dreh=0.75, schwelle=0.18, seite=0.95, ungueltig=0.20, rauschen=9.0,
                 lidar_winkel=0.0, zufall=1, echt=1, zug=-0.06, zug_rueck=0.03, einstellungen=None, verzug=0.07, signal=None, vorher=None, lidar_an=None, boden=(1.0, 1.0, 1.0, 1.0)):
        """boden: Faktoren zum Betonboden vom 29.12.2026 für (Gas zum Rollen, Tempo, Gas zum Drehen, Drehrate). Teppich etwa
        (1.6, 0.8, 2.2, 0.7), glatt und leicht (0.8, 1.2, 0.8, 1.3)."""
        self.lidar_an, self.boden = lidar_an, boden
        self.echt, self.zug, self.zug_rueck, self.haft = echt, zug, zug_rueck, 0.12
        self.befehle, self.schlinger = [(0.0, 0.0)] * 3, 0.0       # Fahrbefehle wirken erst nach 0,06 s
        self.welt, self.vmax, self.dreh, self.schwelle, self.seite = welt, vmax, dreh, schwelle, seite
        self.ungueltig, self.rauschen, self.lidar_winkel, self.verzug = ungueltig, rauschen, lidar_winkel, verzug
        self.signal = signal or (lambda t: True)       # Verbindung zur App da?
        self.rng = np.random.default_rng(zufall)
        self.uhr = Uhr()
        heim = Path(heim)
        heim.mkdir(parents=True, exist_ok=True)
        (heim / "erkundung").mkdir(exist_ok=True)
        if einstellungen is None:                      # erfundene Motoren (echt=0): nur die Regler sind wie am Fahrzeug
            einstellungen = EINSTELLUNGEN if echt else {k: EINSTELLUNGEN[k] for k in ("regler_voll", "anlauf", "doppeltipp")}
        if einstellungen:
            (heim / "erkundung" / "einstellungen.json").write_text(json.dumps(einstellungen))
        os.environ["HOME"] = str(heim)
        self.heim = heim
        uhr = self.uhr
        ordner = str(Path(datei).resolve().parent)
        if ordner not in sys.path:
            sys.path.insert(0, ordner)
        spec = importlib.util.spec_from_file_location("fahrzeug_sim", datei)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        self.m = m
        m.time = uhr
        m.threading = faeden(uhr)
        basis = echtes_datum(2026, 12, 23, 15, 0, 0)

        class Datum(echtes_datum):
            @classmethod
            def now(cls, tz=None):
                return basis + timedelta(seconds=uhr.t - 1000.0)
        m.datetime = Datum
        if vorher:
            vorher(self)
        self.st = m.Steuerung(sim=True)
        self.st.lidar.quelle = object()
        if getattr(uhr, "kuenstlich", False) and "betrieb" in sys.modules:       # der Taktwächter misst in echter Zeit
            sys.modules["betrieb"].HAENGER_S = sys.modules["betrieb"].HAENGER_ENDE_S = math.inf
        # Lage des LiDAR in der Welt
        self.x, self.y, self.a = (float(k) for k in welt.start)
        self.vl = self.vr = 0.0
        self.strahl = 0.0
        self.umdrehung = []
        self.kontakte = []                  # (Zeit, Geschwindigkeit mm/s, Phase, vorwärts/drehen)
        self.druckzeit = 0.0
        self.im_kontakt = False
        self.kontakt_frei_seit = -9.0
        self.weg = 0.0
        self.min_abstand = 1e9
        self.bahn = [(self.x, self.y)]
        self.scans = []                     # (fällig, ...) für das neue Modul
        self.letzter_kontakt = -9.0
        self.texte = []
        self.faktor_t = 0

    # ---- Bewegung ----
    def achse(self, x, y, a):
        return (x + ACHSE * math.sin(a), y + ACHSE * math.cos(a), a)

    def feste(self):
        seg = self.welt.fest
        extra = []
        for p in self.welt.personen:
            q = p(self.uhr.t - 1000.0)
            if q:
                extra += kasten(q[0] - 70, q[1] - 130, q[0] + 70, q[1] + 130)
        return np.vstack((seg, np.array(extra, float))) if extra else seg

    def bewegen(self):
        st = self.st
        def seite(r, faktor):
            c = r.signal * (-1 if r.invertiert else 1)
            c = 0.0 if abs(c) < 0.05 else c
            return c * faktor
        cl, cr = seite(st.links, 1.0), seite(st.rechts, self.seite)
        vor, diff = (cl + cr) / 2, (cl - cr) / 2
        # Drehen auf der Stelle braucht Kraft gegen den Schlupf, beim Rollen weniger
        s = self.schwelle * (0.25 if abs(self.vl + self.vr) / 2 > 40 else 1.0)
        diff_wirk = math.copysign(max(0.0, abs(diff) - s) / (1 - s), diff)
        ziel_v, ziel_d = vor * self.vmax, diff_wirk * self.vmax * self.dreh
        if self.echt:
            self.befehle.append((cl, cr * (1.0 / self.seite if self.seite else 1.0)))
            ziel_v, ziel_d = self.echter_motor(*self.befehle.pop(0))
        ist_v, ist_d = (self.vl + self.vr) / 2, (self.vl - self.vr) / 2
        def nach(ist, ziel, an, ab):
            tau = ab if abs(ziel) < abs(ist) or ziel * ist < 0 else an
            return ist + (ziel - ist) * min(1.0, TICK / tau)
        if self.echt:                                  # träge wie am 29.12.2026 gemessen: rollt nach dem Stopp noch aus
            ist_v, ist_d = nach(ist_v, ziel_v, 0.28, 0.25), nach(ist_d, ziel_d, 0.10, 0.16)
        else:
            ist_v, ist_d = nach(ist_v, ziel_v, 0.12, 0.05), nach(ist_d, ziel_d, 0.12, 0.05)
        ist_v *= 1 + self.rng.normal(0, 0.02)
        ist_d *= 1 + self.rng.normal(0, 0.04)
        self.vl, self.vr = ist_v + ist_d, ist_v - ist_d
        om = 2 * ist_d / 206.0
        if abs(ist_v) < 0.5 and abs(om) < 0.005:
            self.druck(False, 0, 0, vor, diff)
            return
        ax, ay, a = self.achse(self.x, self.y, self.a)
        fest = self.feste()
        nah = self.nahe(fest, ax, ay)
        def frei(px, py, pa):
            return not beruehrt(in_achse(nah, (px, py, pa)))
        dx, dy, da = ist_v * TICK * math.sin(a), ist_v * TICK * math.cos(a), om * TICK
        if frei(ax + dx, ay + dy, a + da):
            n = (ax + dx, ay + dy, a + da)
            self.druck(False, ist_v, om, vor, diff)
        else:
            self.druck(True, ist_v, om, vor, diff)
            if abs(da) > 1e-4 and frei(ax, ay, a + da * 0.5):
                n = (ax, ay, a + da * 0.5)
            elif frei(ax + dx * 0.5, ay + dy * 0.5, a):
                n = (ax + dx * 0.5, ay + dy * 0.5, a)
            else:
                n = (ax, ay, a)
                self.vl *= 0.2
                self.vr *= 0.2
        self.weg += math.hypot(n[0] - ax, n[1] - ay)
        self.a = n[2]
        self.x, self.y = n[0] - ACHSE * math.sin(self.a), n[1] - ACHSE * math.cos(self.a)

    def echter_motor(self, cl, cr):
        """Regler links/rechts -> (Tempo, halbe Differenz der Seiten) in mm/s.
        Aus den vier Fahrten im Keller vom 29.12.2026: Tempo 3300 mm/s x (Mittel - 0,078), zum Losfahren braucht es mehr. Auf der
        Stelle drehen 500 Grad/s x (Gas - 0,13). Beim Rollen lenkt ein Unterschied der Seiten mit 87 Grad/s, dazu zieht das
        Fahrzeug etwas zur Seite und schlingert um 3 Grad/s."""
        m, d = (cl + cr) / 2, cl - cr
        if self.rng.random() < 0.02:                   # der Boden ist nicht überall gleich
            self.haft = float(np.clip(self.rng.normal(0.12, 0.012), 0.09, 0.15))
        self.schlinger += (-self.schlinger * TICK / 0.4) + self.rng.normal(0, 3.2 * math.sqrt(2 * TICK / 0.4))
        steht = abs(self.vl + self.vr) < 30 and abs(self.vl - self.vr) < 30
        rollen, tempo, drehen, rate = self.boden
        v = 0.0 if abs(m) < rollen * (self.haft if steht else 0.078) else math.copysign(self.vmax / 700 * 3300 * tempo * (abs(m) - rollen * 0.078), m)
        gegen = max(0.0, abs(d) / 2 - abs(m))
        om = math.copysign(500.0 * rate * max(0.0, gegen - drehen * (self.haft + 0.03 if steht else 0.129)), d)
        if abs(v) > 1:
            om += 87.0 * (d + (self.zug if m > 0 else self.zug_rueck)) + self.schlinger * min(1.0, abs(v) / 300)
        return v, math.radians(om) * 206.0 / 2

    @staticmethod
    def nahe(seg, x, y, r=420):
        if not len(seg):
            return seg
        return seg[(np.minimum(seg[:, 0], seg[:, 2]) < x + r) & (np.maximum(seg[:, 0], seg[:, 2]) > x - r)
                   & (np.minimum(seg[:, 1], seg[:, 3]) < y + r) & (np.maximum(seg[:, 1], seg[:, 3]) > y - r)]

    def druck(self, kontakt, v, om, vor, diff):
        t = self.uhr.t - 1000.0
        if kontakt:
            self.druckzeit += TICK
            if not self.im_kontakt and t - self.kontakt_frei_seit > 0.5:
                ek = self.st.ek
                phase = ek["phase"] if ek else ("Rückkehr" if self.st.rueckkehr else "-")
                art = "vor" if abs(v) > abs(om) * 100 and v > 0 else "zurück" if abs(v) > abs(om) * 100 else "drehen"
                self.kontakte.append((round(t, 1), round(max(abs(v), abs(om) * 170)), phase, art, round(self.x), round(self.y)))
            self.im_kontakt = True
        elif self.im_kontakt:
            self.im_kontakt = False
            self.kontakt_frei_seit = t

    # ---- LiDAR ----
    def lidar(self):
        n = LIDAR_HZ * PUNKTE * TICK
        ende = self.strahl + n
        nr = np.arange(math.ceil(self.strahl), math.ceil(ende))
        self.strahl = ende
        if len(nr):
            w = nr * (2 * math.pi / PUNKTE)
            seg = self.welt.sicht
            extra = []
            for p in self.welt.personen:
                q = p(self.uhr.t - 1000.0)
                if q:
                    extra += kasten(q[0] - 60, q[1] - 60, q[0] + 60, q[1] + 60)
            if extra:
                seg = np.vstack((seg, np.array(extra, float)))
            richtung = w + self.a + math.radians(self.lidar_winkel)
            d, nummer = strahlen(seg, self.x, self.y, richtung, True)
            if len(self.welt.glas):
                g, k = strahlen(self.welt.glas, self.x, self.y, richtung, True)
                q = self.welt.glas[k]
                schraeg = np.degrees(np.arcsin(np.clip(np.abs(np.cos(richtung - np.arctan2(q[:, 2] - q[:, 0], q[:, 3] - q[:, 1]))), 0, 1)))
                nah = (g < d) & (g < np.minimum(680.0, GLAS_MM - GLAS_JE_GRAD * schraeg) + self.rng.normal(0, 20, len(g))) & (self.rng.random(len(g)) < 0.9)
                d = np.where(nah, g, d)
            echo = np.ones(len(seg))
            echo[:len(self.welt.echo)] = self.welt.echo
            # Mischpunkte an Kanten: Der Strahl trifft halb das nahe, halb das ferne Ding
            sprung = np.abs(np.diff(d, append=d[-1:])) > 250
            misch = sprung & np.isfinite(d) & (self.rng.random(len(d)) < 0.4)
            if misch.any():
                nachbar = np.append(d[1:], d[-1:])
                anteil = self.rng.random(len(d))
                d = np.where(misch & np.isfinite(nachbar), d + (np.where(np.isfinite(nachbar), nachbar, d) - d) * anteil, d)
            d = d + self.rng.normal(0, self.rauschen, len(d))
            ok = np.isfinite(d) & (d > 30) & (d < 12000) & (self.rng.random(len(d)) > self.ungueltig) & (self.rng.random(len(d)) < echo[nummer])
            if self.lidar_an is not None and not self.lidar_an(self.uhr.t - 1000.0):
                ok[:] = False
            for k, dd, g in zip(nr, d, ok):
                if k >= PUNKTE and k - 1 < PUNKTE:
                    self.fertig()
                if g:
                    self.umdrehung.append((round(self.st.lidar._ausrichten((k % PUNKTE) * 360.0 / PUNKTE), 1), float(round(dd)), 180))
        if self.strahl >= PUNKTE:
            self.strahl -= PUNKTE
        self.st.lidar.letztes_paket = self.uhr.t

    def fertig(self):
        if self.lidar_an is not None and not self.lidar_an(self.uhr.t - 1000.0):
            self.umdrehung = []
            return
        self.st.lidar._umdrehung_fertig(self.umdrehung, LIDAR_HZ * 360)
        self.umdrehung = []
        self.scans.append(self.uhr.t + self.verzug)

    # ---- Ablauf ----
    def tick(self):
        uhr, st = self.uhr, self.st
        uhr.t += TICK
        t = uhr.t - 1000.0
        self.bewegen()
        self.lidar()
        if self.signal(t) and t - self.letzter_kontakt >= 0.2:
            self.letzter_kontakt = t
            st.kontakt("app")
        for f in [f for f in uhr.warteschlange if f[0] <= uhr.t]:
            uhr.warteschlange.remove(f)
            f[1].target(*f[1].args, **f[1].kwargs)
        ek = st.ek
        while self.scans and self.scans[0] <= uhr.t:
            self.scans.pop(0)
            motor = ek or getattr(getattr(st, "heimweg", None), "fahrer", None) or getattr(getattr(st, "automation", None), "fahrer", None)
            if hasattr(motor, "rechne"):
                motor.rechne()
        karte_vorher = getattr(ek, "karte", None)
        st.takt(TICK)
        if ek is not None and getattr(ek, "karte", None) is not karte_vorher:
            self.start_lage = (self.x, self.y, self.a)      # neue Erkundung: Die Karte beginnt nach dem Einmessen
        text = (st.ek["text"] if st.ek else None) or ("Rückkehr" if st.rueckkehr else st.meldung)
        if not self.texte or self.texte[-1][1] != text:
            self.texte.append((round(t, 1), text))
        if math.hypot(self.x - self.bahn[-1][0], self.y - self.bahn[-1][1]) > 30:
            self.bahn.append((self.x, self.y))

    def lauf(self, dauer=900, bis_fertig=True, haken=None):
        st = self.st
        for _ in range(60):
            self.tick()
        st.freigeben("app", True)
        for _ in range(20):
            self.tick()
        self.start_lage = (self.x, self.y, self.a)
        st.erkunden_aktion("start", "app")
        if not st.ek:
            return self.bericht("startet nicht: " + st.meldung)
        ende = self.uhr.t + dauer
        while self.uhr.t < ende:
            self.tick()
            if not hasattr(self, "rahmen") and st.gesamtkarte.standorte:      # Kartenrahmen: Lage beim ersten Standort
                self.rahmen = self.lidar_winkel - self.m.konfig["lidar_offset"]
            if haken:
                haken(self)
            if bis_fertig and not st.ek and not st.rueckkehr:
                break
        for _ in range(50):
            self.tick()
        return self.bericht(st.meldung)

    # ---- Auswertung ----
    def bericht(self, schluss):
        g = self.st.gesamtkarte
        p = np.array([(x, y) for x, y, _ in g.punkte], float).reshape(-1, 2)
        # Gesamtkarte -> Welt: Ursprung ist die Startlage des LiDAR
        sx, sy, sa = getattr(self, "start_lage", (self.x, self.y, self.a))
        sa_l = sa + math.radians(getattr(self, "rahmen", self.lidar_winkel - self.m.konfig["lidar_offset"]))
        c, s = math.cos(sa_l), math.sin(sa_l)
        q = np.column_stack((sx + p[:, 0] * c + p[:, 1] * s, sy - p[:, 0] * s + p[:, 1] * c)) if len(p) else p
        soll = sichtbare_punkte(self.welt, (sx, sy, sa))
        fehler = abstand_segmente(q, np.vstack((self.welt.sicht, self.welt.glas))) if len(q) else np.array([])
        deckung = 0.0
        if len(q) and len(soll):
            d = np.sqrt(((soll[:, None, :] - q[None, :, :]) ** 2).sum(axis=2)).min(axis=1)
            deckung = float((d < 120).mean() * 100)
        return {"schluss": schluss, "zeit": round(self.uhr.t - 1000.0), "kontakte": self.kontakte, "druck_s": round(self.druckzeit, 1),
                "standorte": len(g.standorte), "deckung": round(deckung), "weg_m": round(self.weg / 1000, 1),
                "kartenfehler_mm": round(float(np.median(fehler))) if len(fehler) else None,
                "kartenfehler_90": round(float(np.percentile(fehler, 90))) if len(fehler) else None,
                "abstand_start_cm": round(math.hypot(self.x - sx, self.y - sy) / 10),
                "glas": len(self.st.glas.liste) if hasattr(self.st, "glas") else 0}


def abstand_segmente(p, seg):
    a, b = seg[:, :2], seg[:, 2:]
    ab = b - a
    l2 = np.maximum((ab ** 2).sum(axis=1), 1e-9)
    t = np.clip(((p[:, None, :] - a[None]) * ab[None]).sum(axis=2) / l2, 0, 1)
    q = a[None] + t[:, :, None] * ab[None]
    return np.sqrt(((p[:, None, :] - q) ** 2).sum(axis=2)).min(axis=1)


_cache = {}


def sichtbare_punkte(welt, start):
    """Wandpunkte, die das Fahrzeug von irgendeinem erreichbaren Ort aus sehen kann (Referenz für die Deckung)."""
    key = (welt.name, tuple(round(k, 1) for k in start))
    if key in _cache:
        return _cache[key]
    schritt, r = 100, 175
    ax, ay = start[0] + ACHSE * math.sin(start[2]), start[1] + ACHSE * math.cos(start[2])
    seg, sicht = welt.fest, np.vstack((welt.sicht, welt.glas))
    frei, offen = {(0, 0)}, [(0, 0)]
    while offen:
        i, j = offen.pop()
        for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            k = (i + di, j + dj)
            if k in frei or abs(k[0]) > 120 or abs(k[1]) > 120:
                continue
            p = np.array([[ax + k[0] * schritt, ay + k[1] * schritt]])
            if abstand_segmente(p, seg)[0] < r:
                continue
            frei.add(k)
            offen.append(k)
    w = np.radians(np.arange(0, 360, 1.0))
    treffer = set()
    for i, j in frei:
        if (i + j) % 2:
            continue
        x, y = ax + i * schritt, ay + j * schritt
        d = strahlen(sicht, x, y, w)
        ok = d < 5000
        for a, b in zip(np.round((x + d[ok] * np.sin(w[ok])) / 60), np.round((y + d[ok] * np.cos(w[ok])) / 60)):
            treffer.add((int(a), int(b)))
    erg = np.array(sorted(treffer), float).reshape(-1, 2) * 60
    _cache[key] = erg
    return erg


def bild(sim, datei, titel=""):
    """Karte, Fahrweg und Kontakte als PNG."""
    from PIL import Image, ImageDraw
    seg = np.vstack((sim.welt.sicht, sim.welt.fest))
    x0, y0 = seg[:, [0, 2]].min() - 200, seg[:, [1, 3]].min() - 200
    x1, y1 = seg[:, [0, 2]].max() + 200, seg[:, [1, 3]].max() + 200
    f = min(900 / (x1 - x0), 800 / (y1 - y0))
    W, H = int((x1 - x0) * f), int((y1 - y0) * f)
    im = Image.new("RGB", (W, H + 26), "white")
    d = ImageDraw.Draw(im)
    X = lambda x: (x - x0) * f
    Y = lambda y: H + 26 - (y - y0) * f
    for t, sicht, fest, _ in sim.welt.teile:
        farbe = (150, 150, 150) if sicht and fest else (90, 170, 255) if fest else (220, 220, 220)
        for a, b, c, e in t:
            d.line((X(a), Y(b), X(c), Y(e)), fill=farbe, width=3)
    sx, sy, sa = sim.start_lage
    sa += math.radians(getattr(sim, "rahmen", sim.lidar_winkel - sim.m.konfig["lidar_offset"]))
    c, s = math.cos(sa), math.sin(sa)
    for px, py, _ in sim.st.gesamtkarte.punkte:
        wx, wy = sx + px * c + py * s, sy - px * s + py * c
        d.ellipse((X(wx) - 1.5, Y(wy) - 1.5, X(wx) + 1.5, Y(wy) + 1.5), fill=(200, 60, 20))
    d.line([(X(a), Y(b)) for a, b in sim.bahn], fill=(30, 120, 60), width=2)
    for st in sim.st.gesamtkarte.standorte:
        wx, wy = sx + st["x"] * c + st["y"] * s, sy - st["x"] * s + st["y"] * c
        d.ellipse((X(wx) - 6, Y(wy) - 6, X(wx) + 6, Y(wy) + 6), outline=(20, 60, 200), width=2)
    for k in sim.kontakte:
        d.ellipse((X(k[4]) - 9, Y(k[5]) - 9, X(k[4]) + 9, Y(k[5]) + 9), outline=(230, 0, 0), width=3)
    d.text((6, 6), titel, fill="black")
    im.save(datei)
