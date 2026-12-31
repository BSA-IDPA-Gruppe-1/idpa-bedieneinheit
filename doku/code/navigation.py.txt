# -*- coding: utf-8 -*-
"""Navigation für die Automationen: der Wand entlang, Wegsuche, Lage aus dem LiDAR (IDPA Gruppe 1, mit KI-Unterstützung).

Lagen sind (x, y in mm, Winkel rad im Uhrzeigersinn ab +y), Punkte (x, y) mit x rechts und y vorne.
Eine Lage in der Karte ist immer: Ursprung + Fahrspur. Die Fahrspur ist nur geschätzt (keine Radsensoren),
der Vergleich des Scans mit der Karte verschiebt darum laufend den Ursprung.
"""
import heapq
import math
import threading
import time

import erkundung
import glas

try:
    import numpy as np
except ImportError:             # Meldung erst beim Start einer Funktion
    np = None

SYNCHRON = False                # nur für die Simulation: ohne eigenen Faden rechnen

ZELLE_MM = 50                   # Raster der Wegsuche
HART_MM = 200                   # so nah am Hindernis führt kein Weg durch (halbe Breite plus Rand)
WEICH_MM = 350                  # näher ist erlaubt, aber teurer
STRECKE_FREI_MM = 160           # aufgenommene Strecke gilt näher als versperrt
AUSWEICHEN_MM = 230             # so viel Abstand, wenn das Fahrzeug an einer engen Stelle hängen blieb
HIER_MM = 110                   # so nah an einem Punkt der Strecke ist das Fahrzeug dort
DURCH_MM = 125                  # so knapp neben einem Hindernis geht es nur, wenn kein Umweg frei ist
STRECKE_ENG_MM = 100            # ausser sie führte schon damals so nah vorbei
RASTER_MAX = 240                # höchstens 12 x 12 m
KOERPER_MM = 100                # nähere Punkte gehören zum Fahrzeug selbst
ORTEN_WEG_MM = 300              # nach so viel Weg oder Drehung den Scan neu vergleichen
ORTEN_WINKEL = math.radians(15)
BILD_ABSTAND_MM = 700           # so weit vom letzten Bild: Scan in die Karte aufnehmen
SICHT_MM = 4000                 # weiter entfernte Punkte sind für die Karte zu ungenau
START_MM = 500                  # so weit neben dem Anfang einer Strecke darf das Fahrzeug stehen
START_WINKEL = math.radians(35)
START_TREFFER = 0.62            # so viel des Scans muss am Anfang auf der Karte liegen (falsche Lagen: unter 0,6)
PUNKT_MM = 50                   # Abstand der Punkte einer aufgenommenen Strecke


def rund(winkel):
    """Winkel auf -180 bis 180 Grad (rad)."""
    return (winkel + math.pi) % (2 * math.pi) - math.pi


def plus(ursprung, lage):
    """Lage, die vom Ursprung aus gesehen bei lage liegt."""
    x, y, a = ursprung
    c, s = math.cos(a), math.sin(a)
    return (x + lage[0] * c + lage[1] * s, y - lage[0] * s + lage[1] * c, a + lage[2])


def ursprung_aus(karte, spur):
    """Ursprung, mit dem plus(ursprung, spur) die Lage karte ergibt."""
    a = karte[2] - spur[2]
    c, s = math.cos(a), math.sin(a)
    return (karte[0] - spur[0] * c - spur[1] * s, karte[1] + spur[0] * s - spur[1] * c, a)


def in_karte(lage, punkte):
    """Punkte im Fahrzeug -> Punkte in der Karte."""
    p = np.asarray(punkte, float).reshape(-1, 2)
    c, s = math.cos(lage[2]), math.sin(lage[2])
    return np.column_stack((lage[0] + p[:, 0] * c + p[:, 1] * s, lage[1] - p[:, 0] * s + p[:, 1] * c))


