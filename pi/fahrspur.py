# -*- coding: utf-8 -*-
"""Fahrspur und Tempo aus dem LiDAR (IDPA Gruppe 1, mit KI-Unterstützung).

Das Fahrzeug hat keine Radsensoren. Aus den Reglersignalen allein ist nur ungenau bekannt, wie weit es fährt.
Hier wird jede Umdrehung des LiDAR (10 pro Sekunde) mit den Umdrehungen vorher verglichen. Daraus folgen
  Spurmesser: die Lage seit dem Startpunkt, das Tempo und die Drehrate, auch beim Fahren von Hand,
  Antrieb:    so viel Gas, dass Rückkehr und Automation das gewünschte Tempo wirklich fahren,
  Ausrichtung: ob der LiDAR dorthin schaut, wohin das Fahrzeug fährt. Ist er verdreht, korrigiert sie die Einstellung.
Ohne LiDAR gilt die Schätzung aus den Reglersignalen, mit den Faktoren, die vorher gelernt wurden.
"""
import math
import threading
import time
import types
from collections import deque

import erkundung as ek
from navigation import plus, rund, ursprung_aus

SYNCHRON = False             # nur für die Simulation: ohne eigenen Faden rechnen

# Motoren, gemessen in den Aufzeichnungen der Fahrten vom 29.12.2026 (Gas 0 bis 1), gleich wie in erkundung.py
GAS_TOT = ek.GAS_TOT         # darunter steht das Fahrzeug
MM_S_JE_GAS = ek.STEIL_MM_S  # Tempo je Gas darüber
DREH_TOT = ek.DREH_TOT       # auf der Stelle drehen: darunter dreht es nicht
GRAD_S_JE_GAS = math.degrees(ek.DREH_STEIL)
ROLL_GRAD_S = math.degrees(ek.LENK)     # beim Rollen: Drehrate je Unterschied der Seiten

VERLAUF_N = 100              # Regeltakte, 2 s
BILD_MM = 300                # nach so viel Weg oder Drehung kommt die Umdrehung in die Karte
BILD_RAD = 0.5
KARTE_MAX_MM = 45000         # weiter weg beginnt eine neue Karte
FEHL_NEU = 12                # so viele misslungene Vergleiche nacheinander: neue Karte
GESEHEN_MM = 60              # ab dieser Bewegung laut LiDAR steht das Fahrzeug sicher nicht aufgebockt
GESEHEN_RAD = 0.10
NACHLAUF_S = 1.0             # so lange nach dem Anhalten wird noch verglichen

# Ausrichtung des LiDAR: gefahrene Richtung gegen Blickrichtung
STUECK_MM = 80               # so lange Wegstücke werden ausgewertet
BLOCK_MM = 300               # nach so viel geradem Weg gilt ein Ergebnis, eine Abweichung erst beim zweiten Mal
SCHIEF_RAD = math.radians(11)       # ab hier hält es auch unterwegs an und korrigiert
SCHIEF_FEIN_RAD = math.radians(6)   # nach LANG_MM geradem Weg auch kleinere Abweichungen, beim nächsten Halt
LANG_MM = 2000
EINIG_RAD = math.radians(8)
KORREKTUR_AB_RAD = math.radians(3)  # beim Einmessen
STILL_S = 0.4                # so lange steht es vor der Korrektur
NEUE_SCANS_S = 0.6           # danach sind alle Umdrehungen mit der neuen Ausrichtung gemessen


def modell(links, rechts):
    """Gas der beiden Seiten -> (Tempo mm/s, Drehrate rad/s im Uhrzeigersinn), wie am Fahrzeug gemessen."""
    m, d = (links + rechts) / 2, (links - rechts) / 2
    v = math.copysign(max(0.0, abs(m) - GAS_TOT), m) * MM_S_JE_GAS
    om = math.copysign(max(0.0, abs(d) - abs(m) - DREH_TOT), d) * GRAD_S_JE_GAS
    if v:
        om += ROLL_GRAD_S * 2 * d
    return v, math.radians(om)


