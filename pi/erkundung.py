# -*- coding: utf-8 -*-
"""Raum selbst erfassen, Version 3 (29.12.2026, IDPA Gruppe 1, mit KI-Unterstützung).

Liegt neben fahrzeug.py und wird beim Start mit anschliessen(globals()) eingehängt.

Ablauf:
1. Einmessen: 20 cm vor und zurück fahren. Daraus folgt, wohin das Fahrzeug wirklich fährt (Ausrichtung des
   LiDAR) und wie stark es zur Seite zieht (Geradeaus-Korrektur). War das vor weniger als zwei Stunden, entfällt es.
2. Startplatz im Stillstand messen.
3. Planen: Ein Raster merkt sich, was frei, belegt oder noch unbekannt ist. Aus allen offenen Stellen macht es
   den kürzesten Rundweg zurück zum Start und fährt die erste an. Schmale Stellen mit grossem Umweg lässt es weg.
4. Fahren und messen: Jede LiDAR-Umdrehung (10 pro Sekunde) wird mit der Karte verglichen. Daraus kommen Lage,
   Tempo und Richtung, danach regelt es das Gas links und rechts. Die Karte wächst während der Fahrt. Noch bevor es
   ankommt, plant es das nächste Stück. Es hält nur an, wenn es wenden oder um eine enge Ecke muss.
5. Fertig, wenn keine lohnende offene Stelle mehr da ist. Danach zurück zum Startpunkt.
6. Eine Gesamtkarte pro Fahrt speichern: raumkarte_<Datum_Uhrzeit>.png, .svg, .dxf und .csv.

Glasscheiben sieht der LiDAR nicht: Der Bediener zeigt sie in der App, oder es merkt sie sich beim zweiten Anhalten (glas.py).

Reisst die Verbindung zur App ab, macht es weiter, kehrt am Schluss selbst zurück und bleibt dort stehen. Nach einem
Abbruch geht es auf Wunsch dort weiter, wo es aufgehört hat, solange niemand das Fahrzeug weggetragen hat.

Lagen sind (x mm, y mm, Winkel rad im Uhrzeigersinn ab +y) der LiDAR-Mitte, Punkte (x rechts, y vorne).
"""
import copy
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
V_VOLL_MM_S = 1800              # «Tempo der Erkundung» 25 % heisst 450 mm/s, egal wie stark die Motoren sind
GAS_MAX = 0.7                   # mehr bekommen die Regler beim selbständigen Fahren nie
# So antwortet das Fahrzeug auf das Gas (0 bis 1), berechnet aus den vier Fahrten im Keller vom 29.12.2026 (glatter Beton). Wie es
# auf dem jeweiligen Boden wirklich ist, lernt es unterwegs (Klasse Motor, gier)
GAS_TOT = 0.078                 # darunter steht es
STEIL_MM_S = 3300.0             # Tempo je Gas darüber
TRAEGE_S = 0.27                 # so träge folgt das Tempo dem Gas
WIRK_S = 0.06                   # so spät wirkt ein Fahrbefehl
DREH_TOT = 0.13                 # auf der Stelle: darunter dreht es nicht
DREH_STEIL = math.radians(500)  # Drehrate je Gas darüber
LENK = math.radians(87)         # Drehrate beim Rollen je Unterschied links minus rechts
MELDE_S = 0.24                  # so alt ist das Tempo aus dem LiDAR: halbe Umdrehung, Mittelwert, Rechnen
AN_MM_S2 = 450.0                # so sanft fährt es an und bremst
AB_MM_S2 = 700.0
DREH_SCHNELL = math.radians(75) # so schnell dreht es auf der Stelle, gegen Schluss langsamer
DREH_LANGSAM = math.radians(38)
LENK_K = 1.5                    # Richtungsfehler (rad) -> Drehrate (rad/s)
LENK_MAX = 0.35                 # grösster Unterschied der beiden Seiten beim Fahren (Gas)
HALT_MM = 110                   # so viel Platz bleibt vor der Kameraspitze (Schuhe stehen weiter vor als Beine)
TOLERANZ_MM = 60                # Zwischenpunkt erreicht
DREH_TOLERANZ = math.radians(9)
DREH_ROLLEND = math.radians(20) # so ungefähr genügt eine Drehung, wenn Platz ist: Den Rest lenkt es beim Losfahren aus
DREH_NEU = math.radians(28)     # weicht die Richtung beim Fahren stärker ab: anhalten und drehen
DREH_NEU_FREI = math.radians(50)  # ausser rundum ist Platz, dann lenkt es im Fahren ein
DREH_FLUESSIG = math.radians(24)  # kleinere Knicke im Weg fährt es ohne Halt
DREH_BOGEN = math.radians(62)   # bei viel Platz fährt es bis hier einen Bogen
BOGEN_FREI_MM = 330             # so viel Platz muss dafür rund um die Ecke sein
RUECK_AB = math.radians(100)    # liegt der Weg weiter hinten, könnte es rückwärts fahren statt zu wenden
RUECK_WINKEL = math.radians(40) # und zwar, wenn das Heck ungefähr dorthin zeigt
RUECK_MM = 1200                 # so kurze Rückwege fährt es rückwärts, längere nur, wenn zum Wenden der Platz fehlt
RUECK_MM_S = 300.0
WEG_FREI_MM = 160               # so nah neben dem geplanten Weg darf der LiDAR nichts sehen, sonst plant es neu (enge Wege: näher)
DREH_PAUSE_S = 0.24             # nach dem Drehen stillstehen, bis eine saubere Umdrehung da ist
KONTAKT_S = 1.0                 # so lange ohne Bewegung trotz mehr Gas als sonst: Das Fahrzeug steht an

# ---------- Karte ----------
ZELLE = 50                      # mm
N = 2000                        # Raster 100 x 100 m
MITTE = N // 2
SICHT_MM = 5000                 # so weit gilt ein Strahl als «frei gesehen»: Bis hier misst der LiDAR die Wände genau
BELEGT = 5                      # ab diesem Wert gilt eine Zelle als belegt (zwei Treffer mehr als Durchsicht)
LUECKE_MM = 350                 # schmalere unbekannte Stellen zählen nicht, da kommt das Fahrzeug nicht hindurch
OFFEN_MM = 1200                 # breitere Stellen (Gang, Tür, Zimmer) werden immer erkundet, schmalere nur ohne grossen Umweg
UMWEG = 12                      # so viele mm Umweg ist 1 mm Breite einer schmalen Stelle wert
UMWEG_FREI_MM = 6000            # so viel Umweg ist jede Stelle wert, das sind etwa 13 s
HALT_KOSTET_MM = 1500           # Anhalten und Wenden dauert etwa so lange wie diese Strecke
MESSEN_N = 10                   # Umdrehungen am Startplatz (1 s)
FLUG_ALLE_S = 1.2               # so oft plant es während der Fahrt neu
FLUG_REST_MM = 2600             # aber erst, wenn der geplante Weg nur noch so lang ist oder die Stelle schon gesehen ist
FLUG_DREH = math.radians(35)    # bis zu diesem Knick geht es ohne Halt auf den neuen Weg
FLUG_RECHNEN_S = 0.4            # Simulation: so lange rechnet der Pi daran
STANDORT_MM = 2500              # so oft kommt während der Fahrt ein Standort in die Gesamtkarte
NAH_MM = 3000                   # nähere Wände kommen schon während der Fahrt in die Gesamtkarte, fernere erst am Schluss
FERN_MM = 7500                  # weiter weg misst der LiDAR zu ungenau für die Karte
QUER_MM = 4000                  # flach und von weit weg getroffene Wände taugen nicht zum Weiterbauen der Karte
HART = (225, 165, 140)            # Abstand Achsmitte bis Hindernis: zuerst bequem, dann eng, zuletzt nur knapp breiter als das Fahrzeug
WEICH_MM = 340                  # näher am Hindernis ist erlaubt, aber teurer
MAX_S = 1200                    # nach 20 min ist Schluss
HEIM_MAX_S = 300
PAUSE_MAX_S = 10.0              # so lange wartet es auf den LiDAR
FAHRPHASEN = ("planen", "warten", "drehpause", "drehen", "fahren", "blockiert", "zurueck", "rangieren")
LAGE_GILT_S = 12 * 3600         # so lange gilt ein Einmessen, wenn es zu eng dafür ist
EINMESSEN_S = 2 * 3600          # so lange entfällt es ganz
WEITER_S = 30 * 60              # so lange nach einem Abbruch kann es weitermachen
GLAS_FERN_MM = 800              # Was der LiDAR aus dieser Distanz noch sieht, ist kein Glas (einzelne Strahlen genau senkrecht schon)
GLAS_WARTEN_S = 60.0            # so lange wartet es, bis der Bediener sagt, wo die Scheibe ist

GEMESSEN = {}                   # letztes Einmessen: {"t": Zeit, "eigen": eigene Punkte}
GELERNT = {}                    # so fährt es auf diesem Boden: Motoren, Lenken, Gas zum Losfahren
VERSATZ = {}                    # Geradeaus-Korrektur während einer Erkundung, {1: vorwärts, -1: rückwärts}. Leer: Einstellung gilt
LETZTE = {}                     # letzte fertige Gesamtkarte: {"version", "zusatz": (Weg, Boden, Name)}
LEER_MAX_S = 10.0
FESTGEFAHREN = "Das Fahrzeug steckt fest und bewegt sich nicht mehr. Bitte frei hinstellen."
OFFEN = {}                      # abgebrochene Erkundung, die weitergehen kann: {"ek", "t"}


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
    """Richtung senkrecht zur Wand in jedem Punkt, (0, 0) bei Einzelpunkten. p nach Winkel sortiert. Gerechnet wird mit einer Geraden
    durch die Nachbarn, bis das Stück Wand 13 cm lang ist: Aus zwei Punkten, die nur Millimeter auseinanderliegen, käme beim
    Rauschen des LiDAR eine zufällige Richtung heraus, und im Gang verrutscht dann die Lage der Länge nach."""
    n = len(p)
    aus = np.zeros((n, 2))
    if n < 3:
        return aus
    q = np.asarray(p, float)
    sprung = np.hypot(*(q - np.roll(q, 1, axis=0)).T) > 90 + 0.05 * np.hypot(q[:, 0], q[:, 1])
    x, y = np.tile(q[:, 0], 3), np.tile(q[:, 1], 3)
    summe = lambda k: np.concatenate(([0.0], np.cumsum(k)))
    X, Y, XX, YY, XY, S = (summe(k) for k in (x, y, x * x, y * y, x * y, np.tile(sprung, 3)))
    i, offen = np.arange(n) + n, np.ones(n, bool)
    for k in (1, 2, 3, 5, 8, 12, 18, 27):
        if 2 * k + 1 > n or not offen.any():
            break
        ab, bis, m = i - k, i + k + 1, 2.0 * k + 1
        mx, my = (X[bis] - X[ab]) / m, (Y[bis] - Y[ab]) / m
        xx, yy, xy = (XX[bis] - XX[ab]) / m - mx * mx, (YY[bis] - YY[ab]) / m - my * my, (XY[bis] - XY[ab]) / m - mx * my
        w = np.hypot((xx - yy) / 2, xy)
        lang, quer = (xx + yy) / 2 + w, (xx + yy) / 2 - w                    # Streuung längs und quer im Quadrat
        offen &= (S[bis] - S[ab + 1] == 0) & (quer < 14.0 ** 2)              # kein Sprung dazwischen, keine Ecke
        neu = offen & (lang > 14.0 ** 2)
        a = 0.5 * np.arctan2(2 * xy, xx - yy)
        aus[neu] = np.column_stack((-np.sin(a), np.cos(a)))[neu]
        offen &= lang < 38.0 ** 2
    return aus


