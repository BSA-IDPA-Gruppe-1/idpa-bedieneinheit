# -*- coding: utf-8 -*-
"""Raum selbst erfassen, Version 2 (23.12.2026, IDPA Gruppe 1, mit KI-Unterstützung).

Liegt neben fahrzeug.py und wird beim Start mit anschliessen(globals()) eingehängt. Ersetzt die erste
Erkundung vom 21.12.2026. Die hatte drei Fehler: Sie nahm an, dass der LiDAR genau nach vorne zeigt, sie
rechnete Abstände ab der LiDAR-Mitte statt ab der Kameraspitze, und sie verliess sich beim Fahren und
Drehen auf die geschätzte Geschwindigkeit.

Ablauf:
1. Einmessen: kurz vor und zurück fahren. Aus dem LiDAR-Bild folgt, wohin das Fahrzeug wirklich fährt.
   Zeigt der LiDAR in eine andere Richtung, wird die Einstellung «LiDAR Ausrichtung» korrigiert.
2. Messen: 50 Umdrehungen im Stillstand, Standort in die Gesamtkarte einfügen.
3. Planen: Ein Raster merkt sich, was frei, belegt oder noch unbekannt ist. Ziel ist der nächste Ort,
   von dem aus das Fahrzeug in eine unbekannte Stelle hineinsieht. Der Weg führt nur durch freie Zellen.
4. Fahren: Jede LiDAR-Umdrehung (10 pro Sekunde) wird mit der Karte verglichen. Daraus kommen Lage,
   Geschwindigkeit und Drehung. Abstände zählen ab der Kameraspitze.
5. Fertig, wenn keine erreichbare unbekannte Stelle mehr da ist. Danach zurück zum Startpunkt.

Lagen sind (x mm, y mm, Winkel rad im Uhrzeigersinn ab +y) der LiDAR-Mitte, Punkte (x rechts, y vorne).
"""
import csv
import heapq
import math
import threading
from collections import deque

try:
    import numpy as np
except ImportError:             # Meldung erst beim Start der Erkundung
    np = None

SYNCHRON = False                # nur für die Simulation: ohne eigenen Faden rechnen

# ---------- Fahrzeug, mm ab LiDAR-Mitte. Aus Fotos und Journal bestimmt, nicht nachgemessen ----------
FRONT_MM = 230                  # bis Kameraspitze (Foto: etwa 215), einstellbar «Abstand LiDAR-Mitte bis Front»
HECK_MM = 150                   # bis Heck mit Kabel, einstellbar «Abstand LiDAR-Mitte bis Heck»
HALB_MM = 110                   # halbe Breite über die Räder
RAD_MM = 130                    # Räder: so weit vor und hinter der mittleren Achse
KAMERA_HALB_MM = 55             # halbe Breite von Kamera und Gehäuse
ACHSE_MM = 45                   # mittlere Achse vor dem LiDAR, darum dreht sich das Fahrzeug
RAND_MM = 12                    # so viel Luft bleibt beim Drehen mindestens
EIGEN_MM = 90                   # nähere Punkte gehören zum Fahrzeug selbst

# ---------- Fahren ----------
V_MAX_MM_S = 260                # schneller fährt es nicht, egal wie stark die Motoren sind
HALT_MM = 110                   # so viel Platz bleibt vor der Kameraspitze (Schuhe stehen weiter vor als Beine)
TOLERANZ_MM = 60                # Zwischenpunkt erreicht
DREH_TOLERANZ = math.radians(9)
DREH_NEU = math.radians(32)     # weicht die Richtung beim Fahren stärker ab: anhalten und drehen
DREH_PAUSE_S = 0.38             # nach dem Drehen stillstehen, bis zwei saubere Umdrehungen da sind
KONTAKT_S = 1.0                 # so lange ohne Bewegung trotz Fahrbefehl: Das Fahrzeug steht an

# ---------- Karte ----------
ZELLE = 50                      # mm
N = 400                         # Raster 20 x 20 m
MITTE = N // 2
SICHT_MM = 4500                 # so weit gilt ein Strahl als «frei gesehen»
BELEGT = 5                      # ab diesem Wert gilt eine Zelle als belegt (zwei Treffer mehr als Durchsicht)
LUECKE_MIN = 6                  # so viele Randzellen (30 cm) muss eine unbekannte Stelle haben
RADIUS_MM = 8000                # nicht weiter als so weit vom Startpunkt
HART = (225, 165, 140)            # Abstand Achsmitte bis Hindernis: zuerst bequem, dann eng, zuletzt nur knapp breiter als das Fahrzeug
WEICH_MM = 340                  # näher am Hindernis ist erlaubt, aber teurer
MAX_S = 900                     # nach 15 min ist Schluss
HEIM_MAX_S = 300
PAUSE_MAX_S = 10.0              # so lange wartet es auf den LiDAR
LAGE_GILT_S = 12 * 3600         # so lange gilt ein Einmessen

GEMESSEN = {}                   # letztes Einmessen: {"t": Zeit, "eigen": eigene Punkte}


def rund(w):
    """Winkel auf -180 bis 180 Grad (rad)."""
    return (w + math.pi) % (2 * math.pi) - math.pi


def plus(a, b):
    """Lage b, von der Lage a aus gesehen, in Karte umrechnen."""
    c, s = math.cos(a[2]), math.sin(a[2])
    return (a[0] + b[0] * c + b[1] * s, a[1] - b[0] * s + b[1] * c, a[2] + b[2])


def ursprung(karte, roh):
    """K so, dass plus(K, roh) = karte."""
    w = karte[2] - roh[2]
    c, s = math.cos(w), math.sin(w)
    return (karte[0] - roh[0] * c - roh[1] * s, karte[1] + roh[0] * s - roh[1] * c, w)


def in_karte(lage, p):
    c, s = math.cos(lage[2]), math.sin(lage[2])
    return np.column_stack((lage[0] + p[:, 0] * c + p[:, 1] * s, lage[1] - p[:, 0] * s + p[:, 1] * c))


def glaubwuerdig(p, vorher):
    """Maske ohne Streupunkte. An Kanten trifft der Strahl halb das nahe und halb das ferne Ding, die Distanz liegt
    dann irgendwo dazwischen. Ein Punkt zählt, wenn ein Nachbar im gleichen Scan oder ein Punkt im letzten Scan
    fast am gleichen Ort liegt (dünne Stuhlbeine)."""
    if len(p) < 5:
        return np.ones(len(p), bool)
    grenze = 45 + 0.03 * np.hypot(p[:, 0], p[:, 1])
    ok = np.zeros(len(p), bool)
    for k in (-2, -1, 1, 2):
        q = np.roll(p, k, axis=0)
        ok |= np.hypot(p[:, 0] - q[:, 0], p[:, 1] - q[:, 1]) < grenze
    einzeln = np.flatnonzero(~ok)
    if len(einzeln) and vorher is not None and len(vorher):
        q = p[einzeln]
        d = ((q[:, None, :] - vorher[None]) ** 2).sum(axis=2).min(axis=1)
        ok[einzeln] = d < 90 ** 2
    return ok


def achse(lage):
    """Mittlere Achse zu einer LiDAR-Lage."""
    return (lage[0] + ACHSE_MM * math.sin(lage[2]), lage[1] + ACHSE_MM * math.cos(lage[2]))


# =====================================================================
# Scan und Karte vergleichen
# =====================================================================

def normalen(p):
    """Richtung senkrecht zur Wand in jedem Punkt, (0, 0) bei Einzelpunkten. p nach Winkel sortiert."""
    if len(p) < 3:
        return np.zeros_like(p)
    vor, nach = np.roll(p, 1, axis=0), np.roll(p, -1, axis=0)
    r = np.hypot(p[:, 0], p[:, 1])
    grenze = 90 + 0.05 * r
    ok = (np.hypot(*(p - vor).T) < grenze) & (np.hypot(*(p - nach).T) < grenze)
    t = nach - vor
    l = np.hypot(t[:, 0], t[:, 1])
    ok &= l > 5
    l = np.where(ok, l, 1.0)
    return np.where(ok[:, None], np.column_stack((t[:, 1] / l, -t[:, 0] / l)), 0.0)


FEIN = 25                       # mm, Zellen der Nachschlagetabelle
M = 960                         # 24 x 24 m
FANG_MM = 300                   # so weit wird ein Kartenpunkt gefunden


def _umkreis():
    """Alle Tabellenzellen im Umkreis, die fernen zuerst: Beim Eintragen gewinnt so der nächste Punkt."""
    n = FANG_MM // FEIN
    q = np.arange(-n, n + 1)
    dx, dy = (k.ravel() for k in np.meshgrid(q, q))
    d = np.hypot(dx, dy) * FEIN
    ok = d <= FANG_MM
    dx, dy, d = dx[ok], dy[ok], d[ok]
    i = np.argsort(-d, kind="stable")
    return dx[i], dy[i], d[i]