class Spurmesser:
    """takt() läuft im Regeltakt mit gesperrtem st.lock, der Vergleich der Umdrehungen in einem eigenen Faden."""

    def __init__(self, st, m):
        self.st, self.m = st, m
        self.signale = deque([(0.0, 0.0, 0.0)])  # (Zeit, Gas links, Gas rechts), wirkt erst etwas später
        self.v_n = self.om_n = 0.0               # Tempo und Drehrate nach dem Modell
        self.modell_pose = [0.0, 0.0, 0.0]       # nur Modell, ohne LiDAR und ohne gelernte Faktoren
        self.weg_mm = 0.0                        # gefahrene Strecke seit dem Programmstart
        self.v_ist = self.om_ist = 0.0           # laut LiDAR, sonst Modell
        self.scan_nr = None
        self.fehler = None
        self.fuehrer = None                      # wer die Lage gerade selbst misst
        self.ausrichtung = Ausrichtung(st, m)
        self.neu()
        if ek.np is not None and not SYNCHRON:
            threading.Thread(target=self._lauf, daemon=True).start()

    def neu(self, lage=(0.0, 0.0, 0.0)):
        """Die Fahrspur geht bei lage weiter, die Karte beginnt neu."""
        self.epoche = getattr(self, "epoche", 0) + 1       # Ergebnisse von vorher gelten nicht mehr
        self.K = (0.0, 0.0, 0.0)
        self.roh = tuple(lage)
        self.nom = [0.0, 0.0]                    # Weg und Drehung nach dem Modell
        self.verlauf = deque(maxlen=VERLAUF_N)   # (Zeit, roh, Weg, Drehung)
        self.mess = deque(maxlen=12)             # (Zeit, Lage laut LiDAR, Weg, Drehung nach dem Modell)
        self.karte = self.mitte = self.bild = self.pts_alle = None
        self.ganz = not any(lage)                # die Karte reicht ohne Unterbruch vom Startpunkt bis hierher
        self.gesehen = False                     # der LiDAR hat seither eine Bewegung gesehen, also nicht aufgebockt
        self.fehl = self.fremd = 0
        self.bewegt_t = self.geprueft_t = -math.inf
        self.ausrichtung.unterbrochen()

    def gedreht(self, abw):
        """Der LiDAR ist neu ausgerichtet: Das Fahrzeug steht am gleichen Ort, schaut aber abw (rad) weiter nach rechts.
        Karte und Weg bleiben gültig. Aufruf im Stillstand mit gesperrtem st.lock."""
        self.epoche += 1                         # ein Vergleich, der gerade rechnet, gilt nicht mehr
        x, y, a = self.st.spur_pose
        self.K = ursprung_aus((x, y, a + abw), self.roh)
        self.st.spur_pose = [x, y, a + abw]
        self.mess = deque(((t, (l[0], l[1], l[2] + abw), weg, dreh) for t, l, weg, dreh in self.mess), maxlen=self.mess.maxlen)
        if self.bild is not None:
            self.bild = (self.bild[0], self.bild[1], self.bild[2] + abw)
        self.pts_alle = None
        self.v_ist = self.om_ist = 0.0

    @property
    def folgt(self):
        """Weiss der LiDAR gerade, wie sich das Fahrzeug bewegt?"""
        return bool(self.gesehen and not self.fehl and self.mess and self.zeit() - self.mess[-1][0] < 0.6)

    def uebernehmen(self, g):
        """«Raum selbst erfassen» oder der Heimfahrer ist fertig: Mit seiner Karte geht es gleich weiter, der Weg bleibt bekannt."""
        lage = tuple(g.lage())
        self.neu(lage)
        if not g.fehl and len(g.karte.p) >= 20:
            self.karte, self.mitte, self.bild, self.gesehen, self.ganz = g.karte, (0.0, 0.0), lage, True, getattr(g, "ganz", True)
            self.mess.append((self.zeit(), lage, 0.0, 0.0))

    def kennt_weg(self):
        """Hat der LiDAR die ganze Fahrt seit dem Startpunkt verfolgt?"""
        return bool(self.ganz and self.gesehen and self.karte is not None and not self.fehl and not self.fehler)

    @property
    def gefuehrt(self):
        """«Raum selbst erfassen» und die Fahrer von Rückkehr und Automation messen die Lage selbst, hier ist dann Pause."""
        return self._fuehrer() is not None

    def _fuehrer(self):
        st = self.st
        return st.ek or getattr(getattr(st, "heimweg", None), "fahrer", None) or getattr(getattr(st, "automation", None), "fahrer", None) or None

    def zeit(self):
        return self.m["time"].monotonic()

    # ---------- Regeltakt ----------

    def uebergabe(self):
        """Hat «Raum selbst erfassen» oder ein Fahrer aufgehört? Dann geht es sofort mit seiner Lage weiter, die eigene ist veraltet."""
        st = self.st
        if self.gefuehrt:
            self.fuehrer = self._fuehrer()
        elif self.fuehrer is not None:
            g, self.fuehrer = self.fuehrer, None
            if any(st.spur_pose) and hasattr(g, "karte"):
                self.uebernehmen(g)
            else:                                    # Startpunkt inzwischen neu gesetzt
                self.neu(st.spur_pose)

    def takt(self, dt, jetzt):
        st, auto = self.st, self.st.automation
        self.uebergabe()
        self.signale.append((jetzt, st.links.ist, st.rechts.ist))
        while len(self.signale) > 1 and self.signale[1][0] <= jetzt - ek.WIRK_S + 0.001:
            self.signale.popleft()
        v, om = modell(*self.signale[0][1:])
        for name, ziel, an, ab in (("v_n", v, ek.TRAEGE_S, 0.25), ("om_n", om, 0.10, 0.16)):       # rollt nach dem Stopp noch aus
            ist = getattr(self, name)
            tau = ab if abs(ziel) < abs(ist) or ziel * ist < 0 else an
            setattr(self, name, ist + (ziel - ist) * min(1.0, dt / tau))
        if not (st.links.ist or st.rechts.ist) and abs(self.v_n) < 5 and abs(self.om_n) < 0.02:
            self.v_n = self.om_n = 0.0
        if self.v_n or self.om_n:
            self.bewegt_t = jetzt
            p = self.modell_pose
            p[2] += self.om_n * dt
            p[0] += self.v_n * math.sin(p[2]) * dt
            p[1] += self.v_n * math.cos(p[2]) * dt
            self.nom[0] += self.v_n * dt
            self.nom[1] += self.om_n * dt
            if not self.gefuehrt:
                x, y, a = self.roh
                a += self.om_n * auto.faktor_dreh * dt
                s = self.v_n * auto.faktor_weg * dt
                self.roh = (x + s * math.sin(a), y + s * math.cos(a), a)
                st.spur_pose = list(plus(self.K, self.roh))
        self.weg_mm += abs(self.v_ist if self.folgt or self.gefuehrt else self.v_n * auto.faktor_weg) * dt
        self.verlauf.append((jetzt, self.roh, self.nom[0], self.nom[1]))
        if not self.folgt:
            self.v_ist, self.om_ist = self.v_n * auto.faktor_weg, self.om_n * auto.faktor_dreh
        if self.gefuehrt:
            self.v_ist, self.om_ist = getattr(self.fuehrer, "v_ist", 0.0), getattr(self.fuehrer, "om_ist", 0.0)
        self.ausrichtung.takt(jetzt)
        if SYNCHRON:
            self.rechne()

    def _bei(self, t):
        v = list(self.verlauf)
        for i in range(len(v) - 1, 0, -1):
            if v[i - 1][0] <= t:
                a, b = v[i - 1], v[i]
                f = min(1.0, max(0.0, (t - a[0]) / max(1e-6, b[0] - a[0])))
                return tuple(p + (q - p) * f for p, q in zip(a[1], b[1])), a[2] + (b[2] - a[2]) * f, a[3] + (b[3] - a[3]) * f
        return (v[0][1], v[0][2], v[0][3]) if v else (self.roh, *self.nom)

    # ---------- Umdrehungen vergleichen ----------

    def _lauf(self):
        while True:
            if not self.rechne():
                time.sleep(0.01)

    def rechne(self):
        """Vergleicht eine neue Umdrehung mit der Karte. False: Es gab nichts zu tun."""
        li = self.st.lidar
        with li.lock:
            nr, scan, ende = li.scan_nr, li.scan, li.letzte_umdrehung
        if nr == self.scan_nr or self.gefuehrt or self.fuehrer is not None or ek.np is None:
            return False
        self.scan_nr = nr
        if self.ausrichtung.wartet:              # diese Umdrehung ist teils mit der alten Ausrichtung gemessen
            return True
        try:
            self._umdrehung(scan, ende)
            self.fehler = None
        except Exception as e:                   # dann gilt die Schätzung
            if not self.fehler:
                import traceback
                traceback.print_exc()
            self.fehler, self.fehl = f"{type(e).__name__}: {e}", self.fehl + 1
        return True

    def _punkte(self, scan):
        """Punkte ohne Verzerrung: Während der Umdrehung fährt das Fahrzeug weiter."""
        np, k = ek.np, self.m["konfig"]
        a = np.asarray(scan, dtype=float).reshape(-1, len(scan[0]))
        w, d = a[:, 0], a[:, 1]
        w, d = w[d > ek.EIGEN_MM], d[d > ek.EIGEN_MM]
        anteil = ((w - k["lidar_offset"]) % 360) / 360.0 - 0.5
        if not k["lidar_uhrzeigersinn"]:
            anteil = -anteil
        r = np.radians(w) + self.om_ist * 0.1 * anteil
        p = np.column_stack((d * np.sin(r), d * np.cos(r) + self.v_ist * 0.1 * anteil))
        p = p[np.argsort(w)]
        gut, self.pts_alle = p[ek.glaubwuerdig(p, self.pts_alle)], p
        return gut

    def _umdrehung(self, scan, ende):
        if len(scan) < 25:
            self.fehl += 1
            return
        t = ende - 0.05                          # Mitte der Umdrehung
        with self.st.lock:
            epoche, K = self.epoche, self.K
            roh, weg, dreh = self._bei(t)
            steht = t - self.bewegt_t > NACHLAUF_S
        if steht and self.karte is not None and self.gesehen:
            self.v_ist = self.om_ist = 0.0
            if self.mess and not self.fehl:      # weiterhin bekannt, nur ab und zu prüfen, ob es jemand weggetragen hat
                self.mess[-1] = (t, *self.mess[-1][1:])
                if t - self.geprueft_t > 1.0:
                    self.geprueft_t, l = t, self.mess[-1][1]
                    e = self.karte.einpassen(self._punkte(scan), (l[0] - self.mitte[0], l[1] - self.mitte[1], l[2]))
                    self.fremd = 0 if e and e[1] >= 0.45 and math.dist(e[0][:2], (l[0] - self.mitte[0], l[1] - self.mitte[1])) < 150 else self.fremd + 1
                    if self.fremd >= 2:
                        self.karte, self.gesehen = None, False
                        self._woanders()
                return
        p = self._punkte(scan)
        soll = plus(K, roh)
        if self.karte is None or self.fehl >= FEHL_NEU or math.dist(soll[:2], self.mitte) > KARTE_MAX_MM:
            if not steht and abs(self.om_n) > 0.3:       # verzerrt, damit beginnt keine Karte
                return
            if steht and self.fehl >= FEHL_NEU:
                self._woanders()
            karte = ek.Punktkarte()
            karte.dazu((0.0, 0.0, soll[2]), p, ek.normalen(p), True)
            with self.st.lock:
                if epoche == self.epoche:
                    self.ganz = self.ganz and self.karte is None and math.hypot(*soll[:2]) < 30
                    self.karte, self.mitte, self.bild, self.fehl = karte, soll[:2], soll, 0
                    self.mess.clear()
                    self.mess.append((t, soll, weg, dreh))
            return
        karte, (mx, my) = self.karte, self.mitte
        starts = [(soll[0] - mx, soll[1] - my, soll[2])]
        if self.mess and not self.fehl and t - self.mess[-1][0] < 0.35:
            l = self.mess[-1][1]                 # steht es an, drehen die Räder, aber das Fahrzeug bewegt sich nicht
            if abs(rund(soll[2] - l[2])) > 0.08 or math.dist(soll[:2], l[:2]) > 60:
                starts += [(l[0] - mx, l[1] - my, l[2]), ((soll[0] + l[0]) / 2 - mx, (soll[1] + l[1]) / 2 - my, (soll[2] + l[2]) / 2)]
        erg = self._einpassen(karte, p, starts)
        if self.mess and not self.gesehen and self._steht_noch(karte, p, erg):
            self.fehl = 0
            return
        if erg is None:
            self.fehl += 1
            return
        erg, guete = erg
        # Bis zur ersten Bewegung zählte die Schätzung vielleicht ganze Drehungen, die es nicht gab
        bezug = soll[2] if self.gesehen or not self.mess else self.mess[0][1][2]
        lage = (erg[0] + mx, erg[1] + my, bezug + rund(erg[2] - bezug))
        with self.st.lock:
            if epoche != self.epoche or not self._glauben(lage, soll, weg, dreh):
                return
            self.K = ursprung_aus(lage, roh)
            if any(self.st.spur_pose) or not steht:
                self.st.spur_pose = list(plus(self.K, self.roh))
            self.fehl = 0
            self.mess.append((t, lage, weg, dreh))
            self._tempo(guete > 0.5)
            self.ausrichtung.dazu(t, lage, weg, guete > 0.5)
        b = self.bild
        if guete > 0.5 and abs(self.om_ist) < 0.35 and abs(self.om_n) < 0.35 and (math.dist(lage[:2], b[:2]) > BILD_MM or abs(rund(lage[2] - b[2])) > BILD_RAD):
            karte.dazu((lage[0] - mx, lage[1] - my, lage[2]), p, ek.normalen(p))
            self.bild = lage

    def _woanders(self):
        """Jemand hat das Fahrzeug weggetragen: Dort stehen die gemerkten Glasscheiben nicht."""
        if hasattr(self.st, "glas"):
            self.st.glas.vergessen("das Fahrzeug steht an einem anderen Ort")

    def _steht_noch(self, karte, p, erg):
        """Aufgebockt drehen die Räder, aber der LiDAR sieht immer das Gleiche. Passt der Anfang deutlich besser als jede
        andere Lage, hat es sich nicht bewegt, auch wenn anderswo etwas zufällig ähnlich aussieht."""
        x, y, a = self.mess[0][1]
        start = (x - self.mitte[0], y - self.mitte[1], a)
        e = karte.einpassen(p, start)
        return bool(e and e[1] >= 0.45 and e[2] < 38 and e[3] > (erg[1] if erg else 0.4) + 0.05
                    and math.dist(e[0][:2], start[:2]) <= GESEHEN_MM and abs(rund(e[0][2] - a)) <= GESEHEN_RAD)

    @staticmethod
    def _einpassen(karte, p, starts):
        """Beste Lage und ihre Güte (Anteil genau passender Punkte), None: Es passt nirgends."""
        soll = starts[0]

        def passt(e, weit, dreh):
            return (e and e[1] >= 0.45 and e[2] < 38 and math.dist(e[0][:2], soll[:2]) < weit and abs(rund(e[0][2] - soll[2])) < dreh)
        beste = None
        for start in starts:
            e = karte.einpassen(p, start)
            if passt(e, 400, 0.8) and (beste is None or e[3] > beste[3] + 0.03):
                beste = e
        if beste and beste[3] > 0.45:
            return beste[0], beste[3]
        np = ek.np                               # weiter herum suchen
        for _, l in karte.suche(p, soll, np.radians(np.arange(-40, 41, 2.5)), np.arange(-300, 301, 100)):
            e = karte.einpassen(p, l, (250, 180, 130, 100, 80, 80))
            if passt(e, 500, 0.8) and (beste is None or e[3] > beste[3]):
                beste = e
        return (beste[0], beste[3]) if beste else None

    def _glauben(self, lage, soll, weg, dreh):
        """Drehen die Räder und der LiDAR hat noch nie eine Bewegung gesehen, steht das Fahrzeug aufgebockt (oder die
        Räder drehen durch). Dann gilt die Schätzung, bis er zum ersten Mal eine Bewegung sieht."""
        if self.gesehen:
            return True
        start = self.mess[0][1]
        if math.dist(lage[:2], start[:2]) > GESEHEN_MM or abs(rund(lage[2] - start[2])) > GESEHEN_RAD:
            self.gesehen = True
        return self.gesehen

    def _tempo(self, sicher):
        """Tempo aus den letzten rund 0,3 s, und wie gut das Modell stimmt."""
        t, lage, weg, dreh = self.mess[-1]
        for t0, l0, w0, d0 in reversed(self.mess):
            if t - t0 < 0.28:
                continue
            if t - t0 > 1.0:
                return
            dt, h = t - t0, (l0[2] + lage[2]) / 2
            vor, da = (lage[0] - l0[0]) * math.sin(h) + (lage[1] - l0[1]) * math.cos(h), lage[2] - l0[2]
            self.v_ist, self.om_ist = vor / dt, da / dt
            if not sicher:
                return
            auto, geradeaus = self.st.automation, abs(dreh - d0) < 0.15
            if abs(weg - w0) > 25 and geradeaus and vor / (weg - w0) > 0.3:
                auto.faktor_weg += 0.1 * (min(3.0, max(0.3, vor / (weg - w0))) - auto.faktor_weg)
            # Bewegt es sich viel weniger, steht es an. Daraus lernt es nichts
            if abs(dreh - d0) > 0.15 and abs(weg - w0) < 15 and da / (dreh - d0) > 0.4:
                auto.faktor_dreh += 0.1 * (min(2.5, max(0.4, da / (dreh - d0))) - auto.faktor_dreh)
            return