def ausduennen(punkte, mm=40):
    """Höchstens ein Punkt pro Zelle."""
    p = np.asarray(punkte, float).reshape(-1, 2)
    z = np.round(p / mm).astype(np.int64)
    _, i = np.unique(z[:, 0] * 2 ** 31 + z[:, 1], return_index=True)
    return p[np.sort(i)]


def zur_spur(ursprung, punkte):
    """Punkte der Karte -> Punkte der Fahrspur, die Umkehrung von plus()."""
    p = np.asarray(punkte, float).reshape(-1, 2) - ursprung[:2]
    c, s = math.cos(ursprung[2]), math.sin(ursprung[2])
    return np.column_stack((p[:, 0] * c - p[:, 1] * s, p[:, 0] * s + p[:, 1] * c))


def laenge(punkte):
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(punkte, punkte[1:]))


def ohne_schleifen(punkte, nah=120):
    """Kürzt einen Weg: Kommt er später wieder an derselben Stelle vorbei, fällt die Schleife dazwischen weg.
    Gibt Punkte mit gleichem Abstand (PUNKT_MM) zurück."""
    p = np.asarray(punkte, float).reshape(-1, 2)
    weg, i = [p[0]], 0
    while i < len(p) - 1:
        wieder = np.flatnonzero(np.hypot(p[i + 1:, 0] - p[i, 0], p[i + 1:, 1] - p[i, 1]) < nah)
        i += int(wieder[-1]) + 1 if len(wieder) else 1
        if np.hypot(*(p[i] - weg[-1])) > 1:
            weg.append(p[i])
    w = np.array(weg)
    s = np.concatenate(([0.0], np.cumsum(np.hypot(*np.diff(w, axis=0).T))))
    t = np.linspace(0, s[-1], max(2, round(s[-1] / PUNKT_MM) + 1))
    return np.column_stack((np.interp(t, s, w[:, 0]), np.interp(t, s, w[:, 1])))


def begradigen(weg, karte, frei=230, neben=200, weit=50):
    """Schneidet Kehren und Schlenker ab. Die neue Strecke bleibt höchstens «neben» mm neben der gefahrenen, denn dort war
    sicher Platz, und hält «frei» mm Abstand zu allem, was der LiDAR sah."""
    p = np.asarray(weg, float)
    aus, i = [p[0]], 0
    while i < len(p) - 1:
        ziel = i + 1
        for j in range(min(len(p) - 1, i + weit), i + 1, -1):
            n = max(2, int(np.hypot(*(p[j] - p[i])) / PUNKT_MM) + 1)
            linie = p[i] + (p[j] - p[i]) * np.linspace(0, 1, n)[:, None]
            if (_abstand(linie, p[i:j + 1]) < neben).all() and (not len(karte) or (_abstand(linie[1:-1], karte) >= frei).all()):
                ziel = j
                break
        aus.append(p[ziel])
        i = ziel
    w = np.array(aus)
    s = np.concatenate(([0.0], np.cumsum(np.hypot(*np.diff(w, axis=0).T))))
    t = np.linspace(0, s[-1], max(2, round(s[-1] / PUNKT_MM) + 1))
    return np.column_stack((np.interp(t, s, w[:, 0]), np.interp(t, s, w[:, 1])))


def _ohne_koerper(punkte):
    p = np.asarray(punkte, float).reshape(-1, 2)
    return p[np.hypot(p[:, 0], p[:, 1]) > KOERPER_MM]


# ---------- Der Wand entlang ----------

def wand_messen(punkte, seite, abstand):
    """Gerade durch die Wand auf einer Seite (1 rechts, -1 links). Gibt (Abstand mm, Winkel rad der Wand
    zur Fahrtrichtung, plus = Wand läuft nach rechts) zurück oder None, wenn dort keine gerade Wand ist."""
    p = _ohne_koerper(punkte)
    w = np.degrees(np.arctan2(p[:, 0] * seite, p[:, 1]))
    p = p[(w > 35) & (w < 115) & (p[:, 0] * seite < abstand + 500)]
    if len(p) < 12:
        return None
    for grenze in (120, 50, 30):
        x, y = p[:, 0], p[:, 1]
        if len(p) < 12 or y.max() - y.min() < 200:
            return None
        steigung, achse = np.polyfit(y, x, 1)
        p = p[np.abs(x - (steigung * y + achse)) < grenze]
    if len(p) < 12 or p[:, 1].max() < 80 or abs(steigung) > 1:
        return None
    return abs(achse) / math.hypot(1, steigung), math.atan(steigung)


