# -*- coding: utf-8 -*-
"""Fahrspur und Tempo aus dem LiDAR (IDPA Gruppe 1, mit KI-Unterstützung).

Das Fahrzeug hat keine Radsensoren. Aus den Reglersignalen allein ist nur ungenau bekannt, wie weit es fährt.
Hier wird jede Umdrehung des LiDAR (10 pro Sekunde) mit den Umdrehungen vorher verglichen. Daraus folgen
  Spurmesser: die Lage seit dem Startpunkt, das Tempo und die Drehrate, auch beim Fahren von Hand,
  Antrieb:    so viel Gas, dass Rückkehr und Automation das gewünschte Tempo wirklich fahren.
Ohne LiDAR gilt die Schätzung aus den Reglersignalen, mit den Faktoren, die vorher gelernt wurden.
"""
import math
import threading
import time
from collections import deque

import erkundung as ek
from navigation import plus, rund, ursprung_aus

SYNCHRON = False             # nur für die Simulation: ohne eigenen Faden rechnen

# Motoren, gemessen in der Aufzeichnung der Fahrt vom 23.12.2026 (Gas 0 bis 1, für die Einstellungen von damals)
GAS_TOT = 0.065              # darunter steht das Fahrzeug
MM_S_JE_GAS = 2700.0         # Tempo je Gas darüber
DREH_TOT = 0.14              # auf der Stelle drehen: darunter dreht es nicht
GRAD_S_JE_GAS = 780.0
ROLL_GRAD_S = 25.0           # beim Rollen lenkt ein Unterschied der Seiten nur schwach

VERLAUF_N = 100              # Regeltakte, 2 s
BILD_MM = 300                # nach so viel Weg oder Drehung kommt die Umdrehung in die Karte
BILD_RAD = 0.5
KARTE_MAX_MM = 25000         # weiter weg beginnt eine neue Karte
FEHL_NEU = 12                # so viele misslungene Vergleiche nacheinander: neue Karte
GESEHEN_MM = 60              # ab dieser Bewegung laut LiDAR steht das Fahrzeug sicher nicht aufgebockt
GESEHEN_RAD = 0.10
NACHLAUF_S = 1.0             # so lange nach dem Anhalten wird noch verglichen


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
        self.v_n = self.om_n = 0.0               # Tempo und Drehrate nach dem Modell
        self.modell_pose = [0.0, 0.0, 0.0]       # nur Modell, ohne LiDAR und ohne gelernte Faktoren
        self.weg_mm = 0.0                        # gefahrene Strecke seit dem Programmstart
        self.v_ist = self.om_ist = 0.0           # laut LiDAR, sonst Modell
        self.scan_nr = None
        self.fehler = None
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
        self.gesehen = False                     # der LiDAR hat seither eine Bewegung gesehen, also nicht aufgebockt
        self.fehl = self.fremd = 0
        self.bewegt_t = self.geprueft_t = -math.inf

    @property
    def folgt(self):
        """Weiss der LiDAR gerade, wie sich das Fahrzeug bewegt?"""
        return bool(self.gesehen and not self.fehl and self.mess and self.zeit() - self.mess[-1][0] < 0.6)

    def zeit(self):
        return self.m["time"].monotonic()

    # ---------- Regeltakt ----------

    def takt(self, dt, jetzt):
        st, auto = self.st, self.st.automation
        v, om = modell(st.links.ist, st.rechts.ist)
        for name, ziel in (("v_n", v), ("om_n", om)):
            ist = getattr(self, name)
            tau = 0.05 if abs(ziel) < abs(ist) or ziel * ist < 0 else 0.12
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
            if not st.ek:
                x, y, a = self.roh
                a += self.om_n * auto.faktor_dreh * dt
                s = self.v_n * auto.faktor_weg * dt
                self.roh = (x + s * math.sin(a), y + s * math.cos(a), a)
                st.spur_pose = list(plus(self.K, self.roh))
        self.weg_mm += abs(self.v_ist if self.folgt else self.v_n * auto.faktor_weg) * dt
        self.verlauf.append((jetzt, self.roh, self.nom[0], self.nom[1]))
        if not self.folgt:
            self.v_ist, self.om_ist = self.v_n * auto.faktor_weg, self.om_n * auto.faktor_dreh
        if st.ek:                                # «Raum selbst erfassen» misst selbst
            self.war_ek = True
        elif getattr(self, "war_ek", False):
            self.war_ek = False
            self.neu(st.spur_pose)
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
        if nr == self.scan_nr or self.st.ek or ek.np is None:
            return False
        self.scan_nr = nr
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
                return
        p = self._punkte(scan)
        soll = plus(K, roh)
        if self.karte is None or self.fehl >= FEHL_NEU or math.dist(soll[:2], self.mitte) > KARTE_MAX_MM:
            if not steht and abs(self.om_n) > 0.3:       # verzerrt, damit beginnt keine Karte
                return
            karte = ek.Punktkarte()
            karte.dazu((0.0, 0.0, soll[2]), p, ek.normalen(p))
            with self.st.lock:
                if epoche == self.epoche:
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
        if erg is None:
            self.fehl += 1
            return
        erg, guete = erg
        lage = (erg[0] + mx, erg[1] + my, soll[2] + rund(erg[2] - soll[2]))
        with self.st.lock:
            if epoche != self.epoche or not self._glauben(lage, soll, weg, dreh):
                return
            self.K = ursprung_aus(lage, roh)
            if any(self.st.spur_pose) or not steht:
                self.st.spur_pose = list(plus(self.K, self.roh))
            self.fehl = 0
            self.mess.append((t, lage, weg, dreh))
            self._tempo(guete > 0.5)
        b = self.bild
        if guete > 0.5 and abs(self.om_ist) < 0.35 and abs(self.om_n) < 0.35 and (math.dist(lage[:2], b[:2]) > BILD_MM or abs(rund(lage[2] - b[2])) > BILD_RAD):
            karte.dazu((lage[0] - mx, lage[1] - my, lage[2]), p, ek.normalen(p))
            self.bild = lage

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


