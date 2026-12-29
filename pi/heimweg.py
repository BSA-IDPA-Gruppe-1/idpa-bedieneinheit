# -*- coding: utf-8 -*-
"""Rückkehr zum Startpunkt mit dem LiDAR (F02), IDPA Gruppe 1, mit KI-Unterstützung.

Während der Fahrt nimmt das Programm den Weg und eine Karte der Umgebung auf. Für die Rückkehr vergleicht es
jeden Scan mit dieser Karte und weiss so, wo es steht, auch wenn die Räder rutschen. Es wendet und fährt denselben
Weg vorwärts zurück, ohne die Umwege und ohne Halt (Heimfahrer, gleiche Fahrweise wie «Raum selbst erfassen»). Rückwärts
fährt es nur, wenn zum Wenden der Platz fehlt oder der Weg kurz ist. Am Startpunkt dreht es sich in die Richtung vom Anfang.
Erkennt der LiDAR die Umgebung nicht wieder, fährt es nach der geschätzten Fahrspur und sucht dabei weiter.
Kommt es so nicht durch, übernimmt die einfache Rückkehr in fahrzeug.py mit ihrem Ausweichen.
"""
import math
import threading
import time

import erkundung
import navigation as nav
from automation import KOERPER_MM, Folgen
from fahrer import Wegfahrer

ANFANG_S = 1.0               # so oft wird am Startpunkt der Scan erneuert, solange das Fahrzeug steht
PUNKTE_MIN = 60              # mit weniger Punkten lässt sich der Ort nicht wiedererkennen
VERSETZT_ANTEIL = 0.6        # stimmen weniger Punkte mit dem Scan vorher überein, wurde das Fahrzeug getragen
BEWEGT_ANTEIL = 0.25         # sieht der LiDAR weniger von der Bewegung, steht das Fahrzeug aufgebockt
WEG_MAX_M = 300              # längere Wege nimmt es nicht auf, dort gilt die Fahrspur
STECKT_S = 45.0              # so lange ohne Fortschritt auf dem Weg: Abbruch
FORTSCHRITT_MM = 100
DANEBEN_MM = 300              # so weit neben dem Startpunkt gilt er nicht als erreicht
BLIND_AB = 3                 # so viele misslungene Vergleiche nacheinander: Meldung an den Bediener
RAND_KARTE_MM = 47000        # so weit reicht die Karte des Heimfahrers um den Startpunkt
BESTAETIGEN_S = 4.0          # so lange sucht er im Stillstand seine Lage in der Karte


class Heimfahrer(Wegfahrer):
    """Fährt wie «Raum selbst erfassen», aber nur noch auf dem bekannten Weg zum Startpunkt. Der Startpunkt ist der Ursprung."""

    NAME = "Rückkehr"

    def __init__(self, heim, karte, weg, lage):
        """karte: Punktkarte der Fahrt. weg: Punkte von hier bis zum Startpunkt. lage: Hier steht das Fahrzeug."""
        self.heim = heim
        super().__init__(heim.st, heim.m, karte, lage, erkundung.V_VOLL_MM_S * float(heim.m["konfig"]["rueckkehr_tempo"]))
        self["text"] = "fährt zurück"
        self.ziel, self.bekannt = {"heim": True}, nav.np.asarray(weg, float)
        self.raster.vorgeben(self.bekannt, karte.p)
        self.heim_max_s = 120 + 6 * nav.laenge(self.bekannt) / 1000
        self._faeden()

    def _p_start(self, dt, jetzt):
        self._stopp()
        if self._geortet(jetzt):
            self._phase("planen", jetzt)
        elif jetzt - self.seit > BESTAETIGEN_S:
            self.beenden("Der LiDAR erkennt den Ort nicht sicher.")

    def _p_ziel(self, dt, jetzt):
        if not self._einparken(jetzt):
            self.heim.angekommen(self)

    def beenden(self, text, client=""):
        self.heim.nicht_angekommen(self, text)

    def rest_mm(self):
        return sum(self._laengen(erkundung.achse(self.lage()), self.ecken)) if self["phase"] == "fahren" else None