class Punktkarte:
    """Wandpunkte mit Richtung, höchstens alle 4,5 cm einer. Eine Tabelle sagt für jede Stelle, welcher Punkt der nächste ist."""

    def __init__(self):
        self.p = np.zeros((0, 2), np.float32)
        self.n = np.zeros((0, 2), np.float32)
        self.index = np.full(M * M, -1, np.int32)
        self.abstand = np.full(M * M, 9999, np.uint16)
        self.feld = np.zeros(M * M, np.uint8)        # 100 auf einem Kartenpunkt, 0 ab 30 cm daneben

    @staticmethod
    def _zellen(x, y):
        """Tabellenplatz, -1 ausserhalb."""
        i, j = np.floor(x / FEIN).astype(np.int32) + M // 2, np.floor(y / FEIN).astype(np.int32) + M // 2
        return np.where((i >= 0) & (j >= 0) & (i < M) & (j < M), i * M + j, -1)

    def naechste(self, x, y):
        """Nächster Kartenpunkt: (Nummer, Quadrat des Abstands), Nummer -1 und 1e9, wenn bis 30 cm keiner da ist."""
        z = self._zellen(x, y)
        k = np.where(z >= 0, self.index[z], -1)
        d2 = np.where(k >= 0, (x - self.p[k, 0]) ** 2 + (y - self.p[k, 1]) ** 2, 1e9)
        return k, d2

    def dazu(self, lage, p, n):
        if not len(p):
            return
        w = in_karte(lage, p).astype(np.float32)
        c, s = math.cos(lage[2]), math.sin(lage[2])
        m = np.column_stack((n[:, 0] * c + n[:, 1] * s, -n[:, 0] * s + n[:, 1] * c)).astype(np.float32)
        _, i = np.unique(np.round(w / 45).astype(np.int32), axis=0, return_index=True)
        w, m = w[i], m[i]
        z = self._zellen(w[:, 0], w[:, 1])
        neu = z >= 0
        if len(self.p):
            neu &= self.naechste(w[:, 0], w[:, 1])[1] > 45 * 45
        w, m, z = w[neu], m[neu], z[neu]
        if not len(w):
            return
        nummer = np.arange(len(self.p), len(self.p) + len(w), dtype=np.int32)
        self.p, self.n = np.vstack((self.p, w)), np.vstack((self.n, m))
        dx, dy, d = _umkreis()
        i, j = (z // M)[None, :] + dx[:, None], (z % M)[None, :] + dy[:, None]
        ok = ((i >= 0) & (j >= 0) & (i < M) & (j < M)).ravel()
        platz = (i * M + j).ravel()[ok]
        weit = np.repeat(d, len(w))[ok]
        nr = np.tile(nummer, len(d))[ok]
        besser = self.abstand[platz] > weit
        platz, weit, nr = platz[besser], weit[besser], nr[besser]
        self.abstand[platz] = weit                   # bei doppelten Plätzen gilt der letzte, also nächste
        self.index[platz] = nr
        self.feld[platz] = 100 - weit * (100.0 / (FANG_MM + 1))

    def suche(self, p, mitte, winkel, weiten, anzahl=10):
        """Grobe Suche ohne gute Schätzung: alle Winkel und Verschiebungen durchprobieren.
        Gibt die besten Lagen [(Güte 0 bis 1, Lage)] zurück."""
        p = p[::max(1, len(p) // 140)]
        w = mitte[2] + np.asarray(winkel)
        c, s = np.cos(w)[:, None], np.sin(w)[:, None]
        x, y = p[None, :, 0] * c + p[None, :, 1] * s, -p[None, :, 0] * s + p[None, :, 1] * c
        t = np.asarray(weiten, float)
        tx, ty = (q.ravel() for q in np.meshgrid(t, t))
        z = self._zellen(mitte[0] + x[:, None, :] + tx[None, :, None], mitte[1] + y[:, None, :] + ty[None, :, None])
        guete = np.where(z >= 0, self.feld[z], 0).sum(axis=2) / (100.0 * len(p))
        beste = []
        for k in np.argsort(-guete, axis=None)[:400]:
            i, j = np.unravel_index(k, guete.shape)
            lage = (mitte[0] + tx[j], mitte[1] + ty[j], float(w[i]))
            if all(abs(rund(lage[2] - b[2])) > 0.07 or math.hypot(lage[0] - b[0], lage[1] - b[1]) > 145 for _, b in beste):
                beste.append((float(guete[i, j]), lage))
            if len(beste) >= anzahl:
                break
        return beste

    def einpassen(self, p, start, grenzen=(300, 200, 140, 100, 80, 80)):
        """Scan an die Karte schieben, Abstand der Punkte zu den Wandlinien klein machen.
        Gibt (Lage, Anteil passender Punkte, Restfehler mm, Anteil genau passender Punkte) zurück oder None."""
        if len(self.p) < 20 or len(p) < 20:
            return None
        p = p[::max(1, len(p) // 220)].astype(np.float32)
        x, y, a = start
        for schritt in range(len(grenzen) + 1):
            c, s = math.cos(a), math.sin(a)
            wx, wy = x + p[:, 0] * c + p[:, 1] * s, y - p[:, 0] * s + p[:, 1] * c
            j, d2 = self.naechste(wx, wy)
            letzter = schritt == len(grenzen)
            m = d2 < (150 if letzter else grenzen[schritt]) ** 2
            if m.sum() < 15:
                return None
            jm = j[m]
            ex, ey = wx[m] - self.p[jm, 0], wy[m] - self.p[jm, 1]
            nx, ny = self.n[jm, 0], self.n[jm, 1]
            l = np.hypot(ex, ey) + 1e-6
            einzel = (nx == 0) & (ny == 0)
            nx, ny = np.where(einzel, ex / l, nx), np.where(einzel, ey / l, ny)
            r = ex * nx + ey * ny
            if letzter:
                nah = d2[m] < 80 ** 2
                if nah.sum() < 15:
                    return None
                return ((float(x), float(y), float(a)), float(nah.sum() / len(p)), float(np.sqrt((r[nah] ** 2).mean())),
                        float((np.abs(r) < 35).sum() / len(p)))
            rx, ry = wx[m] - x, wy[m] - y
            J = np.column_stack((nx, ny, (nx * ry - ny * rx) / 1000.0)).astype(float)
            g = 1.0 / (1.0 + (r / 25.0) ** 2)
            # Schwache Bindung an die Schätzung: In glatten Gängen verrutscht die Lage sonst der Länge nach
            H = (J * g[:, None]).T @ J + np.diag((1.5, 1.5, 0.5))
            b = (J * g[:, None]).T @ r + np.array((1.5 * (x - start[0]), 1.5 * (y - start[1]), 0.5 * (a - start[2]) * 1000))
            dx, dy, da = -np.linalg.solve(H, b)
            x, y, a = x + float(dx), y + float(dy), a + float(da) / 1000.0
        return None


# =====================================================================
# Raster: frei, belegt, unbekannt. Ziele und Wege
# =====================================================================

def scheibe(r):
    n = int(r / ZELLE) + 1
    q = np.arange(-n, n + 1)
    dx, dy = (k.ravel() for k in np.meshgrid(q, q))
    ok = np.hypot(dx, dy) * ZELLE <= r
    return dx[ok], dy[ok]


def ausweiten(maske, r):
    """Alle Zellen im Umkreis r (mm) um die gesetzten Zellen."""
    i, j = np.nonzero(maske)
    aus = np.zeros_like(maske)
    if len(i):
        dx, dy = scheibe(r)
        x, y = (i[:, None] + dx).ravel(), (j[:, None] + dy).ravel()
        ok = (x >= 0) & (y >= 0) & (x < maske.shape[0]) & (y < maske.shape[1])
        aus[x[ok], y[ok]] = True
    return aus


class Raster:
    def __init__(self):
        self.w = np.zeros((N, N), np.int8)          # negativ: frei gesehen, ab BELEGT: belegt
        self.sperr = np.zeros((N, N), bool)         # hier stand das Fahrzeug an, der LiDAR sieht nichts

    @staticmethod
    def zelle(x, y):
        return int(math.floor(x / ZELLE)) + MITTE, int(math.floor(y / ZELLE)) + MITTE

    @staticmethod
    def ort(i, j):
        return (i - MITTE + 0.5) * ZELLE, (j - MITTE + 0.5) * ZELLE

    def eintragen(self, lage, p, mal=1):
        """Eine Umdrehung: Bis kurz vor den ersten Treffer ist jede Richtung frei, der Treffer ist belegt."""
        d = np.hypot(p[:, 0], p[:, 1])
        w = np.degrees(np.arctan2(p[:, 0], p[:, 1])) % 360
        r = np.full(360, 1e9)
        np.minimum.at(r, w.astype(int) % 360, d)
        r[r > 1e8] = 0                               # kein Echo: weiss nichts, gilt nicht als frei
        i0, j0 = self.zelle(lage[0], lage[1])
        n = int(min(SICHT_MM, r.max()) / ZELLE) + 1
        ia, ib, ja, jb = max(0, i0 - n), min(N, i0 + n + 1), max(0, j0 - n), min(N, j0 + n + 1)
        if ia >= ib or ja >= jb:
            return
        x = (np.arange(ia, ib) - MITTE + 0.5) * ZELLE - lage[0]
        y = (np.arange(ja, jb) - MITTE + 0.5) * ZELLE - lage[1]
        gx, gy = np.meshgrid(x, y, indexing="ij")
        weit = np.hypot(gx, gy)
        fach = (np.degrees(np.arctan2(gx, gy)) - math.degrees(lage[2])) % 360
        frei = weit < np.minimum(r[fach.astype(int) % 360], SICHT_MM) - 70
        teil = self.w[ia:ib, ja:jb].astype(np.int16) - mal * frei
        q = in_karte(lage, p[d < 7000])
        c = np.floor(q / ZELLE).astype(int) + MITTE
        c = np.unique(c[(c[:, 0] >= ia) & (c[:, 0] < ib) & (c[:, 1] >= ja) & (c[:, 1] < jb)], axis=0)
        teil[c[:, 0] - ia, c[:, 1] - ja] += 3 * mal
        self.w[ia:ib, ja:jb] = np.clip(teil, -10, 14)

    def standplatz(self, x, y):
        """Wo das Fahrzeug steht, ist frei."""
        i, j = self.zelle(x, y)
        dx, dy = scheibe(170)
        a, b = i + dx, j + dy
        ok = (a >= 0) & (b >= 0) & (a < N) & (b < N)
        a, b = a[ok], b[ok]
        m = (self.w[a, b] < BELEGT) & (self.w[a, b] > -4)
        self.w[a[m], b[m]] = -4

    def kontakt(self, lage, front):
        """Vor der Kameraspitze steht etwas, das der LiDAR nicht sieht."""
        x, y = np.meshgrid(np.arange(-HALB_MM, HALB_MM + 1, 25), np.arange(front - 10, front + 90, 25))
        q = in_karte(lage, np.column_stack((x.ravel(), y.ravel())).astype(float))
        c = np.floor(q / ZELLE).astype(int) + MITTE
        c = c[((c >= 0) & (c < N)).all(axis=1)]
        self.sperr[c[:, 0], c[:, 1]] = True

    def dreh_kontakt(self, lage, front, sinn):
        """Beim Drehen angestanden: Kamera oder vorderes Rad auf der Seite, in die es drehen wollte."""
        q = in_karte(lage, np.array([(sinn * (KAMERA_HALB_MM + 35.0), front - 25.0), (sinn * (HALB_MM + 35.0), ACHSE_MM + 105.0)]))
        for x, y in q:
            i, j = self.zelle(x, y)
            if 0 <= i < N and 0 <= j < N:
                self.sperr[i, j] = True

    def sperrlinie(self, a, b, mehr):
        """Sperrt die Linie von a nach b und mehr mm darüber hinaus."""
        l = math.hypot(b[0] - a[0], b[1] - a[1])
        ux, uy = (b[0] - a[0]) / l, (b[1] - a[1]) / l
        t = np.arange(-mehr, l + mehr, 20.0)
        c = np.floor(np.column_stack((a[0] + ux * t, a[1] + uy * t)) / ZELLE).astype(int) + MITTE
        c = c[((c >= 0) & (c < N)).all(axis=1)]
        self.sperr[c[:, 0], c[:, 1]] = True

    def sperrpunkte(self, lage, weit=700):
        """Gesperrte Zellen in der Nähe als Punkte im Fahrzeug, damit Drehen und Fahren sie beachten."""
        i, j = np.nonzero(self.sperr)
        if not len(i):
            return np.zeros((0, 2))
        x, y = (i - MITTE + 0.5) * ZELLE - lage[0], (j - MITTE + 0.5) * ZELLE - lage[1]
        nah = np.hypot(x, y) < weit
        c, s = math.cos(lage[2]), math.sin(lage[2])
        return np.column_stack((x[nah] * c - y[nah] * s, x[nah] * s + y[nah] * c))

    def flaeche_m2(self):
        return float((self.w <= -1).sum()) * (ZELLE / 1000.0) ** 2


class Wege:
    """Alle Wege ab dem Standort durch freie Zellen, um die Hindernisse herum."""

    def __init__(self, raster, start, sicht, hart, ziele_extra=()):
        belegt = (raster.w >= BELEGT) | raster.sperr
        if len(sicht):                               # was der LiDAR gerade sieht, auch wenn es neu ist
            c = np.floor(sicht / ZELLE).astype(int) + MITTE
            c = c[((c >= 0) & (c < N)).all(axis=1)]
            belegt[c[:, 0], c[:, 1]] = True
        frei = (raster.w <= -1) & ~belegt
        offen = ~frei & ~belegt
        f = frei.astype(np.int8)
        nachbarn = sum(np.roll(np.roll(f, a, 0), b, 1) for a in (-1, 0, 1) for b in (-1, 0, 1) if a or b)
        loch = offen & (nachbarn >= 6)               # einzelne nie getroffene Zellen
        self.frei, self.belegt = frei | loch, belegt
        self.unbekannt = offen & ~loch
        i, j = np.nonzero(self.frei)
        self.leer = not len(i)
        if self.leer:
            return
        a0, a1, b0, b1 = i.min(), i.max() + 1, j.min(), j.max() + 1
        self.a0, self.b0, self.n, self.m = int(a0), int(b0), int(a1 - a0), int(b1 - b0)
        rand = 8
        ausschnitt = np.zeros((self.n + 2 * rand, self.m + 2 * rand), bool)
        ax0, bx0 = max(0, a0 - rand), max(0, b0 - rand)
        ax1, bx1 = min(N, a1 + rand), min(N, b1 + rand)
        ausschnitt[ax0 - (a0 - rand):ax1 - (a0 - rand), bx0 - (b0 - rand):bx1 - (b0 - rand)] = belegt[ax0:ax1, bx0:bx1]
        innen = (slice(rand, rand + self.n), slice(rand, rand + self.m))
        k = np.where(self.frei[a0:a1, b0:b1], 1.0, np.inf)
        k[ausweiten(ausschnitt, WEICH_MM)[innen] & np.isfinite(k)] = 2.0
        k[ausweiten(ausschnitt, (WEICH_MM + hart) / 2)[innen] & np.isfinite(k)] = 4.0
        k[ausweiten(ausschnitt, hart)[innen]] = np.inf
        self.k = k
        s = self._zelle(start)
        self.start, self.anfang = start, None
        if s is None or not np.isfinite(k[s]):       # steht schon nah an etwas: nächste gute Zelle
            gi, gj = np.nonzero(np.isfinite(k))
            if len(gi):
                x, y = (gi + a0 - MITTE + 0.5) * ZELLE - start[0], (gj + b0 - MITTE + 0.5) * ZELLE - start[1]
                d = np.hypot(x, y)
                q = int(d.argmin())
                s = (int(gi[q]), int(gj[q])) if d[q] <= 350 else None
            else:
                s = None
            self.anfang = s
        self.s = s
        if s is None:
            self.wert = None
            return
        self._ausbreiten(s)

    def _zelle(self, p):
        i, j = Raster.zelle(p[0], p[1])
        i, j = i - self.a0, j - self.b0
        return (i, j) if 0 <= i < self.n and 0 <= j < self.m else None

    def _ausbreiten(self, s):
        n, m = self.n, self.m
        k = self.k.ravel().tolist()
        wert = [math.inf] * (n * m)
        her = [-1] * (n * m)
        start = s[0] * m + s[1]
        wert[start] = 0.0
        offen = [(0.0, start)]
        w2 = math.sqrt(2)
        while offen:
            g, p = heapq.heappop(offen)
            if g > wert[p]:
                continue
            i, j = divmod(p, m)
            for di, dj, l in ((1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0), (1, 1, w2), (1, -1, w2), (-1, 1, w2), (-1, -1, w2)):
                a, b = i + di, j + dj
                if not (0 <= a < n and 0 <= b < m):
                    continue
                q = a * m + b
                h = g + l * k[q]
                if h < wert[q]:
                    wert[q], her[q] = h, p
                    heapq.heappush(offen, (h, q))
        self.wert = np.array(wert).reshape(n, m) * ZELLE
        self.her = her

    def erreichbar(self):
        i, j = np.nonzero(np.isfinite(self.wert))
        return (i + self.a0 - MITTE + 0.5) * ZELLE, (j + self.b0 - MITTE + 0.5) * ZELLE, self.wert[i, j]

    def weg(self, ziel):
        """Eckpunkte des Wegs zur Zelle bei ziel, ohne den Standort. None, wenn nicht erreichbar."""
        z = self._zelle(ziel)
        if z is None or not np.isfinite(self.wert[z]):
            return None
        q, m = z[0] * self.m + z[1], self.m
        zellen = [q]
        while self.her[q] >= 0:
            q = self.her[q]
            zellen.append(q)
        punkte = [Raster.ort(c // m + self.a0, c % m + self.b0) for c in reversed(zellen)]
        punkte[-1] = tuple(ziel) if math.hypot(punkte[-1][0] - ziel[0], punkte[-1][1] - ziel[1]) < ZELLE else punkte[-1]
        if self.anfang is None:
            punkte[0] = tuple(self.start)
        else:
            punkte.insert(0, tuple(self.start))
        # Gerade ziehen: so weit wie möglich direkt fahren, wenig drehen
        ecken, i = [], 0 if self.anfang is None else 1
        if self.anfang is not None:
            ecken.append(punkte[1])
        while i < len(punkte) - 1:
            j = len(punkte) - 1
            while j > i + 1 and not self._gerade_frei(punkte, i, j):
                j -= max(1, (j - i) // 8)
            ecken.append(punkte[j])
            i = j
        return ecken

    def _gerade_frei(self, punkte, i, j):
        a, b = punkte[i], punkte[j]
        n = int(math.hypot(b[0] - a[0], b[1] - a[1]) / 35) + 1
        grenze = max([1.5] + [self.k[z] for z in (self._zelle(q) for q in punkte[i:j + 1:2]) if z and math.isfinite(self.k[z])])
        for t in range(n + 1):
            z = self._zelle((a[0] + (b[0] - a[0]) * t / n, a[1] + (b[1] - a[1]) * t / n))
            if z is None or not self.k[z] <= grenze:
                return False
        return True

    def luecken(self):
        """Grenzen zwischen frei und unbekannt als Gruppen [(x, y)-Feld], grosse zuerst."""
        u = self.unbekannt
        rand = self.frei & (np.roll(u, 1, 0) | np.roll(u, -1, 0) | np.roll(u, 1, 1) | np.roll(u, -1, 1))
        rand &= ~ausweiten(self.belegt, 75)
        offen = set(zip(*(q.tolist() for q in np.nonzero(rand))))
        gruppen = []
        while offen:
            g, liste = [], [offen.pop()]
            while liste:
                i, j = liste.pop()
                g.append((i, j))
                for a in (-1, 0, 1):
                    for b in (-1, 0, 1):
                        z = (i + a, j + b)
                        if z in offen:
                            offen.remove(z)
                            liste.append(z)
            if len(g) >= LUECKE_MIN:
                gruppen.append((np.array(g) - MITTE + 0.5) * ZELLE)
        return sorted(gruppen, key=len, reverse=True)

    def sichtlinie(self, a, b):
        n = int(math.hypot(b[0] - a[0], b[1] - a[1]) / 40) + 1
        t = np.arange(1, n) / n
        i = np.floor((a[0] + (b[0] - a[0]) * t) / ZELLE).astype(int) + MITTE
        j = np.floor((a[1] + (b[1] - a[1]) * t) / ZELLE).astype(int) + MITTE
        ok = (i >= 0) & (j >= 0) & (i < N) & (j < N)
        return bool(ok.all()) and not self.belegt[i, j].any()


# =====================================================================
# Ablauf
# =====================================================================

class Erkunder(dict):
    """Eine laufende Erkundung. Steht in Steuerung.ek, die Schlüssel braucht der Rest des Programms."""

    def __init__(self, st, g, client):
        k = g["konfig"]
        super().__init__(modus="erkunden", phase="start", ortung=None, anker=None, nr=0, eingefuegt=0,
                         max=int(k["erkunden_max"]), text="bereitet sich vor")
        self.st, self.g, self.zeit = st, g, g["time"].monotonic
        jetzt = self.zeit()
        self["start"] = jetzt
        self.vmax, self.breite = float(g["SPUR_VMAX_MM_S"]), float(g["SPURBREITE_MM"])
        self.front, self.heck = masse(g)
        self.an = True
        self.seit = jetzt
        self.pausiert = False
        self.lidar_weg = 0.0
        # Lage
        self.K = (0.0, 0.0, 0.0)
        self.roh = (0.0, 0.0, 0.0)
        self.verlauf = deque(maxlen=120)             # (Zeit, Fahrspur, Weg nominell, Drehung nominell)
        self.v_n = self.om_n = 0.0
        self.nom_weg = self.nom_dreh = 0.0
        self.fw, self.fd = 1.0, 1.0                  # wirklich / geschätzt, Fahren und Drehen
        self.fw_sicher = self.fd_sicher = False
        self.mess = deque(maxlen=60)                 # (Zeit, Lage aus dem LiDAR, Weg nominell, Drehung nominell)
        self.v_ist = self.om_ist = 0.0
        self.fehl = 0
        self.guete = (0.0, 0.0)
        self.sicher = True                           # Lage seit der letzten Drehung bestätigt, nur dann wächst die Karte
        self.sicher_n = 0
        self.probe = None
        self.scan_nr = st.lidar.scan_nr
        self.ueberspringen = 0
        self.ruhig = False                           # letzte Umdrehung ohne Drehung aufgenommen
        self.pts = np.zeros((0, 2), np.float32)      # Punkte der letzten Umdrehung im Fahrzeug, ohne Streupunkte
        self.pts_alle = None
        self.pts_zeit = 0.0
        self.frei_vor = self.frei_hinten = 0.0
        self.karte, self.raster = Punktkarte(), Raster()
        self.letztes_bild = None
        self.auftrag = self.antwort = None
        self.rechenfehler = 0
        # Fahren
        self.ecken = []
        self.ziel = None                             # {"ort", "luecke"} oder {"heim": True}
        self.fahr_min = 0.10
        self.dreh_cmd = max(0.30, k["dreh_tempo_min"])
        self.dreh_gut = 0.0                          # Reglerwert, mit dem es sich zuletzt gedreht hat
        self.dreh_block = 0
        self.anlauf = 0                              # so viele Drehimpulse hintereinander ohne Wirkung
        self.gespiegelt = 0
        self.kontakte = self.blockaden = self.fehlplaene = 0
        self.kontaktorte = []
        self.kraft_n = 0                             # so oft wurde für diese Fahrt schon mehr Kraft gegeben
        self.fahrt_seit = 0.0
        self.fuhr = False                            # war auf diesem Teilstück schon in Bewegung
        self.geprueft = 0.0
        self.fest_seit = None                        # Wächter: Fahrbefehl ohne Bewegung
        self.fest_n = 0
        self.erledigt = []                           # (x, y, Radius): dort ist nichts mehr zu holen
        self.versuche = []                           # (x, y): Mitte der schon angefahrenen Lücken
        self.wand_ziel = None                        # Wandpunkte, die von hier aus nachgemessen werden
        self.wand_erledigt = np.zeros((0, 2))
        self.wand_n = 0
        self.standorte = []                          # (x, y) der Achse
        self.offen = 0
        self.hinweis = ""
        self.einmessen = None
        self.eigen = GEMESSEN.get("eigen")
        self.dreh = None
        self.rang = None                             # Rangieren in einer engen Stelle: {"n", "rand"}
        self.richtung = None                         # Kontrolle, ob es dorthin fährt, wohin es schaut
        self.heim_start = 0.0
        self.schluss = ""
        self.diag = None
        self.diag_naechste = 0.0
        self._diag_oeffnen()
        if not SYNCHRON:
            threading.Thread(target=self._lauf, daemon=True).start()

    # ---------- eigener Faden: rechnen, damit der Regeltakt nie wartet ----------

    def _lauf(self):
        import time
        while self.an:
            if not self.rechne():
                time.sleep(0.008)

    def rechne(self):
        """Verarbeitet eine neue Umdrehung und danach einen offenen Auftrag. True, wenn etwas zu tun war."""
        li = self.st.lidar
        with li.lock:
            nr, scan, ende = li.scan_nr, li.scan, li.letzte_umdrehung
        if nr == self.scan_nr:
            return False
        self.scan_nr = nr
        try:
            if self.ueberspringen > 0:
                self.ueberspringen -= 1
                return True
            self._umdrehung(scan, ende)
            auftrag = self.auftrag
            if auftrag and self.antwort is None:
                ergebnis = getattr(self, "_a_" + auftrag[0])()
                if self.auftrag is auftrag:          # inzwischen nicht verworfen
                    self.antwort, self.auftrag = ergebnis, None
            self.rechenfehler = 0
        except Exception as e:
            self.rechenfehler += 1
            self.schluss = f"{type(e).__name__}: {e}"
            if self.rechenfehler == 1:
                import traceback
                traceback.print_exc()
        return True

    def _punkte(self, w, d):
        r = np.radians(w)
        return np.column_stack((d * np.sin(r), d * np.cos(r)))

    def _umdrehung(self, scan, ende):
        """Entzerren, Lage bestimmen, Karte und Raster nachführen, Abstände messen."""
        if len(scan) < 25:
            self.fehl += 1
            return
        a = np.asarray(scan, dtype=np.float64)
        w, d = a[:, 0], a[:, 1]
        ok = d > EIGEN_MM
        if self.eigen is not None:                   # Punkte am eigenen Fahrzeug, beim Einmessen gefunden
            e = self.eigen[(w / 2).astype(int) % 180]
            ok &= ~((e > 0) & (np.abs(d - e) < 40))
        w, d = w[ok], d[ok]
        t_mitte = ende - 0.05
        # Während der Umdrehung bewegt sich das Fahrzeug weiter
        anteil = ((w - self.g["konfig"]["lidar_offset"]) % 360) / 360.0 - 0.5
        if not self.g["konfig"]["lidar_uhrzeigersinn"]:
            anteil = -anteil
        p = self._punkte(w + math.degrees(self.om_ist) * 0.1 * anteil, d)
        p[:, 1] += self.v_ist * 0.1 * anteil
        ordnung = np.argsort(w)
        alle = p[ordnung]
        p = alle[glaubwuerdig(alle, self.pts_alle)]
        self.pts_alle, self.pts_zeit = alle, t_mitte
        roh, weg, dreh = self._roh_bei(t_mitte)
        sperr = self.raster.sperrpunkte(plus(self.K, roh))
        self.pts = np.vstack((p, sperr)) if len(sperr) else p      # für Schutz und Planung
        self._abstaende(self.pts)
        if not len(self.karte.p):                    # erster Scan einer neuen Karte
            self.karte.dazu(plus(self.K, roh), p, normalen(p))
            self.letztes_bild = plus(self.K, roh)
        schaetzung = plus(self.K, roh)
        # Dreht es sich gerade? Dann ist die Umdrehung verzerrt, die Lage danach muss bestätigt werden
        _, _, d0 = self._roh_bei(t_mitte - 0.06)
        _, _, d1 = self._roh_bei(t_mitte + 0.05)
        ruhig = abs(d1 - d0) * self.fd < 0.03
        if not self.sicher and ruhig and self.mess and self.ruhig:
            erg, klar = self._beste_lage(p, schaetzung, 60 if self.fd_sicher else 180)
            self.sicher_n += 1
            if not erg:
                self.probe = None
                self.fehl += 1
                self.guete = (0.0, 0.0)
                return
            # Bestätigt ist die Lage erst, wenn zwei Umdrehungen unabhängig voneinander das Gleiche sagen
            l, alt = erg[0], self.probe
            self.probe = (t_mitte, l) if klar or self.sicher_n > 6 else None
            if (alt and self.probe and t_mitte - alt[0] < 0.35 and math.hypot(l[0] - alt[1][0], l[1] - alt[1][1]) < 45
                    and abs(rund(l[2] - alt[1][2])) < math.radians(1.8)):
                self.sicher, self.sicher_n, self.probe = True, 0, None
        else:
            erg = self.karte.einpassen(p, schaetzung)
        self.ruhig = ruhig
        if not self._passt(erg, schaetzung, 280, 4.0 if self.sicher and erg and erg[3] > 0.5 else 0.4):
            erg, _ = self._beste_lage(p, schaetzung, 40)
        if erg is None:
            self.fehl += 1
            self.guete = (0.0, 0.0)
            return
        self._uebernehmen(erg, roh, weg, dreh, t_mitte)
        lage = erg[0]
        if abs(self.om_ist) > 0.6 or not ruhig:
            self.sicher, self.sicher_n, self.probe = False, 0, None
        if self.sicher:
            self.raster.eintragen(lage, p)
            self.raster.standplatz(*achse(lage))
            b = self.letztes_bild
            if (abs(self.om_ist) < 0.35 and erg[3] > 0.5
                    and (math.hypot(lage[0] - b[0], lage[1] - b[1]) > 300 or abs(rund(lage[2] - b[2])) > 0.5)):
                self.karte.dazu(lage, p, normalen(p))
                self.letztes_bild = lage

    def _beste_lage(self, p, schaetzung, dreh, weit=200):
        """Die ganze Umgebung grob durchsuchen und die besten Lagen genau einpassen. Dünne Stuhlbeine passen leicht auch
        ein paar Grad daneben, darum zählt der Anteil genau passender Punkte. Gibt (Ergebnis, eindeutig) zurück."""
        schritt = 2.5 if dreh <= 60 else 4.0
        lagen = [(schaetzung, (300, 200, 140, 100, 80, 80))]
        lagen += [(l, (250, 180, 130, 100, 80, 80)) for _, l in
                  self.karte.suche(p, schaetzung, np.radians(np.arange(-dreh, dreh + 0.1, schritt)), np.arange(-weit, weit + 1, 100))]
        gute = []
        for start, grenzen in lagen:
            q = self.karte.einpassen(p, start, grenzen)
            if q and q[1] >= 0.4 and q[2] < 40:
                d, w = math.hypot(q[0][0] - schaetzung[0], q[0][1] - schaetzung[1]), abs(rund(q[0][2] - schaetzung[2]))
                if d < 450:
                    gute.append((q[3] - 0.05 * d / 200 - 0.03 * w, q))
        if not gute:
            return None, False
        gute.sort(key=lambda k: -k[0])
        wert, q = gute[0]
        klar = not any(abs(rund(k[1][0][2] - q[0][2])) > 0.07 and k[0] > wert - 0.05 for k in gute[1:])
        return q, klar and q[3] > 0.35

    @staticmethod
    def _passt(erg, schaetzung, weit, dreh):
        return (erg is not None and erg[1] >= 0.45 and erg[2] < 38
                and math.hypot(erg[0][0] - schaetzung[0], erg[0][1] - schaetzung[1]) < weit
                and abs(rund(erg[0][2] - schaetzung[2])) < dreh)

    def _uebernehmen(self, erg, roh, weg, dreh, t):
        lage = erg[0]
        with self.st.lock:
            self.K = ursprung(lage, roh)
        self.fehl = 0
        self.guete = (erg[1], erg[2])
        self.mess.append((t, lage, weg, dreh))
        # Geschwindigkeit aus den letzten rund 0,3 s
        for t0, l0, w0, d0 in reversed(self.mess):
            if t - t0 >= 0.28:
                dt = t - t0
                h = (l0[2] + lage[2]) / 2
                self.v_ist = ((lage[0] - l0[0]) * math.sin(h) + (lage[1] - l0[1]) * math.cos(h)) / dt
                self.om_ist = rund(lage[2] - l0[2]) / dt
                break

    def _abstaende(self, p):
        """Freier Platz vor der Kameraspitze und hinter dem Heck, ein einzelner Punkt zählt nicht."""
        streifen = p[np.abs(p[:, 0]) < HALB_MM + RAND_MM]
        vor = np.sort(streifen[streifen[:, 1] > 0, 1])
        hint = np.sort(-streifen[streifen[:, 1] < 0, 1])
        self.frei_vor = (vor[min(1, len(vor) - 1)] if len(vor) else 12000) - self.front
        self.frei_hinten = (hint[min(1, len(hint) - 1)] if len(hint) else 12000) - self.heck

    def _frei_strecke(self, sinn, rand):
        """Freier Weg vor (sinn 1) oder hinter dem Fahrzeug mit dem wirklichen Umriss, für enge Züge."""
        x, y = np.abs(self.pts[:, 0]), sinn * (self.pts[:, 1] - ACHSE_MM)
        ende = self.front - ACHSE_MM if sinn > 0 else self.heck + ACHSE_MM
        rad = y[(x < HALB_MM + rand) & (y > RAD_MM - 25)] - RAD_MM
        mitte = y[(x < KAMERA_HALB_MM + rand) & (y > 0)] - ende
        alle = np.sort(np.concatenate((rad, mitte)))
        return float(alle[min(1, len(alle) - 1)]) if len(alle) else 9000.0

    def drehung_frei(self, winkel):
        """Stösst das Fahrzeug an, wenn es sich um winkel (rad, plus = rechts) dreht? Prüft den Umriss alle 5 Grad."""
        rand = self.rang["rand"] if self.rang else RAND_MM
        p = self.pts
        p = p[(np.hypot(p[:, 0], p[:, 1] - ACHSE_MM) < 330)] - (0.0, ACHSE_MM)
        if len(p) < 2:
            return True
        n = max(1, int(abs(winkel) / 0.087) + 1)
        w = -winkel * np.arange(1, n + 1) / n        # Punkte drehen sich im Fahrzeug andersherum
        c, s = np.cos(w)[:, None], np.sin(w)[:, None]
        x, y = p[None, :, 0] * c + p[None, :, 1] * s, -p[None, :, 0] * s + p[None, :, 1] * c
        drin = (np.abs(x) < HALB_MM + rand) & (np.abs(y) < RAD_MM + rand)
        drin |= (np.abs(x) < KAMERA_HALB_MM + rand) & (y < self.front - ACHSE_MM + rand) & (y > -self.heck - ACHSE_MM - rand)
        # Punkte, die schon jetzt im Umriss liegen, sind Messfehler oder das Fahrzeug selbst
        jetzt = (np.abs(p[:, 0]) < HALB_MM) & (np.abs(p[:, 1]) < RAD_MM)
        jetzt |= (np.abs(p[:, 0]) < KAMERA_HALB_MM) & (p[:, 1] < self.front - ACHSE_MM) & (p[:, 1] > -self.heck - ACHSE_MM)
        return not (drin[:, ~jetzt].sum(axis=1) > 1).any()

    # ---------- Lage ----------

    def _roh_bei(self, t):
        with self.st.lock:
            v = list(self.verlauf)[-40:]
        if not v:
            return self.roh, self.nom_weg, self.nom_dreh
        for i in range(len(v) - 1, 0, -1):
            if v[i - 1][0] <= t:
                a, b = v[i - 1], v[i]
                f = min(1.0, max(0.0, (t - a[0]) / max(1e-6, b[0] - a[0])))
                return (tuple(p + (q - p) * f for p, q in zip(a[1], b[1])), a[2] + (b[2] - a[2]) * f, a[3] + (b[3] - a[3]) * f)
        return v[0][1], v[0][2], v[0][3]

    def lage(self):
        return plus(self.K, self.roh)

    def _odometrie(self, dt, jetzt):
        """Schätzt die Bewegung seit der letzten Umdrehung aus den Reglersignalen, mit gelernten Faktoren."""
        st = self.st
        v, om = (st.links.ist + st.rechts.ist) / 2 * self.vmax, (st.links.ist - st.rechts.ist) * self.vmax / self.breite
        tau = lambda ziel, ist: 0.05 if abs(ziel) < abs(ist) or ziel * ist < 0 else 0.10
        self.v_n += (v - self.v_n) * min(1.0, dt / tau(v, self.v_n))
        self.om_n += (om - self.om_n) * min(1.0, dt / tau(om, self.om_n))
        self.nom_weg += self.v_n * dt
        self.nom_dreh += self.om_n * dt
        ds, da = self.v_n * self.fw * dt, self.om_n * self.fd * dt
        x, y, a = self.roh
        cx, cy = x + ACHSE_MM * math.sin(a), y + ACHSE_MM * math.cos(a)
        a += da
        cx, cy = cx + ds * math.sin(a), cy + ds * math.cos(a)
        self.roh = (cx - ACHSE_MM * math.sin(a), cy - ACHSE_MM * math.cos(a), a)
        self.verlauf.append((jetzt, self.roh, self.nom_weg, self.nom_dreh))
        st.spur_pose = list(self.lage())

    def _bewegt(self, seit):
        """Weg (mm) und Drehung (rad) laut LiDAR seit einem Zeitpunkt, dazu Weg und Drehung nominell."""
        neu = self.mess[-1] if self.mess else None
        if not neu:
            return None
        for alt in reversed(self.mess):
            if alt[0] <= seit:
                h = (alt[1][2] + neu[1][2]) / 2
                vor = (neu[1][0] - alt[1][0]) * math.sin(h) + (neu[1][1] - alt[1][1]) * math.cos(h)
                return vor, neu[1][2] - alt[1][2], neu[2] - alt[2], neu[3] - alt[3]
        return None

    # ---------- Regeltakt, 50 Mal pro Sekunde ----------

    def takt(self, dt, jetzt):
        st = self.st
        self._odometrie(dt, jetzt)
        if not st.freigegeben:
            self.beenden("Erkundung beendet: Freigabe aufgehoben." if not self.pausiert else
                         "Erkundung beendet: Verbindung zur App länger als 10 s weg.")
            return
        misst = self["phase"] in ("messen", "abgleich")       # im Stillstand, das läuft auch bei einem Unterbruch weiter
        if st.signalverlust and st.lidar.daten_frisch:
            if misst:
                self._stopp()
                getattr(self, "_p_" + self["phase"])(dt, jetzt)
            else:
                self._halten(dt, "wartet auf die Verbindung zur App")
            return
        if not st.lidar.daten_frisch:
            self.lidar_weg += dt
            if misst:
                self._stopp()
                self.seit += dt
            else:
                self._halten(dt, "wartet auf den LiDAR")
            if self.lidar_weg > PAUSE_MAX_S:
                self.beenden("Erkundung abgebrochen: LiDAR liefert keine Daten. Ohne LiDAR fährt es nicht selbst.")
            return
        if self.rechenfehler > 8:
            self.beenden("Erkundung abgebrochen: Rechenfehler, " + self.schluss)
            return
        self.lidar_weg = 0.0
        if self.pausiert:
            self.pausiert = False
            st.meldung = "Verbindung wieder da, die Erkundung geht weiter."
            st.protokoll.schreiben("Erkundung geht weiter", st)
            if self["phase"] in ("drehen", "drehpause", "fahren", "blockiert", "zurueck", "rangieren"):
                # Das Ziel wurde nicht erreicht, also zählt es auch nicht als versucht
                if self.versuche and "luecke" in (self.ziel or {}):
                    self.versuche.pop()
                if self.wand_ziel is not None:
                    self.wand_ziel, self.wand_n = None, max(0, self.wand_n - 1)
                self.ziel = None if self["modus"] == "erkunden" else self.ziel
                self._phase("planen", jetzt)
        if self["modus"] == "erkunden" and jetzt - self["start"] > MAX_S and self["phase"] in ("planen", "drehpause", "ruhe"):
            self._heim(f"Zeit abgelaufen, {MAX_S // 60} min", jetzt)
        if self["modus"] == "heimweg" and jetzt - self.heim_start > HEIM_MAX_S:
            self.beenden(self.schluss + " Der Rückweg dauert zu lange, das Fahrzeug steht.")
            return
        if self.fehl >= 7 and self["phase"] not in ("start", "orten", "einmessen"):
            self._stopp()
            self._protokoll("Lage verloren, sucht neu")
            self._phase("orten", jetzt)
        getattr(self, "_p_" + self["phase"])(dt, jetzt)
        if st.ek is self:
            self._waechter(jetzt)
            self._diagnose(jetzt)

    def _waechter(self, jetzt):
        """Letzte Sicherung: Fahrbefehl, aber 2,5 s lang keine Bewegung, egal in welchem Schritt. Dann weg vom Gas."""
        st = self.st
        if not (st.links.soll or st.rechts.soll) or abs(self.v_ist) > 25 or abs(self.om_ist) > 0.15 or self.fehl > 2:
            if abs(self.v_ist) > 40 or abs(self.om_ist) > 0.3:
                self.fest_n = 0
            self.fest_seit = None
            return
        self.fest_seit = self.fest_seit or jetzt
        if jetzt - self.fest_seit < 2.5 or self["phase"] == "einmessen":
            return
        self.fest_seit = None
        self.fest_n += 1
        self._stopp()
        if self.fest_n >= 4:
            self.beenden((self.schluss + " " if self.schluss else "") + "Das Fahrzeug steckt fest und bewegt sich nicht mehr. "
                         "Bitte frei hinstellen.")
            return
        self._protokoll("bewegt sich nicht, setzt zurück")
        if self["phase"] == "zurueck" and self.rueck["sinn"] < 0:
            self._rueckwaerts(-min(120, max(40, self.frei_vor - 60)), jetzt)
        else:
            self._rueckwaerts(150, jetzt)

    def _phase(self, name, jetzt, text=None):
        self["phase"], self.seit = name, jetzt
        if text:
            self["text"] = text
        if name in ("planen", "orten", "ruhe", "rangieren"):
            self.auftrag = self.antwort = None
        if name in ("planen", "ruhe", "orten", "blockiert"):
            self.rang = None

    def _halten(self, dt, text):
        self._stopp()
        self.seit += dt
        if not self.pausiert:
            self.pausiert = True
            self["text"] = text
            self._protokoll("Pause, " + text)
            if self._messung_verwerfen():
                self["phase"] = "ruhe"

    def _messung_verwerfen(self):
        """Bricht eine laufende Kartenmessung still ab. True, wenn eine lief."""
        li = self.st.lidar
        if li.mittel is None:
            return False
        li.mittel_abbrechen("")
        li.hinweis = None                            # sonst überschreibt der Hinweis die Meldung der Erkundung
        return True

    def _protokoll(self, text):
        self.st.protokoll.schreiben("Erkundung: " + text, self.st)

    def _fahren(self, links, rechts):
        self.st.links.soll = max(-1.0, min(1.0, links))
        self.st.rechts.soll = max(-1.0, min(1.0, rechts))

    def _stopp(self):
        self.st.links.soll = self.st.rechts.soll = 0.0

    def _steht(self):
        st = self.st
        return not st.links.signal and not st.rechts.signal and abs(self.v_ist) < 25 and abs(self.om_ist) < 0.12

    # ---- 1. Einmessen ----

    def _p_start(self, dt, jetzt):
        """Kurz stillstehen, dann einmessen. Steht es dafür zu eng, gilt das letzte Einmessen."""
        self._stopp()
        if jetzt - self.seit < 0.9 or len(self.mess) < 4:
            if jetzt - self.seit > 6:
                self.beenden("Erkundung abgebrochen: Der LiDAR liefert zu wenig Messpunkte.")
            return
        d = np.hypot(self.pts[:, 0], self.pts[:, 1])
        w = np.abs(np.degrees(np.arctan2(self.pts[:, 0], self.pts[:, 1])))
        vorne, hinten = d[w < 60], d[w > 120]
        vorn_mm = (np.sort(vorne)[1] if len(vorne) > 1 else 9000) - self.front
        hint_mm = (np.sort(hinten)[1] if len(hinten) > 1 else 9000) - self.heck
        rund_mm = np.sort(d)[1] if len(d) > 1 else 9000
        # Die Richtung ist noch unbekannt: Rundum müssen die ersten Zentimeter frei sein
        if rund_mm < self.front + 60 or max(vorn_mm, hint_mm) < 190:
            if GEMESSEN and 0 <= jetzt - GEMESSEN["t"] < LAGE_GILT_S:
                self._phase("ruhe", jetzt, "misst den Startplatz")
                return
            self.beenden(f"Zu eng zum Starten: Rund um das Fahrzeug braucht es {(self.front + 90) / 10:.0f} cm Platz ab dem LiDAR, "
                         "vorne oder hinten etwas mehr. Bitte freier hinstellen und nochmals drücken.")
            return
        self.einmessen = {"schritt": "hin", "sinn": 1 if vorn_mm >= hint_mm else -1, "cmd": 0.12, "ab": self.mess[-1],
                          "seit": jetzt, "hoch": jetzt, "bilder": [self._naehe()], "teile": []}
        self["text"] = "misst sich ein"
        self._phase("einmessen", jetzt)

    def _naehe(self):
        """Nächste Punkte je 2 Grad, um Teile des eigenen Fahrzeugs zu erkennen."""
        d = np.hypot(self.pts[:, 0], self.pts[:, 1])
        f = (np.degrees(np.arctan2(self.pts[:, 0], self.pts[:, 1])) % 360 / 2).astype(int) % 180
        r = np.full(180, 1e9)
        np.minimum.at(r, f, d)
        return r

    def _p_einmessen(self, dt, jetzt):
        e = self.einmessen
        lage = self.mess[-1][1]
        x0, y0, a0 = e["ab"][1]
        dx, dy = lage[0] - x0, lage[1] - y0
        weit = math.hypot(dx, dy)
        if e["schritt"].startswith("pause"):
            self._stopp()
            if jetzt - e["seit"] < 0.6 or not self._steht():
                return
            sinn = e["sinn"] if e["schritt"] == "pause1" else -e["sinn"]
            richtung = rund(math.atan2(dx, dy) - (a0 + lage[2]) / 2 + (0 if sinn > 0 else math.pi))
            e["teile"].append((weit, richtung, abs(self.nom_weg - e["nom"])))
            e["bilder"].append(self._naehe())
            if e["schritt"] == "pause1":
                e.update(schritt="her", ab=self.mess[-1], seit=jetzt, hoch=jetzt, soll=weit)
            else:
                self._einmessen_fertig(jetzt)
            return
        sinn = e["sinn"] if e["schritt"] == "hin" else -e["sinn"]
        if "nom" not in e or e["schritt"] != e.get("nom_schritt"):
            e["nom"], e["nom_schritt"] = self.nom_weg, e["schritt"]
        soll = 200 if e["schritt"] == "hin" else e["soll"]
        # Platz in der Richtung, in die es sich wirklich bewegt (anfangs: in der vermuteten)
        platz = 9000.0
        if weit > 30:
            w = rund(math.atan2(dx, dy) - lage[2])
            c, s = math.cos(w), math.sin(w)
            quer, vor = self.pts[:, 0] * c - self.pts[:, 1] * s, self.pts[:, 0] * s + self.pts[:, 1] * c
            v = np.sort(vor[(np.abs(quer) < HALB_MM + 25) & (vor > 0)])
            platz = (v[1] if len(v) > 1 else 9000) - (self.front if sinn > 0 else self.heck)
        lange = jetzt - e["seit"]
        if weit >= soll or platz < 60 or lange > 6:
            self._stopp()
            e.update(schritt="pause1" if e["schritt"] == "hin" else "pause2", seit=jetzt)
            return
        # Tempo langsam steigern, bis es sich bewegt
        if jetzt - e["hoch"] > 0.45 and abs(self.v_ist) < 70 and e["cmd"] < 0.45:
            e["cmd"] += 0.03
            e["hoch"] = jetzt
        elif abs(self.v_ist) > 200:
            e["cmd"] = max(0.08, e["cmd"] - 0.01)
        self._fahren(sinn * e["cmd"], sinn * e["cmd"])

    def _einmessen_fertig(self, jetzt):
        e = self.einmessen
        gut = [(w, r, n) for w, r, n in e["teile"] if w >= 70]
        if not gut:
            self.beenden("Erkundung abgebrochen: Das Fahrzeug bewegt sich nicht. Sind beide Regler eingeschaltet?")
            return
        if len(gut) == 2 and abs(rund(gut[0][1] - gut[1][1])) > math.radians(14):
            e["wieder"] = e.get("wieder", 0) + 1
            if e["wieder"] < 2:
                e.update(schritt="hin", ab=self.mess[-1], seit=jetzt, hoch=jetzt, teile=[])
                return
            self.beenden("Erkundung abgebrochen: Beim Einmessen passen Hin- und Rückweg nicht zusammen. Bitte auf glattem Boden "
                         "und mit etwas Platz nochmals versuchen.")
            return
        x = sum(w * math.sin(r) for w, r, _ in gut)
        y = sum(w * math.cos(r) for w, r, _ in gut)
        verdreht = math.degrees(math.atan2(x, y))
        # Geschwindigkeit: wirklicher Weg zu geschätztem Weg
        nom = sum(n for _, _, n in gut)
        if nom > 30:
            self.fw, self.fw_sicher = min(8.0, max(0.15, sum(w for w, _, _ in gut) / nom)), True
        self.fahr_min = max(0.08, min(0.3, e["cmd"] * 0.6))
        # Punkte, die beim Fahren am gleichen Ort im Bild bleiben, gehören zum Fahrzeug
        b = np.array(e["bilder"])
        fest = (b.max(axis=0) < 330) & (b.max(axis=0) - b.min(axis=0) < 12)
        eigen = np.where(fest, b.mean(axis=0), 0.0)
        self.eigen = eigen if (eigen > 0).any() else None
        if abs(verdreht) >= 3.0:
            self._ausrichten(verdreht, "beim Einmessen")
        else:
            self._protokoll(f"eingemessen, LiDAR zeigt nach vorne ({verdreht:+.0f} Grad)")
        GEMESSEN.clear()
        GEMESSEN.update(t=jetzt, eigen=self.eigen)
        self._protokoll(f"Tempo bei 100 % etwa {self.fw * self.vmax / 1000:.1f} m/s, eigene Punkte {int((eigen > 0).sum())}")
        self._karte_neu(3)
        self._phase("ruhe", jetzt, "misst den Startplatz")

    def _karte_neu(self, ueberspringen):
        """Karte und Lage beginnen hier bei null."""
        with self.st.lock:
            self.karte, self.raster = Punktkarte(), Raster()
            self.roh = (0.0, 0.0, 0.0)
            self.K = (0.0, 0.0, 0.0)
            self.verlauf.clear()
            self.mess.clear()
            self.letztes_bild = None
            self.ueberspringen = ueberspringen
            self.v_ist = self.om_ist = 0.0
            self.fehl = 0
            self.st.spur_loeschen()

    # ---- 2. Messen und einfügen ----

    def _p_ruhe(self, dt, jetzt):
        self._stopp()
        if not self._steht() or len(self.mess) < 3:
            if jetzt - self.seit > 8:
                self._phase("orten", jetzt)
            return
        if jetzt - self.seit < 0.5:
            return
        li = self.st.lidar
        info = li.karte_info
        if li.mittel_starten():
            self.messname = info["name"] if info else None
            self.leer_seit = None
            self._phase("messen", jetzt, "misst den Startplatz" if not self.standorte else f"misst Standort {len(self.standorte) + 1}")
        elif jetzt - self.seit > 10:
            self.beenden("Erkundung abgebrochen: Die Kartenmessung startet nicht.")

    def _p_messen(self, dt, jetzt):
        self._stopp()
        li = self.st.lidar
        if li.mittel is not None:
            if jetzt - self.seit > 30:
                li.mittel_abbrechen("dauert zu lange")
            return
        info = li.karte_info
        if not info or info["name"] == self.messname:    # gespeichert wird erst kurz nach dem Messen
            self.leer_seit = self.leer_seit or jetzt
            if jetzt - self.leer_seit > 3:
                self._phase("ruhe", jetzt)
            return
        self.auftrag, self.antwort = ["einfuegen"], None
        self._phase("abgleich", jetzt)

    def _p_abgleich(self, dt, jetzt):
        self._stopp()
        if self.antwort is None:
            if jetzt - self.seit > 15:
                self._phase("planen", jetzt)
            return
        ok, text = self.antwort
        self.antwort = None
        li = self.st.lidar
        with li.lock:                                # gilt nur hier: Sonst zeichnet die App sie beim Weiterfahren falsch mit
            li.karte, li.karte_info = [], None
        self["nr"] += 1
        self["eingefuegt"] += bool(ok)
        self._protokoll(text)
        self.standorte.append(achse(self.lage()))
        if self["nr"] >= self["max"]:
            self._heim(f"{self['nr']} Standorte gemessen, das ist das eingestellte Maximum", jetzt)
            return
        self._phase("planen", jetzt, "sucht unbekannte Stellen")

    def _a_einfuegen(self):
        """Gemittelte Messung genau einpassen und als Standort in die Gesamtkarte legen."""
        li, karte = self.st.lidar, self.st.gesamtkarte
        roh, weg, dreh = self._roh_bei(self.zeit())
        w = np.array([k[0] for k in li.karte])
        d = np.array([k[1] for k in li.karte])
        ok = d > EIGEN_MM
        if self.eigen is not None:
            e = self.eigen[(w / 2).astype(int) % 180]
            ok &= ~((e > 0) & (np.abs(d - e) < 40))
        p = self._punkte(w[ok], d[ok])
        roh_mm = [(float(a), float(b)) for a, b in zip(w[ok], d[ok])]
        name = li.karte_info["name"]
        if not karte.standorte:
            karte.hinzufuegen(roh_mm, name)
            lage = plus(self.K, roh)
            self.karte.dazu(lage, p, normalen(p))
            self.raster.eintragen(lage, p, 3)
            return True, "Startplatz gemessen"
        schaetzung = plus(self.K, roh)
        erg, klar = self._beste_lage(p, schaetzung, 40)
        if not klar or not self._passt(erg, schaetzung, 300, 0.75):
            return False, f"Standort {len(self.standorte) + 1} passt nicht sicher zur Karte, nicht eingefügt"
        lage, treff, rest, _ = erg
        with self.st.lock:
            self.K = ursprung(lage, roh)
        self.karte.dazu(lage, p, normalen(p))
        self.raster.eintragen(lage, p, 3)
        with karte.lock:
            karte.fehler = None
            karte.letzte_quelle = name
            karte.vorschlag = {"x": lage[0], "y": lage[1], "winkel": -math.degrees(rund(lage[2])), "ueberlappung": treff * 100,
                               "rest_mm": rest, "punkte": [(float(a), float(b)) for a, b in in_karte(lage, p)]}
        karte.uebernehmen()
        return True, f"Standort {len(self.standorte) + 1} eingefügt, Überlappung {treff * 100:.0f} %, Restfehler {rest:.0f} mm"

    # ---- 3. Planen ----

    def _p_planen(self, dt, jetzt):
        self._stopp()
        if self.antwort is None:
            if self.auftrag is None and self._steht() and jetzt - self.seit > 0.25:
                self.auftrag = ["plan"]
            elif jetzt - self.seit > 25:
                self.beenden("Erkundung abgebrochen: Die Wegsuche dauert zu lange.")
            return
        art, daten = self.antwort
        self.antwort = None
        heim = self["modus"] == "heimweg"
        if art == "weg":
            self.fehlplaene = 0
            self.ecken = daten
            if not heim:
                self["text"] = f"fährt zu Standort {len(self.standorte) + 1}"
            self._naechste_ecke(jetzt)
        elif art == "hier":                          # die Lücke ist von hier aus sichtbar, nochmals messen
            self._phase("ruhe", jetzt)
        elif art == "fertig":
            self._heim(daten, jetzt)
        else:                                        # gerade kein Weg: kurz warten, vielleicht steht jemand davor
            self.fehlplaene += 1
            grenze = 4 if heim else 2
            if self.fehlplaene <= grenze:
                self["text"] = "Weg versperrt, wartet" if heim or not self.standorte else "prüft, ob noch etwas fehlt"
                self._phase("warten", jetzt)
            elif heim:
                self.beenden(self.schluss + " Der Rückweg ist versperrt, das Fahrzeug steht.")
            else:
                self._heim("weitere Stellen sind nicht erreichbar", jetzt)

    def _p_warten(self, dt, jetzt):
        self._stopp()
        if jetzt - self.seit > 2.5:
            self._phase("planen", jetzt)

    # Beim Fahren sieht der LiDAR Wände, die danach als bekannt gelten. In der gespeicherten Gesamtkarte stehen aber nur
    # die genauen Messungen im Stillstand. Was dort fehlt, wird am Schluss von einem guten Platz aus nachgemessen.

    def _fehlende_waende(self):
        karte = self.st.gesamtkarte
        with karte.lock:
            q = np.array([(x, y) for x, y, _ in karte.punkte], float).reshape(-1, 2)
        p, n = self.karte.p.astype(float), self.karte.n
        if not len(q) or not len(p):
            return p[:0], n[:0]
        da = np.zeros((N, N), bool)
        c = np.floor(q / ZELLE).astype(int) + MITTE
        c = c[((c >= 0) & (c < N)).all(axis=1)]
        da[c[:, 0], c[:, 1]] = True
        da = ausweiten(da, 150)
        fest = ausweiten(self.raster.w >= BELEGT, 60)          # Personen sind inzwischen weg und zählen nicht
        z = np.floor(p / ZELLE).astype(int) + MITTE
        ok = ((z >= 0) & (z < N)).all(axis=1)
        p, n, z = p[ok], n[ok], z[ok]
        ok = ~da[z[:, 0], z[:, 1]] & fest[z[:, 0], z[:, 1]]
        if len(self.wand_erledigt) and ok.any():
            i = np.flatnonzero(ok)
            d = ((p[i][:, None] - self.wand_erledigt[None]) ** 2).sum(axis=2).min(axis=1)
            ok[i[d < 120 ** 2]] = False
        p, n = p[ok], n[ok]
        if len(p) > 1:                               # einzelne Punkte lohnen keine Fahrt
            nachbarn = (((p[:, None] - p[None]) ** 2).sum(axis=2) < 350 ** 2).sum(axis=1)
            p, n = p[nachbarn >= 4], n[nachbarn >= 4]
        return p, n

    def _wand_waehlen(self, w, c):
        """Bester Platz zum Nachmessen: sieht viele fehlende Wandpunkte, liegt nah. None, wenn nichts mehr fehlt."""
        if self.wand_ziel is not None:               # was nach dem Nachmessen immer noch fehlt, wird nicht wieder versucht
            self.wand_erledigt = np.vstack((self.wand_erledigt, self.wand_ziel))
            self.wand_ziel = None
        p, n = self._fehlende_waende()
        if len(p) < 6 or self.wand_n >= 10:
            return None
        k = max(1, len(p) // 160)
        p, n = p[::k], n[::k]
        x, y, kosten = w.erreichbar()
        i = np.flatnonzero((np.round(x / ZELLE).astype(int) % 4 == 0) & (np.round(y / ZELLE).astype(int) % 4 == 0))
        if len(i) < 5:
            i = np.arange(len(x))
        i = i[np.argsort(kosten[i])][:150]
        dx, dy = p[None, :, 0] - x[i][:, None], p[None, :, 1] - y[i][:, None]
        d = np.hypot(dx, dy)
        steil = np.abs(dx * n[None, :, 0] + dy * n[None, :, 1]) / np.maximum(d, 1.0)
        gut = (d < 3500) & (d > 200) & ((steil > 0.25) | ((n == 0).all(axis=1)[None]))
        t = np.linspace(0.02, 1.0, 45)[None, None]
        kurz = np.maximum(0.0, 1 - 130.0 / np.maximum(d, 1.0))[..., None] * t
        a = np.floor((x[i][:, None, None] + dx[..., None] * kurz) / ZELLE).astype(int) + MITTE
        b = np.floor((y[i][:, None, None] + dy[..., None] * kurz) / ZELLE).astype(int) + MITTE
        drin = (a >= 0) & (b >= 0) & (a < N) & (b < N)
        gut &= ~(w.belegt[np.where(drin, a, 0), np.where(drin, b, 0)] | ~drin).any(axis=2)
        zahl = gut.sum(axis=1) * k
        wert = 90.0 * np.minimum(zahl, 60) - kosten[i]
        wert[zahl < 6] = -1e9
        j = int(wert.argmax())
        if zahl[j] < 6:
            return None
        ort = (float(x[i][j]), float(y[i][j]))
        self.wand_ziel = p[gut[j]]
        self.wand_n += 1
        weit = math.hypot(ort[0] - c[0], ort[1] - c[1])
        if weit < 160:
            letzter = self.standorte[-1] if self.standorte else (1e9, 1e9)
            if math.hypot(c[0] - letzter[0], c[1] - letzter[1]) < 160:       # hier wurde schon gemessen
                return self._wand_waehlen(w, c)
            self.ziel = {"ort": ort, "wand": True}
            return "hier", None
        weg = w.weg(ort)
        if not weg:
            return self._wand_waehlen(w, c)
        self.ziel = {"ort": ort, "wand": True}
        self._protokoll(f"misst Wände nach, etwa {zahl[j] * 0.05:.1f} m fehlen noch in der Karte")
        return "weg", self._kurz(weg, c)

    def _a_plan(self):
        lage = self.lage()
        c = achse(lage)
        sicht = in_karte(lage, self.pts[np.hypot(self.pts[:, 0], self.pts[:, 1]) < 3000])
        heim = self["modus"] == "heimweg"
        offen_gesamt, bequem = None, None
        for hart in HART:
            w = Wege(self.raster, c, sicht, hart)
            if w.leer or w.wert is None:
                continue
            bequem = bequem or w
            if heim:
                if math.hypot(c[0], c[1] - ACHSE_MM) < 120:      # schon da
                    self.ziel = {"heim": True}
                    return "weg", []
                ziel = self._heimziel(w)
                if ziel:
                    weg = w.weg(ziel)
                    if weg:
                        self.ziel = {"heim": True}
                        return "weg", self._kurz(weg, c)
                continue
            erg, offen = self._ziel_waehlen(w, c, lage[2])
            offen_gesamt = offen if offen_gesamt is None else min(offen, offen_gesamt)
            if erg:
                return erg
        if heim or offen_gesamt is None:
            return "nichts", None
        if len(self.standorte) > 1 or not offen_gesamt:
            erg = self._wand_waehlen(bequem, c)
            if erg:
                return erg
        self.offen = offen_gesamt
        flaeche = self.raster.flaeche_m2()
        if (offen_gesamt and self.fehlplaene and len(self.standorte) == 1
                and math.hypot(c[0] - self.standorte[0][0], c[1] - self.standorte[0][1]) < 300):
            return "fertig", "das Fahrzeug steht zu eng, bitte etwas freier hinstellen und nochmals drücken"
        if offen_gesamt and not self.fehlplaene:     # vielleicht steht nur gerade jemand im Weg: einmal nachsehen
            return "nichts", None
        return "fertig", ("ganzer Raum erfasst" if not offen_gesamt else
                          "alles Erreichbare erfasst, verdeckte Ecken bleiben") + f", {flaeche:.0f} m² Boden"

    def _heimziel(self, w):
        """Achse am Startpunkt, sonst die nächste erreichbare Zelle bis 25 cm daneben."""
        soll = (0.0, float(ACHSE_MM))
        z = w._zelle(soll)
        if z is not None and np.isfinite(w.wert[z]):
            return soll
        x, y, _ = w.erreichbar()
        if not len(x):
            return None
        d = np.hypot(x - soll[0], y - soll[1])
        i = int(d.argmin())
        return (float(x[i]), float(y[i])) if d[i] <= 250 else None

    @staticmethod
    def _kurz(ecken, c):
        """Sehr kurze Teilstücke weglassen, ausser dem letzten."""
        aus, vorher = [], c
        for i, e in enumerate(ecken):
            if i < len(ecken) - 1 and math.hypot(e[0] - vorher[0], e[1] - vorher[1]) < 90:
                continue
            aus.append(e)
            vorher = e
        return aus

    @staticmethod
    def _blickplatz(w, g, x, y, kosten):
        """Nächster Platz, von dem aus man das meiste von der unbekannten Stelle hinter der Lücke g sieht.
        Gibt (Ort, Fahrkosten) zurück oder None. Sonst rückt es nur wenig vor und schaut knapp um die Ecke."""
        maske = np.zeros((N, N), bool)
        z = np.floor(g / ZELLE).astype(int) + MITTE
        maske[z[:, 0], z[:, 1]] = True
        u = np.column_stack(np.nonzero(ausweiten(maske, 550) & w.unbekannt))
        if len(u) < 4:
            u = z
        u = (u[::max(1, len(u) // 60)] - MITTE + 0.5) * ZELLE
        m = u.mean(axis=0)
        i = np.flatnonzero(np.hypot(x - m[0], y - m[1]) < 2500)
        fein = i[(np.floor(x[i] / ZELLE).astype(int) % 3 == 0) & (np.floor(y[i] / ZELLE).astype(int) % 3 == 0)]
        i = fein if len(fein) >= 8 else i
        if not len(i):
            return None
        i = i[np.argsort(kosten[i])]
        i = i[::max(1, len(i) // 130)]
        dx, dy = u[None, :, 0] - x[i][:, None], u[None, :, 1] - y[i][:, None]
        d = np.hypot(dx, dy)
        t = np.linspace(0.02, 1.0, 45)[None, None]
        kurz = np.maximum(0.0, 1 - 40.0 / np.maximum(d, 1.0))[..., None] * t
        a = np.floor((x[i][:, None, None] + dx[..., None] * kurz) / ZELLE).astype(int) + MITTE
        b = np.floor((y[i][:, None, None] + dy[..., None] * kurz) / ZELLE).astype(int) + MITTE
        drin = (a >= 0) & (b >= 0) & (a < N) & (b < N)
        sieht = ~(w.belegt[np.where(drin, a, 0), np.where(drin, b, 0)] | ~drin).any(axis=2) & (d < 3200)
        zahl = sieht.sum(axis=1)
        if zahl.max() < 3:
            return None
        k = int(i[np.flatnonzero(zahl >= 0.7 * zahl.max())[0]])
        return (float(x[k]), float(y[k])), float(kosten[k])

    def _ziel_waehlen(self, w, c, blick):
        """Beste Lücke: nah, gross, wenig drehen. Gibt (Antwort oder None, Anzahl nicht erreichbarer Lücken) zurück."""
        x, y, kosten = w.erreichbar()
        if not len(x):
            return None, 0
        beste, offen = None, 0
        for g in w.luecken():
            m = g.mean(axis=0)
            if math.hypot(*m) > RADIUS_MM:
                continue
            g = g[[all(math.hypot(q[0] - a, q[1] - b) > r for a, b, r in self.erledigt) for q in g]]
            if len(g) < LUECKE_MIN:                  # schon aufgegeben, ist aber immer noch unbekannt
                offen += 1
                continue
            m = g.mean(axis=0)
            kandidat = self._blickplatz(w, g, x, y, kosten)
            if not kandidat:
                offen += 1
                continue
            ort, k = kandidat
            schon = sum(math.hypot(m[0] - a, m[1] - b) < 350 for a, b in self.versuche)
            if schon >= 2:                           # zweimal hingefahren und immer noch unbekannt: aufgeben
                self.erledigt.append((float(m[0]), float(m[1]), 400.0))
                offen += 1
                continue
            weit = math.hypot(ort[0] - c[0], ort[1] - c[1])
            dreh = abs(rund(math.atan2(ort[0] - c[0], ort[1] - c[1]) - blick)) if weit > 100 else 0
            wert = k + 250 * dreh / math.pi - 45 * min(len(g), 40) + 700 * schon
            if beste is None or wert < beste[0]:
                beste = (wert, ort, m, weit)
        if beste is None:
            return None, offen
        _, ort, m, weit = beste
        self.versuche.append((float(m[0]), float(m[1])))
        self.ziel = {"ort": ort, "luecke": (float(m[0]), float(m[1]))}
        if weit < 160:
            letzter = self.standorte[-1] if self.standorte else (1e9, 1e9)
            if math.hypot(c[0] - letzter[0], c[1] - letzter[1]) < 160:   # hier wurde gerade gemessen: nichts zu holen
                self.erledigt.append((float(m[0]), float(m[1]), 450.0))
                return self._ziel_waehlen(w, c, blick)
            return ("hier", None), offen
        weg = w.weg(ort)
        if not weg:
            self.erledigt.append((float(m[0]), float(m[1]), 300.0))
            return self._ziel_waehlen(w, c, blick)
        self._protokoll(f"nächste Lücke {m[0] / 1000:.1f} / {m[1] / 1000:.1f} m, fährt {sum(self._laengen(c, weg)) / 1000:.1f} m")
        return ("weg", self._kurz(weg, c)), offen

    @staticmethod
    def _laengen(c, ecken):
        p = [c] + list(ecken)
        return [math.hypot(p[i + 1][0] - p[i][0], p[i + 1][1] - p[i][1]) for i in range(len(p) - 1)]

    # ---- 4. Drehen und fahren ----

    def _naechste_ecke(self, jetzt, rangiert=False):
        c = achse(self.lage())
        if not rangiert:
            self.rang = None
        while self.ecken and math.hypot(self.ecken[0][0] - c[0], self.ecken[0][1] - c[1]) < (100 if rangiert else TOLERANZ_MM):
            self.ecken.pop(0)
        if not self.ecken:
            self._angekommen(jetzt)
            return
        z = self.ecken[0]
        self.ab = c
        self.dreh_versuche = 0
        self._drehen_auf(math.atan2(z[0] - c[0], z[1] - c[1]), jetzt)

    def _drehen_auf(self, ziel, jetzt, danach="fahren"):
        self.dreh = {"ziel": ziel, "danach": danach, "n": 0, "steif": 0}
        self._phase("drehpause", jetzt)
        self.seit = jetzt - DREH_PAUSE_S             # steht schon still

    def _p_drehpause(self, dt, jetzt):
        """Im Stillstand: Was hat die Drehung gebracht, braucht es noch eine?"""
        self._stopp()
        u = self.dreh
        if jetzt - self.seit < DREH_PAUSE_S or not self._steht() or not self.mess or self.mess[-1][0] < self.seit + 0.12:
            if jetzt - self.seit > 4:
                self._phase("planen", jetzt)
            return
        if not self.sicher and jetzt - self.seit < 2.0:
            return
        lage = self.mess[-1][1]
        if "ab" in u:                                # Ergebnis des letzten Drehimpulses auswerten
            wirklich, nominell = lage[2] - u["ab"], self.nom_dreh - u["nom"]
            if abs(nominell) > 0.1:
                f = wirklich / nominell
                if f < -0.3 and abs(wirklich) > 0.15:
                    self.gespiegelt += 1             # einmal kann auch ein Ruck am LiDAR sein
                    if self.gespiegelt >= 2:
                        self.beenden("Erkundung abgebrochen: Das LiDAR-Bild ist gespiegelt. Bitte in den Einstellungen unter LiDAR "
                                     "die Drehrichtung umstellen.")
                        return
                elif abs(wirklich) < 0.02 and abs(nominell) * self.fd > 0.1:
                    u["steif"] += 1
                    self.anlauf += 1
                    if not self.dreh_gut:            # noch nie gedreht: Kraft steigern, bis es geht
                        self.dreh_cmd = min(0.85, self.dreh_cmd + 0.09)
                    elif u["steif"] == 1:            # ging schon: einmal etwas mehr, dann steht es wohl an
                        self.dreh_cmd = min(0.85, self.dreh_gut + 0.08)
                    else:
                        sinn = 1 if nominell > 0 else -1
                        self.raster.dreh_kontakt(lage, self.front, sinn)
                        self.dreh_cmd = self.dreh_gut
                        self.dreh_block += 1
                        if self.dreh_block >= 2:     # auch anderswo nicht: eher Teppich als Hindernis
                            self.dreh_gut, self.dreh_block = 0.0, 0
                        self._ausweichen(jetzt, "Drehen blockiert")
                        return
                else:
                    self.gespiegelt = self.anlauf = 0
                    erwartet = abs(nominell) * self.fd
                    f = min(12.0, max(0.10, f))
                    self.fd = f if not self.fd_sicher else 0.5 * self.fd + 0.5 * f
                    self.fd_sicher = True
                    dauer = max(0.1, u.get("dauer", 0.5) - 0.1)
                    if abs(wirklich) < 0.12 and abs(wirklich) < 0.5 * erwartet:
                        self.dreh_cmd = min(0.85, self.dreh_cmd + 0.05)      # dreht nur mühsam
                    elif abs(wirklich) / dauer > 2.4:
                        self.dreh_cmd = max(0.14, self.dreh_cmd * 0.8)       # dreht viel zu schnell
                    if abs(wirklich) > 0.06:
                        self.dreh_gut, self.dreh_block = self.dreh_cmd, 0
                    if abs(wirklich) > 0.1:
                        u["steif"] = 0
            del u["ab"]
        fehler = rund(u["ziel"] - lage[2])
        u["n"] += 1
        # Nach mehreren Versuchen reicht es ungefähr, beim Fahren lenkt es den Rest aus
        genug = DREH_TOLERANZ * (1.0 if u["n"] <= 3 else 1.5 if u["n"] <= 6 else 2.3) * (0.6 if u["danach"] == "rangieren" else 1.0)
        if abs(fehler) < genug or u["n"] > 14:
            if u["danach"] == "fahren" and abs(fehler) > DREH_NEU:
                self._ausweichen(jetzt, "Drehen gelingt nicht")
                return
            self._phase(u["danach"], jetzt)
            self.fahrt_seit, self.fuhr, self.kraft_n = jetzt, False, 0
            self.richtung = {"ab": None, "s": 0.0, "c": 0.0, "weg": 0.0} if self.richtung is None else dict(self.richtung, ab=None)
            return
        if u["steif"] >= 10:
            self._ausweichen(jetzt, "dreht sich nicht")
            return
        if not self.drehung_frei(fehler):
            if u["danach"] in ("ziel", "rangieren"): # am Startpunkt ist die Richtung nicht so wichtig, beim Rangieren neu rechnen
                self._phase(u["danach"], jetzt)
                return
            anders = fehler - math.copysign(2 * math.pi, fehler)
            if self.drehung_frei(anders):
                fehler = anders
            elif u["danach"] == "fahren" and self.ecken and (self.rang or {"n": 0})["n"] < 16:
                self.rang = self.rang or {"n": 0, "rand": RAND_MM}
                self._phase("rangieren", jetzt, "rangiert")
                return
            else:
                self._ausweichen(jetzt, "zu eng zum Drehen")
                return
        u.update(ab=lage[2], nom=self.nom_dreh, rest=fehler, seit=jetzt)
        self._phase("drehen", jetzt)

    def _p_drehen(self, dt, jetzt):
        """Ein Drehimpuls. Endet, wenn die Drehung laut Schätzung reicht, beim ersten Mal nach kurzer Zeit."""
        u = self.dreh
        gedreht = self.lage()[2] - u["ab"]
        rest = u["rest"] - gedreht
        dauer = jetzt - u["seit"]
        laenge = 2.5 if self.fd_sicher else min(0.8, 0.20 + 0.07 * self.anlauf)
        sinn = 1 if u["rest"] > 0 else -1
        nachlauf = abs(self.om_ist) * 0.03
        u["dauer"] = dauer
        if dauer > 0.6 and abs(self.om_ist) < 0.06 and self.mess and self.mess[-1][0] > u["seit"] + 0.45:
            self._stopp()                            # dreht nicht: nicht weiter drücken
            self._phase("drehpause", jetzt)
            return
        if rest * sinn <= 0.03 + nachlauf or dauer > laenge or not self.drehung_frei(0.14 * sinn):
            self._stopp()
            self._phase("drehpause", jetzt)
            return
        self._fahren(sinn * self.dreh_cmd, -sinn * self.dreh_cmd)

    def _p_fahren(self, dt, jetzt):
        if not self.ecken:
            self._angekommen(jetzt)
            return
        lage = self.lage()
        c, z = achse(lage), self.ecken[0]
        dx, dy = z[0] - self.ab[0], z[1] - self.ab[1]
        l = math.hypot(dx, dy) or 1.0
        entlang = ((c[0] - self.ab[0]) * dx + (c[1] - self.ab[1]) * dy) / l
        rest = l - entlang
        if rest < 25 or math.hypot(z[0] - c[0], z[1] - c[1]) < 35:
            self._stopp()
            self.ecken.pop(0)
            self._naechste_ecke(jetzt)
            return
        # Auf der Linie bleiben: einen Punkt 35 cm weiter vorne anpeilen
        t = min(l, entlang + 350)
        px, py = self.ab[0] + dx * t / l, self.ab[1] + dy * t / l
        fehler = rund(math.atan2(px - c[0], py - c[1]) - lage[2]) if rest > 80 else 0.0
        if abs(fehler) > DREH_NEU:
            self._stopp()
            self.dreh_versuche += 1
            if self.dreh_versuche > 6:
                self._ausweichen(jetzt, "kommt nicht auf den Weg")
                return
            self.ab = c
            self._drehen_auf(math.atan2(z[0] - c[0], z[1] - c[1]), jetzt)
            return
        v = max(abs(self.v_ist), abs(self.v_n * self.fw))
        vor = self._frei_strecke(1, max(5, self.rang["rand"] - 3)) if self.rang else self.frei_vor
        halt = 45 if self.rang else min(HALT_MM, rest + 45)      # an der Ecke hält es ohnehin
        frei = vor - v * (jetzt - self.pts_zeit + 0.10)
        if frei < halt:
            self._stopp()
            self._phase("blockiert", jetzt)
            return
        # Tempo aus dem gelernten Verhältnis von Regler zu Bewegung
        k = self.g["konfig"]
        soll = min(120 if self.rang else V_MAX_MM_S, (frei - halt) * 1.1 + 70, rest * 1.6 + 60) * (1 - 0.5 * min(1.0, abs(fehler) / DREH_NEU))
        cmd = soll / (self.vmax * self.fw)
        cmd = max(self.fahr_min, min(max(k["erkunden_tempo"], self.fahr_min), cmd))
        if not self.fw_sicher:
            cmd = max(self.fahr_min, min(cmd, 0.14))
        # Lenken: gewünschte Drehrate 1,6 pro Sekunde, begrenzt, damit beide Seiten vorwärts drehen
        s = 1.6 * fehler * self.breite / (2 * self.vmax * max(0.4, self.fd))
        s = max(-0.7 * cmd - 0.03, min(0.7 * cmd + 0.03, s))
        self._fahren(cmd + s, cmd - s)
        if entlang > 250:
            self.rang = None                         # aus der engen Stelle heraus
        if not self._richtung_pruefen(jetzt):
            self._kontakt_pruefen(jetzt, +1)

    def _kontakt_pruefen(self, jetzt, sinn):
        """Fahrbefehl da, aber der LiDAR sieht keine Bewegung: zuerst etwas mehr Kraft, dann gilt es als Kontakt."""
        if jetzt - self.seit < KONTAKT_S + 0.35 or not self.mess or self.mess[-1][0] == self.geprueft:
            return
        self.geprueft = self.mess[-1][0]             # einmal pro Umdrehung
        b = self._bewegt(jetzt - KONTAKT_S - 0.12)
        if not b:
            return
        weg, nominell = b[0] * sinn, abs(b[2])
        erwartet = nominell * self.fw
        if nominell > 15 and weg < max(10.0, min(30.0, 0.25 * erwartet)):
            # Am Anfang einer Fahrt fehlt vielleicht nur Kraft. War es schon in Fahrt, steht etwas im Weg
            if self.kraft_n < 3 and self.frei_vor > 200 and jetzt - self.fahrt_seit < 4 and not self.fuhr:
                self.fahr_min = min(0.30, max(self.fahr_min, nominell / (KONTAKT_S + 0.12) / self.vmax) + 0.05)
                self.kraft_n += 1
                self.seit = jetzt - 0.7
                return
            self._kontakt(jetzt)
        elif weg > 0.6 * erwartet or weg > 60:
            self.fuhr = True
            self.kraft_n = 0
            if nominell > 25 and weg > 0.6 * erwartet:       # Verhältnis langsam nachführen, nie beim Anstehen
                self.fw += 0.08 * (min(8.0, max(0.15, weg / nominell)) - self.fw)
                self.fw_sicher = True

    def _kontakt(self, jetzt):
        """Das Fahrzeug steht an etwas an, das der LiDAR nicht sieht: merken, zurücksetzen, neu planen."""
        self._stopp()
        self.kraft_n = 0
        self.kontakte += 1
        lage = self.lage()
        spitze = plus(lage, (0.0, self.front + 30.0, 0.0))[:2]
        self.raster.kontakt(lage, self.front)
        for alt in self.kontaktorte:                 # zwei Kontakte nebeneinander: dazwischen ist wohl eine Scheibe
            d = math.hypot(spitze[0] - alt[0], spitze[1] - alt[1])
            if 120 < d < 1000:
                self.raster.sperrlinie(alt, spitze, 300)
        self.kontaktorte.append(spitze)
        self._protokoll("steht an etwas an, das der LiDAR nicht sieht, fährt zurück")
        if self.kontakte > 7:
            self._heim("zu viele unsichtbare Hindernisse", jetzt)
            return
        self._rueckwaerts(180, jetzt)

    def _p_blockiert(self, dt, jetzt):
        """Vorne ist es zu nah. Fast am Ziel: hier messen. Sonst zurücksetzen und neu planen."""
        self._stopp()
        if jetzt - self.seit < 0.4 or not self._steht():
            return
        c = achse(self.lage())
        rest = sum(self._laengen(c, self.ecken)) if self.ecken else 0
        if rest < 280 and not (self.ziel or {}).get("heim"):
            self._angekommen(jetzt)
            return
        if rest < 150:
            self._angekommen(jetzt)
            return
        self._ausweichen(jetzt, "Weg versperrt")

    def _ausweichen(self, jetzt, grund):
        """Etwas zurücksetzen, wenn hinten Platz ist, dann neu planen."""
        self.blockaden += 1
        self._protokoll(grund + ", plant neu")
        c = achse(self.lage())
        letzte = getattr(self, "ausweich_ort", None)
        self.ausweich_n = getattr(self, "ausweich_n", 0) + 1 if letzte and math.hypot(c[0] - letzte[0], c[1] - letzte[1]) < 250 else 1
        self.ausweich_ort = c
        if self.ausweich_n >= 3 and self.ziel and "luecke" in self.ziel:
            a, b = self.ziel["luecke"]
            self.erledigt.append((a, b, 500.0))      # Wandziele gibt _wand_waehlen von selbst auf
        if self.ausweich_n >= 6 or self.blockaden > 25:
            self._stopp()
            if self["modus"] == "heimweg":
                self.beenden(self.schluss + " Der Rückweg ist versperrt, das Fahrzeug steht.")
            else:
                self._heim("kommt hier nicht weiter", jetzt)
            return
        if grund == "Weg versperrt" and self.ausweich_n in (2, 4) and self.ecken:
            self.rang = {"n": 0, "rand": RAND_MM}
            self._phase("rangieren", jetzt, "rangiert")
            return
        if self.frei_hinten > 130 and (self.frei_vor < 110 or self.ausweich_n > 1 or "Drehen" in grund):
            self._rueckwaerts(min(160, self.frei_hinten - 60), jetzt)
        elif self.frei_vor > 190 and "Drehen" in grund:
            self._rueckwaerts(-min(140, self.frei_vor - 80), jetzt)
        else:
            self._phase("planen", jetzt)

    def _rueckwaerts(self, weit, jetzt):
        """weit mm rückwärts, negativ: vorwärts."""
        self.rueck = {"weit": abs(weit), "sinn": -1 if weit > 0 else 1, "ab": self.lage()}
        self._phase("zurueck", jetzt)

    def _p_zurueck(self, dt, jetzt):
        r = self.rueck
        lage = self.lage()
        weg = math.hypot(lage[0] - r["ab"][0], lage[1] - r["ab"][1])
        if self.rang:
            frei = self._frei_strecke(r["sinn"], self.rang["rand"] - 3) + 25
        else:
            frei = self.frei_hinten if r["sinn"] < 0 else self.frei_vor
        dauer = jetzt - self.seit
        nachlauf = abs(self.v_ist) * 0.08 if self.rang else 0.0
        if weg + nachlauf >= r["weit"] or frei < 45 or dauer > 3.0:
            self._stopp()
            self._phase("rangieren" if self.rang else "planen", jetzt)
            return
        cmd = min(0.35, max(self.fahr_min, 130 / (self.vmax * self.fw)) + (0.05 if dauer > 1.2 and weg < 20 else 0))
        self._fahren(r["sinn"] * cmd, r["sinn"] * cmd)

    def _angekommen(self, jetzt):
        self._stopp()
        self.ecken = []
        if (self.ziel or {}).get("heim"):
            self.auftrag = None
            self._drehen_auf(0.0, jetzt, danach="ziel")
            return
        self._phase("ruhe", jetzt)

    def _p_ziel(self, dt, jetzt):
        """Zurück am Startpunkt."""
        st = self.st
        self.beenden(f"{self.schluss} Wieder am Startpunkt.")
        st.spur_loeschen()
        st.fahrtenbuch.clear()

    # ---- Rangieren: in engen Lücken mit kleinen Zügen vor, zurück und drehen in Fahrtrichtung kommen ----

    def _p_rangieren(self, dt, jetzt):
        """Nach jedem Zug neu rechnen, so summieren sich keine Fehler."""
        self._stopp()
        if self.antwort is None:
            if self.auftrag is None and self._steht() and jetzt - self.seit > 0.3:
                self.auftrag = ["rangieren"]
            elif jetzt - self.seit > 12:
                self._ausweichen(jetzt, "zu eng zum Drehen")
            return
        zug, self.antwort = self.antwort, None
        self.rang["n"] += 1
        if zug == "frei":                            # steht jetzt in Fahrtrichtung
            self._naechste_ecke(jetzt, True)
        elif zug is None or self.rang["n"] > 16:
            self._ausweichen(jetzt, "zu eng zum Drehen")
        else:
            art, wert, self.rang["rand"] = zug
            if self.rang["n"] == 1:
                self._protokoll("steht eng, rangiert")
            if art == "drehen":
                self._drehen_auf(self.mess[-1][1][2] + wert if self.mess else self.lage()[2] + wert, jetzt, "rangieren")
            else:
                self._rueckwaerts(-wert, jetzt)

    def _a_rangieren(self):
        """Kürzeste Folge von Zügen suchen (4 cm fahren oder 10 Grad drehen) und den ersten Zug zurückgeben."""
        lage = self.lage()
        a = achse(lage)
        ecken = [e for e in self.ecken if math.hypot(e[0] - a[0], e[1] - a[1]) >= 100]
        if not ecken:
            return "frei"
        z = ecken[0]
        c, s = math.cos(lage[2]), math.sin(lage[2])
        zx, zy = (z[0] - a[0]) * c - (z[1] - a[1]) * s, (z[0] - a[0]) * s + (z[1] - a[1]) * c
        p = self.pts - (0.0, ACHSE_MM)
        p = p[np.hypot(p[:, 0], p[:, 1]) < 850]
        _, i = np.unique(np.round(p / 15).astype(int), axis=0, return_index=True)
        p = p[i]
        vorn, hint = self.front - ACHSE_MM, self.heck + ACHSE_MM
        innen = (np.abs(p[:, 0]) < HALB_MM) & (np.abs(p[:, 1]) < RAD_MM)
        innen |= (np.abs(p[:, 0]) < KAMERA_HALB_MM) & (p[:, 1] < vorn) & (p[:, 1] > -hint)
        p = p[~innen]                                # Messfehler oder das Fahrzeug selbst
        px, py = p[:, 0][None], p[:, 1][None]

        def frei(lagen, rand):
            l = np.asarray(lagen, float)
            co, si = np.cos(l[:, 2])[:, None], np.sin(l[:, 2])[:, None]
            dx, dy = px - l[:, 0][:, None], py - l[:, 1][:, None]
            x, y = np.abs(dx * co - dy * si), dx * si + dy * co
            zu = (x < HALB_MM + rand) & (np.abs(y) < RAD_MM + rand)
            zu |= (x < KAMERA_HALB_MM + rand) & (y < vorn + rand) & (y > -hint - rand)
            return ~zu.any(axis=1)

        zehn, ende = math.radians(10), self.zeit() + 6.0
        for rand in (22, 14, 7):
            if not frei([(0, 0, 0)], rand)[0]:
                continue
            offen, wert, her, zahl = [(0.0, 0, (0.0, 0.0, 0), None, None)], {}, {}, 0
            while offen:
                g, _, (x, y, h), art, davor = heapq.heappop(offen)
                k = (round(x / 25), round(y / 25), h, art)
                if k in her:
                    continue
                her[k] = (davor, art)
                w = h * zehn
                zl = math.hypot(zx - x, zy - y)
                # Am Ziel: beim Wegpunkt, oder in seine Richtung gedreht mit freier Bahn
                if zl < 90 or (abs(rund(math.atan2(zx - x, zy - y) - w)) < math.radians(7)
                               and frei([(x + d * math.sin(w), y + d * math.cos(w), w)
                                         for d in np.arange(50, max(80, min(zl - 40, 400)), 50)], rand).all()):
                    folge = []
                    while k is not None and her[k][1] is not None:
                        folge.append(her[k][1])
                        k = her[k][0]
                    if not folge:
                        return "frei"
                    folge.reverse()
                    n = next((i for i, f in enumerate(folge) if f != folge[0]), len(folge))
                    if abs(folge[0]) == 1:
                        return "drehen", folge[0] * n * zehn, rand
                    return "fahren", folge[0] / 2 * n * 40.0, rand
                zahl += 1
                if zahl > 9000 or (zahl % 200 == 0 and self.zeit() > ende):
                    break
                f = frei([(x, y, w + zehn / 2), (x, y, w + zehn), (x, y, w - zehn / 2), (x, y, w - zehn),
                          (x + 40 * math.sin(w), y + 40 * math.cos(w), w), (x - 40 * math.sin(w), y - 40 * math.cos(w), w)], rand)
                for neu, ok, zug, kosten in (((x, y, (h + 1) % 36), f[0] and f[1], 1, 1.0), ((x, y, (h - 1) % 36), f[2] and f[3], -1, 1.0),
                                             ((x + 40 * math.sin(w), y + 40 * math.cos(w), h), f[4], 2, 1.0),
                                             ((x - 40 * math.sin(w), y - 40 * math.cos(w), h), f[5], -2, 1.2)):
                    if ok and math.hypot(neu[0], neu[1]) < 560:
                        q = (round(neu[0] / 25), round(neu[1] / 25), neu[2], zug)
                        gn = g + kosten + (0 if art == zug or art is None else 5.0)     # jeder Wechsel kostet einen Halt
                        if q not in her and gn < wert.get(q, 1e9):
                            wert[q] = gn
                            heapq.heappush(offen, (gn, zahl * 10 + zug, neu, zug, k))
        return None

    # ---- Schaut es dorthin, wohin es fährt? ----

    def _richtung_pruefen(self, jetzt):
        """Vergleicht beim Geradeausfahren die Fahrtrichtung mit der Blickrichtung. Hat sich der LiDAR verdreht, wird das
        hier bemerkt, bevor der Schutz lange in die falsche Richtung schaut."""
        r, neu = self.richtung, self.mess[-1] if self.mess else None
        if r is None or neu is None or neu is r["ab"]:
            return False
        if not self.sicher:
            r["ab"] = None
            return False
        if r["ab"] is None or neu[0] < r["ab"][0]:
            r["ab"] = neu
            return False
        a, b = achse(r["ab"][1]), achse(neu[1])
        d = math.hypot(b[0] - a[0], b[1] - a[1])
        if d < 80:
            return False
        dreh = neu[1][2] - r["ab"][1][2]
        w = math.atan2(b[0] - a[0], b[1] - a[1]) - r["ab"][1][2] - dreh / 2
        r["ab"] = neu
        if abs(dreh) < 0.2:
            r["s"], r["c"], r["weg"] = r["s"] + d * math.sin(w), r["c"] + d * math.cos(w), r["weg"] + d
        if r["weg"] < 240:
            return False
        abw = math.atan2(r["s"], r["c"])
        for k in ("s", "c", "weg"):
            r[k] *= 0.6
        if abs(abw) < math.radians(11):
            r["alarm"] = None
            return False
        if r.get("alarm") is None or abs(rund(r["alarm"] - abw)) > math.radians(8):
            r.update(alarm=abw, ab=None, s=0.0, c=0.0, weg=0.0)      # erst glauben, wenn es sich gleich nochmals zeigt
            return False
        r["abw"], r["alarm"] = abw, None
        self._stopp()
        self._phase("richten", jetzt, "richtet den LiDAR neu aus")
        return True

    def _p_richten(self, dt, jetzt):
        """Ausrichtung nach der gefahrenen Richtung korrigieren, die Karte bleibt gültig."""
        self._stopp()
        if not self._steht() or jetzt - self.seit < 0.4:
            return
        abw = self.richtung["abw"]
        lage = self.lage()
        self._ausrichten(math.degrees(abw), "während der Fahrt")
        with self.st.lock:
            self.K = ursprung((lage[0], lage[1], lage[2] + abw), self.roh)
            self.mess.clear()
            self.pts_alle = None
            self.v_ist = self.om_ist = 0.0
            self.ueberspringen = 3
        GEMESSEN.update(t=jetzt, eigen=self.eigen)
        self._phase("ruhe", jetzt, "misst nach")

    def _ausrichten(self, verdreht, wann):
        """Einstellung «LiDAR Ausrichtung» um verdreht Grad korrigieren und speichern."""
        k = self.g["konfig"]
        neu = max(-180, min(180, int(round(math.degrees(rund(math.radians(k["lidar_offset"] - verdreht)))))))
        if self.eigen is not None:
            self.eigen = np.roll(self.eigen, int(round((neu - k["lidar_offset"]) / 2.0)))
        try:
            k.setzen({"lidar_offset": neu})
        except (OSError, ValueError) as f:           # gilt trotzdem für diesen Lauf
            k.werte["lidar_offset"] = neu
            self._protokoll(f"Ausrichtung nicht gespeichert: {f}")
        self.hinweis = f"LiDAR war {abs(verdreht):.0f}° verdreht, automatisch korrigiert."
        self._protokoll(f"LiDAR um {verdreht:+.0f} Grad verdreht ({wann} gemessen), Ausrichtung neu {neu} Grad")

    # ---- Lage verloren ----

    def _p_orten(self, dt, jetzt):
        self._stopp()
        self["text"] = "orientiert sich neu"
        if jetzt - self.seit < 0.5:
            return
        if self.antwort is None:
            if self.auftrag is None:
                self.auftrag = ["orten"]
            if jetzt - self.seit > 12:
                self.beenden("Erkundung abgebrochen: Das Fahrzeug erkennt nicht mehr, wo es steht. Die bisherige Karte bleibt gespeichert.")
            return
        ok, self.antwort = self.antwort, None
        if ok:
            self.fehl = 0
            self._protokoll("Lage wieder gefunden")
            self._phase("planen", jetzt, "sucht unbekannte Stellen")

    def _a_orten(self):
        """Alle Richtungen und 70 cm im Umkreis durchsuchen. Nur eine eindeutige Lage zählt."""
        if self.fehl == 0 and self.guete[0] >= 0.5:
            return True
        roh, weg, dreh = self._roh_bei(self.pts_zeit)
        schaetzung = plus(self.K, roh)
        gute = []
        for _, lage in self.karte.suche(self.pts, schaetzung, np.radians(np.arange(-180, 180, 4)), np.arange(-700, 701, 100)):
            q = self.karte.einpassen(self.pts, lage, (250, 180, 120, 90, 80))
            if q and q[1] >= 0.55 and q[2] < 38:
                gute.append(q)
        gute.sort(key=lambda q: -q[1])
        if not gute or (len(gute) > 1 and gute[1][1] > gute[0][1] - 0.06
                        and (math.hypot(gute[0][0][0] - gute[1][0][0], gute[0][0][1] - gute[1][0][1]) > 200
                             or abs(rund(gute[0][0][2] - gute[1][0][2])) > 0.3)):
            return False
        self._uebernehmen(gute[0], roh, weg, dreh, self.pts_zeit)
        self.mess.clear()
        return True

    # ---- 5. Schluss ----

    def _heim(self, grund, jetzt):
        """Erkundung fertig. Zurück zum Startpunkt, wenn eingestellt."""
        n = len(self.st.gesamtkarte.standorte)
        self.schluss = f"Erkundung fertig: {grund}, {n} Standort{'e' if n != 1 else ''} in der Gesamtkarte."
        if self.hinweis:
            self.schluss += " " + self.hinweis
        self._protokoll(f"fertig, {grund}. Tempo {self.fw * self.vmax / 1000:.2f} m/s, Drehfaktor {self.fd:.2f}, Kontakte {self.kontakte}")
        c = achse(self.lage())
        if not self.g["konfig"]["erkunden_zurueck"] or math.hypot(c[0], c[1] - ACHSE_MM) < 120:
            self.beenden(self.schluss)
            return
        self["modus"] = "heimweg"
        self.heim_start = jetzt
        self.fehlplaene = self.blockaden = 0
        self.ausweich_ort = None
        self["text"] = "fertig, fährt zum Startpunkt zurück"
        self.st.meldung = self.schluss + " Fährt zum Startpunkt zurück."
        self._phase("planen", jetzt)

    def beenden(self, text, client=""):
        st = self.st
        self.an = False
        st.ek = None
        st._alles_neutral()
        self._messung_verwerfen()
        st.meldung = text
        st.protokoll.schreiben(text, st, client)
        if self.diag:
            try:
                self.diag.close()
            except OSError:
                pass
            self.diag = None

    # ---- Aufzeichnung zum Nachschauen, falls etwas schiefgeht ----

    def _diag_oeffnen(self):
        try:
            name = "erkundung_" + self.g["datetime"].now().strftime("%Y%m%d_%H%M%S") + ".csv"
            self.diag = open(self.g["ablage_ordner"]() / name, "w", newline="", encoding="utf-8")
            self.diag_schreiber = csv.writer(self.diag, delimiter=";")
            self.diag_schreiber.writerow(["t_s", "Phase", "x_mm", "y_mm", "Winkel_Grad", "frei_vorne_mm", "frei_hinten_mm", "v_mm_s",
                                          "Drehrate_Grad_s", "Regler_links", "Regler_rechts", "Treffer", "Rest_mm", "Punkte"])
        except OSError:
            self.diag = None

    def _diagnose(self, jetzt):
        if not self.diag or jetzt < self.diag_naechste:
            return
        self.diag_naechste = jetzt + 0.2
        x, y, a = self.lage()
        try:
            self.diag_schreiber.writerow([round(jetzt - self["start"], 1), self["phase"], round(x), round(y), round(math.degrees(rund(a))),
                                          round(self.frei_vor), round(self.frei_hinten), round(self.v_ist), round(math.degrees(self.om_ist)),
                                          round(self.st.links.ist, 2), round(self.st.rechts.ist, 2), round(self.guete[0], 2),
                                          round(self.guete[1]), len(self.pts)])
        except (OSError, ValueError):
            self.diag = None


# =====================================================================
# Anschluss an fahrzeug.py
# =====================================================================

def masse(g):
    """(Front, Heck) in mm ab LiDAR-Mitte. 0 in den Einstellungen heisst: nicht gemessen, Schätzung verwenden."""
    k = g["konfig"].werte
    return float(k.get("lidar_front_mm") or FRONT_MM), float(k.get("lidar_heck_mm") or HECK_MM)


def anschliessen(g):
    """Hängt die Erkundung in das laufende Programm ein. g: globals() von fahrzeug.py, vor dem Erzeugen der Steuerung."""
    schema, konfig, Steuerung, Lidar = g["KONFIG_SCHEMA"], g["konfig"], g["Steuerung"], g["Lidar"]
    selbst = "lidar_front_mm" in schema              # fahrzeug.py zieht eine gemessene Front schon selbst ab
    neu = {}
    if not selbst:
        neu["lidar_front_mm"] = (0, 0, 500, 5, "Abstand LiDAR-Mitte bis Front (0 = Schätzung 23 cm)", "mm", "Kollisionsschutz")
        neu["lidar_heck_mm"] = (0, 0, 500, 5, "Abstand LiDAR-Mitte bis Heck (0 = Schätzung 15 cm)", "mm", "Kollisionsschutz")
    neu["erkunden_max"] = (25, 2, 40, 1, "Erkundung höchstens", "Standorte", "Fahren")
    schema.pop("erkunden_standorte", None)
    konfig.werte.pop("erkunden_standorte", None)
    for name, e in neu.items():
        schema[name] = e
        konfig.werte.setdefault(name, e[0])

    # Abstand vorne ab der Kameraspitze statt ab der LiDAR-Mitte: Sonst greift der Kollisionsschutz bei
    # 15 cm nie, weil die Kamera schon 21 cm vorsteht
    def vorne_lesen(self):
        return self.__dict__.get("_vorne_mm")

    def vorne_setzen(self, wert):
        if wert is not None:
            front = konfig.werte.get("lidar_front_mm") or 0
            wert = max(0, wert - ((0 if front else FRONT_MM) if selbst else (front or FRONT_MM)))
        self.__dict__["_vorne_mm"] = wert
    Lidar.vorne_mm = property(vorne_lesen, vorne_setzen)

    def erkunden_aktion(self, aktion, client):
        """Knopf «Raum selbst erfassen»: start oder stopp. Nur das Steuergerät, nur mit Freigabe."""
        with self.lock:
            if aktion == "stopp":
                if self.ek and client == self.aktiver_client:
                    self._erkunden_beenden("Erkundung gestoppt.", client)
                return
            if aktion != "start":
                raise ValueError("Unbekannte Aktion")
            if not self.freigegeben or client != self.aktiver_client:
                self.meldung = "Erkundung nur mit Freigabe vom Steuergerät."
                return
            auto = getattr(self, "automation", None)
            if self.ek or self.rueckkehr or self.testfahrt_bis or (auto and auto.lauf):
                return
            if np is None:
                self.meldung = "Erkundung nicht möglich: Paket python3-numpy fehlt."
                return
            if not self.lidar.daten_frisch:
                self.meldung = "Erkundung nicht möglich: Ohne LiDAR sieht das Fahrzeug nichts."
                return
            if self.lidar.mittel is not None or self.gesamtkarte.laeuft:
                self.meldung = "Zuerst die laufende Kartenmessung oder den Abgleich abwarten."
                return
            self._alles_neutral()
            self.gesamtkarte.neu()
            self.fahrtenbuch.clear()
            self.fahrtenbuch_voll = False
            self._letzter_eintrag = None
            self.spur_loeschen()                     # Startpunkt und Ausgangsort der Gesamtkarte sind hier
            if auto:
                auto.karte_ursprung = (0.0, 0.0, 0.0)
            self.ek = Erkunder(self, g, client)
            self.meldung = "Erkundung läuft. Stoppen: Knopf nochmals drücken, Joystick bewegen oder Not-Stopp."
            self.protokoll.schreiben(f"Erkundung gestartet, höchstens {self.ek['max']} Standorte", self, client)

    def _erkunden_beenden(self, text, client=""):
        if not self.ek:
            return
        if text.startswith("Signalverlust"):         # kurzer Unterbruch: stehen bleiben und warten statt abbrechen
            return
        auto = getattr(self, "automation", None)
        if auto:
            auto.lage_uebernehmen(tuple(self.spur_pose))
        self.ek.beenden(text, client)

    def _erkunden_stand(self):
        ek = self.ek
        if not ek:
            return None
        return {"text": ek["text"], "nr": ek["nr"], "max": ek["max"], "eingefuegt": ek["eingefuegt"],
                "dauer_s": int(g["time"].monotonic() - ek["start"]), "modus": ek["modus"]}

    def _erkunden_takt(self, dt, jetzt):
        self.ek.takt(dt, jetzt)

    def _erkunden_pose(self):
        return tuple(self.spur_pose)

    for f in (erkunden_aktion, _erkunden_beenden, _erkunden_stand, _erkunden_takt, _erkunden_pose):
        setattr(Steuerung, f.__name__, f)
