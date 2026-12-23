# -*- coding: utf-8 -*-
"""Rückkehr zum Startpunkt mit dem LiDAR (F02), IDPA Gruppe 1, mit KI-Unterstützung.

Während der Fahrt nimmt das Programm den Weg und eine Karte der Umgebung auf. Für die Rückkehr vergleicht es
jeden Scan mit dieser Karte und weiss so, wo es steht, auch wenn die Räder rutschen. Es fährt denselben Weg
zurück, ohne die Umwege, und wendet dafür nicht: Liegt der Weg hinter dem Fahrzeug, fährt es rückwärts.
Erkennt der LiDAR die Umgebung nicht wieder, fährt es nach der geschätzten Fahrspur weiter und sucht dabei weiter.
Kommt es so nicht durch, übernimmt die einfache Rückkehr in fahrzeug.py mit ihrem Ausweichen.
"""
import math
import threading
import time

import navigation as nav
from automation import KOERPER_MM, Folgen

ANFANG_S = 1.0               # so oft wird am Startpunkt der Scan erneuert, solange das Fahrzeug steht
PUNKTE_MIN = 60              # mit weniger Punkten lässt sich der Ort nicht wiedererkennen
VERSETZT_ANTEIL = 0.6        # stimmen weniger Punkte mit dem Scan vorher überein, wurde das Fahrzeug getragen
BEWEGT_ANTEIL = 0.25         # sieht der LiDAR weniger von der Bewegung, steht das Fahrzeug aufgebockt
WEG_MAX_M = 300              # längere Wege nimmt es nicht auf, dort gilt die Fahrspur
STECKT_S = 45.0              # so lange ohne Fortschritt auf dem Weg: Abbruch
FORTSCHRITT_MM = 100
DANEBEN_MM = 300              # so weit neben dem Startpunkt gilt er nicht als erreicht
BLIND_AB = 3                 # so viele misslungene Vergleiche nacheinander: Meldung an den Bediener