class Antrieb:
    """Fährt für Rückkehr und Automation das Tempo, das verlangt ist. Der LiDAR meldet, was die Motoren wirklich tun:
    Ist es zu langsam, gibt es mehr Gas. Ohne LiDAR gilt das Modell."""

    TEMPO_MM_S = 1000.0          # «Tempo 30 %» heisst 300 mm/s, egal wie stark die Motoren sind
    DREH_GRAD_S = 200.0          # «Drehen 35 %» heisst 70 Grad pro Sekunde
    GAS_MAX = 0.6
    HAENGT_S = 2.5               # so lange Gas ohne Bewegung: Es steht an etwas an
    LENK_MAX = 0.45

    def __init__(self, st, m):
        self.st, self.m = st, m
        self.gas_i = {1: 0.0, -1: 0.0}           # gelernter Zuschlag, vorwärts und rückwärts
        self.dreh_i = 0.0
        self.haengt = False
        self.halt()
        self.gier = [1.0, 1.0]                   # Drehrate (rad/s) je Lenkbefehl beim Rollen, nach links und rechts

    def halt(self):
        self.art = None
        self.t = self.seit = 0.0
        self.v_soll = self.lenk_i = 0.0
        if self.haengt:                          # das viele Gas galt dem Hindernis
            self.gas_i, self.dreh_i, self.haengt = {1: 0.0, -1: 0.0}, 0.0, False
        self.bewegt = 0.0

    def setzen(self, links, rechts):
        """links, rechts: Anteile -1 bis 1. Gibt das Gas der beiden Seiten zurück."""
        if not (links or rechts):
            self.halt()
            return 0.0, 0.0
        jetzt, spur = self.m["time"].monotonic(), self.st.fahrspur
        m, d = (links + rechts) / 2, (links - rechts) / 2
        art = ("drehen", d > 0) if abs(m) < 0.02 else ("rollen", m > 0)
        if art != self.art:
            self.art, self.seit, self.t, self.v_soll = art, jetzt, jetzt, 0.0
            self.lenk_i, self.bewegt = 0.0, jetzt
        dt, self.t = min(0.1, jetzt - self.t), jetzt
        dauer = jetzt - self.seit
        messbar = spur.folgt and dauer > 0.35    # vorher hat der LiDAR die Bewegung noch nicht gesehen
        if not spur.folgt or abs(spur.v_ist) > 25 or abs(spur.om_ist) > 0.15:
            self.bewegt = jetzt
        self.haengt = jetzt - self.bewegt > self.HAENGT_S
        om_soll = math.radians(d * self.DREH_GRAD_S)
        if art[0] == "drehen":
            grund = DREH_TOT + math.degrees(abs(om_soll)) / GRAD_S_JE_GAS
            if messbar:
                ist = spur.om_ist * (1 if d > 0 else -1)
                self.dreh_i += (abs(om_soll) - ist) * (0.12 if ist > 0.1 else 0.2) * dt
                self.dreh_i = max(-0.08, min(self.GAS_MAX - DREH_TOT, self.dreh_i))
            g = math.copysign(max(0.05, min(self.GAS_MAX, grund + self.dreh_i)), d)
            return g, -g
        sinn, ziel = (1 if m > 0 else -1), abs(m) * self.TEMPO_MM_S
        self.v_soll = min(ziel, max(self.v_soll, 60.0) + 500.0 * dt)
        v = spur.v_ist * sinn
        if messbar:
            if v < 15:                           # losfahren braucht mehr Gas als rollen
                self.gas_i[sinn] += 0.15 * dt
            else:
                self.gas_i[sinn] += (self.v_soll - v) / (MM_S_JE_GAS * 0.7) * dt
            self.gas_i[sinn] = max(-0.06, min(self.GAS_MAX - GAS_TOT, self.gas_i[sinn]))
        gas = max(0.04, min(self.GAS_MAX, GAS_TOT + self.v_soll / MM_S_JE_GAS + self.gas_i[sinn]))
        seite = 1 if om_soll + self.lenk_i > 0 else 0
        if messbar and v > 45:                   # das Fahrzeug zieht zur Seite, und es lenkt nicht nach beiden Seiten gleich gut
            self.lenk_i = max(-0.6, min(0.6, self.lenk_i + 1.0 * (om_soll - spur.om_ist) * dt))
        diff = max(-self.LENK_MAX, min(self.LENK_MAX, (om_soll + self.lenk_i) / self.gier[seite]))
        l, r = sinn * gas + diff / 2, sinn * gas - diff / 2
        zuviel = min(0.0, l * sinn, r * sinn)    # keine Seite bremst oder läuft gegen die Fahrt
        return l - sinn * zuviel, r - sinn * zuviel