def wand_richtung(punkte, seite, halbbreite, weit):
    """Ohne gerade Wand (Ecken): die Richtung am nächsten bei der Wandseite, in der ein Streifen frei ist.
    Grad, plus = rechts, oder None."""
    p = _ohne_koerper(punkte)
    grade = np.arange(100, -181, -5) * seite
    r = np.radians(grade)
    vor = np.outer(np.sin(r), p[:, 0]) + np.outer(np.cos(r), p[:, 1])
    quer = np.abs(np.outer(np.cos(r), p[:, 0]) - np.outer(np.sin(r), p[:, 1]))
    frei = ((vor > 0) & (vor < weit) & (quer < halbbreite)).sum(axis=1) < 2
    return float(grade[np.argmax(frei)]) if frei.any() else None


# ---------- Wegsuche (A*) ----------

def weg_suchen(start, ziel, hindernisse):
    """Weg von start nach ziel um die Hindernisse herum. Punkte alle 5 cm oder None."""
    h = np.asarray(hindernisse, float).reshape(-1, 2)
    mitte = (np.array(start[:2], float) + np.array(ziel[:2], float)) / 2
    spanne = np.abs(np.array(ziel[:2], float) - np.array(start[:2], float)).max() / 2 + 2500
    n = min(RASTER_MAX, int(2 * spanne / ZELLE_MM))
    ecke = mitte - n * ZELLE_MM / 2

    def zelle(p):
        return tuple(((np.array(p[:2], float) - ecke) / ZELLE_MM).astype(int))
    s, z = zelle(start), zelle(ziel)
    if not all(0 <= k < n for k in s + z):
        return None
    kosten = np.zeros((n, n))
    c = ((h - ecke) / ZELLE_MM).astype(int)
    rand = int(WEICH_MM / ZELLE_MM) + 1
    c = np.unique(c[((c >= -rand) & (c < n + rand)).all(axis=1)], axis=0)
    r = np.arange(-rand, rand + 1)
    dx, dy = (q.ravel() for q in np.meshgrid(r, r))
    d = np.hypot(dx, dy) * ZELLE_MM
    for grenze, wert in ((WEICH_MM, 1.5), ((HART_MM + WEICH_MM) / 2, 4.0), (HART_MM, np.inf)):
        m = d <= grenze
        x, y = (c[:, 0:1] + dx[m]).ravel(), (c[:, 1:2] + dy[m]).ravel()
        ok = (x >= 0) & (y >= 0) & (x < n) & (y < n)
        kosten[x[ok], y[ok]] = wert
    # Steht das Fahrzeug schon nah an einer Wand, darf es von dort wegfahren
    gx, gy = np.ogrid[:n, :n]
    nah = np.hypot(gx - s[0], gy - s[1]) * ZELLE_MM <= 300
    kosten[nah & np.isinf(kosten)] = 12.0
    if np.isinf(kosten[z]):                 # Ziel zu nah am Hindernis: nächste freie Zelle, höchstens 30 cm
        frei = np.where(np.isinf(kosten), np.inf, np.hypot(gx - z[0], gy - z[1]))
        z = tuple(int(k) for k in np.unravel_index(np.argmin(frei), frei.shape))
        if frei[z] * ZELLE_MM > 300:
            return None
        ziel = ecke + (np.array(z) + 0.5) * ZELLE_MM
    k = kosten.tolist()
    nachbarn = [(a, b, math.hypot(a, b)) for a in (-1, 0, 1) for b in (-1, 0, 1) if a or b]
    offen, wert, her = [(0.0, s)], {s: 0.0}, {}
    zu = set()
    while offen:
        _, p = heapq.heappop(offen)
        if p in zu:
            continue
        if p == z:
            break
        zu.add(p)
        for a, b, l in nachbarn:
            q = (p[0] + a, p[1] + b)
            if not (0 <= q[0] < n and 0 <= q[1] < n) or q in zu:
                continue
            g = wert[p] + l * (1 + k[q[0]][q[1]])
            if g < wert.get(q, math.inf):
                wert[q], her[q] = g, p
                heapq.heappush(offen, (g + math.hypot(q[0] - z[0], q[1] - z[1]), q))
    else:
        return None
    weg = [z]
    while weg[-1] != s:
        weg.append(her[weg[-1]])
    w = ecke + (np.array(weg[::-1], float) + 0.5) * ZELLE_MM
    w[0], w[-1] = start[:2], ziel[:2]
    if len(w) > 4:                          # Treppenstufen des Rasters glätten
        g = w.copy()
        g[1:-1] = (w[:-2] + w[1:-1] + w[2:]) / 3
        w = g
    return [(float(x), float(y)) for x, y in w]