FEIN = 25                       # mm, Zellen der Nachschlagetabelle
M = 4000                        # 100 x 100 m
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
        self.r = np.zeros(0, np.float32)             # aus dieser Distanz gemessen
        self.index = np.zeros(M * M, np.int32)       # Nummer des nächsten Punkts plus 1, 0: keiner bis 30 cm
        self.naehe = np.zeros(M * M, np.uint16)      # 1000 minus Abstand zu diesem Punkt
        self.feld = np.zeros(M * M, np.uint8)        # 100 auf einem Kartenpunkt, 0 ab 30 cm daneben

    @staticmethod
    def _zellen(x, y):
        """Tabellenplatz, -1 ausserhalb."""
        i, j = np.floor(x / FEIN).astype(np.int32) + M // 2, np.floor(y / FEIN).astype(np.int32) + M // 2
        return np.where((i >= 0) & (j >= 0) & (i < M) & (j < M), i * M + j, -1)

    def naechste(self, x, y):
        """Nächster Kartenpunkt: (Nummer, Quadrat des Abstands), Nummer -1 und 1e9, wenn bis 30 cm keiner da ist."""
        z = self._zellen(x, y)
        k = np.where(z >= 0, self.index[z] - 1, -1)
        d2 = np.where(k >= 0, (x - self.p[k, 0]) ** 2 + (y - self.p[k, 1]) ** 2, 1e9)
        return k, d2

    def dazu(self, lage, p, n, alles=False):
        r = np.maximum(np.hypot(p[:, 0], p[:, 1]), 1.0) if len(p) else np.zeros(0)
        if not alles and len(p):
            # Ein kleiner Winkelfehler verschiebt eine ferne Wand, die der Strahl flach trifft, um Zentimeter: warten, bis es näher ist
            einzeln = (n[:, 0] == 0) & (n[:, 1] == 0)
            quer = np.where(einzeln, 2 * r, np.abs(n[:, 0] * p[:, 1] - n[:, 1] * p[:, 0]))
            p, n, r = p[quer < QUER_MM], n[quer < QUER_MM], r[quer < QUER_MM]
        if not len(p):
            return
        w = in_karte(lage, p).astype(np.float32)
        c, s = math.cos(lage[2]), math.sin(lage[2])
        m = np.column_stack((n[:, 0] * c + n[:, 1] * s, -n[:, 0] * s + n[:, 1] * c)).astype(np.float32)
        if len(self.p):                              # aus der Nähe misst der LiDAR besser: alte Punkte verbessern
            k, d2 = self.naechste(w[:, 0], w[:, 1])
            mit = (m != 0).any(axis=1)
            ohne = ~(self.n != 0).any(axis=1)
            besser = (k >= 0) & (d2 <= 45 * 45) & mit & (ohne[k] | (self.r[k] > 1.5 * r))
            i = k[besser]
            self.n[i], self.r[i] = m[besser], r[besser]
            nah = besser & (d2 < 30 * 30)
            self.p[k[nah]] = w[nah]
        _, i = np.unique(np.round(w / 45).astype(np.int32), axis=0, return_index=True)
        w, m, r = w[i], m[i], r[i]
        z = self._zellen(w[:, 0], w[:, 1])
        neu = z >= 0
        if len(self.p):
            neu &= self.naechste(w[:, 0], w[:, 1])[1] > 45 * 45
        w, m, z, r = w[neu], m[neu], z[neu], r[neu]
        if not len(w):
            return
        nummer = np.arange(len(self.p), len(self.p) + len(w), dtype=np.int32)
        self.p, self.n, self.r = np.vstack((self.p, w)), np.vstack((self.n, m)), np.append(self.r, r).astype(np.float32)
        dx, dy, d = _umkreis()
        i, j = (z // M)[None, :] + dx[:, None], (z % M)[None, :] + dy[:, None]
        ok = ((i >= 0) & (j >= 0) & (i < M) & (j < M)).ravel()
        platz = (i * M + j).ravel()[ok]
        weit = np.repeat(d, len(w))[ok]
        nr = np.tile(nummer, len(d))[ok]
        besser = self.naehe[platz] < 1000 - weit
        platz, weit, nr = platz[besser], weit[besser], nr[besser]
        self.naehe[platz] = 1000 - weit              # bei doppelten Plätzen gilt der letzte, also nächste
        self.index[platz] = nr + 1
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
            # Im Gang treffen fast alle Punkte die langen Wände, sie sagen nichts über die Lage der Länge nach. Die wenigen Punkte
            # auf Stirnwand, Pfeilern und Nischen zählen darum mehr
            f = np.minimum((np.arctan2(ny, nx) % math.pi) * (12 / math.pi), 11.99).astype(int)
            f[einzel] = 12
            n = np.bincount(f, minlength=13)
            schwer = np.sqrt(n[:12].max() / np.maximum(n, 1.0)) if n[:12].any() else np.ones(13)
            schwer[12] = 1.0
            g = g * np.clip(schwer, 1.0, 5.0)[f]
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
    dx, dy = scheibe(r)
    i, j = np.nonzero(maske)
    if len(i) * len(dx) < maske.size:                # wenige Zellen: jede einzeln
        aus = np.zeros_like(maske)
        x, y = (i[:, None] + dx).ravel(), (j[:, None] + dy).ravel()
        ok = (x >= 0) & (y >= 0) & (x < maske.shape[0]) & (y < maske.shape[1])
        aus[x[ok], y[ok]] = True
        return aus
    # Viele Zellen: zuerst in der Zeile ausweiten, dann die Zeilen übereinanderlegen
    aus, zeile, h = np.zeros_like(maske), maske.copy(), 0
    n = maske.shape[0]
    for breite, d in sorted((int(dy[dx == d].max()), int(d)) for d in np.unique(dx)):
        while h < breite:
            h += 1
            zeile[:, h:] |= maske[:, :-h]
            zeile[:, :-h] |= maske[:, h:]
        aus[max(0, d):n + min(0, d)] |= zeile[max(0, -d):n + min(0, -d)]
    return aus


class Raster:
    def __init__(self):
        self.w = np.zeros((N, N), np.int8)          # negativ: frei gesehen, ab BELEGT: belegt
        self.sperr = np.zeros((N, N), bool)         # hier stand das Fahrzeug an, der LiDAR sieht nichts
        self.gesperrt = False
        self.glas = None                            # gemerkte Glasscheiben, siehe glas.py
        self.war_frei = np.zeros((N, N), bool)      # hier sah der LiDAR schon einmal sicher hindurch
        self.box = (MITTE, MITTE, MITTE, MITTE)     # benutzter Ausschnitt, spart Rechenzeit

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
        k = self.box
        self.box = (min(k[0], ia), max(k[1], ib), min(k[2], ja), max(k[3], jb))
        x = (np.arange(ia, ib) - MITTE + 0.5) * ZELLE - lage[0]
        y = (np.arange(ja, jb) - MITTE + 0.5) * ZELLE - lage[1]
        gx, gy = np.meshgrid(x, y, indexing="ij")
        weit = np.hypot(gx, gy)
        fach = (np.degrees(np.arctan2(gx, gy)) - math.degrees(lage[2])) % 360
        frei = weit < np.minimum(r[fach.astype(int) % 360], SICHT_MM) - 70
        teil = self.w[ia:ib, ja:jb].astype(np.int16) - mal * frei
        self.war_frei[ia:ib, ja:jb] |= teil <= -6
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

    def kontakt(self, lage, front, sinn=1):
        """Vor der Kameraspitze (sinn -1: hinter dem Heck) steht etwas, das der LiDAR nicht sieht. front: bis dorthin in mm."""
        x, y = np.meshgrid(np.arange(-HALB_MM, HALB_MM + 1, 25), sinn * np.arange(front - 10, front + 90, 25))
        q = in_karte(lage, np.column_stack((x.ravel(), y.ravel())).astype(float))
        c = np.floor(q / ZELLE).astype(int) + MITTE
        c = c[((c >= 0) & (c < N)).all(axis=1)]
        c = c[~self.sperr[c[:, 0], c[:, 1]]]
        self.letzte = c
        self.sperr[c[:, 0], c[:, 1]] = self.gesperrt = True

    def kontakt_zurueck(self):
        """Der letzte Kontakt war keiner."""
        self.sperr[self.letzte[:, 0], self.letzte[:, 1]] = False

    def dreh_kontakt(self, lage, front, sinn):
        """Beim Drehen angestanden: Kamera oder vorderes Rad auf der Seite, in die es drehen wollte."""
        q = in_karte(lage, np.array([(sinn * (KAMERA_HALB_MM + 35.0), front - 25.0), (sinn * (HALB_MM + 35.0), ACHSE_MM + 105.0)]))
        for x, y in q:
            i, j = self.zelle(x, y)
            if 0 <= i < N and 0 <= j < N:
                self.sperr[i, j] = self.gesperrt = True

    def sperrlinie(self, a, b, mehr):
        """Sperrt die Linie von a nach b und mehr mm darüber hinaus."""
        l = math.hypot(b[0] - a[0], b[1] - a[1])
        ux, uy = (b[0] - a[0]) / l, (b[1] - a[1]) / l
        t = np.arange(-mehr, l + mehr, 20.0)
        c = np.floor(np.column_stack((a[0] + ux * t, a[1] + uy * t)) / ZELLE).astype(int) + MITTE
        c = c[((c >= 0) & (c < N)).all(axis=1)]
        self.sperr[c[:, 0], c[:, 1]] = True

    def scheiben(self, punkte):
        """Diese Punkte sind Glas: Hier kommt es nicht durch, auch wenn der LiDAR hindurchsieht."""
        c = np.floor(punkte / ZELLE).astype(int) + MITTE
        c = c[((c >= 0) & (c < N)).all(axis=1)]
        neu = np.zeros((N, N), bool)
        neu[c[:, 0], c[:, 1]] = True
        self.glas = neu if len(c) else None

    def zu(self, bereich):
        """Belegte Zellen in diesem Ausschnitt (zwei slices)."""
        zu = (self.w[bereich] >= BELEGT) | self.sperr[bereich]
        return zu if self.glas is None else zu | self.glas[bereich]

    def sperrpunkte(self, lage, weit=700):
        """Gesperrte Zellen in der Nähe als Punkte im Fahrzeug, damit Drehen und Fahren sie beachten."""
        if not self.gesperrt:
            return np.zeros((0, 2))
        i0, j0 = self.zelle(lage[0], lage[1])
        n = int(weit / ZELLE) + 1
        ia, ja = max(0, i0 - n), max(0, j0 - n)
        i, j = np.nonzero(self.sperr[ia:i0 + n + 1, ja:j0 + n + 1])
        if not len(i):
            return np.zeros((0, 2))
        x, y = (i + ia - MITTE + 0.5) * ZELLE - lage[0], (j + ja - MITTE + 0.5) * ZELLE - lage[1]
        nah = np.hypot(x, y) < weit
        c, s = math.cos(lage[2]), math.sin(lage[2])
        return np.column_stack((x[nah] * c - y[nah] * s, x[nah] * s + y[nah] * c))

    def vorgeben(self, weg, karte):
        """Rückweg: Dort, wo das Fahrzeug schon gefahren ist, ist es frei. karte: Wände, die es dabei sah."""
        a = np.floor(np.asarray(weg, float) / ZELLE).astype(int) + MITTE
        a = np.unique(a[((a > 8) & (a < N - 8)).all(axis=1)], axis=0)
        spur = np.zeros_like(self.sperr)
        spur[a[:, 0], a[:, 1]] = True
        i0, j0 = np.maximum(a.min(axis=0) - 8, 0)
        i1, j1 = np.minimum(a.max(axis=0) + 9, N)
        self.box = (int(i0), int(i1), int(j0), int(j1))
        teil = (slice(i0, i1), slice(j0, j1))
        self.w[teil][ausweiten(spur[teil], 300)] = -4
        c = np.floor(np.asarray(karte, float) / ZELLE).astype(int) + MITTE
        c = c[(c[:, 0] >= i0) & (c[:, 0] < i1) & (c[:, 1] >= j0) & (c[:, 1] < j1)]
        wand = np.zeros_like(spur[teil])
        wand[c[:, 0] - i0, c[:, 1] - j0] = True
        wand &= ~ausweiten(spur[teil], 170)          # so nah am Weg stand höchstens jemand, der inzwischen weg ist
        self.w[teil][wand] = BELEGT + 1

    def flaeche_m2(self):
        a, b, c, d = self.box
        return float((self.w[a:b, c:d] <= -1).sum()) * (ZELLE / 1000.0) ** 2


def breite(g):
    """Ausdehnung einer Lücke in mm. Bei gebogenen Lücken zählt ihre Länge."""
    return max(math.hypot(*(g.max(axis=0) - g.min(axis=0))) + ZELLE, 0.8 * ZELLE * len(g)) if len(g) else 0.0


def verbunden(frei, start):
    """Freie Zellen, die von start aus [(i, j)] durch mindestens 15 cm breite Öffnungen zusammenhängen. Einzelne freie Flecken
    hinter einer Wand (Messfehler, Glas) gehören nicht dazu."""
    weit = frei & ~ausweiten(~frei, 75)
    i, j = np.nonzero(weit)
    if not len(i):
        return frei
    ni, nj = frei.shape
    feld = np.zeros((ni + 2, nj + 2), np.uint8)
    feld[1:-1, 1:-1] = weit
    b, w, liste = bytearray(feld.tobytes()), nj + 2, []
    for x, y in start:                               # die nächste genügend freie Zelle bei jedem Startpunkt
        k = int(((i - x) ** 2 + (j - y) ** 2).argmin())
        q = (int(i[k]) + 1) * w + int(j[k]) + 1
        if b[q] == 1:
            b[q] = 2
            liste.append(q)
    for q in liste:                                  # die Liste wächst, während sie abgearbeitet wird
        for r in (q - 1, q + 1, q - w, q + w):
            if b[r] == 1:
                b[r] = 2
                liste.append(r)
    fest = np.frombuffer(b, np.uint8).reshape(feld.shape)[1:-1, 1:-1] == 2
    return ausweiten(fest, 75) & frei


class Wege:
    """Alle Wege ab dem Standort durch freie Zellen, um die Hindernisse herum."""

    def __init__(self, raster, start, sicht, hart, blick, bekannt=None):
        """start, blick: Hier steht das Fahrzeug, dorthin schaut es (rad). bekannt: Punkte eines Wegs, den es schon gefahren ist.
        Daneben kostet es das Vierfache."""
        i0, i1, j0, j1 = raster.box
        i0, i1, j0, j1 = max(0, i0 - 12), min(N, i1 + 12), max(0, j0 - 12), min(N, j1 + 12)
        self.oi, self.oj = i0 - MITTE, j0 - MITTE    # Ausschnitt: Zelle 0, 0 liegt hier
        w = raster.w[i0:i1, j0:j1]
        belegt = raster.zu((slice(i0, i1), slice(j0, j1)))
        self.ni, self.nj = w.shape
        if len(sicht):                               # was der LiDAR gerade sieht, auch wenn es neu ist
            a, b = self.zellen(sicht[:, 0], sicht[:, 1])
            ok = (a >= 0) & (b >= 0) & (a < self.ni) & (b < self.nj)
            belegt[a[ok], b[ok]] = True
        frei = (w <= -1) & ~belegt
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
        ax1, bx1 = min(self.ni, a1 + rand), min(self.nj, b1 + rand)
        ausschnitt[ax0 - (a0 - rand):ax1 - (a0 - rand), bx0 - (b0 - rand):bx1 - (b0 - rand)] = belegt[ax0:ax1, bx0:bx1]
        innen = (slice(rand, rand + self.n), slice(rand, rand + self.m))
        k = np.where(self.frei[a0:a1, b0:b1], 1.0, np.inf)
        k[ausweiten(ausschnitt, WEICH_MM)[innen] & np.isfinite(k)] = 2.0
        k[ausweiten(ausschnitt, (WEICH_MM + hart) / 2)[innen] & np.isfinite(k)] = 4.0
        if bekannt is not None and len(bekannt):
            spur = np.zeros((self.n, self.m), bool)
            a, b = self.zellen(bekannt[:, 0], bekannt[:, 1])
            a, b = a - a0, b - b0
            ok = (a >= 0) & (b >= 0) & (a < self.n) & (b < self.m)
            spur[a[ok], b[ok]] = True
            k[~ausweiten(spur, 250)] *= 4.0
        k[ausweiten(ausschnitt, hart)[innen]] = np.inf
        self.k = k
        s = self._zelle(start)
        self.start, self.anfang = start, None
        if s is None or not np.isfinite(k[s]):       # steht schon nah an etwas: nächste gute Zelle
            quellen = self._hinaus(start, blick)
            s = self.anfang = quellen[0][0] if quellen else None
        else:
            quellen = [(s, 0.0)]
        self.s = s
        if s is None:
            self.wert = None
            return
        self._ausbreiten(quellen)

    def _hinaus(self, start, blick):
        """Das Fahrzeug steht nah an etwas. Nächste gute Zellen vor und hinter ihm, denn seitwärts kommt es nur beim Fahren weg:
        [(Zelle, Kosten)]"""
        i, j = np.nonzero(np.isfinite(self.k))
        x, y = self.orte(i + self.a0, j + self.b0)
        dx, dy = x - start[0], y - start[1]
        vor = dx * math.sin(blick) + dy * math.cos(blick) > 0
        d, quer = np.hypot(dx, dy), np.abs(dx * math.cos(blick) - dy * math.sin(blick))
        # bequem, zur Not, sonst irgendwohin
        stufe = np.where((quer < 0.12 * d) & (d <= 700), 0, np.where((quer < 0.25 * d) & (d <= 700), 1000, np.where(d <= 350, 2000, 9999)))
        aus = []
        for seite in (vor, ~vor):
            gut = np.flatnonzero((stufe < 9999) & seite)
            for q in gut[np.argsort(d[gut] + stufe[gut])][:40]:
                t = np.linspace(0, 1, int(d[q] / 30) + 2)
                a, b = self.zellen(start[0] + dx[q] * t, start[1] + dy[q] * t)
                if not self.belegt[np.clip(a, 0, self.ni - 1), np.clip(b, 0, self.nj - 1)].any():
                    aus.append(((int(i[q]), int(j[q])), float(d[q] + stufe[q]) / ZELLE))
                    break
        return sorted(aus, key=lambda k: k[1])

    def preis(self, x, y):
        """1: viel Platz rundum, 2 und 4: nah an einem Hindernis."""
        i, j = self.zellen(x, y)
        return self.k[i - self.a0, j - self.b0]

    def zellen(self, x, y):
        """Karte (mm) -> Zellen des Ausschnitts."""
        return np.floor(x / ZELLE).astype(int) - self.oi, np.floor(y / ZELLE).astype(int) - self.oj

    def orte(self, i, j):
        return (i + self.oi + 0.5) * ZELLE, (j + self.oj + 0.5) * ZELLE

    def _zelle(self, p):
        i, j = int(math.floor(p[0] / ZELLE)) - self.oi - self.a0, int(math.floor(p[1] / ZELLE)) - self.oj - self.b0
        return (i, j) if 0 <= i < self.n and 0 <= j < self.m else None

    def _ausbreiten(self, quellen):
        n, m = self.n, self.m
        k = self.k.ravel().tolist()
        wert = [math.inf] * (n * m)
        her = [-1] * (n * m)
        offen = []
        for (i, j), g in quellen:
            wert[i * m + j] = g
            offen.append((g, i * m + j))
        heapq.heapify(offen)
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
        x, y = self.orte(i + self.a0, j + self.b0)
        return x, y, self.wert[i, j]

    def kette(self, ziel):
        """Zellen vom Standort bis ziel mit der Weglänge (mm) bis dorthin, None wenn nicht erreichbar."""
        z = self._zelle(ziel)
        if z is None or not np.isfinite(self.wert[z]):
            return None
        q, m = z[0] * self.m + z[1], self.m
        zellen = [q]
        while self.her[q] >= 0:
            q = self.her[q]
            zellen.append(q)
        zellen.reverse()
        lang, laenge, vor = {}, 0.0, zellen[0]
        for q in zellen:
            laenge += math.hypot(q // m - vor // m, q % m - vor % m) * ZELLE
            lang[q] = laenge
            vor = q
        return zellen, lang

    @staticmethod
    def abstand(a, b):
        """Weglänge zwischen zwei Zielen: zurück bis zur Verzweigung der beiden Wege und von dort weiter."""
        gemeinsam = 0.0
        for p, q in zip(a[0], b[0]):
            if p != q:
                break
            gemeinsam = a[1][p]
        return a[1][a[0][-1]] + b[1][b[0][-1]] - 2 * gemeinsam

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
        punkte = [self.orte(c // m + self.a0, c % m + self.b0) for c in reversed(zellen)]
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
        # Kurze Zwischenstücke weglassen, wenn es auch direkt geht: weniger Halte
        vorher, i = punkte[0], 0
        while i < len(ecken) - 1:
            a, b, c = vorher, ecken[i], ecken[i + 1]
            if min(math.hypot(b[0] - a[0], b[1] - a[1]), math.hypot(c[0] - b[0], c[1] - b[1])) < 450 and self._linie_frei(a, c, 1e9):
                ecken.pop(i)
                continue
            vorher, i = b, i + 1
        return ecken

    def _linie_frei(self, a, b, grenze):
        n = int(math.hypot(b[0] - a[0], b[1] - a[1]) / 35) + 1
        for t in range(n + 1):
            z = self._zelle((a[0] + (b[0] - a[0]) * t / n, a[1] + (b[1] - a[1]) * t / n))
            if z is None or not self.k[z] <= grenze:
                return False
        return True

    def _gerade_frei(self, punkte, i, j):
        a, b = punkte[i], punkte[j]
        grenze = max([1.5] + [self.k[z] for z in (self._zelle(q) for q in punkte[i:j + 1:2]) if z and math.isfinite(self.k[z])])
        return self._linie_frei(a, b, grenze)

    def luecken(self):
        """Grenzen zwischen frei und unbekannt als Gruppen [(x, y)-Feld], grosse zuerst."""
        # Schmale Streifen zwischen der freien Fläche und einer Wand sind keine Lücken: flach getroffene Wände haben solche
        kern = self.unbekannt & ~ausweiten(~self.unbekannt, 100)
        u = ausweiten(kern, 150) & self.unbekannt
        rand = verbunden(self.frei, [(self.s[0] + self.a0, self.s[1] + self.b0)]) & (np.roll(u, 1, 0) | np.roll(u, -1, 0) | np.roll(u, 1, 1) | np.roll(u, -1, 1))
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
            g = np.column_stack(self.orte(*np.array(g).T))
            if breite(g) >= LUECKE_MM:
                gruppen.append(g)
        return sorted(gruppen, key=breite, reverse=True)

    def sieht(self, x, y, px, py, vorher):
        """Freie Sicht von jedem Platz (x, y) zu jedem Punkt (px, py)? Die letzten vorher mm zählen nicht. Dazu die Abstände."""
        dx, dy = px[None] - x[:, None], py[None] - y[:, None]
        d = np.hypot(dx, dy)
        t = np.linspace(0.02, 1.0, int(min(3200.0, d.max()) / 35) + 5)[None, None]
        kurz = np.maximum(0.0, 1 - vorher / np.maximum(d, 1.0))[..., None] * t
        a, b = self.zellen(x[:, None, None] + dx[..., None] * kurz, y[:, None, None] + dy[..., None] * kurz)
        drin = (a >= 0) & (b >= 0) & (a < self.ni) & (b < self.nj)
        return ~(self.belegt[np.where(drin, a, 0), np.where(drin, b, 0)] | ~drin).any(axis=2), d


# =====================================================================
# Ablauf
# =====================================================================

class Motor:
    """Wie antwortet das Fahrzeug auf das Gas? Tempo = steil x Gas - reib. Teppich bremst: Es braucht mehr Gas, bis es sich überhaupt
    bewegt (reib), darüber wird es gleich schnell wie sonst. Beide Werte lernt es aus dem Vergleich von Gas und gemessenem Tempo,
    mit einem Kalman-Filter. Für das Fahren in mm/s, für das Drehen auf der Stelle in rad/s."""

    def __init__(self, steil, tot, rauschen):
        self.normal, self.rauschen = steil, rauschen
        self.steil, self.reib, self.n = steil, steil * tot, 0
        self.unsicher()

    def unsicher(self):
        """Neue Fahrt, vielleicht auf anderem Boden: Die Werte gelten als Anfang, aber neue Messungen zählen wieder voll."""
        self.p = [(0.35 * self.normal) ** 2, 0.0, (0.07 * self.normal) ** 2]       # Unsicherheit: steil, gemeinsam, reib

    def tempo(self, gas):
        return max(0.0, self.steil * gas - self.reib)

    def gas(self, tempo):
        return (tempo + self.reib) / self.steil

    @property
    def tot(self):
        """Bis zu diesem Gas bewegt es sich nicht."""
        return self.reib / self.steil

    def lernen(self, gas, an, tempo):
        """gas, an: Mittelwerte der letzten 0,3 s, an ist der Anteil mit genug Gas. tempo: gemessen."""
        a, b, c = self.p
        a, c = a + (0.004 * self.normal) ** 2, c + (0.0015 * self.normal) ** 2
        ka, kc = a * gas - b * an, b * gas - c * an
        s = gas * ka - an * kc + self.rauschen ** 2
        ka, kc, e = ka / s, kc / s, tempo - (self.steil * gas - self.reib * an)
        self.steil = min(6 * self.normal, max(0.1 * self.normal, self.steil + ka * e))
        self.reib = min(0.45 * self.steil, max(0.01 * self.steil, self.reib + kc * e))
        self.p = [a - ka * s * ka, b - ka * s * kc, c - kc * s * kc]
        self.n += 1


class Erkunder(dict):
    """Eine laufende Erkundung. Steht in Steuerung.ek, die Schlüssel braucht der Rest des Programms. Die Rückkehr (heimweg.py)
    fährt mit der gleichen Klasse."""

    NAME = "Erkundung"
    ZIEL_GENAU = 0.6                                 # Anteil der Dreh-Toleranz am Startpunkt und beim Rangieren
    GLAS_MERKEN = True                               # erkennt Glasscheiben selbst, wenn es zweimal davor anhält

    def __init__(self, st, g, client):
        k = g["konfig"]
        super().__init__(modus="erkunden", phase="start", ortung=None, anker=None, nr=0, eingefuegt=0,
                         max=int(einst(g, "erkunden_max")), text="bereitet sich vor")
        self.st, self.g, self.zeit = st, g, g["time"].monotonic
        jetzt = self.zeit()
        self["start"] = jetzt
        self.front, self.heck = masse(g)
        self.an = True
        self.seit = jetzt
        self.pausiert = False
        self.ohne_app = bool(k.werte.get("weiter_ohne_app", True)) if hasattr(k, "werte") else True
        self.weg_seit, self.weg_gemeldet = None, False
        self.lidar_weg = 0.0
        # Lage
        self.K = (0.0, 0.0, 0.0)
        self.roh = (0.0, 0.0, 0.0)
        self.verlauf = deque(maxlen=120)             # (Zeit, Fahrspur, Weg nominell, Drehung nominell)
        self.signale = deque(maxlen=30)              # (Zeit, Gas links, Gas rechts), wirkt erst WIRK_S später
        self.v_n = self.om_n = self.roll_n = 0.0     # Tempo, Drehrate auf der Stelle und beim Rollen nach dem Modell
        self.nom_weg = self.nom_dreh = 0.0
        self.motor = Motor(STEIL_MM_S, GAS_TOT, 45.0)                       # Fahren
        self.dreher = Motor(DREH_STEIL, DREH_TOT, math.radians(8))          # Drehen auf der Stelle
        self.lag = [0.0] * 4                         # Gas und «an» für Fahren und Drehen, so träge wie das Fahrzeug
        self.lag_verlauf = deque(maxlen=60)          # (Zeit, lag)
        self.mess = deque(maxlen=90)                 # (Zeit, Lage aus dem LiDAR, Weg nominell, Drehung nominell)
        self.v_ist = self.om_ist = 0.0
        self.fehl = 0
        self.guete = (0.0, 0.0)
        self.sicher = True                           # Lage seit der letzten Drehung bestätigt, nur dann wächst die Karte
        self.sicher_n = 0
        self.probe = None
        self.verfolgt = True                         # beim Drehen riss die Verfolgung nie ab
        self.scan_nr = st.lidar.scan_nr
        self.ueberspringen = 0
        self.ruhig = False                           # letzte Umdrehung ohne Drehung aufgenommen
        self.pts = np.zeros((0, 2), np.float32)      # Punkte der letzten Umdrehung im Fahrzeug, ohne Streupunkte
        self.pts_alle = None
        self.pts_zeit = 0.0
        self.frei_vor = self.frei_hinten = 0.0
        self.eng_vorn = self.eng_hinten = self.eng_seitlich = self.weit_frei = False
        self.karte, self.raster = Punktkarte(), Raster()
        self.pts_echt = self.pts                     # das Gleiche ohne gesperrte Zellen und Glasscheiben
        self.glas = getattr(st, "glas", None)        # gemerkte Glasscheiben, glas.Scheiben
        self.glas_v, self.glas_neu = None, False     # Stand, der im Raster ist, und ob es darum neu planen muss
        self.glas_weg = []                           # eben gelöschte Scheiben: Dahinter geht es vielleicht weiter
        self.scheiben, self.glas_p = [], self.pts    # [(x1, y1, x2, y2)] und Punkte entlang davon, in Karte
        self.glas_echos = deque(maxlen=40)           # nahe Flächen: (Zeit, Seite, Lage der Ebene, sieht aus wie Glas, Wölbung)
        self.wand, self.wand_n = None, 0             # Richtung der meisten Wände in der Karte, gerechnet mit so vielen Punkten
        self.letztes_bild = None
        self.auftrag = self.antwort = None
        self.rechenfehler = 0
        # Fahren
        self.ecken = []
        self.ziel = None                             # {"ort", "luecke"} oder {"heim": True}
        self.v_max = V_VOLL_MM_S * float(k["erkunden_tempo"])
        self.schief = {1: float(einst(g, "geradeaus")), -1: float(einst(g, "geradeaus_rueck"))}      # links minus rechts, damit es gerade fährt
        self.gier = [LENK, LENK]                     # Drehrate (rad/s) je Lenkbefehl beim Rollen, nach links und nach rechts
        self.gier_n = [[0.0, 0.0], [0.0, 0.0]]       # dafür gesammelt: Summe Befehl mal Drehrate und Befehl im Quadrat
        self.gas = self.gas_i = 0.0                  # Gas jetzt, davon Anteil des Tempo-Reglers
        self.gas_ab = 0.13                           # so viel Gas braucht es, damit es losfährt
        self.rollt = False                           # auf dieser Strecke schon in Bewegung
        self.gestoppt = False                        # rollte und blieb plötzlich stehen
        self.schnell = 0.0                           # höchstes Tempo auf dieser Strecke
        self.kontakt_gas = None                      # so viel Gas half beim letzten Kontakt nicht
        self.soll_v = 0.0                            # Soll-Tempo jetzt
        self.soll_verlauf = deque(maxlen=60)         # (Zeit, Soll-Tempo), zum Vergleich mit dem gemessenen von vorhin
        self.befehle = deque(maxlen=60)              # (Zeit, Lenkbefehl) für das Lernen von gier
        self.dreh_i = 0.0                            # Anteil des Reglers beim Drehen
        self.dreh_ab = 0.17                          # so viel Gas braucht es, damit es sich zu drehen beginnt
        self.dreh_geht = False                       # hat sich in dieser Erkundung schon gedreht
        self.gas_dreh = 0.0
        self.dreh_block = 0
        self.auslauf_s = 0.22                        # so lange dreht es nach dem Stopp mit der letzten Drehrate weiter
        self.gespiegelt = 0
        self.kontakte = self.blockaden = self.fehlplaene = 0
        self.kontaktorte = []
        self.fahrt_seit = 0.0
        self.geprueft = 0.0
        self.fest_seit = None                        # Wächter: Fahrbefehl ohne Bewegung
        self.fest_n = 0
        self.leer_s = 0.0                            # so lange schon Gas ohne Bewegung
        self.erledigt = []                           # (x, y, Radius): dort ist nichts mehr zu holen
        self.versuche = []                           # (x, y): Mitte der schon angefahrenen Lücken
        self.reichweite = 1000.0 * float(einst(g, "erkunden_reichweite"))
        self.zu_weit = False                         # es ginge weiter, aber über die eingestellte Reichweite hinaus
        self._nah_neu()
        self.sammlung = []                           # Umdrehungen der laufenden Messung
        self.standorte = []                          # (x, y) der Achse
        self.flug = None                             # Planung während der Fahrt: {"seit", "antwort", "gilt_ab"}
        self.flug_zuletzt = -9.0
        self.flug_da = threading.Event()
        self.bahn = []                               # gefahrener Weg für das Bild
        self.offen = 0
        self.hinweis = ""
        self.einmessen = None
        self.eigen = GEMESSEN.get("eigen")
        self._gelerntes_nehmen()
        self.dreh = None
        self.sinn = 1                                # fährt den Weg vorwärts (1) oder rückwärts (-1)
        self.wende_ab = None                         # rückwärts: hier zuletzt geprüft, ob es wenden kann
        self.eingeparkt = 0                          # am Startpunkt: so oft hat es noch nachgerückt
        self.nachgefasst = False
        self.weg_hart = HART[0]                      # mit so viel Abstand ist der Weg geplant
        self.weg_zu = None                           # so weit voraus versperrt etwas den geplanten Weg (mm)
        self.bekannt = None                          # Rückweg: Punkte des Wegs, auf dem es gekommen ist
        self.rang = None                             # Rangieren in einer engen Stelle: {"n", "rand"}
        self.richtung = None                         # Kontrolle, ob es dorthin fährt, wohin es schaut
        self.heim_start, self.heim_max_s = 0.0, HEIM_MAX_S
        self.schluss = ""
        self.diag = None
        self.diag_naechste = 0.0
        self._diag_oeffnen()
        self._faeden()

    def _gelerntes_nehmen(self):
        """Auf dem gleichen Boden fährt es gleich wie vorhin. Brauchte es dort aber mehr Gas als üblich (Teppich), steht es jetzt
        vielleicht auf glattem Boden und ginge viel zu schnell los: Dann beginnt es mit den üblichen Werten und lernt neu."""
        for namen, tempo in ((("motor", "gas_ab"), 450.0), (("dreher", "dreh_ab", "dreh_geht"), 1.2)):
            if namen[0] in GELERNT and GELERNT[namen[0]].gas(tempo) <= 1.05 * getattr(self, namen[0]).gas(tempo):
                for n in namen:
                    setattr(self, n, copy.deepcopy(GELERNT[n]))
                getattr(self, namen[0]).unsicher()
        self.gas_ab, self.dreh_ab = min(0.20, self.gas_ab), min(0.30, self.dreh_ab)          # drehten die Räder nur in der Luft, sind sie zu hoch
        for n in ("gier", "auslauf_s"):
            setattr(self, n, copy.deepcopy(GELERNT.get(n, getattr(self, n))))

    def _faeden(self):
        if not SYNCHRON:
            threading.Thread(target=self._lauf, daemon=True).start()
            threading.Thread(target=self._flug_lauf, daemon=True).start()

    # ---------- eigene Fäden: rechnen, damit der Regeltakt nie wartet ----------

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
            if SYNCHRON and self.flug and "arbeit" in self.flug:
                self._flug_rechnen(self.flug)
        except Exception as e:
            self.rechenfehler += 1
            self.schluss = f"{type(e).__name__}: {e}"
            if self.rechenfehler == 1:
                import traceback
                traceback.print_exc()
        return True

    def _flug_lauf(self):
        """Plant während der Fahrt voraus, neben den Umdrehungen."""
        while self.an:
            if self.flug_da.wait(0.5):
                self.flug_da.clear()
                flug = self.flug
                if self.an and flug and "arbeit" in flug:
                    self._flug_rechnen(flug)

    def _flug_rechnen(self, flug):
        flug.pop("arbeit")
        try:
            flug["antwort"] = (self._a_flug(),)
        except Exception as e:                       # dann hält es am Ende dieses Stücks an und plant dort
            flug["antwort"] = (None,)
            if not getattr(self, "flug_fehler", None):
                self.flug_fehler = f"{type(e).__name__}: {e}"
                import traceback
                traceback.print_exc()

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
        glas_neu = self._glas_nachfuehren()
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
        sperr, scheiben = self.raster.sperrpunkte(plus(self.K, roh)), self._glas_nah(plus(self.K, roh))
        self.pts_echt = p
        self.pts = np.vstack((p, sperr, scheiben)) if len(sperr) or len(scheiben) else p      # für Schutz und Planung
        self._abstaende(self.pts)
        self.glas_neu |= glas_neu
        if self["phase"] == "messen":
            self.sammlung.append((w, d))
        if not len(self.karte.p):                    # erster Scan einer neuen Karte
            self.karte.dazu(plus(self.K, roh), p, normalen(p), True)
            self.letztes_bild = plus(self.K, roh)
        schaetzung = plus(self.K, roh)
        # Dreht es sich gerade? Dann ist die Umdrehung verzerrt, die Lage danach muss bestätigt werden
        _, _, d0 = self._roh_bei(t_mitte - 0.06)
        _, _, d1 = self._roh_bei(t_mitte + 0.05)
        ruhig = abs(d1 - d0) < 0.03
        if not self.sicher and ruhig and self.mess and self.ruhig:
            erg, klar = self._beste_lage(p, schaetzung, 60 if self.dreher.n else 180)
            self.sicher_n += 1
            if not erg:
                self.probe = None
                self.fehl += 1
                self.guete = (0.0, 0.0)
                return
            # Bestätigt ist die Lage erst, wenn zwei Umdrehungen unabhängig voneinander das Gleiche sagen
            l, alt = erg[0], self.probe
            self.probe = (t_mitte, l) if klar or self.sicher_n > 6 else None
            einig = (alt and self.probe and t_mitte - alt[0] < 0.35 and math.hypot(l[0] - alt[1][0], l[1] - alt[1][1]) < 45
                     and abs(rund(l[2] - alt[1][2])) < math.radians(1.8))
            if not einig and self.verfolgt and self.probe:
                v = self.karte.einpassen(p, schaetzung)
                einig = (v and v[3] > 0.6 and math.hypot(l[0] - v[0][0], l[1] - v[0][1]) < 30
                         and abs(rund(l[2] - v[0][2])) < math.radians(1.2))
            if einig:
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
        if self.sicher:
            self.verfolgt = True
        if erg[3] < 0.5 or abs(rund(erg[0][2] - schaetzung[2])) > 0.3:
            self.verfolgt = False
        self._uebernehmen(erg, roh, weg, dreh, t_mitte)
        lage = erg[0]
        self._weg_pruefen(lage, self.pts)
        if not self.bahn or math.hypot(lage[0] - self.bahn[-1][0], lage[1] - self.bahn[-1][1]) > 60:
            self.bahn.append(lage[:2])
        if abs(self.om_ist) > 0.6 or not ruhig or self["phase"] == "drehen":
            self.sicher, self.sicher_n, self.probe = False, 0, None
        if self.sicher and abs(self.om_ist) < 0.35:
            if self.GLAS_MERKEN and self.glas is not None and self.standorte and erg[3] > 0.5:
                self._glas_suchen(lage, p, t_mitte)
                self.glas.pruefen(lage, p)
            bis, davor = self._bis_glas(lage, p)
            self.raster.eintragen(lage, bis)
            self.raster.standplatz(*achse(lage))
            if erg[3] > 0.4:
                self._sammeln(lage, davor)
                if self["phase"] == "fahren":
                    self._standort_unterwegs(lage)
            b = self.letztes_bild
            if (erg[3] > 0.5 and (math.hypot(lage[0] - b[0], lage[1] - b[1]) > 300 or abs(rund(lage[2] - b[2])) > 0.5)):
                self.karte.dazu(lage, p, normalen(p))
                self.letztes_bild = lage

    # ---- Glasscheiben (glas.py): Der LiDAR schaut hindurch, für alles andere gelten sie als Wand ----

    def _glas_nachfuehren(self):
        """Hat jemand eine Scheibe gesetzt oder gelöscht? Dann gilt das ab sofort für Raster, Karte und Planung (True)."""
        if self.glas is None or self.glas.version == self.glas_v:
            return False
        vorher = self.scheiben
        self.scheiben, self.glas_v = self.glas.linien()
        self.glas_weg = [l for l in vorher if l not in self.scheiben] if len(self.scheiben) < len(vorher) else []
        if self.glas_weg:                            # dort ist keine Wand mehr, der LiDAR sieht gleich nach
            i, j = self._zellen(glas.punkte(self.glas_weg, 20.0))
            for a in (-1, 0, 1):
                for b in (-1, 0, 1):
                    self.raster.w[i + a, j + b] = np.minimum(self.raster.w[i + a, j + b], 0)
        self.glas_p = glas.punkte(self.scheiben)
        self.raster.scheiben(glas.punkte(self.scheiben, 20.0))
        if self.scheiben:
            self._dahinter_weg()
        if self["modus"] == "erkunden" or isinstance(self.st.ek, Erkunder):
            self.glas.eintragen()
        return bool(self.scheiben or vorher)

    def _glas_nah(self, lage, weit=3400):
        """Punkte entlang der Scheiben in der Nähe, im Fahrzeug."""
        q = self.glas_p[np.hypot(self.glas_p[:, 0] - lage[0], self.glas_p[:, 1] - lage[1]) < weit] - lage[:2]
        c, s = math.cos(lage[2]), math.sin(lage[2])
        return np.column_stack((q[:, 0] * c - q[:, 1] * s, q[:, 0] * s + q[:, 1] * c))

    def _bis_glas(self, lage, p):
        """Strahlen durch eine Scheibe enden dort. Gibt (alle Punkte mit gekürzten Strahlen, nur die Punkte vor dem Glas) zurück."""
        if not self.scheiben:
            return p, p
        t = glas.schnitt(lage[:2], in_karte(lage, p), self.scheiben)
        davor = (1 - t) * np.hypot(p[:, 0], p[:, 1]) < 45            # auch das Echo der Scheibe selbst
        return np.where(davor, 1.0, t)[:, None] * p, p[davor]

    def _dahinter_weg(self):
        """Was der LiDAR schon durch die Scheiben hindurch sah, gehört nicht zum Raum: Die Zellen sind wieder unbekannt."""
        a, b, c, d = self.raster.box
        a, b, c, d = max(1, a - 60), min(N - 1, b + 60), max(1, c - 60), min(N - 1, d + 60)
        hier = (slice(a, b), slice(c, d))
        w, orte = self.raster.w[hier], [achse(self.lage())] + self.bahn[::5]
        frei = (w <= -1) & ~self.raster.zu(hier)
        drin = verbunden(frei, [(int(x // ZELLE) + MITTE - a, int(y // ZELLE) + MITTE - c) for x, y in orte])
        i, j = np.nonzero(((w != 0) | (self.summe[hier][:, :, 0] > 0)) & ~ausweiten(drin, 120))
        weg = glas.durch(np.column_stack(((i + a - MITTE + 0.5) * ZELLE, (j + c - MITTE + 0.5) * ZELLE)), orte, self.scheiben)
        i, j = i[weg] + a, j[weg] + c
        self.raster.w[i, j], self.summe[i, j], self.schon_drin[i, j] = 0, 0.0, False
        self.nah_mm[i, j], self.fern_n[i, j], self.schraeg_n[:, i, j] = 65535, 0, 0
        karte = self.st.gesamtkarte
        if self["modus"] != "erkunden" or not len(i):
            return
        dahinter = np.zeros((N, N), bool)
        dahinter[i, j] = True
        with karte.lock:
            karte.punkte = [k for k in karte.punkte if not dahinter[self.raster.zelle(k[0], k[1])]]
            karte.version += 1

    def _durchsichtig(self, lage):
        """Hält es vor etwas an, das der LiDAR von weitem nicht sah? Gibt (Ort in der Karte, kennt es dahinter freien Raum) zurück,
        sonst None. Bei Glas ist beides so."""
        p = self.pts_echt
        p = p[(np.abs(p[:, 0]) < HALB_MM + RAND_MM) & (p[:, 1] > self.front - 20) & (p[:, 1] < self.front + HALT_MM + 80)]
        if not self.GLAS_MERKEN or self.glas is None or self.sinn < 0 or len(p) < 3:
            return None
        ort = np.median(p[np.argsort(p[:, 1])][:max(3, len(p) // 2)], axis=0)
        x, y = np.meshgrid(np.arange(-100.0, 101, 50), np.arange(150.0, 701, 50))
        dahinter = self._zellen(in_karte(lage, np.column_stack((x.ravel(), ort[1] + y.ravel()))))
        if self._von_weitem(in_karte(lage, p)).mean() > 0.4:
            return None
        return in_karte(lage, ort[None]), (self.raster.w[dahinter] <= -1).mean() >= 0.6

    @staticmethod
    def _zellen(q):
        """Punkte in der Karte -> Zellen (i, j) des Rasters."""
        c = np.clip(np.floor(np.asarray(q, float) / ZELLE).astype(int) + MITTE, 1, N - 2)
        return c[:, 0], c[:, 1]

    def _von_weitem(self, q):
        """Sah der LiDAR bei diesen Punkten der Karte schon aus grösserer Distanz etwas Festes? Dann ist es kein Glas."""
        i, j = self._zellen(q)
        return np.max([self.fern_n[i + a, j + b] for a in (-1, 0, 1) for b in (-1, 0, 1)], axis=0) >= 4

    def _glas_suchen(self, lage, p, jetzt):
        """Erkennt Glas im Vorbeifahren: Dort, wo der LiDAR von weiter weg hindurchsah, kommt ein Echo, aber nur vom Fleck, auf den er
        senkrecht schaut. Mehrere Umdrehungen müssen das Gleiche sagen."""
        if len(self.karte.p) > 1.15 * self.wand_n:
            self.wand_n, self.wand = len(self.karte.p), glas.hauptrichtung(self.karte.n)
        if self.wand is None or int((np.hypot(p[:, 0], p[:, 1]) < glas.ECHO_MAX_MM).sum()) < 5:
            return
        for k in range(4):
            w = rund(self.wand + k * math.pi / 2 - lage[2])
            e = glas.echo(p, w)
            if e is None:
                continue
            d, wie_glas, rund_ = e
            n, u = np.array((math.sin(w + lage[2]), math.cos(w + lage[2]))), np.array((math.cos(w + lage[2]), -math.sin(w + lage[2])))
            fuss = np.array(lage[:2]) + n * d
            if self.scheiben and glas.abstand_mm(fuss[None], self.scheiben)[0] < 200:
                continue
            if wie_glas:                             # sah es hier auch von weitem oder flach etwas Festes? Und war es hier einmal frei?
                quer = fuss + (u * np.arange(-125.0, 126, 50)[:, None])[:, None] + (n * np.arange(-100.0, 101, 50)[:, None])[None]
                zelle = self._zellen(quer.reshape(-1, 2))
                fest = np.maximum(self.fern_n[zelle], self.schraeg_n[k % 2][zelle]).reshape(6, 5).max(axis=1) >= 4
                wie_glas = fest.sum() < 2 and self.raster.war_frei[self._zellen(fuss + u * np.arange(-60.0, 61, 30)[:, None])].mean() >= 0.6
            self.glas_echos.append((jetzt, k, float(fuss @ n), wie_glas, rund_))
            gleich = [q for q in self.glas_echos if jetzt - q[0] < 2 and q[1] == k and abs(q[2] - fuss @ n) < 50][-6:]
            ja = [q[4] for q in gleich if q[3]]
            if len(ja) >= 4 and len(ja) >= 0.7 * len(gleich) and abs(sum(ja) / len(ja)) < 0.003:
                self.glas_echos.clear()
                self.glas.gesehen(lage, w, d, p)
                return

    def glas_halt(self, jetzt):
        """Knopf «Glas»: stehen bleiben, bis der Bediener sagt, wo die Scheibe ist."""
        if self["phase"] in FAHRPHASEN:
            self._stopp()
            self.glas_text = self["text"]
            self._phase("glas", jetzt, "wartet: Wo ist die Glasscheibe?")

    def _p_glas(self, dt, jetzt):
        self._stopp()
        if jetzt - self.seit > (3.0 if self.st.signalverlust else GLAS_WARTEN_S):
            self.glas_neu = True

    def _glas_beachten(self, jetzt):
        """Eine Scheibe ist dazugekommen oder weggefallen. Es plant neu, ausser sie ist weit weg vom Weg."""
        self.glas_neu, phase = False, self["phase"]
        weg, self.glas_weg = self.glas_weg if self.st.ek is self else [], []
        if weg:                                      # dahinter geht es vielleicht weiter, auch wenn es schon auf dem Heimweg ist
            nah = lambda q: glas.abstand_mm(np.array([q[:2]], float), weg)[0] < 1500
            self.erledigt, self.versuche = [q for q in self.erledigt if not nah(q)], [q for q in self.versuche if not nah(q)]
            if self["modus"] == "heimweg" and self.fehlplaene == 0:
                self["modus"], self["text"], self.glas_text = "erkunden", "sucht unbekannte Stellen", "sucht unbekannte Stellen"
        if phase == "glas":
            self["text"] = self.glas_text
            self.heim_start += jetzt - self.seit
        elif phase not in FAHRPHASEN:
            return
        elif phase == "fahren" and self.ecken and not weg:
            p = [achse(self.lage())] + list(self.ecken)
            if all(glas.abstand_mm(np.linspace(a, b, int(math.dist(a, b) / 100) + 2), self.scheiben).min() > 260 for a, b in zip(p, p[1:])):
                return
        self._stopp()
        self.rang, self.sinn = None, 1
        if self.frei_vor < HALT_MM and self.frei_hinten > 130:
            self._rueckwaerts(min(160, self.frei_hinten - 60), jetzt)
        else:
            self._phase("planen", jetzt)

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
                self._motor_lernen(t0, t)
                if self["phase"] == "fahren" and abs(self.v_ist) > 150:
                    self._lenken_lernen(t0, t)
                break

    def _motor_lernen(self, t0, t):
        """Gas der letzten 0,3 s mit dem gemessenen Tempo vergleichen. Steht es an etwas an, lernt es nichts."""
        x = [k for u, k in list(self.lag_verlauf) if t0 < u <= t]
        if len(x) < 5:
            return
        g, an, dg, dan = (sum(k[i] for k in x) / len(x) for i in range(4))
        if abs(an) > 0.9 and self.v_ist * an > 50:
            self.motor.lernen(abs(g), abs(an), abs(self.v_ist))
        elif abs(dan) > 0.9 and self.om_ist * dan > 0.17:
            self.dreher.lernen(abs(dg), abs(dan), abs(self.om_ist))

    def _lenken_lernen(self, t0, t):
        """Wie stark wirkt das Lenken beim Rollen? Mittel über viele Umdrehungen, denn das Fahrzeug schlingert auch von selbst."""
        x = [b for u, b in list(self.befehle) if t0 - WIRK_S - 0.1 < u < t - WIRK_S - 0.1]
        x = sum(x) / len(x) if x else 0.0
        if abs(x) < 0.02:
            return
        i = 1 if x > 0 else 0
        s = self.gier_n[i]
        s[0], s[1] = 0.985 * s[0] + self.om_ist * x, 0.985 * s[1] + x * x
        self.gier[i] = min(3.2, max(0.6, (s[0] + 0.06 * LENK) / (s[1] + 0.06)))

    def _abstaende(self, p):
        """Freier Platz vor der Kameraspitze und hinter dem Heck, ein einzelner Punkt zählt nicht."""
        x = np.abs(p[:, 0])
        neben = np.sort(x[(p[:, 1] > -self.heck) & (p[:, 1] < self.front) & (x > HALB_MM - 20)])
        self.eng_seitlich = len(neben) > 1 and neben[1] < HALB_MM + 50
        if self.eng_seitlich:                        # Rohr, schmaler Gang: Es zählt nur, woran es wirklich hängen bliebe
            self.frei_vor, self.frei_hinten = self._frei_strecke(1, -5), self._frei_strecke(-1, -5)
        else:
            streifen = p[x < HALB_MM + RAND_MM]
            vor = np.sort(streifen[streifen[:, 1] > 0, 1])
            hint = np.sort(-streifen[streifen[:, 1] < 0, 1])
            self.frei_vor = (vor[min(1, len(vor) - 1)] if len(vor) else 12000) - self.front
            self.frei_hinten = (hint[min(1, len(hint) - 1)] if len(hint) else 12000) - self.heck
        self.eng_vorn = int(((np.abs(p[:, 0]) < 190) & (p[:, 1] > -100) & (p[:, 1] < self.front + 450)).sum()) > 1
        self.eng_hinten = int(((np.abs(p[:, 0]) < 190) & (p[:, 1] < 100) & (p[:, 1] > -self.heck - 450)).sum()) > 1
        self.weit_frei = int(((np.abs(p[:, 0]) < 420) & (p[:, 1] > -150) & (p[:, 1] < self.front + 700)).sum()) < 2

    def _frei_strecke(self, sinn, rand):
        """Freier Weg vor (sinn 1) oder hinter dem Fahrzeug mit dem wirklichen Umriss, für enge Züge. Streift es schon jetzt an einer
        Wand, hindert die gleiche Wand es nicht am Weiterfahren: Es zählt nur, was weiter hereinragt."""
        seite, y = self.pts[:, 0], sinn * (self.pts[:, 1] - ACHSE_MM)
        x, breit = np.abs(seite), np.full(len(y), HALB_MM + rand)
        for q in (seite > 70, seite < -70):
            neben = x[q & (np.abs(y) < RAD_MM)]
            if len(neben) > 2:
                breit[q] = max(70.0, min(HALB_MM + rand, float(np.median(neben)) - 25))
        ende = self.front - ACHSE_MM if sinn > 0 else self.heck + ACHSE_MM
        rad = y[(x < breit) & (y > RAD_MM - 25)] - RAD_MM
        mitte = y[(x < KAMERA_HALB_MM + rand) & (y > 0)] - ende
        alle = np.sort(np.concatenate((rad, mitte)))
        return float(alle[min(1, len(alle) - 1)]) if len(alle) else 9000.0

    def drehung_frei(self, winkel, rand=None):
        """Stösst das Fahrzeug an, wenn es sich um winkel (rad, plus = rechts) dreht? Prüft den Umriss alle 5 Grad."""
        if rand is None:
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
        """Schätzt die Bewegung seit der letzten Umdrehung aus den Reglersignalen, mit dem gelernten Verhalten der Motoren."""
        st, q = self.st, self.signale
        q.append((jetzt, st.links.ist, st.rechts.ist))
        while len(q) > 1 and q[1][0] <= jetzt - WIRK_S + 0.001:
            q.popleft()
        _, links, rechts = q[0]
        m, d = (links + rechts) / 2, links - rechts
        gegen = max(0.0, abs(d) / 2 - abs(m))        # beim Drehen laufen die Seiten gegeneinander
        ziel = []
        for motor, gas, sinn in ((self.motor, abs(m), 1 if m > 0 else -1), (self.dreher, gegen, 1 if d > 0 else -1)):
            ziel += [sinn * gas, sinn] if gas > motor.tot else [0.0, 0.0]
        for i, ist, an, ab in ((0, self.v_n, TRAEGE_S, 0.25), (2, self.om_n, 0.10, 0.16)):
            motor = self.motor if not i else self.dreher
            soll = motor.steil * ziel[i] - motor.reib * ziel[i + 1]
            k = min(1.0, dt / (ab if abs(soll) < abs(ist) or soll * ist < 0 else an))
            for j in (i, i + 1):
                self.lag[j] += (ziel[j] - self.lag[j]) * k
        self.lag_verlauf.append((jetzt, tuple(self.lag)))
        self.v_n = self.motor.steil * self.lag[0] - self.motor.reib * self.lag[1]
        self.om_n = self.dreher.steil * self.lag[2] - self.dreher.reib * self.lag[3]
        rollen = min(1.0, abs(self.v_n) / 150)       # im Stand lenkt ein kleiner Unterschied nicht
        lenkt = d * self.gier[1 if d > 0 else 0] * rollen if not ziel[3] else 0.0
        self.roll_n += (lenkt - self.roll_n) * min(1.0, dt / 0.12)
        self.nom_weg += self.v_n * dt
        self.nom_dreh += self.om_n * dt
        ds, da = self.v_n * dt, (self.om_n + self.roll_n) * dt
        x, y, a = self.roh
        cx, cy = x + ACHSE_MM * math.sin(a), y + ACHSE_MM * math.cos(a)
        cx, cy = cx + ds * math.sin(a + da / 2), cy + ds * math.cos(a + da / 2)
        a += da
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
        self._verbindung(jetzt)
        if st.signalverlust and st.lidar.daten_frisch and not self.ohne_app:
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
                self.ziel = None if self["modus"] == "erkunden" else self.ziel
                self._phase("planen", jetzt)
        if self["modus"] == "erkunden" and jetzt - self["start"] > MAX_S and self["phase"] in ("planen", "drehpause", "ruhe"):
            self._heim(f"Zeit abgelaufen, {MAX_S // 60} min", jetzt)
        if self["modus"] == "heimweg" and jetzt - self.heim_start > self.heim_max_s:
            self.beenden(self.schluss + " Der Rückweg dauert zu lange, das Fahrzeug steht.")
            return
        if self.fehl >= 7 and self["phase"] not in ("start", "orten", "einmessen"):
            self._stopp()
            self._protokoll("Lage verloren, sucht neu")
            self._phase("orten", jetzt)
        if self.glas_neu:
            self._glas_beachten(jetzt)
        getattr(self, "_p_" + self["phase"])(dt, jetzt)
        if self.an:
            self._waechter(jetzt)
            self._leerlauf(dt)
            self._diagnose(jetzt)

    def _verbindung(self, jetzt):
        """Ist die App weg, macht es weiter: Der LiDAR hält es von Hindernissen fern, und am Schluss kehrt es zurück."""
        weg = self.st.signalverlust
        if weg and self.weg_seit is None:
            self.weg_seit = jetzt
        elif not weg and self.weg_seit is not None:
            if self.weg_gemeldet:
                self._protokoll(f"Verbindung wieder da, war {jetzt - self.weg_seit:.0f} s weg")
                self.st.meldung = f"Verbindung wieder da, die {self.NAME} läuft noch."
            self.weg_seit, self.weg_gemeldet = None, False
        elif weg and not self.weg_gemeldet and jetzt - self.weg_seit > 2 and self.ohne_app:
            self.weg_gemeldet = True                 # kurze Unterbrüche gehören zum Alltag, die stehen nicht einzeln im Protokoll
            self._protokoll("Verbindung zur App weg, macht selbst weiter" + (" und kehrt am Schluss zurück" if self["modus"] == "erkunden" else ""))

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
            self.beenden((self.schluss + " " if self.schluss else "") + FESTGEFAHREN)
            return
        self._protokoll("bewegt sich nicht, setzt zurück")
        if self["phase"] == "zurueck" and self.rueck["sinn"] < 0:
            self._rueckwaerts(-min(120, max(40, self.frei_vor - 60)), jetzt)
        else:
            self._rueckwaerts(150, jetzt)

    def _leerlauf(self, dt):
        """Gas, aber schon lange keine Bewegung mehr, auch nicht beim Zurücksetzen: aufhören, statt es endlos zu versuchen."""
        if abs(self.v_ist) > 40 or abs(self.om_ist) > 0.3:
            self.leer_s = 0.0
        elif (self.st.links.soll or self.st.rechts.soll) and self.fehl <= 2 and self["phase"] != "einmessen":
            self.leer_s += dt
            if self.leer_s > LEER_MAX_S and self.an:
                self.beenden((self.schluss + " " if self.schluss else "") + FESTGEFAHREN)

    def _phase(self, name, jetzt, text=None):
        self["phase"], self.seit = name, jetzt
        if text:
            self["text"] = text
        if name in ("planen", "orten", "ruhe", "rangieren"):
            self.auftrag = self.antwort = None
        if name != "fahren":
            self.flug = self.weg_zu = None
        if name in ("planen", "ruhe", "orten", "blockiert"):
            self.rang = None

    def _halten(self, dt, text):
        self._stopp()
        self.seit += dt
        if not self.pausiert:
            self.pausiert = True
            self["text"] = text
            self._protokoll("Pause, " + text)

    def _protokoll(self, text):
        self.st.protokoll.schreiben(f"{self.NAME}: {text}", self.st)

    def _fahren(self, links, rechts):
        self.st.links.soll = max(-GAS_MAX, min(GAS_MAX, links))
        self.st.rechts.soll = max(-GAS_MAX, min(GAS_MAX, rechts))

    def _stopp(self):
        self.st.links.soll = self.st.rechts.soll = 0.0

    def _regeln(self, soll, fehler, dt, jetzt):
        """Tempo (mm/s, negativ: rückwärts) und Richtung (rad) halten. Aus dem Modell folgt, wie viel Gas das Soll-Tempo braucht. Was
        die Motoren wirklich tun, meldet der LiDAR 0,2 s später: Darum vergleicht es mit dem Soll-Tempo von damals und korrigiert
        langsam. Zieht das Fahrzeug zur Seite, verschiebt sich die Geradeaus-Korrektur."""
        sinn, soll = (1 if soll > 0 else -1), abs(soll)
        v = max(0.0, self.v_ist * sinn)
        vorher = self.soll_v
        self.soll_v = min(soll, max(vorher, 60.0) + AN_MM_S2 * dt) if soll > vorher else max(soll, vorher - AB_MM_S2 * dt)
        self.soll_verlauf.append((jetzt, self.soll_v))
        damals = next((q for t, q in reversed(self.soll_verlauf) if t <= jetzt - WIRK_S - MELDE_S), 0.0)
        steil = self.motor.steil
        zunahme = max(-AB_MM_S2, min(AN_MM_S2, (self.soll_v - vorher) / dt)) if dt > 0 else 0.0
        grund = self.motor.gas(max(0.0, self.soll_v + 0.7 * TRAEGE_S * zunahme))
        if not self.rollt:                           # Losfahren braucht mehr Gas als Rollen, der LiDAR meldet es 0,3 s später
            dauer = jetzt - self.fahrt_seit
            self.gas = max(self.gas_ab, min(grund, 1.5 * self.gas_ab)) + 0.20 * max(0.0, dauer - 0.55)
            b = self._bewegt(self.fahrt_seit)
            if (b and b[0] * sinn > 12) or v > 45:
                self.rollt = True
                if self.kontakt_gas and self.gas > 0.9 * self.kontakt_gas and not self.gestoppt:
                    self.raster.kontakt_zurueck()    # auch weg vom Hindernis brauchte es so viel: Der Boden ist schwer
                    self.kontakte, self.gas_ab = max(0, self.kontakte - 1), min(0.6, 1.1 * self.gas)
                    if self.kontaktorte:
                        self.kontaktorte.pop()
                self.kontakt_gas, self.gestoppt = None, False
                self.gas_ab += 0.3 * (min(0.6, self.gas if dauer > 0.8 else 0.97 * self.gas_ab) - self.gas_ab)
                self.gas_i = 0.0
        elif v < 15 and self.soll_v > 40 and self._bewegt(jetzt - 0.35) and abs(self._bewegt(jetzt - 0.35)[0]) < 8:
            self.rollt, self.fahrt_seit, self.gas = False, jetzt - 0.2, min(self.gas, self.gas_ab)       # stehen geblieben
            self.gestoppt = self.schnell > 90
        self.schnell = max(self.schnell, v)
        if self.rollt:
            zu_langsam = damals - v if damals > 0 else 0.0
            # Was auf Dauer fehlt, lernt der Motor. Hier geht es nur um Steigungen, Kanten und Unebenheiten
            self.gas_i += zu_langsam / (steil * 1.1) * dt - self.gas_i * dt / 2.0
            self.gas_i = min(0.4, max(0.5 * self.motor.tot - grund, self.gas_i))
            self.gas = grund + self.gas_i + 0.25 * zu_langsam / steil
        self.gas = min(GAS_MAX, max(0.04, self.gas))
        gier = self.gier[1 if fehler > 0 else 0]
        if v > 100 and abs(fehler) < 0.3:
            self._schief_setzen(sinn, self.schief[sinn] + 0.4 * fehler / gier * dt)
        d = max(-LENK_MAX, min(LENK_MAX, LENK_K * fehler / gier))
        l, r = sinn * self.gas + d / 2, sinn * self.gas - d / 2
        zuviel = min(0.0, l * sinn, r * sinn)        # keine Seite bremst oder läuft gegen die Fahrt
        self.befehle.append((jetzt, d))
        self._fahren(l - sinn * zuviel, r - sinn * zuviel)

    def _schief_setzen(self, sinn, wert):
        self.schief[sinn] = max(-0.3, min(0.3, wert))
        VERSATZ.update(self.schief)

    def _schief_merken(self):
        """Gelernte Geradeaus-Korrektur speichern, sie gilt dann auch beim Fahren von Hand."""
        VERSATZ.clear()
        k = self.g["konfig"]
        neu = {"geradeaus": round(self.schief[1], 2), "geradeaus_rueck": round(self.schief[-1], 2)}
        neu = {n: w for n, w in neu.items() if abs(w - einst(self.g, n)) > 0.005}
        if self.motor.n and neu:
            try:
                k.setzen(neu)
            except (OSError, ValueError, KeyError):
                k.werte.update(neu)

    def _anfahren(self, jetzt):
        """Neue Strecke: mit dem bewährten Gas beginnen."""
        rollt = abs(self.v_ist) > 60                 # aus der Bewegung heraus weiter
        self.fahrt_seit, self.gas_i, self.rollt = jetzt, 0.0, rollt
        self.soll_v = abs(self.v_ist) if rollt else 0.0
        self.soll_verlauf.clear()
        self.gestoppt, self.schnell = False, 0.0

    def _haengt(self, jetzt, sinn):
        """Keine Bewegung, obwohl es mehr Gas gibt als sonst zum Losfahren: Es steht an etwas an. Blieb es aus voller Fahrt
        stehen, ist das schnell klar. Beim Losfahren könnte auch der Boden schwerer sein, dann gibt es zuerst mehr Gas."""
        if self.rollt or not self.mess or self.mess[-1][0] == self.geprueft:
            return False
        self.geprueft = self.mess[-1][0]             # einmal pro Umdrehung
        dauer = jetzt - self.fahrt_seit
        if dauer < (0.75 if self.gestoppt else KONTAKT_S + 0.2):
            return False
        b = self._bewegt(jetzt - 0.6)
        if not b or b[0] * sinn >= 12:
            return False
        return self.gas >= min(GAS_MAX, self.gas_ab + (0.03 if self.gestoppt else 0.25 * self.gas_ab + 0.08))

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
        if GEMESSEN and 0 <= jetzt - GEMESSEN["t"] < EINMESSEN_S and GEMESSEN.get("offset") == self.g["konfig"]["lidar_offset"]:
            self._karte_neu(1)                       # erst gerade eingemessen, das gilt noch
            self._phase("ruhe", jetzt, "misst den Startplatz")
            return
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
            # Dreht es beim Losfahren zur Seite, sagt die Linie vom Anfang zum Ende nichts über die Fahrtrichtung: Teilstück für
            # Teilstück gegen die Blickrichtung von dort vergleichen
            quer = vor = 0.0
            lagen = [m[1] for m in self.mess if m[0] >= e["ab"][0]]
            for a, b in zip(lagen, lagen[1:]):
                h = (a[2] + b[2]) / 2
                quer += (b[0] - a[0]) * math.cos(h) - (b[1] - a[1]) * math.sin(h)
                vor += (b[0] - a[0]) * math.sin(h) + (b[1] - a[1]) * math.cos(h)
            richtung = rund(math.atan2(quer, vor) + (0 if sinn > 0 else math.pi))
            e["teile"].append((weit, richtung))
            if e.get("fuhr") and weit > 60:          # Drehrate beim Geradeausfahren: So stark zieht es zur Seite
                e.setdefault("zieht", {})[sinn] = rund(lage[2] - a0) / max(0.4, e["halt"] - e["fuhr"])
            e["fuhr"] = None
            e["bilder"].append(self._naehe())
            if e["schritt"] == "pause1":
                e.update(schritt="her", ab=self.mess[-1], seit=jetzt, hoch=jetzt, soll=weit, cmd=max(0.12, e["cmd"] - 0.02))
            else:
                self._einmessen_fertig(jetzt)
            return
        sinn = e["sinn"] if e["schritt"] == "hin" else -e["sinn"]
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
        if weit > 12 and not e.get("fuhr"):
            e["fuhr"] = e["hoch"] = jetzt
            e.setdefault("ab_gas", e["cmd"])         # ab so viel Gas bewegt es sich
        nachlauf = abs(self.v_ist) * 0.25
        if weit + nachlauf >= soll or platz - nachlauf < 60 or lange > 7:
            self._stopp()
            e.update(schritt="pause1" if e["schritt"] == "hin" else "pause2", seit=jetzt, halt=jetzt)
            return
        # Gas langsam steigern, bis es rollt, danach ruhig lassen
        if jetzt - e["hoch"] > (0.7 if e.get("fuhr") else 0.3):
            if not e.get("fuhr") or abs(self.v_ist) < 60:
                e["cmd"] = min(0.55, e["cmd"] + 0.02)
                e["hoch"] = jetzt
            elif abs(self.v_ist) > 330:
                e["cmd"] = max(self.motor.tot + 0.02, e["cmd"] - 0.03)
                e["hoch"] = jetzt
        self._fahren(sinn * e["cmd"], sinn * e["cmd"])

    def _einmessen_fertig(self, jetzt):
        e = self.einmessen
        gut = [(w, r) for w, r in e["teile"] if w >= 70]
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
        x = sum(w * math.sin(r) for w, r in gut)
        y = sum(w * math.cos(r) for w, r in gut)
        verdreht = math.degrees(math.atan2(x, y))
        self.gas_ab = max(0.10, e.get("ab_gas", 0.13))
        for sinn, zieht in e.get("zieht", {}).items():
            self._schief_setzen(sinn, self.schief[sinn] - 0.7 * zieht / LENK)
            self._protokoll(f"zieht {'vorwärts' if sinn > 0 else 'rückwärts'} {math.degrees(zieht):+.1f} Grad/s zur Seite, "
                            f"Geradeaus-Korrektur {self.schief[sinn] * 100:+.0f} %")
        # Punkte, die beim Fahren am gleichen Ort im Bild bleiben, gehören zum Fahrzeug
        b = np.array(e["bilder"])
        fest = (b.max(axis=0) < 330) & (b.max(axis=0) - b.min(axis=0) < 12)
        eigen = np.where(fest, b.mean(axis=0), 0.0)
        self.eigen = eigen if (eigen > 0).any() else None
        if abs(verdreht) >= 3.0:
            self._ausrichten(verdreht, "beim Einmessen")
            self.st.spur_pose[2] += math.radians(verdreht)       # gleich beginnt hier die Karte, vorher gesetzte Scheiben ziehen mit
        else:
            self._protokoll(f"eingemessen, LiDAR zeigt nach vorne ({verdreht:+.0f} Grad)")
        GEMESSEN.clear()
        GEMESSEN.update(t=jetzt, eigen=self.eigen, offset=self.g["konfig"]["lidar_offset"])
        self._protokoll(f"rollt ab {self.motor.tot * 100:.0f} % Gas, eigene Punkte {int((eigen > 0).sum())}")
        self._karte_neu(3)
        self._phase("ruhe", jetzt, "misst den Startplatz")

    def _nah_neu(self):
        self.schon_drin = np.zeros((N, N), bool)     # Zellen, die in der Gesamtkarte sind
        self.nah_mm = np.full((N, N), 65535, np.uint16)          # je Zelle: Distanz der nächsten Messung
        self.fern_n = np.zeros((N, N), np.uint16)                # und wie oft sie aus mehr als GLAS_FERN_MM getroffen wurde
        self.schraeg_n = np.zeros((2, N, N), np.uint16)          # und wie oft flach zu Wänden der einen und der anderen Richtung
        self.summe = np.zeros((N, N, 3), np.float32)             # je Zelle: Gewicht, Gewicht mal Ort in der Zelle (x und y, mm)

    def _karte_neu(self, ueberspringen):
        """Karte und Lage beginnen hier bei null."""
        karte, raster = Punktkarte(), Raster()
        with self.st.lock:
            self.karte, self.raster = karte, raster
            self._nah_neu()
            self.roh = (0.0, 0.0, 0.0)
            self.K = (0.0, 0.0, 0.0)
            self.verlauf.clear()
            self.mess.clear()
            self.bahn = []
            self.letztes_bild = None
            self.ueberspringen = ueberspringen
            self.v_ist = self.om_ist = 0.0
            self.fehl = 0
            self.st.spur_loeschen()
            self.st.automation.karte_ursprung = (0.0, 0.0, 0.0)      # auch die Gesamtkarte beginnt hier

    # ---- 2. Messen und einfügen ----

    def _p_ruhe(self, dt, jetzt):
        self._stopp()
        if not self._steht() or len(self.mess) < 3 or not self.sicher:
            if jetzt - self.seit > 8:
                self._phase("orten", jetzt)
            return
        if jetzt - self.seit < 0.25:
            return
        self.sammlung = []
        self._phase("messen", jetzt, "misst den Startplatz" if not self.standorte else f"misst Standort {len(self.standorte) + 1}")

    def _p_messen(self, dt, jetzt):
        self._stopp()
        if abs(self.v_ist) > 60 or abs(self.om_ist) > 0.3:       # jemand schiebt es
            self._phase("ruhe", jetzt)
        elif len(self.sammlung) >= MESSEN_N:
            self.auftrag, self.antwort = ["einfuegen"], None
            self._phase("abgleich", jetzt)
        elif jetzt - self.seit > 8:
            self._phase("ruhe", jetzt)

    def _p_abgleich(self, dt, jetzt):
        self._stopp()
        if self.antwort is None:
            if jetzt - self.seit > 15:
                self._phase("planen", jetzt)
            return
        ok, text = self.antwort
        self.antwort = None
        self["nr"] += 1
        self["eingefuegt"] = len(self.st.gesamtkarte.standorte)
        self._protokoll(text)
        self.standorte.append(achse(self.lage()))
        if self["nr"] >= self["max"]:
            self._heim(f"{self['nr']} Standorte gemessen, das ist das eingestellte Maximum", jetzt)
            return
        self._phase("planen", jetzt, "sucht unbekannte Stellen")

    def _gemittelt(self):
        """Mittelwert der gesammelten Umdrehungen je Grad: Punkte im Fahrzeug. Trifft der Strahl in der gleichen Richtung bald
        ein Stuhlbein, bald die Wand dahinter, gibt es zwei Punkte. Einzelne Werte dazwischen sind Streupunkte an Kanten."""
        w = np.concatenate([a for a, _ in self.sammlung])
        d = np.concatenate([b for _, b in self.sammlung])
        fach = (w % 360).astype(int) % 360
        winkel, weite, genug = [], [], max(3, 0.25 * len(self.sammlung))
        for i in np.split(np.argsort(fach, kind="stable"), np.cumsum(np.bincount(fach, minlength=360))[:-1]):
            if len(i) < genug:
                continue
            i = i[np.argsort(d[i])]
            for k in np.split(i, np.flatnonzero(np.diff(d[i]) > 60) + 1):
                if len(k) >= genug:
                    winkel.append(float(w[k].mean()))
                    weite.append(float(d[k].mean()))
        return self._punkte(np.array(winkel), np.array(weite))

    def _a_einfuegen(self):
        """Gemittelte Messung genau einpassen und als Standort in die Gesamtkarte legen, dazu die Wände, die es unterwegs sah."""
        karte = self.st.gesamtkarte
        roh, weg, dreh = self._roh_bei(self.zeit())
        p = self._gemittelt()
        if len(p) < 20:
            return False, f"Standort {len(self.standorte) + 1}: zu wenig Messpunkte, nicht eingefügt"
        lage = plus(self.K, roh)
        treff, rest = 1.0, 0.0
        if karte.standorte:
            erg, klar = self._beste_lage(p, lage, 40)
            if not klar or not self._passt(erg, lage, 300, 0.75):
                return False, f"Standort {len(self.standorte) + 1} passt nicht sicher zur Karte, nicht eingefügt"
            lage, treff, rest, _ = erg
            with self.st.lock:
                self.K = ursprung(lage, roh)
        self.karte.dazu(lage, p, normalen(p), True)
        bis, p = self._bis_glas(lage, p)
        self.raster.eintragen(lage, bis, 3)
        self._sammeln(lage, p, len(self.sammlung))
        punkte = in_karte(lage, p)
        self._merken(punkte)
        self._zur_gesamtkarte([(float(a), float(b)) for a, b in punkte] + self._fahrpunkte(),
                              {"x": float(lage[0]), "y": float(lage[1]), "winkel": -math.degrees(rund(lage[2])),
                               "ueberlappung": treff * 100, "rest_mm": rest, "dicht": True})     # dicht: siehe raumplan.py
        if len(karte.standorte) == 1:
            return True, "Startplatz gemessen"
        return True, f"Standort {len(self.standorte) + 1} eingefügt, Überlappung {treff * 100:.0f} %, Restfehler {rest:.0f} mm"

    def _standort_unterwegs(self, lage):
        """Alle paar Meter kommen die während der Fahrt gemessenen Wände als neuer Standort in die Gesamtkarte."""
        c = achse(lage)
        if not self.standorte or min(math.hypot(c[0] - a, c[1] - b) for a, b in self.standorte) < STANDORT_MM:
            return
        self._zur_gesamtkarte(self._fahrpunkte(), {"x": float(lage[0]), "y": float(lage[1]), "winkel": -math.degrees(rund(lage[2])),
                                       "ueberlappung": self.guete[0] * 100, "rest_mm": self.guete[1], "dicht": True})
        self.standorte.append(c)
        self["eingefuegt"] = len(self.st.gesamtkarte.standorte)

    def _zur_gesamtkarte(self, punkte, standort=None):
        """Neuer Standort mit seinen Punkten, ohne standort nur weitere Punkte zum letzten."""
        karte = self.st.gesamtkarte
        with karte.lock:
            karte.fehler = karte.vorschlag = None
            if standort:
                karte.standorte.append(standort)
            nummer = len(karte.standorte) - 1
            karte.punkte = karte.punkte + [(x, y, nummer) for x, y in punkte]
            karte.version += 1
        if self.scheiben and not nummer:
            self.glas.eintragen()
        karte._ablegen()

    # ---- Eine Gesamtkarte pro Fahrt ----

    def _abschliessen(self, fertig):
        """Letzte Wände dazunehmen, Weggegangenes löschen und die Gesamtkarte dieser Fahrt als Dateien speichern."""
        karte, weg = self.st.gesamtkarte, sum(math.dist(a, b) for a, b in zip(self.bahn, self.bahn[1:]))
        if not karte.standorte or not (fertig or len(karte.standorte) > 1 or weg > 500):
            return ""
        q = np.array(self._endkarte()).reshape(-1, 2)
        if len(q) < 20:
            return ""
        if self.scheiben:                            # Scheiben sind auch in der fertigen Karte eine Wand
            q = np.vstack((q[glas.abstand_mm(q, self.scheiben) > 60], self.glas_p))
        orte = np.array([(k["x"], k["y"]) for k in karte.standorte])
        nummer = ((q[:, None, :] - orte[None]) ** 2).sum(axis=2).argmin(axis=1)          # jeder Punkt zum nächsten Standort
        alle = [(float(x), float(y), int(k)) for (x, y), k in zip(q, nummer)]
        with karte.lock:
            karte.punkte = alle
            karte.version += 1
        name = "raumkarte_" + self.g["datetime"].now().strftime("%Y%m%d_%H%M%S")
        LETZTE.update(version=karte.version, zusatz=(list(self.bahn), self.boden(), name))
        auftrag = (name, alle, [dict(k) for k in karte.standorte], *LETZTE["zusatz"][:2], self.g["ablage_ordner"]())
        if SYNCHRON:
            self._speichern(*auftrag)
        else:
            threading.Thread(target=self._speichern, args=auftrag, daemon=True).start()
        return name

    def boden(self):
        """Frei gesehene Zellen für das Bild: (Feld, i0, j0)."""
        a, b, c, d = self.raster.box
        return self.raster.w[a:b, c:d] <= -1, a - MITTE, c - MITTE

    def _speichern(self, name, punkte, standorte, bahn, frei, ordner):
        """Tabelle, CAD, Vektorgrafik, Grundriss mit Massen und zuletzt das Bild, so steht es in der Dateiliste zuoberst. Jede Datei
        einzeln, damit ein Fehler die anderen nicht verhindert."""
        fehler = []
        for art in ("csv", "dxf", "svg", "pdf", "png"):
            schreiber = self.g["KARTE_FORMATE"][art][1]
            try:
                inhalt = raumbild(punkte, standorte, bahn, frei, self.g["_schrift"]) if art == "png" else schreiber(punkte, standorte)
                if isinstance(inhalt, str):
                    inhalt = inhalt.encode("utf-8-sig" if art == "csv" else "utf-8")
                (ordner / f"{name}.{art}").write_bytes(inhalt)
            except Exception as e:                   # die Fahrt ist vorbei, hier darf nichts mehr das Programm stören
                fehler.append(f"{art}: {e}")
        self.st.gesamtkarte._ablegen()
        if fehler:
            self._protokoll("Gesamtkarte nicht ganz gespeichert, " + ", ".join(fehler))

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
                self["text"] = "fährt und misst"
            self._naechste_ecke(jetzt)
        elif art == "hier":                          # die Lücke ist von hier aus sichtbar, nochmals messen
            self.versuche.append(self.ziel["luecke"])
            self._phase("ruhe", jetzt)
        elif art == "fertig":
            self._heim(daten, jetzt)
        elif heim and self.glas is not None and self.glas.selbst_weg():
            self.fehlplaene = 1                      # vielleicht versperrt nur eine falsch erkannte Scheibe den Rückweg
            self._phase("planen", jetzt)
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

    # Der LiDAR misst jede Wand viele Male. In jeder Zelle von 5 cm wird daraus ein Mittelwert, nahe Messungen zählen mehr. So ist
    # die Gesamtkarte genauer als eine einzelne Umdrehung, und es muss nicht bei jeder Wand anhalten.

    def _sammeln(self, lage, p, mal=1):
        d = np.hypot(p[:, 0], p[:, 1])
        p, d = p[d < FERN_MM], d[d < FERN_MM]
        if not len(p):
            return
        q = in_karte(lage, p) / ZELLE
        z = np.floor(q).astype(int)
        i, j = z[:, 0] + MITTE, z[:, 1] + MITTE
        ok = (i > 0) & (j > 0) & (i < N - 1) & (j < N - 1)
        i, j, d, rest = i[ok], j[ok], d[ok], (q - z)[ok] * ZELLE
        g = mal * 1000.0 / (81.0 + (0.006 * d) ** 2)
        np.add.at(self.summe, (i, j), np.column_stack((g, g * rest[:, 0], g * rest[:, 1])).astype(np.float32))
        np.minimum.at(self.nah_mm, (i, j), d.astype(np.uint16))
        np.add.at(self.fern_n, (i[d > GLAS_FERN_MM], j[d > GLAS_FERN_MM]), 1)
        if self.wand is not None:                    # Glas gibt nur ein Echo, wenn der Strahl fast senkrecht kommt
            p = p[ok]
            flach = np.abs(np.cos(np.arctan2(p[:, 0], p[:, 1]) + lage[2] - self.wand))
            for k, m in ((0, flach < 0.57), (1, flach > 0.82)):                      # mehr als 55 Grad neben senkrecht
                np.add.at(self.schraeg_n[k], (i[m], j[m]), 1)

    def _mittel(self, i, j):
        """Mittlere Wandpunkte dieser Zellen in der Karte."""
        k = self.summe[i, j].astype(float)
        return np.column_stack(((i - MITTE) * ZELLE + k[:, 1] / k[:, 0], (j - MITTE) * ZELLE + k[:, 2] / k[:, 0]))

    def _fahrpunkte(self):
        """Wandpunkte aus der Fahrt, die in der Gesamtkarte noch fehlen, als [(x, y)] in Karte."""
        a, b, c, d = self.raster.box
        a, b, c, d = max(1, a), min(N - 1, b), max(1, c), min(N - 1, d)
        i, j = np.nonzero((self.nah_mm[a:b, c:d] < NAH_MM) & ~self.schon_drin[a:b, c:d])
        i, j = i + a, j + c
        ok = self.raster.w[i, j] >= BELEGT           # Personen sind inzwischen weg, Streupunkte hinter Kanten nie fest
        i, j = i[ok], j[ok]
        self.schon_drin[i, j] = True
        return [(float(x), float(y)) for x, y in self._mittel(i, j)]

    def _endkarte(self):
        """Alle Wandpunkte der Fahrt, höchstens einer je Zelle: [(x, y)]. Was inzwischen weg ist und Streupunkte fehlen."""
        a, b, c, d = self.raster.box
        a, b, c, d = max(1, a - 60), min(N - 1, b + 60), max(1, c - 60), min(N - 1, d + 60)
        g = self.summe[a:b, c:d, 0]
        w = self.raster.w[a:b, c:d]
        stark = np.max([np.roll(np.roll(g, x, 0), y, 1) for x in (-1, 0, 1) for y in (-1, 0, 1)], axis=0)
        # Fest gesehen, oder wenigstens an einem Standort gemessen und seither nicht frei. Schwache Zellen neben starken sind ferne
        # Messungen der gleichen Wand, die etwas danebenliegen
        da = (g > 0) & (g > 0.12 * stark) & ((w >= BELEGT) | ((g > 25) & (w > -3)))
        i, j = np.nonzero(da)
        if not len(i):
            return []
        q, g = self._mittel(i + a, j + c), g[i, j].astype(float)
        # Liegt eine Wand genau auf der Grenze zweier Zellen, gibt es zwei Punkte dicht nebeneinander: zusammenlegen
        platz = {k: n for n, k in enumerate(zip(i.tolist(), j.tolist()))}
        weg = np.zeros(len(q), bool)
        for n in np.argsort(-g).tolist():
            if weg[n]:
                continue
            x, y = int(i[n]), int(j[n])
            for k in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                m = platz.get(k)
                if m is not None and not weg[m] and m != n and math.hypot(q[m, 0] - q[n, 0], q[m, 1] - q[n, 1]) < 28:
                    q[n] = (q[n] * g[n] + q[m] * g[m]) / (g[n] + g[m])
                    g[n] += g[m]
                    weg[m] = True
        return [(float(x), float(y)) for x, y in q[~weg]]

    def _merken(self, punkte):
        """Diese Stellen sind in der Gesamtkarte, samt den Zellen rundum."""
        if len(punkte):
            i, j = (np.floor(punkte[:, k] / ZELLE).astype(int) + MITTE for k in (0, 1))
            for a in (-1, 0, 1):
                for b in (-1, 0, 1):
                    self.schon_drin[np.clip(i + a, 0, N - 1), np.clip(j + b, 0, N - 1)] = True

    def _a_plan(self):
        lage = self.lage()
        c = achse(lage)
        sicht = in_karte(lage, self.pts[np.hypot(self.pts[:, 0], self.pts[:, 1]) < 3000])
        heim = self["modus"] == "heimweg"
        offen_gesamt = None
        self.zu_weit = False
        for hart in HART:
            w = Wege(self.raster, c, sicht, hart, lage[2], self.bekannt)
            if w.leer or w.wert is None:
                continue
            if heim:
                if math.hypot(c[0], c[1] - ACHSE_MM) < TOLERANZ_MM:      # schon da
                    self.ziel = {"heim": True}
                    return "weg", []
                ziel = self._heimziel(w)
                if ziel:
                    weg = w.weg(ziel)
                    if weg:
                        self.ziel, self.weg_hart = {"heim": True}, hart
                        return "weg", self._kurz(weg, c)
                continue
            erg, offen = self._ziel_waehlen(w, c, lage[2])
            offen_gesamt = offen if offen_gesamt is None else min(offen, offen_gesamt)
            if erg:
                self.ziel, self.offen, self.weg_hart = erg["ziel"], erg["offen"], hart
                if erg["art"] == "weg":
                    self._protokoll(erg["text"])
                return erg["art"], erg.get("weg")
        if heim or offen_gesamt is None:
            return "nichts", None
        self.offen = offen_gesamt
        flaeche = self.raster.flaeche_m2()
        if (offen_gesamt and self.fehlplaene and len(self.standorte) == 1
                and math.hypot(c[0] - self.standorte[0][0], c[1] - self.standorte[0][1]) < 300):
            return "fertig", "das Fahrzeug steht zu eng, bitte etwas freier hinstellen und nochmals drücken"
        if offen_gesamt and not self.fehlplaene:     # vielleicht steht nur gerade jemand im Weg: einmal nachsehen
            return "nichts", None
        text = "ganzer Raum erfasst" if not offen_gesamt else "alles Lohnende erfasst, kleine verdeckte Ecken bleiben"
        if self.zu_weit:
            text += f", weiter als {self.reichweite / 1000:.0f} m vom Start fährt es nicht (Einstellung)"
        return "fertig", text + f", {flaeche:.0f} m² Boden"

    def _a_flug(self):
        """Planung während der Fahrt, mit bequemem Abstand. {"art": "fertig"}: Von hier aus gibt es nichts mehr zu holen."""
        lage = self.lage()
        c, p = achse(lage), self.pts
        w = Wege(self.raster, c, in_karte(lage, p[np.hypot(p[:, 0], p[:, 1]) < 3000]), HART[0], lage[2], self.bekannt)
        if w.leer or w.wert is None:
            return None
        if self["modus"] != "erkunden":
            ziel = self._heimziel(w)
            weg = ziel and w.weg(ziel)
            return {"art": "weg", "ziel": {"heim": True}, "weg": self._kurz(weg, c)} if weg else None
        erg, _ = self._ziel_waehlen(w, c, lage[2], True)
        if erg is None:
            return {"art": "fertig"}
        return erg if erg["art"] == "weg" else None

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
            if i < len(ecken) - 1 and math.hypot(e[0] - vorher[0], e[1] - vorher[1]) < (90 if i else 60):
                continue
            aus.append(e)
            vorher = e
        return aus

    @staticmethod
    def _blickplatz(w, g, x, y, kosten, c, blick):
        """Nächster Platz, von dem aus man das meiste von der unbekannten Stelle hinter der Lücke g sieht. Gibt (Ort, unbekannte
        Stellen, wie viele davon man sieht) zurück oder None. Sonst rückt es nur wenig vor und schaut knapp um die Ecke."""
        maske = np.zeros((w.ni, w.nj), bool)
        z = np.column_stack(w.zellen(g[:, 0], g[:, 1]))
        maske[z[:, 0], z[:, 1]] = True
        u = np.column_stack(np.nonzero(ausweiten(maske, 550) & w.unbekannt))
        if len(u) < 4:
            u = z
        u = u[::max(1, len(u) // 60)]
        ux, uy = w.orte(u[:, 0], u[:, 1])
        mx, my = float(ux.mean()), float(uy.mean())
        weit = np.hypot(x - mx, y - my)
        i = np.flatnonzero(weit < 2500)
        fein = i[(np.floor(x[i] / ZELLE).astype(int) % 3 == 0) & (np.floor(y[i] / ZELLE).astype(int) % 3 == 0)]
        i = fein if len(fein) >= 8 else i
        if not len(i):
            return None
        i = i[np.argsort(kosten[i])]
        i = i[::max(1, len(i) // 130)]
        sieht, d = w.sieht(x[i], y[i], ux, uy, 40.0)
        zahl = (sieht & (d < 3200)).sum(axis=1)
        if zahl.max() < 3:
            return None
        gut = np.flatnonzero(zahl >= 0.7 * zahl.max())
        nah = gut[weit[i[gut]] > 500] if breite(g) >= OFFEN_MM else gut[:0]
        # Liegt es ungefähr geradeaus, nimmt es einen Platz, für den es kaum lenken muss und an dem rundum Luft ist
        j = i[nah] if len(nah) else i[gut]
        dx, dy = x[j] - c[0], y[j] - c[1]
        vor, quer = dx * math.sin(blick) + dy * math.cos(blick), np.abs(dx * math.cos(blick) - dy * math.sin(blick))
        ruhig = 0.8 * np.where(vor > 1.4 * quer, quer, 0.0) + 300 * (w.preis(x[j], y[j]) > 1)
        if len(nah):                                 # offener Gang oder Raum: gleich bis zur Grenze fahren statt in kleinen Schritten
            k = nah[(weit[j] + ruhig).argmin()]
        else:                                        # sonst der nächste Platz
            k = gut[(kosten[j] + ruhig).argmin()]
        k, zahl = int(i[k]), int(zahl[k])
        return (float(x[k]), float(y[k])), (ux, uy), zahl

    def _mitnehmen(self, w, c, folge):
        """Liegen mehrere offene Stellen hintereinander, fährt es gleich bis zur letzten, wenn es an den anderen vorbeikommt und
        dabei hineinsieht. So fährt es einen Gang in einem Zug ab, statt jede Nische einzeln anzusteuern."""
        for n in range(min(len(folge), 6) - 1, 0, -1):
            weg = w.weg(folge[n]["ort"])
            if not weg:
                continue
            x, y = [], []
            for a, b in zip([c] + weg, weg):
                t = np.arange(0.0, 1.0, 250.0 / max(250.0, math.hypot(b[0] - a[0], b[1] - a[1])))
                x.append(a[0] + (b[0] - a[0]) * t)
                y.append(a[1] + (b[1] - a[1]) * t)
            x, y = np.concatenate(x)[:60], np.concatenate(y)[:60]
            alle = True
            for k in folge[:n]:
                sieht, d = w.sieht(x, y, *k["u"], 40.0)
                if (sieht & (d < 2800)).any(axis=0).sum() < 0.85 * k["zahl"]:
                    alle = False
                    break
            if alle:
                return folge[n:]
        return folge

    def _ziel_waehlen(self, w, c, blick, flug=False):
        """Plant einen Rundweg über alle offenen Stellen bis zurück zum Start und fährt die erste an. Schmale Stellen, die einen
        grossen Umweg brauchen, lässt es weg. flug: während der Fahrt, dann merkt es sich nichts und wendet nur ungern.
        Gibt (Antwort oder None, Anzahl weggelassener Stellen) zurück."""
        erledigt = list(self.erledigt) if flug else self.erledigt
        x, y, kosten = w.erreichbar()
        if not len(x):
            return None, 0
        kand, offen = [], 0
        for g in w.luecken():
            m = g.mean(axis=0)
            if math.hypot(*m) > self.reichweite:
                self.zu_weit |= breite(g) >= OFFEN_MM and not flug
                continue
            g = g[[all(math.hypot(q[0] - a, q[1] - b) > r for a, b, r in erledigt) for q in g]]
            if breite(g) < LUECKE_MM:                # schon aufgegeben, ist aber immer noch unbekannt
                offen += 1
                continue
            m = g.mean(axis=0)
            schon = sum(math.hypot(m[0] - a, m[1] - b) < 350 for a, b in self.versuche)
            if schon >= 2:                           # zweimal hingefahren und immer noch unbekannt: aufgeben
                erledigt.append((float(m[0]), float(m[1]), 400.0))
                offen += 1
                continue
            platz = self._blickplatz(w, g, x, y, kosten, c, blick)
            kette = w.kette(platz[0]) if platz else None
            if not kette:
                offen += 1
                continue
            kand.append({"ort": platz[0], "m": (float(m[0]), float(m[1])), "breit": breite(g), "kette": kette, "rand": g,
                         "u": platz[1], "zahl": platz[2]})
            if len(kand) >= 8:
                break
        if not kand:
            return None, offen
        heim = w.kette((0.0, float(ACHSE_MM))) if self.g["konfig"]["erkunden_zurueck"] else None
        while True:
            weg, folge = self._rundweg(kand, heim, c, blick, flug)
            # Lohnt sich jede Stelle? Umweg gegen Breite
            schlecht, wahl = 0.0, None
            for k in kand:
                if k["breit"] < OFFEN_MM:
                    ohne = self._rundweg([q for q in kand if q is not k], heim, c, blick, flug)[0]
                    zuviel = weg - ohne - max(UMWEG_FREI_MM, UMWEG * k["breit"])
                    if zuviel > schlecht:
                        schlecht, wahl = zuviel, k
            if wahl is None:
                break
            kand.remove(wahl)
            offen += 1
            if not kand:
                return None, offen
        ziel = self._mitnehmen(w, c, folge)[0]
        ort, m = ziel["ort"], ziel["m"]
        antwort = {"ziel": {"ort": ort, "luecke": m, "rand": ziel["rand"]}, "offen": len(kand)}
        if math.hypot(ort[0] - c[0], ort[1] - c[1]) < 160:
            letzter = self.standorte[-1] if self.standorte else (1e9, 1e9)
            if flug or math.hypot(c[0] - letzter[0], c[1] - letzter[1]) < 160:   # hier wurde gerade gemessen: nichts zu holen
                erledigt.append((m[0], m[1], 450.0))
                return (None, offen) if flug else self._ziel_waehlen(w, c, blick)
            return dict(antwort, art="hier"), offen
        weg = w.weg(ort)
        if not weg:
            erledigt.append((m[0], m[1], 300.0))
            return (None, offen) if flug else self._ziel_waehlen(w, c, blick)
        return dict(antwort, art="weg", weg=self._kurz(weg, c),
                    text=f"nächste Lücke {m[0] / 1000:.1f} / {m[1] / 1000:.1f} m, {ziel['breit'] / 1000:.1f} m breit, "
                         f"fährt {sum(self._laengen(c, weg)) / 1000:.1f} m, noch {len(kand)} offene Stellen"), offen

    @staticmethod
    def _rundweg(kand, heim, c, blick, flug=False):
        """Kürzester Weg über alle Kandidaten und zurück zum Start: (Länge in mm mit Halten, Reihenfolge)."""
        n = len(kand)
        if not n:
            return (heim[1][heim[0][-1]] if heim else 0.0), []
        ketten = [k["kette"] for k in kand]
        ab = []
        for k in kand:
            x, y = k["ort"][0] - c[0], k["ort"][1] - c[1]
            dreh = abs(rund(math.atan2(x, y) - blick)) if math.hypot(x, y) > 100 else 0.0
            ab.append(k["kette"][1][k["kette"][0][-1]] + 500 * dreh / math.pi + (HALT_KOSTET_MM if flug and dreh > FLUG_DREH else 0))
        zw = [[Wege.abstand(a, b) if a is not b else 0.0 for b in ketten] for a in ketten]
        ende = [Wege.abstand(a, heim) if heim else 0.0 for a in ketten]
        stand = {(1 << i, i): (ab[i] + HALT_KOSTET_MM, None) for i in range(n)}
        for maske in range(1, 1 << n):
            for i in range(n):
                a = stand.get((maske, i))
                if a is None:
                    continue
                for j in range(n):
                    if not maske >> j & 1:
                        k = (maske | 1 << j, j)
                        w = a[0] + zw[i][j] + HALT_KOSTET_MM
                        if k not in stand or w < stand[k][0]:
                            stand[k] = (w, (maske, i))
        voll = (1 << n) - 1
        i = min(range(n), key=lambda i: stand[(voll, i)][0] + ende[i])
        lang, folge, k = stand[(voll, i)][0] + ende[i], [], (voll, i)
        while k:
            folge.append(kand[k[1]])
            k = stand[k][1]
        return lang, folge[::-1]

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
        ziel = math.atan2(z[0] - c[0], z[1] - c[1])
        self.sinn = self._fahrtrichtung(ziel, c)
        self._drehen_auf(ziel if self.sinn > 0 else ziel + math.pi, jetzt)

    def _fahrtrichtung(self, ziel, c):
        """1: vorwärts, wenn nötig wendet es dafür. -1: rückwärts, wenn zum Wenden der Platz fehlt oder es sich nicht lohnt."""
        fehler = rund(ziel - self.lage()[2])
        if abs(fehler) < RUECK_AB or abs(rund(fehler + math.pi)) > RUECK_WINKEL or self.rang or self.frei_hinten < 150:
            return 1
        self.wende_ab = c
        if self["modus"] != "erkunden" and sum(self._laengen(c, self.ecken)) < RUECK_MM:
            return -1
        return 1 if self.drehung_frei(fehler) or self.drehung_frei(fehler - math.copysign(2 * math.pi, fehler)) else -1

    def _drehen_auf(self, ziel, jetzt, danach="fahren"):
        self.dreh = {"ziel": ziel, "danach": danach, "n": 0, "steif": 0}
        self._phase("drehpause", jetzt)
        self.seit = jetzt - DREH_PAUSE_S             # steht schon still

    def _platz_zum_rollen(self, fehler):
        """Ist vorne (rückwärts: hinten) so viel Platz, dass es mit diesem Richtungsfehler losfahren und unterwegs einlenken kann?"""
        p, r = self.pts, self.sinn
        d, w = np.hypot(p[:, 0], p[:, 1] - ACHSE_MM), np.arctan2(r * p[:, 0], r * (p[:, 1] - ACHSE_MM))
        nah = (d < 750) & (np.abs(w) < abs(fehler) + math.radians(50))
        if self.ecken and abs(fehler) > 0.10 and math.hypot(self.ecken[0][0] - self.ab[0], self.ecken[0][1] - self.ab[1]) < 2200 * abs(fehler):
            return False                             # auf einem kurzen Stück käme es sonst neben dem Weg an
        return (self.frei_vor if r > 0 else self.frei_hinten) > 700 and int(nah.sum()) < 2

    def _p_drehpause(self, dt, jetzt):
        """Nach einer Drehung: Was hat sie gebracht, braucht es noch eine? Beim Losfahren genügt es ungefähr, den Rest lenkt es aus."""
        self._stopp()
        u = self.dreh
        if "ab" in u and u["danach"] == "fahren" and not self.rang and self.mess and jetzt - self.seit >= 0.10:
            # Dreht noch aus: Schaut es danach ungefähr in die richtige Richtung, fährt es gleich los, ohne stehen zu bleiben
            om = self.om_n
            fehler = rund(u["ziel"] - self.lage()[2] - om * 0.16)
            if (abs(om) < 0.9 and abs(self.om_ist) < 1.2 and abs(fehler) < DREH_ROLLEND and self.guete[0] > 0.6 and self.fehl == 0
                    and self._platz_zum_rollen(fehler)):
                self._dreh_lernen(u, self.mess[-1][1], jetzt)
                self._losfahren(jetzt)
                return
        if jetzt - self.seit < DREH_PAUSE_S or not self._steht() or not self.mess or self.mess[-1][0] < self.seit + 0.12:
            if jetzt - self.seit > 4:
                self._phase("planen", jetzt)
            return
        if not self.sicher and jetzt - self.seit < 2.0:
            return
        lage = self.mess[-1][1]
        if "ab" in u and not self._dreh_lernen(u, lage, jetzt, True):
            return
        fehler = rund(u["ziel"] - lage[2])
        if "weit" in u:                              # erster Versuch: ganze Drehungen und die Drehrichtung zählen
            fehler = u.pop("weit")
        u["n"] += 1
        # Nach mehreren Versuchen reicht es ungefähr, beim Fahren lenkt es den Rest aus
        genug = DREH_TOLERANZ * (1.0 if u["n"] <= 3 else 1.5 if u["n"] <= 6 else 2.3) * (self.ZIEL_GENAU if u["danach"] in ("rangieren", "ziel") else 1.0)
        if u["danach"] == "fahren" and not self.rang:
            if self._platz_zum_rollen(fehler):
                genug = max(genug, DREH_ROLLEND)
            elif abs(fehler) < DREH_ROLLEND and not self.drehung_frei(fehler):
                genug = DREH_ROLLEND                 # im Rohr: beim Fahren sachte einlenken
        if abs(fehler) < genug or u["n"] > 14:
            if u["danach"] == "fahren":
                if abs(fehler) > DREH_NEU:
                    self._ausweichen(jetzt, "Drehen gelingt nicht")
                    return
                self._losfahren(jetzt)
                return
            self._phase(u["danach"], jetzt)
            self._anfahren(jetzt)
            self.richtung = {"ab": None, "s": 0.0, "c": 0.0, "weg": 0.0} if self.richtung is None else dict(self.richtung, ab=None)
            return
        if u["steif"] >= 2:                          # zweimal bis zu zwei Drittel Gas ohne jede Drehung
            self._ausweichen(jetzt, "dreht sich nicht")
            return
        if not self.drehung_frei(fehler):
            if self._richtung_egal(u):
                self._phase(u["danach"], jetzt)
                return
            anders = fehler - math.copysign(2 * math.pi, fehler)
            if self.drehung_frei(anders) and self["modus"] != "ablauf":
                fehler = anders
            elif u["danach"] == "fahren" and self.ecken and (self.rang or {"n": 0})["n"] < 16:
                self.rang = self.rang or {"n": 0, "rand": RAND_MM}
                self._phase("rangieren", jetzt, "rangiert")
                return
            else:
                self._ausweichen(jetzt, "zu eng zum Drehen")
                return
        u.update(ab=lage[2], nom=self.nom_dreh, rest=fehler, seit=jetzt, soll=0.0, bewegt=None)
        self._phase("drehen", jetzt)

    def _richtung_egal(self, u):
        """Kein Platz zum Drehen: Am Startpunkt ist die Richtung nicht so wichtig, beim Rangieren rechnet es neu."""
        return u["danach"] in ("ziel", "rangieren")

    def _losfahren(self, jetzt):
        self._phase("fahren", jetzt)
        self._anfahren(jetzt)
        self.richtung = {"ab": None, "s": 0.0, "c": 0.0, "weg": 0.0} if self.richtung is None else dict(self.richtung, ab=None)

    def _dreh_lernen(self, u, lage, jetzt, steht=False):
        """Ergebnis des letzten Drehimpulses auswerten. False: Es geht anders weiter, die Phase ist schon gewechselt."""
        wirklich, nominell = lage[2] - u.pop("ab"), self.nom_dreh - u["nom"]
        if abs(nominell) <= 0.1:
            return True
        f = wirklich / nominell
        if f < -0.3 and abs(wirklich) > 0.15:
            self.gespiegelt += 1                     # einmal kann auch ein Ruck am LiDAR sein
            if self.gespiegelt >= 2:
                self.beenden("Erkundung abgebrochen: Das LiDAR-Bild ist gespiegelt. Bitte in den Einstellungen unter LiDAR "
                             "die Drehrichtung umstellen.")
                return False
        elif abs(wirklich) < 0.02:
            u["steif"] += 1
            if self.dreh_geht and u["steif"] >= 2:   # ging schon einmal: Hier steht es wohl an
                self.raster.dreh_kontakt(lage, self.front, 1 if nominell > 0 else -1)
                self.dreh_block += 1
                if self.dreh_block >= 2:             # auch anderswo nicht: eher Teppich als Hindernis
                    self.dreh_geht, self.dreh_block = False, 0
                self._ausweichen(jetzt, "Drehen blockiert")
                return False
        else:
            self.gespiegelt = 0
            if abs(wirklich) > 0.06:
                self.dreh_geht, self.dreh_block = True, 0
            if abs(wirklich) > 0.1:
                u["steif"] = 0
            if steht and u.get("om_ende") and abs(wirklich) > 0.3:           # wie weit drehte es nach dem Stopp noch?
                nach = (lage[2] - u["w_ende"]) / u["om_ende"]
                self.auslauf_s += 0.3 * (min(0.6, max(0.05, nach)) - self.auslauf_s)
        return True

    def _p_drehen(self, dt, jetzt):
        """Dreht auf der Stelle mit geregelter Drehrate. Gegen Schluss langsamer, und so früh auf null, dass es am Ziel ausläuft."""
        u = self.dreh
        w = self.lage()[2]
        rest = u["rest"] - (w - u["ab"])
        dauer = jetzt - u["seit"]
        sinn = 1 if u["rest"] > 0 else -1
        ist = max(abs(self.om_n), abs(self.om_ist) if dauer > 0.5 else 0.0)
        if u["bewegt"] is None and self.mess and self.mess[-1][0] > u["seit"] + 0.1 and (self.mess[-1][1][2] - u["ab"]) * sinn > 0.05:
            u["bewegt"] = jetzt
            if self.gas_dreh > self.dreh_ab:
                self.dreh_ab = min(0.6, self.gas_dreh)
        if u["bewegt"] is None and dauer > 2.2:
            self._stopp()                            # dreht nicht, auch nicht mit viel Gas: nicht weiter drücken
            self.dreh_ab = min(0.6, self.dreh_ab + 0.1)
            self._phase("drehpause", jetzt)
            return
        if rest * sinn <= 0.02 + ist * self.auslauf_s or dauer > 9 or not self.drehung_frei(0.14 * sinn):
            u["om_ende"], u["w_ende"] = sinn * max(0.2, ist), w
            self._stopp()
            self._phase("drehpause", jetzt)
            return
        ziel = min(DREH_SCHNELL if self.dreher.n > 5 else DREH_LANGSAM, max(DREH_LANGSAM, 1.6 * (rest * sinn - 0.15)))
        u["soll"] = min(ziel, max(u["soll"], 0.4) + 3.5 * dt) if ziel > u["soll"] else max(ziel, u["soll"] - 5.0 * dt)
        if u["bewegt"] is None:                      # losdrehen braucht mehr Kraft als weiterdrehen
            self.gas_dreh = min(0.65, max(self.dreh_ab, self.dreher.tot) + 0.22 * max(0.0, dauer - 0.40))
            self.dreh_i = 0.0
        elif jetzt - u["bewegt"] > 0.45 and abs(self.om_ist) < 0.12:         # wieder stehen geblieben: nochmals mit mehr Kraft
            self.gas_dreh = min(0.65, max(self.gas_dreh + 0.35 * dt, 0.95 * self.dreh_ab))
        else:
            if jetzt - u["bewegt"] > 0.25:
                fehlt = (u["soll"] - self.om_ist * sinn) / self.dreher.steil
                self.dreh_i = min(0.2, max(-0.1, self.dreh_i + (0.9 * fehlt - 0.5 * self.dreh_i) * dt))
            self.gas_dreh = min(0.65, max(0.06, self.dreher.gas(u["soll"]) + self.dreh_i))
        self._fahren(sinn * self.gas_dreh, -sinn * self.gas_dreh)

    def _knick(self, i):
        """Richtungswechsel (rad) an der Ecke i des geplanten Wegs."""
        a, z, n = self.ecken[i - 1] if i else self.ab, self.ecken[i], self.ecken[i + 1]
        return abs(rund(math.atan2(n[0] - z[0], n[1] - z[1]) - math.atan2(z[0] - a[0], z[1] - a[1])))

    def _rollt_durch(self, i, lage):
        """Fährt es an der Ecke i ohne Halt weiter? Kleine Knicke immer, grössere als Bogen, wenn rundum genug Platz ist."""
        if self.rang or i + 1 >= len(self.ecken):
            return False
        knick = self._knick(i)
        if knick < DREH_FLUESSIG:
            return True
        if knick > DREH_BOGEN or i or self.sinn < 0:
            return False
        z = self.ecken[0]
        c, q = math.cos(lage[2]), math.sin(lage[2])
        x, y = (z[0] - lage[0]) * c - (z[1] - lage[1]) * q, (z[0] - lage[0]) * q + (z[1] - lage[1]) * c
        return int((np.hypot(self.pts[:, 0] - x, self.pts[:, 1] - y) < BOGEN_FREI_MM).sum()) < 2

    def _p_fahren(self, dt, jetzt):
        """Dem Weg nach: Es peilt immer einen Punkt ein Stück weiter vorne auf der Linie an, je schneller, desto weiter. Kleine
        Knicke und Bögen fährt es ohne Halt, das Tempo passt es dem Platz und den Kurven an."""
        lage = self.lage()
        c = achse(lage)
        if self._vorausplanen(c, lage, jetzt):       # neu entschieden: anhalten und wenden
            return
        r = self.sinn
        while True:
            if not self.ecken:
                self._angekommen(jetzt)
                return
            z = self.ecken[0]
            dx, dy = z[0] - self.ab[0], z[1] - self.ab[1]
            l = math.hypot(dx, dy) or 1.0
            entlang = ((c[0] - self.ab[0]) * dx + (c[1] - self.ab[1]) * dy) / l
            rest = l - entlang
            durch = self._rollt_durch(0, lage)
            if durch:
                n = self.ecken[1]
                if rest >= 30 and (c[0] - z[0]) * (n[0] - z[0]) + (c[1] - z[1]) * (n[1] - z[1]) <= 0:
                    break
                self.ab = self.ecken.pop(0)          # auf dem nächsten Stück, ohne Halt
                continue
            if rest >= 30 and math.hypot(z[0] - c[0], z[1] - c[1]) >= 40:
                break
            self.ecken.pop(0)
            self._stopp()
            self._naechste_ecke(jetzt)
            return
        # Der Punkt voraus und der Weg bis zum nächsten Halt. Viel Platz: weiter vorne anpeilen, das fährt ruhiger
        frei_rundum = self.weit_frei and r > 0
        voraus, bremsweg, (px, py) = entlang + (420 if frei_rundum else 300) + 0.7 * abs(self.v_ist), rest, z
        if voraus <= l:
            px, py = self.ab[0] + dx * voraus / l, self.ab[1] + dy * voraus / l
        voraus -= l
        for i in range(len(self.ecken) - 1):
            if not (durch if i == 0 else self._rollt_durch(i, lage)):
                break
            a, b = self.ecken[i], self.ecken[i + 1]
            k = math.hypot(b[0] - a[0], b[1] - a[1]) or 1.0
            bremsweg += k
            if voraus > 0:
                t = min(1.0, voraus / k)
                px, py = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
                voraus -= k
        fehler = rund(math.atan2(px - c[0], py - c[1]) - lage[2] - (0.0 if r > 0 else math.pi)) if rest > 80 or durch else 0.0
        neu = DREH_NEU_FREI if frei_rundum else DREH_NEU
        if abs(fehler) > neu:
            self._stopp()
            self.dreh_versuche += 1
            if self.dreh_versuche > 6:
                self._ausweichen(jetzt, "kommt nicht auf den Weg")
                return
            self.ab = c
            self._drehen_auf(math.atan2(z[0] - c[0], z[1] - c[1]) + (0.0 if r > 0 else math.pi), jetzt)
            return
        if r < 0 and self._kann_wenden(c):
            self._stopp()
            self._naechste_ecke(jetzt)
            return
        v = max(abs(self.v_ist), abs(self.v_n) if self.motor.n else 0.0)
        if self.rang:
            vor = self._frei_strecke(r, max(5, self.rang["rand"] - 3))
        else:
            vor = self.frei_vor if r > 0 else self.frei_hinten
        halt = self._halteabstand(rest)
        frei = vor - min(v, 1.5 * self.v_max) * (jetzt - self.pts_zeit + 0.10)
        if frei < halt:
            self._stopp()
            self._phase("blockiert", jetzt)
            return
        soll = min(120 if self.rang else self.v_max, 240 if (self.eng_vorn if r > 0 else self.eng_hinten) else 9e9,
                   (frei - halt) * 0.9 + 60, bremsweg * 1.2 + 60)
        if r < 0:
            soll = min(soll, RUECK_MM_S)
        if self.eng_seitlich:
            soll = min(soll, 200)
        if durch and rest < 450:                     # vor dem Bogen langsamer
            soll = min(soll, max(250.0, 450.0 - 4.0 * max(0.0, math.degrees(self._knick(0)) - 15)))
        if self.weg_zu is not None:                  # weiter vorne steht etwas auf dem Weg
            soll = min(soll, max(100.0, (self.weg_zu - 350) * 0.8))
        if not self.sicher:
            soll = min(soll, 220)                    # nach dem Drehen: erst schneller, wenn die Lage bestätigt ist
        if abs(fehler) > 0.05:                       # nur so schnell, wie die Lenkung bis zum angepeilten Punkt noch nachkommt
            lenkt = min(LENK_K * abs(fehler), LENK_MAX * self.gier[1 if fehler > 0 else 0])
            weit = math.hypot(px - c[0], py - c[1])
            soll = min(soll, max(100.0, lenkt * weit / (2 * math.sin(min(1.5, abs(fehler)))) * max(1.0, 0.15 / abs(fehler))))
        self._regeln(r * max(60.0, soll * (1 - 0.6 * min(1.0, abs(fehler) / neu))), fehler, dt, jetzt)
        if entlang > 250:
            self.rang = None                         # aus der engen Stelle heraus
        if not self._richtung_pruefen(jetzt) and self._haengt(jetzt, r):
            self._kontakt(jetzt)

    def _halteabstand(self, rest):
        """So viel Platz bleibt vor dem Hindernis. An der Ecke hält es ohnehin, ausser es fährt dort ohne Halt weiter."""
        return 45 if self.rang else min(50 if self.eng_seitlich else HALT_MM, rest + 45)

    def _kann_wenden(self, c):
        """Rückwärts unterwegs: Ist hier genug Platz, und lohnt es sich noch?"""
        if self.wende_ab and math.hypot(c[0] - self.wende_ab[0], c[1] - self.wende_ab[1]) < 250:
            return False
        self.wende_ab = c
        return sum(self._laengen(c, self.ecken)) > RUECK_MM and self.drehung_frei(math.pi, 45)

    def _vorausplanen(self, c, lage, jetzt):
        """Während der Fahrt planen, wohin es danach geht, oder wie es um ein neues Hindernis herumkommt. So hält es nur an, wenn
        es wenden muss. True: Phase gewechselt."""
        erkundet = self["modus"] == "erkunden" and "luecke" in (self.ziel or {})
        if self.rang or self.sinn < 0 or not (erkundet or self["modus"] != "erkunden"):
            self.flug = None
            return False
        flug = self.flug
        if flug and flug.get("antwort") and jetzt >= flug["seit"] + (FLUG_RECHNEN_S if SYNCHRON else 0.0):
            self.flug = None
            neu = flug["antwort"][0]
            if neu:
                return self._umsteigen(neu, c, lage, jetzt)
        if self.flug is None and self.sicher and self.fehl == 0 and jetzt - self.flug_zuletzt > FLUG_ALLE_S:
            versperrt = self.weg_zu is not None and self.weg_zu < 2500
            if versperrt or (erkundet and (sum(self._laengen(c, self.ecken)) < FLUG_REST_MM or self._schon_gesehen())):
                self.flug_zuletzt = jetzt
                self.flug = {"seit": jetzt, "antwort": None, "arbeit": True}
                self.flug_da.set()
        return False

    def _weg_pruefen(self, lage, p):
        """Steht etwas auf dem geplanten Weg? Vergleicht ihn mit der neuen Umdrehung und merkt sich, wie weit weg."""
        ecken = list(self.ecken)
        self.weg_zu = None
        if self["phase"] != "fahren" or not ecken or self.rang:
            return
        c, teile, weit = achse(lage), [], 0.0
        for z in ecken:
            l = math.hypot(z[0] - c[0], z[1] - c[1])
            t = np.arange(0.0, l, 50.0)[:, None]
            if len(t):
                teile.append(np.column_stack((c[0] + (z[0] - c[0]) * t / l, c[1] + (z[1] - c[1]) * t / l, weit + t)))
            c, weit = z, weit + l
            if weit > 3000:
                break
        if not teile:
            return
        w = np.vstack(teile)
        w = w[(w[:, 2] > 250) & (w[:, 2] < 3000)]    # gleich vor dem Fahrzeug gilt der Kollisionsschutz
        q = in_karte(lage, p[np.hypot(p[:, 0], p[:, 1]) < 3400])
        if not len(w) or not len(q):
            return
        zu = (((w[:, None, :2] - q[None]) ** 2).sum(axis=2) < min(WEG_FREI_MM, self.weg_hart - 25) ** 2).sum(axis=1) > 1
        if zu.any():
            self.weg_zu = float(w[int(np.argmax(zu)), 2])

    def _schon_gesehen(self):
        """Ist die offene Stelle, zu der es fährt, inzwischen von unterwegs gesehen?"""
        g = (self.ziel or {}).get("rand")
        if g is None or not len(g):
            return False
        i, j = (np.floor(g[:, k] / ZELLE).astype(int) + MITTE for k in (0, 1))
        w = self.raster.w
        unbekannt = np.zeros(len(g), int)
        for a in (-2, 0, 2):
            for b in (-2, 0, 2):
                unbekannt += (w[np.clip(i + a, 0, N - 1), np.clip(j + b, 0, N - 1)] == 0)
        return float((unbekannt >= 2).mean()) < 0.3

    def _umsteigen(self, neu, c, lage, jetzt):
        """Neuer Weg aus der Planung während der Fahrt. True: Es muss anhalten, die Phase ist gewechselt."""
        if self["modus"] != "erkunden":              # um ein neues Hindernis herum
            if self.weg_zu is None or neu["art"] != "weg":
                return False
            weg = self._anschluss(neu["weg"], c)
            self.ziel, self.ecken, self.ab, self.dreh_versuche, self.weg_zu, self.weg_hart = neu["ziel"], weg, c, 0, None, HART[0]
            self._protokoll("etwas steht im Weg, fährt aussen herum")
            if abs(rund(math.atan2(weg[0][0] - c[0], weg[0][1] - c[1]) - lage[2])) < DREH_NEU_FREI:
                return False
            self._stopp()
            self._naechste_ecke(jetzt)
            return True
        if neu["art"] == "fertig":                   # alles gesehen: nicht mehr bis ans Ende fahren
            if not self._schon_gesehen():
                return False
            self._stopp()
            self._phase("planen", jetzt)
            return True
        alt, ziel = self.ziel["luecke"], neu["ziel"]
        if (math.hypot(alt[0] - ziel["luecke"][0], alt[1] - ziel["luecke"][1]) < 350 and not self._schon_gesehen()
                and self.weg_zu is None):
            return False                             # immer noch die gleiche Stelle
        weg = self._anschluss(neu["weg"], c)
        knick = abs(rund(math.atan2(weg[0][0] - c[0], weg[0][1] - c[1]) - lage[2]))
        if knick < FLUG_DREH:
            self.ziel, self.ecken, self.ab, self.dreh_versuche, self.weg_hart = ziel, weg, c, 0, HART[0]
            self._protokoll(neu["text"])
            return False
        if self._schon_gesehen():                    # hier vorne gibt es nichts mehr zu holen: gleich wenden
            self._stopp()
            self._phase("planen", jetzt)
            return True
        return False

    @staticmethod
    def _anschluss(weg, c):
        """Der neue Weg begann dort, wo es beim Planen war. Punkte, an denen es schon vorbei ist, fallen weg."""
        weg = list(weg)
        while len(weg) > 1 and math.hypot(weg[0][0] - c[0], weg[0][1] - c[1]) < 250:
            weg.pop(0)
        return weg

    def _kontakt(self, jetzt):
        """Das Fahrzeug steht an etwas an, das der LiDAR nicht sieht: merken, zurücksetzen, neu planen."""
        self._stopp()
        self.kontakte += 1
        self.kontakt_gas = None if self.gestoppt else self.gas
        lage = self.lage()
        spitze = plus(lage, (0.0, self.front + 30.0 if self.sinn > 0 else -self.heck - 30.0, 0.0))[:2]
        self.raster.kontakt(lage, self.front if self.sinn > 0 else self.heck, self.sinn)
        for alt in self.kontaktorte:                 # zwei Kontakte nebeneinander: dazwischen ist wohl eine Scheibe
            d = math.hypot(spitze[0] - alt[0], spitze[1] - alt[1])
            if 120 < d < 1000:
                self.raster.sperrlinie(alt, spitze, 300)
        self.kontaktorte.append(spitze)
        self._protokoll("steht an etwas an, das der LiDAR nicht sieht, setzt zurück")
        if self.glas is not None and self.sinn > 0:
            self.glas.fragen(lage)
        if self.kontakte > 7:
            self._heim("zu viele unsichtbare Hindernisse", jetzt)
            return
        self._rueckwaerts(180 * self.sinn, jetzt)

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
        unsichtbar = self._durchsichtig(self.lage())
        if unsichtbar and self.glas.anstehen(self.lage(), *unsichtbar):
            self._versucht()                         # ab jetzt gilt es als Glas: _glas_beachten() setzt zurück und plant neu
            self._phase("warten", jetzt)
            return
        self._ausweichen(jetzt, "Weg versperrt")

    def _ausweichen(self, jetzt, grund):
        """Etwas zurücksetzen, wenn hinten Platz ist, dann neu planen."""
        self.blockaden += 1
        self._versucht()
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
        vor, hinten = (self.frei_vor, self.frei_hinten) if self.sinn > 0 else (self.frei_hinten, self.frei_vor)
        if hinten > 130 and (vor < 110 or self.ausweich_n > 1 or "Drehen" in grund):
            self._rueckwaerts(self.sinn * min(160, hinten - 60), jetzt)
        elif vor > 190 and "Drehen" in grund:
            self._rueckwaerts(-self.sinn * min(140, vor - 80), jetzt)
        else:
            self._phase("planen", jetzt)

    def _rueckwaerts(self, weit, jetzt):
        """weit mm rückwärts, negativ: vorwärts."""
        self.rueck = {"weit": abs(weit), "sinn": -1 if weit > 0 else 1, "ab": self.lage()}
        self._phase("zurueck", jetzt)
        self._anfahren(jetzt)

    def _p_zurueck(self, dt, jetzt):
        r = self.rueck
        lage = self.lage()
        weg = math.hypot(lage[0] - r["ab"][0], lage[1] - r["ab"][1])
        if self.rang:
            frei = self._frei_strecke(r["sinn"], self.rang["rand"] - 3) + 25
        else:
            frei = self.frei_hinten if r["sinn"] < 0 else self.frei_vor
        dauer = jetzt - self.seit
        nachlauf = abs(self.v_ist) * (0.08 if self.rang else 0.25 if "danach" in r else 0.0)
        if weg + nachlauf >= r["weit"] or frei < 45 or dauer > (6.0 if "danach" in r else 3.0):
            self._stopp()
            self._phase(r.get("danach") or ("rangieren" if self.rang else "planen"), jetzt)
            return
        rest = r["weit"] - weg
        self._regeln(r["sinn"] * min(100.0 if self.rang else 170.0, rest * 1.5 + 60), rund(r["ab"][2] - lage[2]), dt, jetzt)

    def _angekommen(self, jetzt):
        self._stopp()
        self.ecken = []
        if (self.ziel or {}).get("heim"):
            self.auftrag, self.eingeparkt = None, 0
            self._drehen_auf(0.0, jetzt, danach="ziel")
            return
        self._versucht()
        c, letzter = achse(self.lage()), self.standorte[-1] if self.standorte else (1e9, 1e9)
        if math.hypot(c[0] - letzter[0], c[1] - letzter[1]) > 700:
            self._phase("ruhe", jetzt)               # hier schaut es genau hin
        else:
            self._phase("planen", jetzt, "sucht unbekannte Stellen")

    def _versucht(self):
        """Diese offene Stelle hat es angefahren. Bleibt sie unbekannt, gibt es sie nach dem zweiten Mal auf."""
        z = self.ziel or {}
        if "luecke" in z and not z.get("gezaehlt"):
            z["gezaehlt"] = True
            self.versuche.append(z["luecke"])

    def _einparken(self, jetzt):
        """Vor einer Wand kommt es vorwärts nicht ganz bis zum Startpunkt: Nach dem Wenden setzt es den Rest zurück. True: fährt."""
        if not self._steht() or not self.mess or self.mess[-1][0] < self.seit + 0.12:
            self._stopp()
            return jetzt - self.seit < 1.5
        lage = self.mess[-1][1]
        x, y = ursprung((0.0, 0.0, 0.0), lage)[:2]   # der Startpunkt, vom Fahrzeug aus gesehen
        if (abs(x) > 80 or abs(y) > 300) and self._nachfassen(lage, jetzt):
            return True
        frei = self.frei_vor if y > 0 else self.frei_hinten
        if self.eingeparkt >= 2 or not 35 < abs(y) < 300 or abs(x) > 150 or frei < 60:
            return False
        self.eingeparkt += 1
        self._rueckwaerts(-math.copysign(min(abs(y), frei - 50), y), jetzt)
        self.rueck["danach"] = "ziel"
        return True

    def _nachfassen(self, lage, jetzt):
        """Seitlich neben dem Startpunkt angekommen: einmal hindrehen und das kurze Stück fahren, wenn dort Platz zum Drehen ist."""
        ziel, c = achse((0.0, 0.0, 0.0)), achse(lage)
        dx, dy = ziel[0] - c[0], ziel[1] - c[1]
        if self.nachgefasst or not 80 < math.hypot(dx, dy) < 1500:
            return False
        w, s, k = math.atan2(dx, dy), math.sin(lage[2]), math.cos(lage[2])
        dort = np.hypot(self.pts[:, 0] - (dx * k - dy * s), self.pts[:, 1] - ACHSE_MM - (dx * s + dy * k))
        if int((dort < 270).sum()) > 1 or not self.drehung_frei(rund(w - lage[2])):
            return False
        self.nachgefasst, self.ziel, self.ab, self.ecken = True, {"heim": True}, c, [ziel]
        self.sinn, self.rang, self.dreh_versuche = 1, None, 0
        self._drehen_auf(w, jetzt)
        return True

    def _p_ziel(self, dt, jetzt):
        """Zurück am Startpunkt."""
        st = self.st
        if self._einparken(jetzt):
            return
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
        if zug == "keiner" and self.rang.setdefault("leer", 0) < 5:
            self.rang["leer"] += 1                   # nochmals mit einer neuen Umdrehung, ab dem dritten Mal ohne Reserve
            return
        self.rang["n"] += 1
        if zug == "frei":                            # steht jetzt in Fahrtrichtung
            self._naechste_ecke(jetzt, True)
        elif zug == "keiner" or self.rang["n"] > 16:
            self._ausweichen(jetzt, "zu eng zum Drehen")
        else:
            art, wert, self.rang["rand"] = zug
            self.rang["leer"] = 0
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
        for rand in (22, 14, 7) if self.rang.get("leer", 0) < 2 else (7, 0):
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
        return "keiner"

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
        w = math.atan2(b[0] - a[0], b[1] - a[1]) - r["ab"][1][2] - dreh / 2 + (0.0 if self.sinn > 0 else math.pi)
        r["ab"] = neu
        if abs(dreh) < 0.45:                         # im Bogen rutscht es etwas zur Seite, das zählt weniger
            d *= 1.0 if abs(dreh) < 0.2 else 0.4
            r["s"], r["c"], r["weg"] = r["s"] + d * math.sin(w), r["c"] + d * math.cos(w), r["weg"] + d
        if r["weg"] < 240:
            return False
        abw = math.atan2(r["s"], r["c"])
        for k in ("s", "c", "weg"):
            r[k] *= 0.6
        if abs(abw) < math.radians(11):
            r["alarm"] = None
            return False
        if r.get("alarm") is None or r["alarm"] * abw < 0:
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
        GEMESSEN.update(t=jetzt, eigen=self.eigen, offset=self.g["konfig"]["lidar_offset"])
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
        for _, lage in self.karte.suche(self.pts_echt, schaetzung, np.radians(np.arange(-180, 180, 4)), np.arange(-700, 701, 100)):
            q = self.karte.einpassen(self.pts_echt, lage, (250, 180, 120, 90, 80))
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
        self._protokoll(f"fertig, {grund}. Rollt ab {self.motor.tot * 100:.0f} %, {self.motor.steil / 1000:.1f} m/s je Gas, "
                        f"dreht ab {self.dreher.tot * 100:.0f} %, {math.degrees(self.dreher.steil):.0f} Grad/s, "
                        f"Lenken {self.gier[0]:.1f}/{self.gier[1]:.1f}, Kontakte {self.kontakte}")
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
        self._aus()
        st.ek = None
        name = self._abschliessen("fertig" in text)
        if name:
            text += f" Gesamtkarte gespeichert: {name}."
        st.meldung = text
        st.protokoll.schreiben(text, st, client)

    def _aus(self, neutral=True):
        """Hält an und merkt sich, wie das Fahrzeug auf diesem Boden fährt."""
        self.an = False
        if neutral:
            self.st._alles_neutral()
        self._schief_merken()
        if self.motor.n or self.dreher.n:
            GELERNT.update({n: copy.deepcopy(getattr(self, n)) for n in ("motor", "dreher", "gier", "gas_ab", "dreh_ab", "dreh_geht", "auslauf_s")})
        if self.diag:
            try:
                self.diag.close()
            except OSError:
                pass
            self.diag = None

    # ---- Aufzeichnung zum Nachschauen, falls etwas schiefgeht ----

    def _diag_oeffnen(self):
        try:
            name = {"Rückkehr": "rueckkehr", "Automation": "ablauf"}.get(self.NAME, "erkundung") + self.g["datetime"].now().strftime("_%Y%m%d_%H%M%S.csv")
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
# Bild der Gesamtkarte: Boden, Wände, gefahrener Weg, Standorte, Massstab
# =====================================================================

def raumbild(punkte, standorte, bahn, frei, schrift):
    """PNG wie die Ansicht «Gesamtkarte» der App, zusätzlich mit der freien Bodenfläche. frei: (Feld, i0, j0) in Zellen."""
    import io
    from PIL import Image, ImageDraw
    p = np.array([k[:2] for k in punkte] + [k for k in bahn] + [(0.0, 0.0)])
    x0, y0 = np.floor(p.min(axis=0) / 1000 - 0.3) * 1000
    x1, y1 = np.ceil(p.max(axis=0) / 1000 + 0.3) * 1000
    m = min(0.16, 3600 / max(x1 - x0, y1 - y0))      # Pixel pro mm: 1 m sind höchstens 160 Pixel
    kopf, rand = 96, 40
    breite, hoehe = max(760, int((x1 - x0) * m) + 2 * rand), int((y1 - y0) * m) + kopf + 2 * rand + 40
    links = (breite - (x1 - x0) * m) / 2
    X = lambda x: links + (x - x0) * m
    Y = lambda y: kopf + rand + (y1 - y) * m
    bild = Image.new("RGB", (breite, hoehe), "#f3f4f6")
    # Boden
    f, i0, j0 = frei
    if f.size:
        boden = Image.fromarray((f.T[::-1] * 255).astype(np.uint8))
        boden = boden.resize((max(1, round(f.shape[0] * ZELLE * m)), max(1, round(f.shape[1] * ZELLE * m))), Image.BILINEAR)
        boden = boden.point(lambda v: 255 if v > 127 else 0)
        bild.paste("#ffffff", (round(X(i0 * ZELLE)), round(Y((j0 + f.shape[1]) * ZELLE))), boden)
    z = ImageDraw.Draw(bild)
    klein, gross = schrift(20), schrift(30)

    def text(ort, t, farbe, f, anker=None):
        try:
            z.text(ort, t, fill=farbe, font=f, anchor=anker)
        except ValueError:                           # einfache Ersatzschrift kennt keine Ausrichtung
            z.text(ort, t, fill=farbe, font=f)

    for meter in range(int(x0 // 1000), int(x1 // 1000) + 1):
        z.line((X(meter * 1000), Y(y0), X(meter * 1000), Y(y1)), fill="#dfe3e8")
    for meter in range(int(y0 // 1000), int(y1 // 1000) + 1):
        z.line((X(x0), Y(meter * 1000), X(x1), Y(meter * 1000)), fill="#dfe3e8")
    if len(bahn) > 1:
        z.line([(X(a), Y(b)) for a, b in bahn], fill="#2f7de1", width=3, joint="curve")
    r = 2.5
    for k in punkte:
        a, b = X(k[0]), Y(k[1])
        z.ellipse((a - r, b - r, a + r, b + r), fill="#111827")
    for a, b, c, d in glas.der_karte(standorte):
        z.line((X(a), Y(b), X(c), Y(d)), fill=glas.FARBE, width=7)
        text((X((a + c) / 2) + 12, Y((b + d) / 2)), "Glas", glas.FARBE, klein, "lm")
    for nr, st in enumerate(standorte):
        a, b = X(st["x"]), Y(st["y"])
        z.ellipse((a - 14, b - 14, a + 14, b + 14), fill="#1a9c5b" if nr == 0 else "#2f7de1", outline="white", width=2)
        text((a, b), str(nr + 1), "white", klein, "mm")
    text((rand, 18), "Gesamtkarte", "#111827", gross)
    text((rand, 58), f"{len(standorte)} Standort{'e' if len(standorte) != 1 else ''}, {float(f.sum()) * (ZELLE / 1000) ** 2:.0f} m² Boden, "
         "Raster 1 m, grün: Start", "#4b5563", klein)
    y = hoehe - 34
    z.line((rand, y, rand + 1000 * m, y), fill="#111827", width=5)
    text((rand + 1000 * m + 12, y), "1 m", "#111827", klein, "lm")
    aus = io.BytesIO()
    bild.save(aus, "PNG")
    return aus.getvalue()


# =====================================================================
# Anschluss an fahrzeug.py
# =====================================================================

EINSTELLUNGEN = {
    "erkunden_max": (25, 2, 40, 1, "Erkundung höchstens", "Standorte", "Fahren"),
    "erkunden_reichweite": (30, 3, 45, 1, "Erkundung vom Startpunkt höchstens", "m", "Fahren"),
    "geradeaus": (0.0, -0.3, 0.3, 0.01, "Geradeaus-Korrektur vorwärts (minus: links weniger)", "%", "Fahren"),
    "geradeaus_rueck": (0.0, -0.3, 0.3, 0.01, "Geradeaus-Korrektur rückwärts", "%", "Fahren"),
}


def einst(g, name):
    """Eigene Einstellung. Rückkehr und Automation fahren auch, wenn die Erkundung nicht angeschlossen ist."""
    return g["konfig"].werte.get(name, EINSTELLUNGEN[name][0])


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
    neu.update(EINSTELLUNGEN)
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

    # Geradeaus-Korrektur: Bei gleichem Gas zieht das Fahrzeug zur Seite. Sie wirkt erst am Reglersignal, Fahrspur, Anzeige und
    # Rückkehr rechnen weiter mit dem gewollten Fahrbefehl.
    Regler = g["Regler"]
    alt_ausgeben, paar = Regler._ausgeben, {}

    def _ausgeben(self, wert):
        paar[self.name] = self
        a, b = self.ist, paar.get("A2" if self.name == "A1" else "A1", self).ist
        sinn = 1 if a + b > 0 else -1
        d = VERSATZ[sinn] if VERSATZ else konfig.werte.get("geradeaus" if sinn > 0 else "geradeaus_rueck") or 0.0
        if wert and d and self.tipp_phase is None:
            rollen = abs(a + b) / max(1e-6, abs(a) + abs(b))                 # 1: beide Seiten gleich, 0: Drehen auf der Stelle
            v = d / 2 * rollen * (konfig["regler_voll"] - konfig["anlauf"])
            v = (v if self.name == "A1" else -v) * (-1 if self.invertiert else 1)                    # A1: links
            wert = max(0.0, wert + v) if wert > 0 else min(0.0, wert + v)
        alt_ausgeben(self, wert)
    Regler._ausgeben = _ausgeben

    # Beide Regler sind auf F/R gesteckt (kein Jumper in der oberen Reihe). Der Doppeltipp für F/B/R stösst dann vor jedem
    # Rückwärtssignal eine Seite 0,1 s lang mit 30 % an und hält sie danach 0,1 s auf: Das Fahrzeug dreht sich beim Losfahren
    # zur Seite. Neuere Programmstände haben dafür eine Einstellung, dort ist er schon aus.
    if "doppeltipp" not in schema:
        g["DOPPELTIPP"] = False

    # Export «PNG» der App: das gleiche Bild wie in der gespeicherten Datei, auch während der Fahrt
    alt_handler = g.get("handler_erstellen")
    if alt_handler:
        def handler_erstellen(steuerung):
            Basis = alt_handler(steuerung)

            class Handler(Basis):
                def _karte_export(self, art):
                    ek, karte = steuerung.ek, steuerung.gesamtkarte
                    zusatz = None
                    if isinstance(ek, Erkunder) and ek.standorte:
                        zusatz = (list(ek.bahn), ek.boden(), "raumkarte_" + g["datetime"].now().strftime("%Y%m%d_%H%M%S"))
                    elif LETZTE and LETZTE["version"] == karte.version:
                        zusatz = LETZTE["zusatz"]
                    if art != "png" or not zusatz:
                        Basis._karte_export(self, art)
                        return
                    with karte.lock:
                        punkte, standorte = list(karte.punkte), list(karte.standorte)
                    try:
                        inhalt = raumbild(punkte, standorte, zusatz[0], zusatz[1], g["_schrift"])
                    except Exception:                # dann eben das einfache Bild
                        Basis._karte_export(self, art)
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(inhalt)))
                    self.send_header("Content-Disposition", f'attachment; filename="{zusatz[2]}.png"')
                    self.end_headers()
                    self.wfile.write(inhalt)
            return Handler
        g["handler_erstellen"] = handler_erstellen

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


import glas                     # am Schluss, weil glas.py diese Datei braucht