class Heimweg(Folgen):
    """Der aufgenommene Weg, rückwärts. takt() und nebenbei() laufen im Regeltakt mit gesperrtem st.lock."""

    NAME = "Rückkehr"
    beide_richtungen = True
    ort_noetig = False

    def __init__(self, st, m):
        self.st, self.m = st, m
        self.lauf = None                # laufende Rückkehr mit dem LiDAR
        self.lotse = None               # führt zurück
        self.rekorder = None            # nimmt den Weg auf, None: noch nicht losgefahren
        self.anfang = None              # letzter Scan am Startpunkt
        self.abweichung_mm = None       # Abstand zum Startpunkt nach der letzten Rückkehr, laut LiDAR
        self._zuletzt = 0.0
        self._gewarnt = False

    # ---------- Weg aufnehmen ----------

    def neu(self):
        """Der Startpunkt ist hier, die Fahrspur beginnt gleich bei null."""
        self._rekorder_zu()
        self.anfang = None

    def nebenbei(self, jetzt):
        """In jedem Regeltakt: am Startpunkt den Scan merken, beim Losfahren die Aufnahme beginnen."""
        if self.lauf and not self.st.rueckkehr:      # Not-Stopp, Joystick, Sperren ...
            self.abbrechen()
        if self.lauf or nav.np is None:
            return
        if not any(self.st.spur_pose):
            if jetzt - self._zuletzt >= ANFANG_S:
                self._zuletzt = jetzt
                self._am_startpunkt(self._scan())
        elif self.rekorder:
            self._ausrichtung_pruefen()
            if len(self.rekorder.punkte) * nav.PUNKT_MM > WEG_MAX_M * 1000:
                self._rekorder_zu()
                self.anfang = ()                     # nicht wieder beginnen
        elif self.anfang:
            self._aufnehmen(self.anfang)
        elif self.anfang is None and abs(self.st.links.ist - self.st.rechts.ist) < 0.12 and (scan := self._scan()):
            # Der LiDAR lief am Startpunkt noch nicht: ab hier aufnehmen, davor gilt die Fahrspur
            self._aufnehmen(nav.in_karte(self.st.spur_pose, scan), punkte=self.st.spur)

    def _ausrichtung_pruefen(self):
        """Der Kollisionsschutz schaut in die falsche Richtung, wenn der LiDAR verdreht ist. Einmal pro Programmstart melden."""
        verdreht = None if self._gewarnt else self.rekorder.verdreht()
        if verdreht is not None:
            self._gewarnt = True
            self.st.meldung = (f"LiDAR etwa {abs(verdreht):.0f} Grad verdreht, der Kollisionsschutz schaut schief. "
                               "«Raum selbst erfassen» misst die Ausrichtung neu ein.")
            self.st.protokoll.schreiben(self.st.meldung, self.st)

    def _am_startpunkt(self, scan):
        if scan is None:
            return
        if self.rekorder and self.anfang:            # nach einer Rückkehr gilt die alte Karte weiter
            abstand = nav._abstand(nav.np.array(scan[::3]), nav.np.array(self.anfang))
            if (abstand < 100).mean() < VERSETZT_ANTEIL:
                self.neu()                           # ausser jemand hat das Fahrzeug woanders hingestellt
        self.anfang = scan

    def _scan(self):
        """Punkte des LiDAR, None wenn es zu wenige sind."""
        if not self.st.lidar.daten_frisch:
            return None
        punkte = [p for p in self.st.lidar.scan_punkte() if KOERPER_MM < math.hypot(*p) < nav.SICHT_MM]
        return punkte if len(punkte) >= PUNKTE_MIN else None

    def _aufnehmen(self, karte, ursprung=(0.0, 0.0, 0.0), punkte=None):
        self._rekorder_zu()
        self.rekorder = nav.Lotse(self.st, self.m, karte, ursprung, aufnahme=True, punkte=punkte)

    def _rekorder_zu(self):
        if self.rekorder:
            self.rekorder.stopp()
            self.rekorder = None

    # ---------- Zurückfahren ----------

    def starten(self):
        """Beginnt die Rückkehr mit dem LiDAR. False: Der Weg ist nicht bekannt, es gilt die Fahrspur."""
        r, st, konfig = self.rekorder, self.st, self.m["konfig"]
        self.abweichung_mm = None
        if not konfig["rueckkehr_lidar"] or r is None or r.fehler:
            return False
        r._ablegen(r.ursprung)                       # das Stück seit dem letzten Vergleich
        stueck = math.dist(st.spur_pose[:2], r.letzte_ortung[:2])
        lauf = self.lauf = {"a": {"tempo": 100 * konfig["rueckkehr_tempo"], "hindernis": "warten"}, "text": "", "z": {},
                            "rest": math.inf, "rest_seit": time.monotonic(), "blind": False,
                            "bewegt": (r.geschaetzt_mm + stueck, r.gemessen_mm, nav.plus(r.ursprung, r.letzte_ortung)[:2])}
        punkte, karte = [r.lage()[:2]] + r.punkte[::-1], r.karte

        def vorbereiten():                           # bei langen Wegen zu langsam für den Regeltakt
            weg = nav.begradigen(nav.ohne_schleifen(punkte), karte)
            with st.lock:
                if self.lauf is lauf:
                    self.lotse = nav.Lotse(st, self.m, karte, r.ursprung, strecke=weg)
                    self.lotse.geortet = False       # zuerst im Stillstand sicher erkennen
                    self._rekorder_zu()
        threading.Thread(target=vorbereiten, daemon=True).start()
        return True

    def takt(self, jetzt):
        lauf = self.lauf
        if self.lotse is None:                       # wird vorbereitet
            return
        fertig = self._folgen(lauf["z"], jetzt, "fährt zurück", "")
        if self.lauf is not lauf:                    # beenden() hat schon übergeben
            return
        if fertig:
            self._angekommen()
        elif self.lotse.geortet:
            if lauf["bewegt"] and self._aufgebockt(lauf):
                self._notiz("Der LiDAR sieht kaum Bewegung (aufgebockt?), fährt nach der Fahrspur")
                self.abbrechen()
                self.st.rk["fortschritt"] = jetzt
                return
            rest = (len(self.lotse.strecke) - 1 - self.lotse.fort) * nav.PUNKT_MM
            blind = self.lotse.fehl >= (1 if lauf["blind"] or lauf["rest"] == math.inf else BLIND_AB)
            if blind != lauf["blind"]:
                lauf["blind"] = blind
                self._notiz("Der LiDAR erkennt den Ort nicht, fährt nach der Fahrspur weiter" if blind else "Der LiDAR erkennt den Ort wieder")
            if rest <= lauf["rest"] - FORTSCHRITT_MM:
                lauf.update(rest=rest, rest_seit=jetzt)
                self.st.meldung = (f"Rückkehr {'nach der Fahrspur, ungenauer' if blind else 'mit LiDAR'}, noch {f'{rest / 1000:.1f}'.replace('.', ',')} m. "
                                   "Joystick, Stopp oder Not-Stopp brechen ab.")
            elif jetzt - lauf["rest_seit"] > STECKT_S:
                self.st._rueckkehr_beenden("Rückkehr abgebrochen: Das Fahrzeug kommt nicht vorwärts.")

    def _aufgebockt(self, lauf):
        """Haben sich vor der Rückkehr nur die Räder gedreht? Einmal nach dem ersten Vergleich im Stillstand."""
        (geschaetzt, gemessen, ort), lauf["bewegt"] = lauf["bewegt"], None
        return not self.lotse.fehl and geschaetzt > 100 and gemessen + math.dist(self.lotse.lage()[:2], ort) < BEWEGT_ANTEIL * geschaetzt

    def _angekommen(self):
        st, lotse = self.st, self.lotse
        lage = lotse.lage()
        self.abweichung_mm = None if lotse.fehl else math.hypot(lage[0], lage[1])
        self.lauf = None
        self._lotse_zu()
        st._rueckkehr_beenden("Startpunkt erreicht" + (", nur geschätzt." if lotse.fehl else f", laut LiDAR {self.abweichung_mm / 10:.0f} cm daneben."))
        st.spur_loeschen()
        st.fahrtenbuch.clear()
        # Der Startpunkt bleibt, wo er war. Sonst käme bei jeder Rückkehr ein kleiner Fehler dazu.
        self._aufnehmen(lotse.karte, lage, [(0.0, 0.0), lage[:2]])

    def beenden(self, text, client=""):
        """_folgen() kommt nicht weiter: Den Rest übernimmt die einfache Rückkehr, sie weicht anders aus."""
        ziele = nav.zur_spur(self.lotse.ursprung, self.lotse.strecke[self.lotse.fort:]).tolist()
        self.abbrechen()
        self.st.protokoll.schreiben(text + " Versucht es mit Ausweichen.", self.st)
        self.st.rueckkehr_nach_spur(ziele)

    def abbrechen(self):
        """Die Rückkehr ist unterbrochen. Aufgenommen ist jetzt der Weg vom Startpunkt bis hierher."""
        lotse, self.lauf = self.lotse, None
        if lotse:
            self._lotse_zu()
            self._aufnehmen(lotse.karte, lotse.ursprung, [tuple(p) for p in lotse.strecke[lotse.fort:][::-1].tolist()])

    def _lernen(self, name, geschaetzt, gemessen):
        self.st.automation._lernen(name, geschaetzt, gemessen)

    # ---------- Nachmessen ----------

    def nachmessen(self):
        """Nach einer Rückkehr nach der Fahrspur: Wie weit neben dem Startpunkt steht das Fahrzeug?"""
        anfang, schaetzung = self.anfang, tuple(self.st.spur_pose)
        self.abweichung_mm = None
        if anfang and nav.np is not None:
            threading.Thread(target=self._nachmessen, args=(anfang, schaetzung), daemon=True).start()

    def _nachmessen(self, anfang, schaetzung):
        time.sleep(1.0)                              # ausgerollt, neue Umdrehung
        st = self.st
        with st.lock:
            scan = self._scan() if self._steht() else None
        lage = self.m["lage_bestimmen"](scan, anfang, schaetzung) if scan else None
        if lage:
            with st.lock:
                self.abweichung_mm = math.hypot(lage[0], lage[1])
                st.protokoll.schreiben(f"Abstand zum Startpunkt laut LiDAR: {self.abweichung_mm / 10:.0f} cm", st)
                if self.abweichung_mm > DANEBEN_MM and not st.rueckkehr:
                    st.meldung = f"Rückkehr beendet, aber laut LiDAR {self.abweichung_mm / 10:.0f} cm neben dem Startpunkt."