def einsehbar(ziel, standorte, karte):
    """Liegt der Punkt im vermessenen Raum? Von einem Standort aus muss er frei sichtbar sein und dahinter eine Wand kommen."""
    k = np.asarray(karte, float).reshape(-1, 2)
    for x, y in standorte:
        dx, dy = ziel[0] - x, ziel[1] - y
        weit = math.hypot(dx, dy)
        if weit < 100:
            return True
        ux, uy = dx / weit, dy / weit
        vor = (k[:, 0] - x) * ux + (k[:, 1] - y) * uy
        quer = np.abs((k[:, 0] - x) * uy - (k[:, 1] - y) * ux)
        if not ((vor > KOERPER_MM) & (vor < weit) & (quer < 40)).sum() > 1 and ((vor >= weit) & (quer < 60 + 0.03 * vor)).any():
            return True
    return False


class Lotse:
    """Weiss, wo das Fahrzeug in einer Karte steht, und sucht den Weg. Rechnet in einem eigenen Faden,
    damit der Regeltakt nie wartet.

    ziel:     fährt zu einem Punkt der Karte
    strecke:  folgt aufgenommenen Punkten und umfährt neue Hindernisse
    aufnahme: der Bediener fährt, gespeichert werden Weg und Karte"""

    def __init__(self, st, m, karte, ursprung=(0.0, 0.0, 0.0), ziel=None, strecke=None, aufnahme=False, punkte=None):
        self.st, self.lage_bestimmen = st, m["lage_bestimmen"]
        self.karte = ausduennen(karte)
        self.ursprung = tuple(ursprung)
        self.ziel, self.aufnahme = ziel, aufnahme
        self.strecke = np.asarray(strecke, float) if strecke is not None else None
        self.strecke_frei = None            # so viel Platz braucht jeder Punkt der Strecke
        self.fort = 0                       # so weit auf der Strecke
        self.umweg = None                   # Stelle der Strecke hinter dem Hindernis
        self.weg = None                     # [(x, y)] in der Karte, None: kein Weg
        self.weg_nr = 0
        self.anfrage = 0                    # Nummer der letzten verlangten Ortung im Stillstand
        self.antwort = (0, False)           # (Nummer, gelungen)
        self.fehl = 0                       # misslungene Ortungen nacheinander
        self.geortet = bool(aufnahme)
        self.bilder = [self.lage()[:2]]
        self.letzte_ortung = tuple(st.spur_pose)
        self.gesehen = []                   # [(Zeit, Punkte)] der letzten Sekunden
        self.punkte = list(punkte or [(0.0, 0.0)]) if aufnahme else []
        self.roh = []                       # Fahrspur seit der letzten Ortung
        self.unsicher_mm = 0.0
        self.geschaetzt_mm = self.gemessen_mm = 0.0   # gleiche Fahrten: nach der Fahrspur und laut LiDAR
        self.scan_vorher = None
        self.rahmen = 0                     # zählt, wie oft die Karte gedreht wurde
        self.fehler = None
        self.an = True
        if not SYNCHRON:
            threading.Thread(target=self._lauf, daemon=True).start()

    def stopp(self):
        self.an = False

    def lage(self):
        return plus(self.ursprung, self.st.spur_pose)

    def _lauf(self):
        while self.an:
            try:
                self._runde()
            except Exception as e:
                self.fehler = str(e) or type(e).__name__
                self.weg = None
            time.sleep(0.1)

    def _runde(self):
        st = self.st
        with st.lock:
            if st.fahrspur.ausrichtung.wartet:       # LiDAR eben neu ausgerichtet, neue Umdrehungen abwarten
                return
            anfrage, spur = self.anfrage, tuple(st.spur_pose)
            scan = st.lidar.scan_punkte()
            ruhig = abs(st.links.ist - st.rechts.ist) < 0.12     # beim Drehen ist der Scan verzerrt
            if self.aufnahme and (not self.roh or math.hypot(spur[0] - self.roh[-1][0], spur[1] - self.roh[-1][1]) >= 20):
                self.roh.append(spur)
        scan = _ohne_koerper(scan)
        if len(scan):                       # Streupunkte an Kanten versperren sonst den Weg
            scan = scan[np.argsort(np.arctan2(scan[:, 0], scan[:, 1]))]
            scan, self.scan_vorher = scan[erkundung.glaubwuerdig(scan, self.scan_vorher)], scan
        alt = self.letzte_ortung
        weit = math.hypot(spur[0] - alt[0], spur[1] - alt[1]) >= ORTEN_WEG_MM or abs(spur[2] - alt[2]) >= ORTEN_WINKEL
        if anfrage != self.antwort[0] or (ruhig and weit):
            ok = self._orten(scan, spur)
            self.antwort = (anfrage, ok)
        if self.aufnahme:
            return
        if self.geortet:
            self._planen(scan, plus(self.ursprung, spur))

    # ---------- Wo steht das Fahrzeug? ----------

    def _orten(self, scan, spur):
        with self.st.lock:
            rahmen, schaetzung = self.rahmen, plus(self.ursprung, spur)
        gedreht = spur[2] - self.letzte_ortung[2]
        nah = self.karte[np.hypot(self.karte[:, 0] - schaetzung[0], self.karte[:, 1] - schaetzung[1]) < 6000]
        lage = None
        # Zuletzt sicher erkannt und wenig gedreht: ein Versuch genügt, das spart zwei Drittel der Rechenzeit
        versuche = [(0.0, (0,))] if self.geortet and not self.fehl and abs(gedreht) < math.radians(25) else []
        # Beim Drehen rutscht das Fahrzeug: nach grossen Drehungen auch kleinere Winkel versuchen
        versuche += [(a, (-20, 0, 20)) for a in ((0.0, -0.3, 0.25) if abs(gedreht) > math.radians(40) else (0.0,))]
        for anteil, winkel in versuche:
            versuch = (schaetzung[0], schaetzung[1], schaetzung[2] + anteil * gedreht)
            lage = self.lage_bestimmen(scan, nah, versuch, winkel) if len(nah) else None
            if lage and not self.geortet and not self._start_sicher(lage, schaetzung, scan, nah):
                lage = None
            if lage:
                break
        with self.st.lock:
            if rahmen != self.rahmen:       # die Karte wurde inzwischen gedreht
                return False
            alt = self.ursprung
            if lage:
                vorher = plus(alt, self.letzte_ortung)
                self.geschaetzt_mm += math.hypot(spur[0] - self.letzte_ortung[0], spur[1] - self.letzte_ortung[1])
                self.gemessen_mm += math.hypot(lage[0] - vorher[0], lage[1] - vorher[1])
                self.ursprung = ursprung_aus(lage, spur)
                self.fehl = 0
                self.geortet = True
            else:
                self.fehl += 1
                if self.aufnahme:
                    self.unsicher_mm += math.hypot(spur[0] - self.letzte_ortung[0], spur[1] - self.letzte_ortung[1])
            self.letzte_ortung = spur
            if self.aufnahme:
                self._ablegen(alt)
        if lage and min(math.hypot(lage[0] - x, lage[1] - y) for x, y in self.bilder) > BILD_ABSTAND_MM:
            karte = ausduennen(np.vstack((self.karte, in_karte(lage, scan[np.hypot(scan[:, 0], scan[:, 1]) < SICHT_MM]))))
            with self.st.lock:
                if rahmen == self.rahmen:
                    self.bilder.append(lage[:2])
                    self.karte = karte
        return lage is not None

    def _start_sicher(self, lage, schaetzung, scan, karte):
        """Vor dem Losfahren strenger: Rechteckige Räume sehen von mehreren Orten ähnlich aus."""
        if self.strecke is not None and (math.hypot(lage[0] - schaetzung[0], lage[1] - schaetzung[1]) > START_MM
                                         or abs(rund(lage[2] - schaetzung[2])) > START_WINKEL):
            return False
        return float((_abstand(in_karte(lage, scan), karte) < 80).mean()) >= START_TREFFER

    def _ablegen(self, alt):
        """Weg seit der letzten Ortung speichern, die Korrektur gleichmässig verteilt."""
        n = len(self.roh)
        for i, s in enumerate(self.roh):
            a, b, t = plus(alt, s), plus(self.ursprung, s), (i + 1) / n
            p = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
            if math.hypot(p[0] - self.punkte[-1][0], p[1] - self.punkte[-1][1]) >= PUNKT_MM:
                self.punkte.append(p)
        self.roh = []

    def neuer_ursprung(self):
        """Die Fahrspur beginnt gleich neu bei null (Aufruf vorher, mit gesperrtem st.lock)."""
        if self.aufnahme:
            self._ablegen(self.ursprung)
        self.ursprung = self.lage()
        self.letzte_ortung = (0.0, 0.0, 0.0)

    def gedreht(self, abw, am_start):
        """Der LiDAR ist neu ausgerichtet, das Fahrzeug schaut abw (rad) weiter nach rechts als gedacht (mit gesperrtem st.lock).
        am_start: Die Fahrspur steht noch auf null, dann steckt die Drehung im Ursprung."""
        if am_start:
            self.ursprung = (self.ursprung[0], self.ursprung[1], self.ursprung[2] + abw)
        else:
            x, y, a = self.letzte_ortung
            self.letzte_ortung = (x, y, a + abw)
        self.scan_vorher = None

    def ab_hier_neu(self, abw):
        """Eine Aufnahme begann mit verdrehtem LiDAR: Karte und Weg so drehen, dass das Fahrzeug am Anfang nach vorne schaute."""
        null = (0.0, 0.0, abw)
        self.rahmen += 1
        self.karte = zur_spur(null, self.karte)
        self.punkte = [tuple(p) for p in zur_spur(null, self.punkte).tolist()]
        self.bilder = [tuple(p) for p in zur_spur(null, self.bilder).tolist()]
        self.ursprung = ursprung_aus(plus(ursprung_aus((0.0, 0.0, 0.0), null), self.lage()), self.st.spur_pose)

    # ---------- Wohin? ----------

    def _planen(self, scan, lage):
        jetzt = time.monotonic()
        sicht = in_karte(lage, scan)
        if not self.gesehen or jetzt - self.gesehen[-1][0] > 1.0:
            self.gesehen = [g for g in self.gesehen if jetzt - g[0] < 8.0] + [(jetzt, sicht)]
        if getattr(self.st, "glas", None) and self.st.glas.liste:        # Glasscheiben sieht der LiDAR nicht
            sicht = np.vstack((sicht, in_karte(self.ursprung, glas.punkte(self.st.glas.linien()[0]))))
        nah = np.vstack([sicht] + [g[1] for g in self.gesehen])
        if self.strecke is None:
            weg = weg_suchen(lage, self.ziel, np.vstack((self.karte, nah)))
        else:
            weg = self._strecke_planen(lage, sicht, nah)
        self.weg = weg
        self.weg_nr += 1

    def _strecke_planen(self, lage, sicht, nah):
        s = self.strecke
        if self.strecke_frei is None:       # wo es schon bei der Aufnahme eng war, darf es wieder so eng sein
            self.strecke_frei = np.clip(_abstand(s, self.karte) - 60, STRECKE_ENG_MM, STRECKE_FREI_MM)
        if self.umweg is not None and math.hypot(*(s[self.umweg] - lage[:2])) < 200:
            self.fort, self.umweg = self.umweg, None
        if self.umweg is None:
            weit = np.hypot(s[self.fort:, 0] - lage[0], s[self.fort:, 1] - lage[1])
            hier = np.flatnonzero(weit < HIER_MM)
            self.fort += int(hier[-1]) if len(hier) else int(np.argmin(weit[:12]))
            vor = slice(self.fort + 1, self.fort + 24)
            if not len(s[vor]) or (_abstand(s[vor], sicht) >= self.strecke_frei[vor]).all():
                return [tuple(p) for p in s[self.fort:self.fort + 60].tolist()]
        # Hindernis auf der Strecke: dahinter wieder einsteigen
        ab = self.fort + 1
        d = _abstand(s[ab:ab + 80], nah)
        zu = np.flatnonzero(d < self.strecke_frei[ab:ab + 80])
        if not len(zu):
            self.umweg = None
            return [tuple(p) for p in s[self.fort:self.fort + 60].tolist()]
        for j in range(int(zu[0]) + 1, len(d)):
            if d[j:j + 4].min() >= HART_MM + ZELLE_MM:
                weg = weg_suchen(lage, s[ab + j], nah)
                if weg:
                    self.umweg = ab + j
                    return weg + [tuple(p) for p in s[ab + j + 1:ab + j + 10].tolist()]
        # Kein Umweg: Passt das Fahrzeug knapp durch, gilt die Strecke, denn hier fuhr es schon einmal
        if d.min() >= DURCH_MM:
            return [tuple(p) for p in s[self.fort:self.fort + 60].tolist()]
        return None

    def ueberspringen(self):
        """An dieser Stelle kommt es nicht näher heran: beim letzten Punkt in der Nähe weitermachen. False: Es gibt keinen."""
        s = self.strecke
        if s is None or self.umweg is not None:
            return False
        x, y, _ = self.lage()
        nah = np.flatnonzero(np.hypot(s[self.fort:self.fort + 40, 0] - x, s[self.fort:self.fort + 40, 1] - y) < 350)
        if not len(nah) or nah[-1] < 3 or self.fort + int(nah[-1]) >= len(s) - 3:
            return False
        self.fort += int(nah[-1])
        return True

    def ausweichen(self):
        """Hier ging es früher knapp vorbei, jetzt reicht der Platz nicht: das nächste Stück mit mehr Abstand umfahren."""
        if self.strecke_frei is not None:
            self.strecke_frei[self.fort + 1:self.fort + 30] = AUSWEICHEN_MM

def _abstand(a, b):
    """Kleinster Abstand jedes Punkts aus a zu den Punkten b (über 1 m genügt ungefähr).
    In Stücken, damit Speicher und Zeit auch bei langen Wegen und grossen Karten reichen."""
    if not len(a) or not len(b):
        return np.full(len(a), np.inf)
    teile = []
    for i in range(0, len(a), 100):
        t = a[i:i + 100]
        nah = b[((b > t.min(axis=0) - 1000) & (b < t.max(axis=0) + 1000)).all(axis=1)] if len(b) > 3000 else b
        teile.append(np.sqrt(((t[:, None, :] - nah[None, :, :]) ** 2).sum(axis=2)).min(axis=1) if len(nah) else np.full(len(t), 1000.0))
    return np.concatenate(teile)
