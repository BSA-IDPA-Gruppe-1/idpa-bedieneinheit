# -*- coding: utf-8 -*-
"""Fahrer für Rückkehr und Automation (29.12.2026, IDPA Gruppe 1, mit KI-Unterstützung).

«Raum selbst erfassen» weiss zehnmal pro Sekunde aus dem LiDAR, wo es steht und wie schnell es ist, und regelt danach das Gas.
Hier fahren Rückkehr und Automation mit der gleichen Fahrweise: ruhig, ohne Halt, auf glattem Boden wie auf Teppich.

Wegfahrer:     gemeinsamer Teil, fährt in einer Punktkarte, die es schon gibt
Heimfahrer:    in heimweg.py, fährt den bekannten Weg zurück zum Startpunkt
Ablauffahrer:  gerade Stücke und Drehungen der Automation
"""
import math

import erkundung as ek


class Wegfahrer(ek.Erkunder):
    """Die Karte gibt es schon, gemessen wird nichts mehr für die Gesamtkarte."""

    GLAS_MERKEN = False

    def __init__(self, st, g, karte, lage, tempo_mm_s, ganz=True):
        """karte: Punktkarte der bisherigen Fahrt. lage: Hier steht das Fahrzeug, in der Fahrspur. ganz: Die Karte reicht vom
        Startpunkt bis hierher."""
        self.bereit = False
        super().__init__(st, g, "")
        self["modus"], self["text"] = "heimweg", ""
        self.v_max, self.ohne_app, self.ganz = float(tempo_mm_s), True, ganz
        self.roh, self.karte = tuple(float(q) for q in lage), karte
        self.letztes_bild = self.roh
        self.sicher = False                          # zuerst im Stillstand bestätigen
        self.heim_start = self.seit = self.zeit()
        self.bereit = True

    def _faeden(self):
        if self.bereit:                              # erst, wenn Karte und Lage stimmen
            super()._faeden()

    def _geortet(self, jetzt):
        return self.sicher and self.fehl == 0 and len(self.mess) >= 3 and self._steht()

    def _p_ruhe(self, dt, jetzt):
        """Nach einer Korrektur am LiDAR: kurz bestätigen, dann weiter."""
        self._stopp()
        if self._geortet(jetzt) and jetzt - self.seit > 0.25:
            self._phase("planen", jetzt)
        elif jetzt - self.seit > 8:
            self._phase("orten", jetzt)

    def _standort_unterwegs(self, lage):             # die Gesamtkarte bleibt, wie sie ist
        pass

    def _sammeln(self, lage, p, mal=1):
        pass

    def ruht(self, dt, jetzt):
        """Ein anderer Schritt ist dran, zum Beispiel ein Foto. Die Lage führt es weiter nach."""
        self._odometrie(dt, jetzt)