class Ausrichtung:
    """Schaut der LiDAR dorthin, wohin das Fahrzeug fährt? Der Sensor kann sich auf seiner Halterung verdrehen. Dann schaut
    der Kollisionsschutz schief, und Rückkehr und Automation fahren schief. Beim Geradeausfahren, von Hand oder selbst,
    vergleicht das Programm darum die gefahrene Richtung mit der Blickrichtung. Weichen sie ab, korrigiert es im Stillstand
    die Einstellung «LiDAR Ausrichtung», so wie es «Raum selbst erfassen» beim Einmessen macht.
    Alle Aufrufe mit gesperrtem st.lock."""

    def __init__(self, st, m):
        self.st, self.m = st, m
        self.offset = m["konfig"]["lidar_offset"]
        self.wartet_bis = -math.inf
        self._von_vorn()

    def _von_vorn(self):
        self.bekannt = False                     # seit der letzten Änderung geprüft
        self.abw = None                          # so viel (rad) ist zu korrigieren, sobald es steht
        self.eilig = False                       # so schief, dass es dafür unterwegs anhält
        self.still_seit = None
        self.lang = [0.0, 0.0, 0.0]              # Summe von sin, cos und Weg
        self.unterbrochen()

    def unterbrochen(self):
        """Das nächste Stück schliesst nicht an das letzte an."""
        self.ab = self.zuletzt = None
        self.alarm = None
        self.summe = [0.0, 0.0, 0.0]

    @property
    def wartet(self):
        """Gerade korrigiert: Die letzte Umdrehung des LiDAR ist teils noch mit der alten Ausrichtung gemessen."""
        return self.m["time"].monotonic() < self.wartet_bis

    # ---------- messen ----------

    def dazu(self, t, lage, weg, sicher):
        """Neue Lage laut LiDAR. weg: gefahrener Weg nach den Reglersignalen, daraus folgt vorwärts oder rückwärts."""
        vorher, self.zuletzt = self.zuletzt, (t, lage, weg)
        if not sicher or vorher is None or t - vorher[0] > 0.35 or (self.ab and (weg - vorher[2]) * (vorher[2] - self.ab[2]) < 0):
            self.ab = None                       # unsicher, Lücke oder Richtung gewechselt
        if self.ab is None:
            self.ab = self.zuletzt if sicher else None
            return
        a, b = ek.achse(self.ab[1]), ek.achse(lage)
        d = math.dist(a, b)
        if d < STUECK_MM:
            return
        dreh, gas = lage[2] - self.ab[1][2], weg - self.ab[2]
        w = math.atan2(b[0] - a[0], b[1] - a[1]) - self.ab[1][2] - dreh / 2 + (math.pi if gas < 0 else 0.0)
        self.ab = self.zuletzt
        if abs(dreh) > 0.2 or abs(gas) < 0.3 * d:            # Kurve, oder jemand schiebt das Fahrzeug
            return
        for s in (self.summe, self.lang):
            s[0], s[1], s[2] = s[0] + d * math.sin(w), s[1] + d * math.cos(w), s[2] + d
        self._beurteilen()

    def _beurteilen(self):
        if self.abw is not None or self.summe[2] < BLOCK_MM:
            return
        abw = self._mittel(self.summe)
        self.summe = [0.0, 0.0, 0.0]
        if abs(abw) < SCHIEF_RAD:
            self.alarm, self.bekannt = None, True
        elif self.alarm is None or abs(rund(self.alarm - abw)) > EINIG_RAD:
            self.alarm = abw                     # erst glauben, wenn es sich gleich nochmals zeigt
        else:
            self.abw, self.eilig = self.alarm + rund(abw - self.alarm) / 2, True
            return
        if self.lang[2] >= LANG_MM:
            fein = self._mittel(self.lang)
            if SCHIEF_FEIN_RAD <= abs(fein) < SCHIEF_RAD and self.alarm is None:
                self.abw, self.eilig = fein, False
            self.lang = [k / 2 for k in self.lang]

    @staticmethod
    def _mittel(s):
        return math.atan2(s[0], s[1])

    def einmessen(self, hin, her):
        """Ergebnis der Messfahrt der Automation, je (sin, cos, Weg). True, wenn es stimmig ist."""
        teile = [s for s in (hin, her) if s[2] >= 1.5 * STUECK_MM]
        if not teile or (len(teile) == 2 and abs(rund(self._mittel(hin) - self._mittel(her))) > math.radians(14)):
            return False
        abw = self._mittel([sum(k) for k in zip(*teile)])
        self.bekannt, self.alarm = True, None
        if abs(abw) >= KORREKTUR_AB_RAD:
            self.abw, self.eilig = abw, True
        return True

    # ---------- korrigieren ----------

    def haelt_an(self):
        """Für Rückkehr und Automation: True, solange sie für die Korrektur stehen bleiben sollen."""
        if self.abw is not None and self.st.fahrspur.gefuehrt:
            self._von_vorn()                     # der Fahrer prüft seine Richtung selbst, takt() korrigiert jetzt nicht
        if (self.abw is not None and self.eilig) or self.wartet:
            self.st._rk_setzen(0.0, 0.0)
            return True
        return False

    def takt(self, jetzt):
        st, offset = self.st, self.m["konfig"]["lidar_offset"]
        if offset != self.offset:                # in den Einstellungen oder beim Raumerfassen geändert
            abw, self.offset = math.radians(self.offset - offset), offset
            self._von_vorn()
            self._uebernehmen(rund(abw), jetzt)
            return
        if self.abw is None:
            return
        steht = not (st.links.signal or st.rechts.signal or st.links.soll or st.rechts.soll) and not st.fahrspur.v_n
        if not steht or st.fahrspur.gefuehrt or st.lidar.mittel is not None or st.gesamtkarte.laeuft:
            self.still_seit = None
        elif self.still_seit is None:
            self.still_seit = jetzt
        elif jetzt - self.still_seit >= STILL_S:
            self._korrigieren(jetzt)

    def _korrigieren(self, jetzt):
        """Einstellung ändern und speichern, wie «Raum selbst erfassen»."""
        st, abw = self.st, self.abw
        eigen = ek.GEMESSEN.get("eigen")
        wer = types.SimpleNamespace(g=self.m, eigen=eigen, _protokoll=lambda text: st.protokoll.schreiben(text, st))
        ek.Erkunder._ausrichten(wer, math.degrees(abw), "beim Fahren")
        if eigen is not None:
            ek.GEMESSEN["eigen"] = wer.eigen
        st.meldung = wer.hinweis
        alt, self.offset = self.offset, self.m["konfig"]["lidar_offset"]
        self._von_vorn()
        self.bekannt = True
        self._uebernehmen(rund(math.radians(alt - self.offset)), jetzt)

    def _uebernehmen(self, abw, jetzt):
        """Alles nachführen, was die alte Blickrichtung kennt. Der Ort des Fahrzeugs ändert sich nicht."""
        st = self.st
        self.wartet_bis = jetzt + NEUE_SCANS_S
        am_start = not any(st.spur_pose) and not st.automation.lauf
        if am_start:                             # noch nicht losgefahren: Fahrspur und Karte beginnen einfach neu
            st.fahrspur.neu()
        elif not st.fahrspur.gefuehrt:           # sonst führt «Raum selbst erfassen» die Fahrspur nach
            st.fahrspur.gedreht(abw)
        st.heimweg.gedreht(abw, am_start)
        st.automation.gedreht(abw, am_start)


