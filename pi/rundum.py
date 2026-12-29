# -*- coding: utf-8 -*-
"""Kollisionsschutz rundum beim Fahren von Hand (IDPA Gruppe 1, mit KI-Unterstützung).

Gesperrt wird nur die Richtung, in der das Hindernis liegt, damit das Fahrzeug immer wieder wegkommt:
  vor, zurueck    etwas steht in der Spur des Fahrzeugs, näher als «Sperre unter» ab Front, Rädern oder Heck
  links, rechts   beim Drehen auf der Stelle würde eine Ecke, die Kamera oder das Heck anstossen
Seitwärts fährt das Fahrzeug nicht, darum zählt ein Hindernis neben ihm nur beim Drehen.

Den Abstand geradeaus vor der Kamera prüft weiterhin fahrzeug.py (_kollision_takt). Hier kommen die Vorderräder, das Heck
und das Drehen dazu. Automation, Rückkehr und «Raum selbst erfassen» prüfen ihren Weg selbst und bleiben unverändert.
Der LiDAR sieht nur eine Ebene: Was tiefer oder höher liegt, sperrt nicht."""
import math
import types

import erkundung
import navigation as nav

KOERPER_MM = 100             # nähere Punkte gehören zum Fahrzeug selbst
SPUR_RAND_MM = 15            # so viel Platz bleibt neben den Rädern, enge Durchgänge bleiben befahrbar
DREH_RAND_MM = 25            # so viel Platz bleibt beim Drehen
DREH_VORAUS = math.radians(30)       # so weit voraus geprüft, reicht für Messtakt und Auslaufen
DREH_LOESEN = math.radians(36)       # erst dann wieder frei, sonst flattert die Sperre
DREH_ANTEIL = 0.5            # ab hier zählt eine Kurve als Drehen
RICHTUNGEN = ("vor", "zurueck", "links", "rechts")
WORT = {"vor": "vorwärts", "zurueck": "rückwärts", "links": "Drehen nach links", "rechts": "Drehen nach rechts"}


class Rundum:
    def __init__(self, st, m):
        self.st, self.m = st, m
        self.nr = None                       # zuletzt ausgewertete Umdrehung
        self.mm = {"vor": None, "zurueck": None}
        self.zu = dict.fromkeys(RICHTUNGEN, False)
        self.greift = ()                     # Richtungen, die gerade verlangt und verweigert werden

    def _rand(self, name):
        return self.m["konfig"][name] or (erkundung.FRONT_MM if name == "lidar_front_mm" else erkundung.HECK_MM)

    def _spur(self, punkte, sinn, ende):
        """Freier Weg in mm auf der Breite des Fahrzeugs. In der Mitte ab Kamera oder Kabel, daneben ab den Rädern."""
        rad = erkundung.RAD_MM + sinn * erkundung.ACHSE_MM       # die Achsmitte liegt vor dem LiDAR
        frei = []
        for x, y in punkte:
            x, y = abs(x), y * sinn
            if x < erkundung.KAMERA_HALB_MM + SPUR_RAND_MM and y > ende - 30:
                frei.append(y - ende)
            elif x < erkundung.HALB_MM + SPUR_RAND_MM and y > rad:
                frei.append(y - rad)
        frei.sort()
        return max(0.0, frei[min(1, len(frei) - 1)]) if frei else None        # ein einzelner Punkt zählt nicht

    def _anstossen(self, punkte, winkel):
        if nav.np is None or len(punkte) < 2:
            return False
        umriss = types.SimpleNamespace(pts=nav.np.array(punkte), front=self._rand("lidar_front_mm"), heck=self._rand("lidar_heck_mm"),
                                       rang={"rand": DREH_RAND_MM})
        return not erkundung.Erkunder.drehung_frei(umriss, winkel)

    def takt(self, frisch):
        """Läuft in jedem Takt nach _kollision_takt. True: Eine Sperre hat sich geändert. Aufruf mit gesperrtem st.lock."""
        st, konfig = self.st, self.m["konfig"]
        vorher = dict(self.zu)
        if not konfig["schutz_rundum"] or st.hindernis_bis:
            self._frei()
        elif not frisch:                     # LiDAR weg: Sperren bleiben, bis der Joystick losgelassen wird
            self.mm = {"vor": None, "zurueck": None}
            if st.richtung == "stopp":
                self._frei()
        elif st.lidar.scan_nr != self.nr:
            self.nr = st.lidar.scan_nr
            punkte = [p for p in st.lidar.scan_punkte() if math.hypot(*p) > KOERPER_MM]
            for name, sinn, rand in (("vor", 1, "lidar_front_mm"), ("zurueck", -1, "lidar_heck_mm")):
                d = self.mm[name] = self._spur(punkte, sinn, self._rand(rand))
                grenze = konfig["kollision_stopp_mm"] + (self.m["KOLLISION_HYSTERESE_MM"] if self.zu[name] else 0)
                self.zu[name] = d is not None and d < grenze
            for name, sinn in (("links", -1), ("rechts", 1)):
                self.zu[name] = self._anstossen(punkte, sinn * (DREH_LOESEN if self.zu[name] else DREH_VORAUS))
        if self.zu["zurueck"] and not vorher["zurueck"]:
            st._faehrt_selbst() or st.protokoll.schreiben(f"Kollision: rückwärts gesperrt, {self.mm['zurueck'] / 10:.0f} cm", st)
        return self.zu != vorher

    def _frei(self):
        self.nr = None
        self.mm = {"vor": None, "zurueck": None}
        self.zu = dict.fromkeys(RICHTUNGEN, False)

    def begrenzen(self, links, rechts):
        """Nimmt aus dem Fahrbefehl nur den gesperrten Anteil heraus, der Rest bleibt."""
        vor, dreh = (links + rechts) / 2, (links - rechts) / 2
        weg = []
        if vor > 0 and (self.zu["vor"] or self.st.kollision_sperre):
            vor = 0.0
            weg.append("vor")
        elif vor < 0 and self.zu["zurueck"]:
            vor = 0.0
            weg.append("zurueck")
        seite = "rechts" if dreh > 0 else "links"
        if dreh and abs(dreh) > abs(vor) * DREH_ANTEIL and self.zu[seite]:
            dreh = 0.0
            weg.append(seite)
        for name in weg:
            if name in ("links", "rechts") and name not in self.greift:
                self.st.protokoll.schreiben(f"Kollision: {WORT[name]} gesperrt", self.st)
        self.greift = tuple(weg)
        return vor + dreh, vor - dreh

    def stand(self):
        """Für die App. None: ausgeschaltet, dann schützt es nur geradeaus vorne."""
        konfig = self.m["konfig"]
        if not konfig["schutz_rundum"]:
            return None
        zu = dict(self.zu, vor=self.zu["vor"] or self.st.kollision_sperre)
        hinten = self.mm["zurueck"]
        return {"gesperrt": [n for n in RICHTUNGEN if zu[n]], "greift": list(self.greift),
                "vorne_mm": None if self.mm["vor"] is None else round(self.mm["vor"]),
                "hinten_mm": None if hinten is None else round(hinten),
                "heck_mm": self._rand("lidar_heck_mm"), "halb_mm": erkundung.HALB_MM}