class Ablauffahrer(Wegfahrer):
    """Führt einen Befehl nach dem anderen aus: gerade() oder drehen(), danach takt(), bis fertig oder versperrt gesetzt ist."""

    NAME = "Automation"
    BESTAETIGEN_S = 4.0
    ABSTAND_MM = 150                                 # so viel Platz bleibt vor einem Hindernis
    ZIEL_GENAU = 0.35                                # Drehungen auf 3 Grad genau

    def __init__(self, st, g, karte, lage, tempo_mm_s, ganz=True):
        super().__init__(st, g, karte, lage, tempo_mm_s, ganz)
        self["modus"] = "ablauf"
        self.befehl = None                           # ("gerade", (x, y), Richtung, Sinn) oder ("drehen", Ziel, Rest)
        self.fertig = self.unbrauchbar = False
        self.versperrt = None                        # Text: was im Weg steht
        self.fest = False
        self.halt_mm = None                          # so weit vor dem Hindernis ist es am Ziel
        self.heim_max_s = 1e9
        self._faeden()

    # ---------- Befehle ----------

    def gerade(self, ziel, richtung, sinn, halt_mm=None):
        """Auf der Linie bis ziel (mittlere Achse). richtung: dorthin schaut es dabei. sinn -1: rückwärts."""
        self.befehl_ab = ek.achse(self.lage())
        self._neu(("gerade", ziel, richtung, sinn), halt_mm)

    def drehen(self, ziel):
        """Auf der Stelle bis zur Richtung ziel, nicht auf dem kürzesten Weg: Es zählen ganze Drehungen mit."""
        self._neu(("drehen", ziel, ziel - self.lage()[2]), None)

    def _neu(self, befehl, halt_mm):
        self.befehl, self.halt_mm = befehl, halt_mm
        self.fertig, self.versperrt, self.fest = False, None, False
        self.fest_n = self.kontakte = 0
        if self["phase"] != "start":
            self._ausfuehren(self.zeit())

    def _ausfuehren(self, jetzt):
        self.rang = None
        art, ziel, wert = self.befehl[:3]
        if art == "gerade":
            c = ek.achse(self.lage())
            self.ecken, self.ab, self.sinn, self.dreh_versuche = [ziel], c, self.befehl[3], 0
            zu = math.atan2(ziel[0] - c[0], ziel[1] - c[1]) + (0.0 if self.sinn > 0 else math.pi)
            # Fast am Ziel oder schon daran vorbei: nur noch die Richtung
            vor = ((ziel[0] - c[0]) * math.sin(wert) + (ziel[1] - c[1]) * math.cos(wert)) * self.sinn
            if vor < 40 or abs(ek.rund(zu - wert)) > math.radians(40):
                self.ecken = []
                self._drehen_auf(wert, jetzt, "ziel")
                return
            self._drehen_auf(zu, jetzt)
        else:
            self.ecken, self.sinn = [], 1
            self._drehen_auf(ziel, jetzt, "ziel")
            self.dreh["weit"] = ziel - self.lage()[2]

    # ---------- Ablauf ----------

    def _p_start(self, dt, jetzt):
        self._stopp()
        if self._geortet(jetzt):
            self._phase("fertig", jetzt)
            if self.befehl:
                self._ausfuehren(jetzt)
        elif jetzt - self.seit > self.BESTAETIGEN_S:
            self.unbrauchbar = True

    def _p_fertig(self, dt, jetzt):
        self._stopp()

    def _p_planen(self, dt, jetzt):
        """Nach einer Pause, oder wenn es die Lage wieder gefunden hat: den Befehl zu Ende führen."""
        self._stopp()
        if self._geortet(jetzt):
            self._ausfuehren(jetzt)

    def _richtung_egal(self, u):                     # nach einer geraden Strecke fehlt nur noch wenig
        return self.befehl[0] == "gerade" and u["danach"] == "ziel"

    def _halteabstand(self, rest):
        return self.ABSTAND_MM if self.halt_mm is None else self.halt_mm

    def _vorausplanen(self, c, lage, jetzt):         # fährt genau die verlangte Linie, nie aussen herum
        return False

    def _p_richten(self, dt, jetzt):
        """Der LiDAR war verdreht: Dann zeigte auch das Ziel in die falsche Richtung, es dreht mit."""
        super()._p_richten(dt, jetzt)
        if self["phase"] != "richten" and self.befehl[0] == "gerade":
            (x, y), abw = self.befehl_ab, self.richtung["abw"]
            dx, dy = self.befehl[1][0] - x, self.befehl[1][1] - y
            ziel = (x + dx * math.cos(abw) + dy * math.sin(abw), y - dx * math.sin(abw) + dy * math.cos(abw))
            self.befehl = ("gerade", ziel, self.befehl[2] + abw, self.befehl[3])

    def _angekommen(self, jetzt):
        self._stopp()
        self._drehen_auf(self.befehl[2], jetzt, "ziel")            # zuletzt genau in die Richtung der Linie

    def _p_ziel(self, dt, jetzt):
        self._stopp()
        self.fertig = True
        self._phase("fertig", jetzt)

    def _p_blockiert(self, dt, jetzt):
        """Vorne steht etwas. Das ist das Ziel, oder es wartet hier, bis der Weg frei ist."""
        self._stopp()
        if jetzt - self.seit < 0.3 or not self._steht():
            return
        frei = self.frei_vor if self.sinn > 0 else self.frei_hinten
        if self.halt_mm is not None:
            self.fertig = True
            self._phase("fertig", jetzt)
        elif frei > self.ABSTAND_MM + 60:
            self.versperrt = None
            self._ausfuehren(jetzt)
        else:
            self.versperrt = "Hindernis " + ("vorne" if self.sinn > 0 else "hinten")

    def _ausweichen(self, jetzt, grund):
        """Die Automation fährt nicht um Hindernisse herum, sie wartet, hört auf oder macht den nächsten Schritt."""
        self._stopp()
        self.versperrt = "zu wenig Platz zum Drehen" if "eng" in grund else None
        if self.versperrt:
            self._phase("versperrt", jetzt)
        else:
            self.fest = True

    def _p_versperrt(self, dt, jetzt):
        self._stopp()
        if jetzt - self.seit > 0.6 and self.pts_zeit > self.seit:
            self.versperrt_alt, self.versperrt = self.versperrt, None
            self._ausfuehren(jetzt)

    def _p_rangieren(self, dt, jetzt):               # so eng dreht es in der Automation nicht
        self._ausweichen(jetzt, "zu eng zum Drehen")

    def _haengt(self, jetzt, sinn):
        """Beim Losfahren könnte es auch Teppich sein: erst mit viel Gas glauben, dass es ansteht."""
        return super()._haengt(jetzt, sinn) and (self.gestoppt or self.gas > 0.45)

    def _kontakt(self, jetzt):
        self._stopp()
        self.fest = True

    def _waechter(self, jetzt):
        st = self.st
        if not (st.links.soll or st.rechts.soll) or abs(self.v_ist) > 25 or abs(self.om_ist) > 0.15 or self.fehl > 2:
            self.fest_seit = None
        else:
            self.fest_seit = self.fest_seit or jetzt
            if jetzt - self.fest_seit > 3.0:
                self._kontakt(jetzt)

    def beenden(self, text, client=""):
        """Freigabe weg, LiDAR aus und so weiter: Das meldet die Automation selbst. Sonst weiss es nicht mehr, wo es steht."""
        self._stopp()
        self.unbrauchbar = True