class Antrieb:
    """Fährt für Rückkehr und Automation das Tempo, das verlangt ist. Der LiDAR meldet, was die Motoren wirklich tun:
    Ist es zu langsam, gibt es mehr Gas. Ohne LiDAR gilt das Modell."""

    TEMPO_MM_S = 1000.0          # «Tempo 30 %» heisst 300 mm/s, egal wie stark die Motoren sind
    DREH_GRAD_S = 200.0          # «Drehen 35 %» heisst 70 Grad pro Sekunde
    GAS_MAX = 0.6
    GAS_BLIND = 0.5              # mehr gibt es nicht, solange der LiDAR noch nie eine Bewegung sah: Es könnte aufgebockt sein
    AN_MM_S2 = 500.0
    VERZUG_S = 0.45              # so viel später sieht der LiDAR, was das Soll-Tempo bewirkt: Trägheit, halbe Umdrehung, Rechnen
    HAENGT_S = 2.5               # so lange Gas ohne Bewegung: Es steht an etwas an
    LENK_MAX = 0.45

    def __init__(self, st, m):
        self.st, self.m = st, m
        self.gas_i = {1: 0.0, -1: 0.0}           # gelernter Zuschlag, vorwärts und rückwärts
        self.dreh_i = 0.0
        self.ab = {"rollen": 0.13, "drehen": 0.16}          # so viel Gas braucht es zum Losfahren und Losdrehen
        self.verlauf = deque(maxlen=60)          # (Zeit, Soll-Tempo)
        self.fest = False
        self.halt()
        self.gier = [ek.LENK, ek.LENK]           # Drehrate (rad/s) je Lenkbefehl beim Rollen, nach links und rechts

    @property
    def haengt(self):
        """Gas, aber keine Bewegung. Gilt nur für die laufende Fahrt, nicht mehr nach einem Abbruch."""
        return self.fest and self.m["time"].monotonic() - self.t < 0.3

    def halt(self):
        self.art = None
        self.t = self.seit = 0.0
        self.v_soll = self.lenk_i = self.anlauf = 0.0
        if self.fest:                            # das viele Gas galt dem Hindernis
            self.gas_i, self.dreh_i, self.fest = {1: 0.0, -1: 0.0}, 0.0, False
        self.bewegt = 0.0

    def _losfahren(self, art, steht, dauer, dt):
        """Zum Losfahren braucht es mehr Gas als zum Rollen, auf Teppich viel mehr: steigern, bis der LiDAR eine Bewegung sieht."""
        spur = self.st.fahrspur
        if not steht:
            if self.anlauf:                      # es bewegt sich: beim nächsten Mal gleich so beginnen
                a = self.anlauf - (0.03 if dauer > 0.6 else 0.0)             # der LiDAR sah es etwas später
                self.ab[art] += 0.5 * (min(0.5, a) - self.ab[art])
                self.anlauf = 0.0
                # Brauchte es viel, bremst der Boden auch beim Weiterfahren
                if art == "drehen" and a > 0.2:
                    self.dreh_i = max(self.dreh_i, 0.86 * a - DREH_TOT)
                elif art == "rollen" and a > 0.17:
                    self.gas_i[self.art[1] or -1] = max(self.gas_i[self.art[1] or -1], 0.65 * a - GAS_TOT)
            return 0.0
        self.anlauf = max(self.anlauf, self.ab[art]) + (0.16 * dt if dauer > 0.45 else 0.0)
        self.anlauf = min(self.anlauf, self.GAS_MAX if spur.gesehen else self.GAS_BLIND)
        return self.anlauf

    def setzen(self, links, rechts):
        """links, rechts: Anteile -1 bis 1. Gibt das Gas der beiden Seiten zurück."""
        if not (links or rechts):
            self.halt()
            return 0.0, 0.0
        jetzt, spur = self.m["time"].monotonic(), self.st.fahrspur
        m, d = (links + rechts) / 2, (links - rechts) / 2
        art = ("drehen", d > 0) if abs(m) < 0.02 else ("rollen", m > 0)
        if jetzt - self.t > 0.3:                 # die letzte Fahrt wurde abgebrochen, das hier ist eine neue
            self.halt()
        if art != self.art:
            self.art, self.seit, self.t, self.v_soll = art, jetzt, jetzt, 0.0
            self.lenk_i, self.bewegt, self.anlauf = 0.0, jetzt, 0.0
            self.verlauf.clear()
        dt, self.t = min(0.1, jetzt - self.t), jetzt
        dauer = jetzt - self.seit
        messbar = spur.folgt and dauer > 0.35    # vorher hat der LiDAR die Bewegung noch nicht gesehen
        if not spur.folgt or abs(spur.v_ist) > 25 or abs(spur.om_ist) > 0.15:
            self.bewegt = jetzt
        self.fest = jetzt - self.bewegt > self.HAENGT_S
        sieht = self.st.lidar.daten_frisch and not spur.gesehen          # der LiDAR läuft, sah aber noch keine Bewegung
        om_soll = math.radians(d * self.DREH_GRAD_S)
        if art[0] == "drehen":
            ist = spur.om_ist * (1 if d > 0 else -1)
            ab = self._losfahren("drehen", ist < 0.12 if spur.folgt else sieht, dauer, dt)
            if messbar and not ab:
                self.dreh_i += (abs(om_soll) - ist) * 0.12 * dt
                self.dreh_i = max(-0.08, min(self.GAS_MAX - DREH_TOT, self.dreh_i))
            grund = DREH_TOT + math.degrees(abs(om_soll)) / GRAD_S_JE_GAS + self.dreh_i
            g = math.copysign(max(0.05, ab, min(self.GAS_MAX, grund)), d)
            return g, -g
        sinn, ziel = (1 if m > 0 else -1), abs(m) * self.TEMPO_MM_S
        vorher = self.v_soll
        self.v_soll = min(ziel, max(vorher, 60.0) + self.AN_MM_S2 * dt)
        self.verlauf.append((jetzt, self.v_soll))
        damals = next((w for t, w in reversed(self.verlauf) if t <= jetzt - self.VERZUG_S), None)
        v = spur.v_ist * sinn
        ab = self._losfahren("rollen", v < 25 if spur.folgt else sieht, dauer, dt)
        if messbar and not ab and damals is not None:
            self.gas_i[sinn] += (damals - v) / MM_S_JE_GAS * dt
            self.gas_i[sinn] = max(-0.06, min(self.GAS_MAX - GAS_TOT, self.gas_i[sinn]))
        zunahme = (self.v_soll - vorher) / dt if dt else 0.0
        gas = GAS_TOT + (self.v_soll + 0.7 * ek.TRAEGE_S * min(self.AN_MM_S2, max(0.0, zunahme))) / MM_S_JE_GAS + self.gas_i[sinn]
        gas = max(0.04, ab, min(self.GAS_MAX, gas))
        seite = 1 if om_soll + self.lenk_i > 0 else 0
        if messbar and v > 45:                   # das Fahrzeug zieht zur Seite, und es lenkt nicht nach beiden Seiten gleich gut
            self.lenk_i = max(-0.6, min(0.6, self.lenk_i + 1.0 * (om_soll - spur.om_ist) * dt))
        diff = max(-self.LENK_MAX, min(self.LENK_MAX, (om_soll + self.lenk_i) / self.gier[seite]))
        l, r = sinn * gas + diff / 2, sinn * gas - diff / 2
        zuviel = min(0.0, l * sinn, r * sinn)    # keine Seite bremst oder läuft gegen die Fahrt
        return l - sinn * zuviel, r - sinn * zuviel