class Heimweg(Folgen):
    """Der aufgenommene Weg, rückwärts. takt() und nebenbei() laufen im Regeltakt mit gesperrtem st.lock."""

    NAME = "Rückkehr"
    beide_richtungen = True         # nur noch, wenn der Heimfahrer nicht fahren kann
    ort_noetig = False

    def __init__(self, st, m):
        self.st, self.m = st, m
        self.lauf = None                # laufende Rückkehr mit dem LiDAR
        self.fahrer = None              # Heimfahrer, sobald er weiss, wo er steht
        self.lotse = None               # sucht die Lage im Stillstand, ohne Heimfahrer führt er auch zurück
        self.rekorder = None            # nimmt den Weg auf, None: noch nicht losgefahren
        self.anfang = None              # letzter Scan am Startpunkt
        self.abweichung_mm = None       # Abstand zum Startpunkt nach der letzten Rückkehr, laut LiDAR
        self.ankunft = None             # Lage nach der letzten Rückkehr, solange das Fahrzeug dort steht
        self._zuletzt = 0.0

    # ---------- Weg aufnehmen ----------

    def neu(self):
        """Der Startpunkt ist hier, die Fahrspur beginnt gleich bei null."""
        self._rekorder_zu()
        self.anfang = self.ankunft = None

    def _steht_am_start(self):
        """Noch nicht losgefahren, oder nach einer Rückkehr noch nicht wieder."""
        p, spur = self.st.spur_pose, self.st.fahrspur
        if self.ankunft and (spur.v_n or spur.om_n or math.dist(p[:2], self.ankunft[:2]) > 10):
            self.ankunft = None
        return not any(p) or self.ankunft is not None

    def nebenbei(self, jetzt):
        """In jedem Regeltakt: am Startpunkt den Scan merken, beim Losfahren die Aufnahme beginnen."""
        if self.lauf and not self.st.rueckkehr:      # Not-Stopp, Joystick, Sperren ...
            self.abbrechen()
        if self.lauf or nav.np is None:
            return
        if self._steht_am_start():
            if jetzt - self._zuletzt >= ANFANG_S:
                self._zuletzt = jetzt
                self._am_startpunkt(self._scan())
        elif self.rekorder:
            if len(self.rekorder.punkte) * nav.PUNKT_MM > WEG_MAX_M * 1000:
                self._rekorder_zu()
                self.anfang = ()                     # nicht wieder beginnen
        elif self.anfang:
            self._aufnehmen(self.anfang)
        elif self.anfang is None and abs(self.st.links.ist - self.st.rechts.ist) < 0.12 and (scan := self._scan()):
            # Der LiDAR lief am Startpunkt noch nicht: ab hier aufnehmen, davor gilt die Fahrspur
            self._aufnehmen(nav.in_karte(self.st.spur_pose, scan), punkte=self.st.spur)

    def gedreht(self, abw, am_start):
        """Der LiDAR ist neu ausgerichtet, das Fahrzeug schaut abw (rad) weiter nach rechts als gedacht."""
        if am_start:
            self.anfang = None                       # gleich neu messen
        for lotse in (self.rekorder, self.lotse):
            if lotse:
                lotse.gedreht(abw, am_start)
        if self.lauf:
            self._folgen_gedreht(self.lauf["z"], abw)

    def _am_startpunkt(self, scan):
        if scan is None:
            return
        if self.rekorder and self.anfang:            # nach einer Rückkehr gilt die alte Karte weiter
            abstand = nav._abstand(nav.np.array(scan[::3]), nav.np.array(self.anfang))
            if (abstand < 100).mean() < VERSETZT_ANTEIL:
                self.st.spur_loeschen()              # ausser jemand hat das Fahrzeug woanders hingestellt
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
        spur = st.fahrspur
        spur.uebergabe()                             # hat eben noch die Erkundung gemessen: gleich mit ihrer Karte weiter
        if konfig["rueckkehr_lidar"] and nav.np is not None and spur.kennt_weg() and tuple(st.spur[0]) == (0.0, 0.0):
            # Der LiDAR hat die ganze Fahrt verfolgt: mit seiner Karte zurück. Sitzt er schief, wird das vor dem ersten takt() korrigiert
            self.lauf = {"a": {"tempo": 100 * konfig["rueckkehr_tempo"], "hindernis": "warten"}, "text": "", "z": {}, "rest": math.inf, "bauen": True}
            self._rekorder_zu()
            return True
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
        lauf, st = self.lauf, self.st
        if self.fahrer:
            self._fahrer_takt(lauf, jetzt)
            return
        if lauf.pop("bauen", False):
            threading.Thread(target=self._fahrer_bauen, args=(lauf, st.fahrspur.karte, list(st.spur), tuple(st.spur_pose)), daemon=True).start()
            return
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

    # ---------- mit dem Heimfahrer ----------

    def _fahrer_bauen(self, lauf, karte, spur, lage):
        """Weg und Karte vorbereiten, bei langen Wegen dauert das."""
        st = self.st
        try:
            weg = nav.ohne_schleifen([lage[:2]] + [tuple(p) for p in spur[::-1]])
            neu = Heimfahrer(self, karte, weg, lage) if abs(weg).max() < RAND_KARTE_MM else None
        except Exception as e:
            import traceback
            traceback.print_exc()
            st.protokoll.schreiben(f"Rückkehr ohne Karte ({type(e).__name__})", st)
            neu = None
        with st.lock:
            if self.lauf is not lauf:                # inzwischen abgebrochen
                if neu:
                    neu.an = False
            elif neu:
                self.fahrer, lauf["t"] = neu, st.fahrspur.zeit()
            else:
                self.lauf = None                     # dann gilt die Fahrspur
                st.rk["fortschritt"] = st.fahrspur.zeit()

    def _fahrer_takt(self, lauf, jetzt):
        dt, lauf["t"] = min(0.1, max(0.001, jetzt - lauf["t"])), jetzt
        fahrer = self.fahrer
        fahrer.takt(dt, jetzt)
        if self.fahrer is fahrer and (rest := fahrer.rest_mm()) is not None and abs(rest - lauf["rest"]) > FORTSCHRITT_MM:
            lauf["rest"] = rest
            self.st.meldung = f"Rückkehr mit LiDAR, noch {f'{rest / 1000:.1f}'.replace('.', ',')} m. Joystick, Stopp oder Not-Stopp brechen ab."

    def angekommen(self, fahrer):
        """Der Heimfahrer steht am Startpunkt."""
        st, lage = self.st, fahrer.lage()
        karte = fahrer.karte.p
        self.abweichung_mm = math.hypot(lage[0], lage[1])
        self.lauf = self.fahrer = None
        fahrer._aus()
        st._rueckkehr_beenden(f"Startpunkt erreicht, laut LiDAR {self.abweichung_mm / 10:.0f} cm daneben.")
        # Der Startpunkt bleibt, wo er war. Sonst käme bei jeder Rückkehr ein kleiner Fehler dazu
        st.spur, st.spur_pose, self.ankunft = [[0.0, 0.0]], list(lage), lage
        st.spur_version += 1
        st.fahrtenbuch.clear()
        self._aufnehmen(karte, punkte=[(0.0, 0.0), lage[:2]])

    def nicht_angekommen(self, fahrer, text):
        """Der Heimfahrer kommt nicht weiter. Der einfachen Rückkehr gelingt es vielleicht, sie weicht anders aus."""
        st, text = self.st, " ".join(text.split())
        if fahrer is not self.fahrer:
            return
        ziele = self._restweg(fahrer)
        self.abbrechen()
        if not st.freigegeben or not st.lidar.daten_frisch:
            st._rueckkehr_beenden("Rückkehr abgebrochen: " + ("LiDAR fehlt." if st.freigegeben else "Freigabe aufgehoben."))
            return
        if erkundung.FESTGEFAHREN in text:
            st._rueckkehr_beenden("Rückkehr abgebrochen: " + erkundung.FESTGEFAHREN)
            return
        st._alles_neutral()
        st.protokoll.schreiben(f"Rückkehr: {text} Versucht es mit Ausweichen.", st)
        st.rueckkehr_nach_spur(ziele)

    @staticmethod
    def _restweg(fahrer):
        """Punkte vom Ort des Fahrzeugs bis zum Startpunkt auf dem bekannten Weg."""
        weg, lage = fahrer.bekannt, fahrer.lage()
        return weg[int(nav.np.hypot(weg[:, 0] - lage[0], weg[:, 1] - lage[1]).argmin()):].tolist()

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
        if self.fahrer:
            fahrer, self.fahrer = self.fahrer, None
            fahrer._aus(False)                       # von Hand übernommen: das Gas gehört schon dem Joystick
            weg = [list(p) for p in self._restweg(fahrer)[::-1]] + [list(fahrer.lage()[:2])]
            self.st.spur = [[round(x, 1), round(y, 1)] for x, y in weg]
            self.st.spur[0] = [0.0, 0.0]
            self.st.spur_version += 1
            self._aufnehmen(fahrer.karte.p, punkte=[tuple(p) for p in weg])
            return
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
