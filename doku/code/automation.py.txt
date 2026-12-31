# -*- coding: utf-8 -*-
"""Automationen: selbst zusammengestellte Abläufe aus einzelnen Schritten (IDPA Gruppe 1, mit KI-Unterstützung).

Ein Ablauf ist eine Liste von Schritten (fahren, drehen, Foto, Karte messen, Wache ...). Erstellt und
gestartet wird er in der App im Bereich «Automation», gespeichert in ~/erkundung/automationen.json.

Sicherheit: läuft nur mit Freigabe, nur vom Steuergerät aus und nur mit laufendem LiDAR. Joystick,
Stopp-Taste, Not-Stopp und Sperren brechen sofort ab. Reisst die Verbindung zur App ab, läuft der Ablauf zu Ende,
ausser die Einstellung «Selbständiges Fahren ohne Verbindung fortsetzen» ist aus.
Genauigkeit: Es gibt keine Radsensoren. Strecke und Winkel werden zuerst aus den Reglersignalen
geschätzt. Nach jeder Fahrt und Drehung vergleicht das Programm den LiDAR-Scan mit dem vorher,
bessert einmal nach und lernt daraus, wie weit das Fahrzeug wirklich fährt und dreht.
Zu einem Punkt oder auf einer aufgenommenen Strecke vergleicht es unterwegs laufend (navigation.py).
Gerade Stücke und Drehungen führt der Ablauffahrer aus (fahrer.py), er kennt die Lage zehnmal pro Sekunde. Nur wenn
der LiDAR die Umgebung nicht wiedererkennt, gilt das Verfahren mit Schätzen und Nachmessen.
"""
import json
import math
import os
import re
import threading
import time
import types
import uuid
from datetime import datetime

import bericht
import erkundung
import glas
import navigation as nav
from fahrer import Ablauffahrer

MAX_AUTOMATIONEN = 30
MAX_SCHRITTE = 30
MAX_S = 3600                 # eine Automation dauert höchstens eine Stunde
ABSTAND_MM = 150             # so viel Platz bleibt mindestens vor einem Hindernis
HALBBREITE_MM = 180          # halbe Fahrzeugbreite mit Rand
STREIF_MM = 125              # halbe Breite über die Räder, ohne Rand
DREH_RAND_MM = 15            # so viel Platz bleibt beim Drehen mindestens
KOERPER_MM = 100             # nähere Punkte gehören zum Fahrzeug selbst
RUHE_S = 0.6                 # stillstehen, bevor ein Scan verglichen wird
WARTEN_HINDERNIS_S = 10.0    # so lange wartet «warten» auf einen freien Weg
ETAPPE_MM = 1000             # längere Fahrten in Etappen, dazwischen misst der LiDAR nach
ETAPPE_GRAD = 60
MESSFAHRT_MM = 200           # so weit fährt es hin und zurück, um die Ausrichtung des LiDAR zu messen
WACHE_SEKTOR = 5             # Grad
WACHE_NAEHER_MM = 300        # so viel näher als der Ruhezustand gilt als Bewegung
WACHE_PAUSE_S = 6.0          # nach einem Alarm

SEITE_MM = 150               # LiDAR-Mitte bis zur Seite des Fahrzeugs (geschätzt)
MAX_STRECKEN = 20
STRECKE_MAX_M = 50           # so lang darf eine Aufnahme werden
AUFNAHME_MAX_S = 900
STRECKE_MIN_MM = 300
ZIEL_MM = 60                 # Ziel gilt als erreicht
VORAUS_MM = 280              # auf diesen Punkt des Wegs zielt das Fahrzeug
DREHEN_AB = math.radians(24) # grösserer Richtungsfehler: auf der Stelle drehen, beim Rollen lenkt das Fahrzeug nur schwach
FEST_MM = 130                # so nah am angepeilten Punkt sucht es den nächsten
DREH_SANFT = math.radians(30)   # so viel vor dem Ziel dreht es langsamer
DREH_STUECK = math.radians(60)  # danach stehen bleiben und nachmessen
AUSLAUF_DREH_S = 0.20        # nach dem Stopp dreht und rollt es noch so lange mit dem letzten Tempo weiter
AUSLAUF_ROLL_S = 0.28
KURS_RAD = math.radians(15)  # weicht die Richtung stärker vom Soll ab, gilt die neue (zum Beispiel nach «der Wand entlang»)
ORTEN_FEHL_MAX = 5           # so viele misslungene Vergleiche nacheinander: Abbruch
RUECKSETZEN_MM = 150
RUECKWAERTS_AB = math.radians(90)          # liegt der Weg weiter hinten, fährt die Rückkehr rückwärts statt zu wenden
RUECKWAERTS_HYSTERESE = math.radians(15)
HEIM_WARTEN_S = 10.0         # Vorwarnung, bevor es selbst zurückfährt
HEIM_WLAN_S = 8.0            # so lange muss das WLAN schwach sein
HEIM_AB_MM = 500             # näher am Startpunkt lohnt sich die Rückkehr nicht

# Art: (Titel, {Feld: (Minimum, Maximum, Standard)})
ARTEN = {
    "fahren": ("Fahren", {"cm": (-500, 500, 50)}),
    "bis_hindernis": ("Fahren bis Hindernis", {"abstand_cm": (15, 200, 40)}),
    "wand": ("Der Wand entlang", {"seite": ("rechts", "links"), "abstand_cm": (20, 100, 30), "cm": (50, 2000, 300)}),
    "strecke": ("Strecke abfahren", {"strecke": None}),
    "drehen": ("Drehen", {"grad": (-360, 360, 90)}),
    "warten": ("Warten", {"s": (1, 300, 3)}),
    "kamera": ("Kamera ausrichten", {"schwenken": (-90, 90, 0), "neigen": (-45, 45, 0)}),
    "foto": ("Foto", {}),
    "video_start": ("Video starten", {}),
    "video_stopp": ("Video stoppen", {}),
    "karte": ("LiDAR-Karte messen", {}),
    "markierung": ("Markierung", {}),
    "wache": ("Wache halten", {"minuten": (1, 30, 5)}),
    "rueckkehr": ("Zurück zum Startpunkt", {}),
    "erkunden": ("Raum selbst erfassen", {}),
}
NUR_AM_SCHLUSS = ("rueckkehr", "erkunden")
FAHRTEN = ("fahren", "bis_hindernis", "wand", "strecke", "ziel")      # davor muss der LiDAR nach vorne schauen
MIT_FAHRER = ("fahren", "bis_hindernis", "drehen")                    # das führt der Ablauffahrer aus
OHNE_FAHRER = ("wand", "strecke", "ziel", "rueckkehr", "erkunden")    # diese Schritte fahren selbst
HINDERNIS = ("warten", "weiter", "stopp")


def pruefen(daten):
    """Prüft einen Ablauf aus der App und gibt ihn bereinigt zurück. ValueError mit Text für die App."""
    if not isinstance(daten, dict):
        raise ValueError("Ungültige Automation")
    name = " ".join(str(daten.get("name", "")).split())[:40]
    if not name:
        raise ValueError("Bitte einen Namen eingeben")
    roh = daten.get("schritte")
    if not isinstance(roh, list) or not roh:
        raise ValueError("Mindestens ein Schritt ist nötig")
    if len(roh) > MAX_SCHRITTE:
        raise ValueError(f"Höchstens {MAX_SCHRITTE} Schritte")
    schritte = []
    for i, s in enumerate(roh):
        if not isinstance(s, dict) or s.get("art") not in ARTEN:
            raise ValueError(f"Schritt {i + 1}: unbekannte Art")
        titel, felder = ARTEN[s["art"]]
        neu = {"art": s["art"]}
        for feld, grenzen in felder.items():
            wert = s.get(feld)
            if feld == "strecke":
                if not isinstance(wert, str) or not re.fullmatch(r"[0-9a-f]{8}", wert):
                    raise ValueError(f"Schritt {i + 1}, {titel}: zuerst eine Strecke aufnehmen und auswählen")
                neu[feld] = wert
            elif feld == "seite":
                if wert not in grenzen:
                    raise ValueError(f"Schritt {i + 1}, {titel}: rechts oder links wählen")
                neu[feld] = wert
            else:
                neu[feld] = _zahl(s.get(feld, grenzen[2]), *grenzen[:2], f"Schritt {i + 1}, {titel}")
        if s["art"] in ("fahren", "drehen") and next(v for k, v in neu.items() if k != "art") == 0:
            raise ValueError(f"Schritt {i + 1}, {titel}: 0 bewegt nichts")
        if s["art"] in NUR_AM_SCHLUSS and i < len(roh) - 1:
            raise ValueError(f"«{titel}» geht nur als letzter Schritt")
        schritte.append(neu)
    mal = _zahl(daten.get("wiederholen", 1), 1, 20, "Durchgänge")
    if mal > 1 and schritte[-1]["art"] in NUR_AM_SCHLUSS:
        raise ValueError(f"Mit «{ARTEN[schritte[-1]['art']][0]}» am Schluss ist nur 1 Durchgang möglich")
    hindernis = daten.get("hindernis", "warten")
    if hindernis not in HINDERNIS:
        raise ValueError("Unbekanntes Verhalten bei Hindernis")
    return {"name": name, "schritte": schritte, "wiederholen": mal, "hindernis": hindernis,
            "tempo": _zahl(daten.get("tempo", 25), 10, 50, "Tempo")}


def _zahl(wert, unten, oben, titel):
    if isinstance(wert, bool) or not isinstance(wert, (int, float)) or not math.isfinite(wert):
        raise ValueError(f"{titel}: Zahl erwartet")
    if not unten <= wert <= oben:
        raise ValueError(f"{titel}: erlaubt sind {unten} bis {oben}")
    return int(round(wert))


class Folgen:
    """Fährt einem Weg nach, den ein Lotse (navigation.py) kennt. Gemeinsam für Automation und Heimweg.

    lauf: laufende Fahrt mit mindestens {"a": {"tempo": Prozent, "hindernis": ...}, "text": ...}
    beide_richtungen: rückwärts fahren statt wenden, wenn der Weg hinter dem Fahrzeug liegt
    ort_noetig: anhalten, wenn der LiDAR den Ort nicht mehr erkennt. Sonst geht es nach der Fahrspur weiter,
                bis er ihn wieder erkennt. Hindernisse sieht das Fahrzeug in beiden Fällen."""

    NAME = "Automation"
    beide_richtungen = False
    ort_noetig = True

    def _halt(self):
        self.st._rk_setzen(0.0, 0.0)

    def _steht(self):
        return not self.st.links.signal and not self.st.rechts.signal

    def _noch_im_stand(self, seit, jetzt):
        """Der LiDAR hat seit dem Startpunkt noch keine Bewegung gesehen: Auf Teppich braucht es zuerst mehr Gas. Bis dahin zählt die
        Schätzung aus den Reglersignalen nicht. Nach 4 s gilt sie doch, dann steht das Fahrzeug wohl aufgebockt."""
        return self.st.lidar.daten_frisch and not self.st.fahrspur.gesehen and jetzt - seit < 4.0

    def _dreht_aus(self):
        """So weit (rad) dreht es nach dem Stopp noch weiter."""
        return min(0.25, abs(self.st.fahrspur.om_n) * AUSLAUF_DREH_S)

    def _notiz(self, text):
        self.st.protokoll.schreiben(f"{self.NAME}: {text}", self.st)

    def _rand(self, name):
        return self.m["konfig"][name] or (erkundung.FRONT_MM if name == "lidar_front_mm" else erkundung.HECK_MM)

    def _frei(self, vorwaerts):
        """Freier Weg ab Front oder Heck in mm, auf der Breite des Fahrzeugs."""
        sinn, ende = (1, self._rand("lidar_front_mm")) if vorwaerts else (-1, self._rand("lidar_heck_mm"))
        frei = []
        for x, y in self.st.lidar.scan_punkte():
            x, y = abs(x), y * sinn
            if y <= 0 or x * x + y * y < KOERPER_MM ** 2:
                continue
            if x < erkundung.KAMERA_HALB_MM + 30:    # vor der Kamera oder hinter dem Kabel
                frei.append(y - ende)
            elif x < (HALBBREITE_MM if y > ende else STREIF_MM):     # vor den Rädern, daneben stört nur, was es streift
                frei.append(y - (ende if y > ende + 200 else min(ende, erkundung.RAD_MM)))
        frei.sort()
        return frei[min(1, len(frei) - 1)] if frei else 6000.0       # ein einzelner Punkt zählt nicht

    def _platz_zum_drehen(self, winkel):
        """Stösst es an, wenn es sich um winkel (rad) dreht? Geprüft wird der Umriss mit der Kamera, nicht ein Kreis."""
        punkte = [p for p in self.st.lidar.scan_punkte() if math.hypot(*p) > KOERPER_MM]
        if nav.np is None or len(punkte) < 2:
            return True
        umriss = types.SimpleNamespace(pts=nav.np.array(punkte), front=self._rand("lidar_front_mm"), heck=self._rand("lidar_heck_mm"),
                                       rang={"rand": DREH_RAND_MM})
        return erkundung.Erkunder.drehung_frei(umriss, winkel)

    def _blockiert(self, z, jetzt, was):
        """Weg versperrt. True: diesen Schritt überspringen."""
        self._halt()
        art = self.lauf["a"]["hindernis"]
        if art == "warten":
            ab = z.setdefault("blockiert", jetzt)
            self.lauf["text"] = was + ", wartet"
            if jetzt - ab < WARTEN_HINDERNIS_S:
                return False
        if art == "weiter":
            self._notiz(was + ", nächster Schritt")
            return True
        self.beenden(f"{self.NAME} gestoppt: {was}.")
        return False

    def _lenken(self, fehler, frei, rueckwaerts=False):
        """Fahren mit Lenkung. Vor Hindernissen langsamer."""
        v = self.lauf["a"]["tempo"] / 100
        v = max(0.1, v * min(1.0, max(0.0, frei - ABSTAND_MM) / 250))
        s = v * 0.8 * max(-1.0, min(1.0, fehler / DREHEN_AB))
        if rueckwaerts:
            v = -v
        self.st._rk_setzen(v + s, v - s)

    def _platz_schaffen(self, z, vorwaerts):
        """Ein Stück in diese Richtung ausweichen. False, wenn es dort auch eng ist oder schon oft versucht wurde."""
        if z.get("ruecksetzer", 0) >= 6 or self._frei(vorwaerts) <= ABSTAND_MM + RUECKSETZEN_MM / 2:
            return False
        x, y, _ = self.st.spur_pose
        z.update(zurueck=(x, y, vorwaerts), ruecksetzer=z.get("ruecksetzer", 0) + 1)
        return True

    def _stelle_drehen(self, z, jetzt, fehler):
        """Dreht auf der Stelle. Fehlt dafür der Platz, zuerst ein Stück zurück."""
        if not self._platz_zum_drehen(fehler):
            if self._platz_schaffen(z, False) or (self.beide_richtungen and self._platz_schaffen(z, True)):
                return False
            return self._blockiert(z, jetzt, "zu wenig Platz zum Drehen")
        z.pop("blockiert", None)
        d = max(self.lauf["a"]["tempo"] / 100, self.m["konfig"]["dreh_tempo_min"]) * (1 if fehler > 0 else -1)
        self._drehen_sanft(d, fehler)
        return False

    def _drehen_sanft(self, d, rest):
        d *= max(0.35, min(1.0, abs(rest) / DREH_SANFT))
        self.st._rk_setzen(d, -d)

    def _ruecksetzen(self, z):
        ab = z.get("zurueck")
        if not ab:
            return False
        p, vorwaerts = self.st.spur_pose, ab[2]
        if math.hypot(p[0] - ab[0], p[1] - ab[1]) >= RUECKSETZEN_MM or self._frei(vorwaerts) <= ABSTAND_MM:
            z["zurueck"] = None
            self._halt()
            return False
        v = max(0.1, min(0.2, self.lauf["a"]["tempo"] / 100)) * (1 if vorwaerts else -1)
        self.st._rk_setzen(v, v)
        return True

    def _lotse_zu(self):
        if self.lotse:
            self.lotse.stopp()
            self.lotse = None

    def _folgen_gedreht(self, z, abw):
        """Der LiDAR ist neu ausgerichtet: Der Winkel zum nächsten Punkt wird neu bestimmt."""
        z.update(dreh=None, fest=None)
        if "ort_vorher" in z:
            x, y, a = z["ort_vorher"]
            z["ort_vorher"] = (x, y, a + abw)
        if "nr" in z and self.lotse:
            z["nr"] = self.lotse.weg_nr              # einen Weg mit der neuen Richtung abwarten

    def _orten_verlangen(self, z, jetzt):
        """Bleibt stehen, bis der Lotse einen Scan im Stillstand verglichen hat. True, wenn fertig."""
        lotse = self.lotse
        if "ort_nr" not in z:
            self._halt()
            if not self._steht():
                z["halt_seit"] = jetzt
            if jetzt - z.setdefault("halt_seit", jetzt) < RUHE_S:
                return False
            z["ort_vorher"] = lotse.lage()
            lotse.anfrage += 1
            z["ort_nr"] = lotse.anfrage
        if lotse.antwort[0] != z["ort_nr"]:
            return False
        del z["ort_nr"], z["halt_seit"]
        return True

    def _folgen(self, z, jetzt, text, fehler_start):
        lotse = self.lotse
        if z.get("phase") is None:                   # zuerst: wo steht es?
            self.lauf["text"] = "sucht seine Lage in der Karte"
            if self._orten_verlangen(z, jetzt):
                if not lotse.antwort[1] and self.ort_noetig:
                    self.beenden(f"{self.NAME} gestoppt: {fehler_start}")
                    return False
                lotse.geortet = True                 # sucht ab jetzt den Weg
                z.update(phase="fahren", fortschritt=jetzt, nr=lotse.weg_nr, start_nr=lotse.weg_nr)
            return False
        self.lauf["text"] = text
        if lotse.fehler:
            self.beenden(f"{self.NAME} gestoppt: Navigation: {lotse.fehler}")
            return False
        if lotse.fehl >= ORTEN_FEHL_MAX and self.ort_noetig:
            self.beenden(f"{self.NAME} gestoppt: Das Fahrzeug weiss nicht mehr sicher, wo es steht.")
            return False
        if z["phase"] == "orten":
            if self._orten_verlangen(z, jetzt):
                gedreht, vorher = z.pop("gedreht_spur", 0.0), z["ort_vorher"]
                if lotse.antwort[1] and abs(gedreht) > math.radians(20):
                    self._lernen("faktor_dreh", gedreht, gedreht + nav.rund(lotse.lage()[2] - vorher[2]))
                z.update(phase="fahren", nr=lotse.weg_nr, fortschritt=jetzt)
                if z.pop("schluss", False):
                    z["schluss_nr"] = z.get("schluss_nr", 0) + 1
            return False
        if self._ruecksetzen(z):
            z["fortschritt"] = jetzt
            return False
        if self.st.antrieb.haengt:                   # Gas, aber keine Bewegung: Es steht an etwas an, das der LiDAR nicht sieht
            self._halt()
            self._notiz("bewegt sich nicht, weicht aus")
            z.update(dreh=None, fest=None)
            vor = bool(z.get("rueckwaerts"))
            if not self._platz_schaffen(z, vor) and not self._platz_schaffen(z, not vor):
                self.beenden(f"{self.NAME} gestoppt: Das Fahrzeug steckt fest.")
            return False
        if lotse.weg_nr <= z["nr"] + (1 if z["nr"] == z["start_nr"] else 0):    # Weg nach der Ortung abwarten
            self._halt()
            return False
        weg = lotse.weg
        if not weg:
            return self._blockiert(z, jetzt, "kein freier Weg")
        x, y, a = lotse.lage()
        ende = lotse.ziel or tuple(lotse.strecke[-1])
        am_schluss = lotse.strecke is None or lotse.fort >= len(lotse.strecke) - 8
        rest = math.hypot(weg[-1][0] - x, weg[-1][1] - y) if lotse.strecke is None else math.hypot(ende[0] - x, ende[1] - y)
        if am_schluss and rest < ZIEL_MM:            # am Ziel nachmessen, höchstens zweimal nachbessern
            if z.get("genau"):
                self._notiz(f"angekommen, {rest / 10:.0f} cm daneben")
                return True
            z.update(phase="orten", genau=True)
            return False
        if z.get("genau") and z.get("nachbessern", 0) >= 2:
            self._notiz(f"angekommen, {rest / 10:.0f} cm daneben")
            return True
        if z.get("genau"):
            z.update(genau=False, nachbessern=z.get("nachbessern", 0) + 1)
        # Punkt auf dem Weg, ein Stück voraus
        i = min(range(len(weg)), key=lambda k: math.hypot(weg[k][0] - x, weg[k][1] - y))
        while i < len(weg) - 1 and math.hypot(weg[i][0] - x, weg[i][1] - y) < VORAUS_MM:
            i += 1
        # Nach einer Drehung gilt derselbe Punkt, bis es dort ist. Sonst zeigt der Weg an Ecken nach jeder Drehung woandershin.
        punkt, fest = weg[i], z.get("fest")
        if fest and math.hypot(fest[0] - x, fest[1] - y) > FEST_MM:
            punkt = fest
        else:
            z["fest"] = None
        fehler = nav.rund(math.atan2(punkt[0] - x, punkt[1] - y) - a)
        vorher = z.get("rueckwaerts")
        rueckwaerts = z["rueckwaerts"] = self.beide_richtungen and abs(fehler) > (
            RUECKWAERTS_AB - RUECKWAERTS_HYSTERESE if z.get("rueckwaerts") else RUECKWAERTS_AB + RUECKWAERTS_HYSTERESE)
        if rueckwaerts:
            fehler = nav.rund(fehler + math.pi)
        if vorher is not None and rueckwaerts != vorher:     # an einer Kehre: diesen Punkt wirklich anfahren
            z["fest"] = punkt
        dreh = z.get("dreh")
        if dreh is None and abs(fehler) > DREHEN_AB:
            dreh = z["dreh"] = (self.st.spur_pose[2], max(-DREH_STUECK, min(DREH_STUECK, fehler)))
            z["fest"] = punkt
        if dreh is not None:
            gedreht = self.st.spur_pose[2] - dreh[0]
            if abs(gedreht) >= abs(dreh[1]) - math.radians(2) - self._dreht_aus():
                z.update(dreh=None, phase="orten", gedreht_spur=gedreht)
                self._halt()
                return False
            weiter = self._stelle_drehen(z, jetzt, dreh[1] - gedreht)
            if z.get("zurueck"):
                z.update(dreh=None, fest=None)
            return weiter
        frei = self._frei(not rueckwaerts)
        if frei <= ABSTAND_MM:
            self._halt()
            z["fest"] = None
            if am_schluss and rest < 200:
                self._notiz(f"Ziel zu nah am Hindernis, hält {rest / 10:.0f} cm davor")
                return True
            if z.get("uebersprungen") != lotse.fort and lotse.ueberspringen():    # so nah an die Wand muss es nicht
                z.update(uebersprungen=lotse.fort, nr=lotse.weg_nr)
                return False
            if jetzt - z["fortschritt"] > 1.5 and self._platz_schaffen(z, rueckwaerts):
                lotse.ausweichen()
                return False
            return self._blockiert(z, jetzt, "Hindernis hinten" if rueckwaerts else "Hindernis vorne") if jetzt - z["fortschritt"] > 2 else False
        z.pop("blockiert", None)
        z["fortschritt"] = jetzt
        self._lenken(fehler, min(frei, ABSTAND_MM + rest) if am_schluss else frei, rueckwaerts)
        return False


class Automation(Folgen):
    """st: Steuerung. m: Namensraum von fahrzeug.py (globals()), dort liegen konfig, freie_strecke usw.
    takt() läuft im Regeltakt (50 Hz) mit gesperrtem st.lock, langsame Dinge laufen in eigenen Fäden."""

    def __init__(self, st, m, datei):
        self.st, self.m, self.datei = st, m, datei
        self.lauf = None
        self.liste = []
        self.faktor_weg = self.faktor_dreh = 1.0     # wirklich / geschätzt, gelernt
        self.fehler = None
        self.lotse = None                            # Navigation des laufenden Schritts
        self.fahrer = None                           # Ablauffahrer, sobald der erste Schritt mit Fahren beginnt
        self.aufnahme = None                         # {"lotse", "name", "start"}
        self.karte_ursprung = (0.0, 0.0, 0.0)        # Beginn der Fahrspur, gesehen in der Gesamtkarte
        self.heim = None                             # Vorwarnung: {"art", "text", "bis"}
        self.heim_ruhe = set()                       # "akku", "wlan": schon gemeldet oder abgelehnt
        self.wlan_schwach_seit = None
        self.strecken_ordner = datei.parent / "strecken"
        self.strecken = {}                           # Kennung: {"id", "name", "zeit", "laenge_m"}
        self._laden()
        self._strecken_laden()
        self.schreiber = bericht.Fahrtenschreiber(st, m, datei.parent / "berichte")

    # ---------- Speichern ----------

    def _laden(self):
        try:
            roh = json.loads(self.datei.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            self.fehler = "automationen.json ist beschädigt und wurde nicht geladen."
            try:                               # nicht überschreiben, sondern aufheben
                os.replace(self.datei, self.datei.with_suffix(".defekt"))
            except OSError:
                pass
            return
        if not isinstance(roh, dict):
            return
        for a in roh.get("automationen", []):
            try:
                self.liste.append(dict(pruefen(a), id=str(a["id"])))
            except (ValueError, KeyError, TypeError):
                self.fehler = "Eine gespeicherte Automation ist ungültig und wurde weggelassen."
        for n in ("faktor_weg", "faktor_dreh"):          # gelten für das Modell in fahrspur.py
            w = roh.get(n + "_3")
            if isinstance(w, (int, float)) and 0.3 <= w <= 3.0:
                setattr(self, n, float(w))

    def _schreiben(self, liste):
        self.datei.parent.mkdir(parents=True, exist_ok=True)
        neu = self.datei.with_suffix(".neu")
        with open(neu, "w", encoding="utf-8") as f:
            json.dump({"automationen": liste, "faktor_weg_3": round(self.faktor_weg, 3),
                       "faktor_dreh_3": round(self.faktor_dreh, 3)}, f, indent=1, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(neu, self.datei)

    def daten(self):
        berichte = self.schreiber.liste()
        with self.st.lock:
            return {"automationen": list(self.liste), "fehler": self.fehler, "berichte": berichte, "direkt": True,
                    "laufend": self.lauf and {"name": self.lauf["a"]["name"], "schritte": self.lauf["a"]["schritte"]},
                    "strecken": sorted(self.strecken.values(), key=lambda s: s["zeit"]),
                    "faktor_weg": round(self.faktor_weg, 2), "faktor_dreh": round(self.faktor_dreh, 2),
                    "heim": {n: self.m["konfig"][n] for n in ("heim_akku", "heim_akku_prozent", "heim_wlan", "heim_wlan_dbm")},
                    "front_gemessen": self.m["konfig"]["lidar_front_mm"] > 0}

    # ---------- Befehle aus der App ----------

    def aktion(self, daten, client):
        was = daten.get("aktion")
        if was == "speichern":
            neu = pruefen(daten.get("automation"))
            kennung = str(daten["automation"].get("id") or "")
            with self.st.lock:
                liste = list(self.liste)
                stelle = next((i for i, a in enumerate(liste) if a["id"] == kennung), None)
                if stelle is None:
                    if len(liste) >= MAX_AUTOMATIONEN:
                        raise ValueError(f"Höchstens {MAX_AUTOMATIONEN} Automationen")
                    neu["id"] = uuid.uuid4().hex[:8]
                    liste.append(neu)
                else:
                    neu["id"] = kennung
                    liste[stelle] = neu
                self._schreiben(liste)
                self.liste = liste
            return neu["id"]
        if was == "loeschen":
            with self.st.lock:
                liste = [a for a in self.liste if a["id"] != daten.get("id")]
                if len(liste) == len(self.liste):
                    raise ValueError("Diese Automation gibt es nicht mehr")
                self._schreiben(liste)
                self.liste = liste
            return None
        if was == "start":
            neu = pruefen(daten["automation"]) if daten.get("automation") else None      # ohne zu speichern
            with self.st.lock:
                a = dict(neu, id=None) if neu else next((a for a in self.liste if a["id"] == daten.get("id")), None)
                if a is None:
                    raise ValueError("Diese Automation gibt es nicht mehr")
                self._starten(a, client)
            return None
        if was == "ziel":
            return self._zu_punkt(daten, client)
        if was in ("aufnahme_start", "aufnahme_stopp", "aufnahme_verwerfen"):
            return self._aufnahme_aktion(was, daten, client)
        if was == "strecke_loeschen":
            return self._strecke_loeschen(str(daten.get("id")))
        if was == "strecke_start":
            with self.st.lock:
                s = self.strecken.get(str(daten.get("id")))
                if s is None:
                    raise ValueError("Diese Strecke gibt es nicht mehr")
                self._starten({"id": None, "name": s["name"], "wiederholen": 1, "hindernis": "warten",
                               "tempo": _zahl(daten.get("tempo", 25), 10, 50, "Tempo"),
                               "schritte": [{"art": "strecke", "strecke": s["id"]}]}, client)
            return None
        if was == "heim_nein":
            with self.st.lock:
                if self.heim and client == self.st.aktiver_client:
                    self.heim_ruhe.add(self.heim["art"])
                    self.heim = None
                    self.st.meldung = "Rückkehr abgelehnt, das Fahrzeug bleibt hier."
                    self.st.protokoll.schreiben(self.st.meldung, self.st, client)
            return None
        if was == "stopp":
            with self.st.lock:
                if self.lauf and client == self.st.aktiver_client:
                    self.beenden("Automation gestoppt.", client)
            return None
        raise ValueError("Unbekannte Aktion")

    def _starten(self, a, client):
        st = self.st
        if not st.freigegeben or client != st.aktiver_client:
            raise ValueError("Zuerst im Bereich Fahren freigeben")
        if self.lauf or st.ek or st.rueckkehr or st.testfahrt_bis or st.richtung != "stopp":
            raise ValueError("Das Fahrzeug fährt schon")
        if not st.lidar.daten_frisch:
            raise ValueError("Ohne LiDAR erkennt das Fahrzeug keine Hindernisse")
        if st.lidar.mittel is not None or st.gesamtkarte.laeuft:
            raise ValueError("Zuerst die laufende Kartenmessung abwarten")
        if self.aufnahme:
            raise ValueError("Zuerst die Aufnahme der Strecke beenden")
        arten = {s["art"] for s in a["schritte"]}
        if arten & {"wand", "strecke", "ziel"} and nav.np is None:
            raise ValueError("Paket python3-numpy fehlt auf dem Fahrzeug")
        for s in a["schritte"]:
            if s["art"] == "strecke" and s["strecke"] not in self.strecken:
                raise ValueError("Die gewählte Strecke gibt es nicht mehr")
        st._alles_neutral()
        if a["schritte"][-1]["art"] == "rueckkehr":
            st.spur_loeschen()                       # der Startpunkt ist hier
        jetzt = time.monotonic()
        self.lauf = {"a": a, "i": 0, "runde": 1, "start": jetzt, "schritt": {}, "seit": jetzt,
                     "client": client, "text": "startet", "video": False, "alarme": 0}
        st.meldung = f"Automation «{a['name']}» läuft. Joystick, Stopp oder Not-Stopp brechen ab."
        st.protokoll.schreiben(f"Automation «{a['name']}» gestartet", st, client)

    def beenden(self, text, client=""):
        """Hält sofort an. Aufruf mit gesperrtem st.lock."""
        lauf, self.lauf = self.lauf, None
        if lauf is None:
            return
        st = self.st
        self._lotse_zu()
        self._fahrer_zu()
        st._alles_neutral()
        if lauf["schritt"].get("misst") and st.lidar.mittel is not None:
            st.lidar.mittel_abbrechen("Automation beendet")
        if lauf["video"]:                            # nur das eigene Video, nicht das des Bedieners
            threading.Thread(target=st.video_aktion, args=("stopp", lauf["client"]), daemon=True).start()
        self.schreiber.beenden(text)
        st.meldung = text
        st.protokoll.schreiben(text, st, client)

    def stand(self):
        l = self.lauf
        if not l:
            return None
        return {"id": l["a"]["id"], "name": l["a"]["name"], "schritt": l["i"] + 1, "von": len(l["a"]["schritte"]),
                "runde": l["runde"], "runden": l["a"]["wiederholen"], "text": l["text"],
                "dauer_s": int(time.monotonic() - l["start"]), "alarme": l["alarme"], "weg": self._weg_stand()}

    def _weg_stand(self):
        """Lage, Ziel und Weg für die Karte in der App."""
        lotse = self.lotse
        if not lotse or not lotse.geortet:
            return None
        weg, lage = lotse.weg or [], lotse.lage()
        punkte = weg[::max(1, len(weg) // 40)] + weg[-1:]
        return {"rahmen": self.lauf["a"].get("rahmen", "live"), "lage": [round(lage[0]), round(lage[1]), round(math.degrees(lage[2]), 1)],
                "punkte": [[round(x), round(y)] for x, y in punkte]}

    def stand_neben(self):
        """Was neben einem Ablauf läuft: Aufnahme einer Strecke und die Vorwarnung zur Rückkehr."""
        a, h = self.aufnahme, self.heim
        return {"aufnahme": a and {"name": a["name"], "laenge_m": round(nav.laenge(a["lotse"].punkte) / 1000, 1),
                                   "unsicher": a["lotse"].fehl >= 3},
                "heim": h and {"text": h["text"], "rest_s": max(0, math.ceil(h["bis"] - time.monotonic()))},
                "bericht": self.schreiber.stand(time.monotonic())}

    # ---------- Ablauf ----------

    def takt(self, jetzt):
        l, st = self.lauf, self.st
        if not st.freigegeben:
            return self.beenden("Automation abgebrochen: Freigabe aufgehoben.")
        if not st.lidar.daten_frisch:
            return self.beenden("Automation abgebrochen: LiDAR fehlt.")
        if jetzt - l["start"] > MAX_S:
            return self.beenden("Automation beendet: länger als eine Stunde.")
        if st.fahrspur.ausrichtung.haelt_an():       # LiDAR war verdreht, wird im Stillstand korrigiert
            return
        schritt = l["a"]["schritte"][l["i"]]
        dt, l["t"] = min(0.1, max(0.001, jetzt - l.get("t", jetzt - 0.02))), jetzt
        if self.fahrer:
            if schritt["art"] in OHNE_FAHRER:
                self._fahrer_zu()
            elif schritt["art"] not in MIT_FAHRER:
                self.fahrer.ruht(dt, jetzt)
        l["dt"] = dt
        if schritt["art"] in FAHRTEN and not l.get("eingemessen"):
            if not self._einmessen(l, jetzt):
                return
        if getattr(self, "_" + schritt["art"])(schritt, l["schritt"], jetzt) and self.lauf is l:
            self._weiter(jetzt)
        elif self.lauf is l and st.antrieb.haengt and schritt["art"] in ("fahren", "bis_hindernis", "drehen", "wand"):
            self.beenden("Automation abgebrochen: Das Fahrzeug steckt fest.")      # Strecke und Punkt weichen selbst aus

    def _weiter(self, jetzt):
        l = self.lauf
        self._lotse_zu()
        self._halt()
        l["i"] += 1
        if l["i"] >= len(l["a"]["schritte"]):
            if l["runde"] >= l["a"]["wiederholen"]:
                zusatz = f" {l['alarme']} Bewegungen erkannt." if l["alarme"] else ""
                return self.beenden(f"Automation «{l['a']['name']}» fertig.{zusatz}")
            l["runde"] += 1
            l["i"] = 0
        l.update(schritt={}, seit=jetzt)

    def _faden(self, z, arbeit):
        """Startet arbeit() einmal in einem eigenen Faden. True, sobald sie fertig ist (Ergebnis in z)."""
        if "auftrag" not in z:
            auftrag = z["auftrag"] = {"fertig": False, "wert": None, "fehler": None}

            def lauf():
                try:
                    auftrag["wert"] = arbeit()
                except Exception as e:              # ein misslungenes Foto stoppt den Ablauf nicht
                    auftrag["fehler"] = str(e) or type(e).__name__
                auftrag["fertig"] = True
            threading.Thread(target=lauf, daemon=True).start()
        return z["auftrag"]["fertig"]

    # ---------- LiDAR einmessen ----------

    def _einmessen(self, l, jetzt):
        """Vor der ersten Fahrt: Schaut der LiDAR nach vorne? Ist das seit dem Programmstart noch nicht geprüft, fährt das
        Fahrzeug 20 cm geradeaus und wieder zurück. True, wenn der Ablauf beginnen kann."""
        ausrichtung = self.st.fahrspur.ausrichtung
        e = l.setdefault("messfahrt", {"schritt": "beginn", "seit": jetzt, "teile": []})
        if (e["schritt"] == "beginn" and ausrichtung.bekannt) or nav.np is None:
            l["eingemessen"] = True
            return True
        l["text"] = "misst den LiDAR ein"
        lage = self.st.spur_pose
        if e["schritt"] in ("beginn", "pause"):
            self._halt()
            if not self._steht():
                e["seit"] = jetzt
            if jetzt - e["seit"] < RUHE_S:
                return False
            if e["schritt"] == "pause":
                e["teile"].append(tuple(ausrichtung.lang))
            if len(e["teile"]) == 2 or (e["teile"] and e["teile"][0][2] < 1):
                return self._einmessen_fertig(l, e, jetzt)
            if not e["teile"]:
                # Wo vorne ist, steht noch nicht fest: Rundum müssen die ersten Zentimeter frei sein
                weit = sorted(d for d in (math.hypot(*p) for p in self.st.lidar.scan_punkte()) if d > erkundung.EIGEN_MM)
                if len(weit) < 2 or weit[1] < self._rand("lidar_front_mm") + 60 or max(self._frei(True), self._frei(False)) < 190:
                    self._notiz("zu eng zum Einmessen, die Ausrichtung des LiDAR wird unterwegs geprüft")
                    l["eingemessen"] = True
                    return True
                e["sinn"] = 1 if self._frei(True) >= self._frei(False) else -1
                e["soll"] = MESSFAHRT_MM
            else:
                e["sinn"], e["soll"] = -e["sinn"], e["weit"]
            ausrichtung.lang = [0.0, 0.0, 0.0]
            ausrichtung.unterbrochen()
            e.update(schritt="fahrt", seit=jetzt, ab=tuple(lage))
            return False
        x, y = (0.0, 0.0) if self._noch_im_stand(e["seit"], jetzt) else (lage[0] - e["ab"][0], lage[1] - e["ab"][1])
        e["weit"] = math.hypot(x, y)
        if e["weit"] >= e["soll"] or jetzt - e["seit"] > 8 or self.st.antrieb.haengt or self._messfahrt_platz(x, y, lage[2], e) < 60:
            self._halt()
            e.update(schritt="pause", seit=jetzt)
            return False
        self.st._rk_setzen(e["sinn"] * 0.15, e["sinn"] * 0.15)
        return False

    def _messfahrt_platz(self, x, y, blick, e):
        """Freier Weg in mm in die Richtung, in die sich das Fahrzeug wirklich bewegt."""
        if e["weit"] < 30:
            return math.inf
        w = math.atan2(x, y) - blick
        c, s = math.cos(w), math.sin(w)
        rand = self._rand("lidar_front_mm" if e["sinn"] > 0 else "lidar_heck_mm")
        vor = sorted(px * s + py * c for px, py in self.st.lidar.scan_punkte()
                     if abs(px * c - py * s) < erkundung.HALB_MM + 25 and px * s + py * c > KOERPER_MM)
        return vor[1] - rand if len(vor) > 1 else math.inf

    def _einmessen_fertig(self, l, e, jetzt):
        hin, her = (e["teile"] + [(0.0, 0.0, 0.0)])[:2]
        l["eingemessen"], l["seit"] = True, jetzt
        if self.st.fahrspur.ausrichtung.einmessen(hin, her):
            self._notiz("LiDAR eingemessen")
        else:
            self._notiz("Einmessen ohne Ergebnis, die Ausrichtung des LiDAR wird unterwegs geprüft")
        return False

    def gedreht(self, abw, am_start):
        """Der LiDAR ist neu ausgerichtet, das Fahrzeug schaut abw (rad) weiter nach rechts als gedacht."""
        if am_start:
            x, y, a = self.karte_ursprung
            self.karte_ursprung = (x, y, a + abw)
        if self.aufnahme:
            lotse = self.aufnahme["lotse"]
            lotse.gedreht(abw, am_start)
            if not self.aufnahme["ausgerichtet"]:    # der LiDAR war schon am Anfang verdreht
                lotse.ab_hier_neu(abw)
                self.aufnahme["ausgerichtet"] = True
        if not self.lauf:
            return
        z = self.lauf["schritt"]
        if self.lotse:
            self.lotse.gedreht(abw, am_start)
            self._folgen_gedreht(z, abw)
        for name in ("ab", "alt"):                   # Lagen, mit denen der Schritt vergleicht
            if isinstance(z.get(name), tuple):
                z[name] = (z[name][0], z[name][1], z[name][2] + abw)
        if "scan_ab" in z:
            z["scan_ab"] = [tuple(p) for p in nav.zur_spur((0.0, 0.0, abw), z["scan_ab"]).tolist()]
        if "scan_neu" in z:                          # noch einmal messen
            z.pop("scan_neu")
            z.pop("auftrag", None)

    # ---------- Fahren und Drehen mit dem Ablauffahrer ----------

    def _fahrer_holen(self, jetzt):
        """Der Fahrer, None solange er sich vorbereitet, False wenn der LiDAR die Umgebung nicht wiedererkennt."""
        l, spur = self.lauf, self.st.fahrspur
        if self.fahrer:
            if not self.fahrer.unbrauchbar:
                return self.fahrer
            self._fahrer_zu()
            self._notiz("der LiDAR erkennt die Umgebung nicht sicher, fährt mit Nachmessen")
            l["ohne_fahrer"] = True
        if l.get("ohne_fahrer") or nav.np is None:
            return False
        if "fahrer_ab" not in l:
            self._halt()
            if not self._steht() or abs(spur.v_n) > 5 or abs(spur.om_n) > 0.05:
                l["fahrer_steht"] = jetzt
            if jetzt - l.setdefault("fahrer_steht", jetzt) < 0.3:
                return None
            l["fahrer_ab"] = jetzt
            threading.Thread(target=self._fahrer_bauen, args=(l,), daemon=True).start()
        return None

    def _fahrer_bauen(self, l):
        """Karte der bisherigen Fahrt übernehmen oder hier eine neue beginnen."""
        st, spur = self.st, self.st.fahrspur
        neu = None
        try:
            with st.lidar.lock:
                scan = st.lidar.scan
            lage, karte, ganz, p = tuple(st.spur_pose), spur.karte, spur.ganz, spur._punkte(scan)
            if karte is not None and not spur.fehl and spur.mitte == (0.0, 0.0):
                e = karte.einpassen(p, lage)         # steht es noch dort, oder hat es jemand umgestellt?
                if not (e and e[1] >= 0.45 and math.dist(e[0][:2], lage[:2]) < 150 and abs(nav.rund(e[0][2] - lage[2])) < 0.3):
                    karte = None
            else:
                karte = None
            if karte is None:
                karte, ganz = erkundung.Punktkarte(), False
                karte.dazu(lage, p, erkundung.normalen(p), True)
            if len(karte.p) >= 40:
                neu = Ablauffahrer(st, self.m, karte, lage, l["a"]["tempo"] / 100 * st.antrieb.TEMPO_MM_S, ganz)
        except Exception:
            import traceback
            traceback.print_exc()
        with st.lock:
            if self.lauf is l and neu:
                self.fahrer = neu
            elif neu:
                neu.an = False
            else:
                l["ohne_fahrer"] = True

    def _fahrer_zu(self):
        """Die Fahrspur führt mit der Karte des Fahrers weiter."""
        if self.fahrer:
            fahrer, self.fahrer = self.fahrer, None
            fahrer._aus()
        if self.lauf:
            self.lauf.pop("fahrer_ab", None)
            self.lauf.pop("soll", None)

    def _soll_lage(self, fahrer):
        """Hier sollte die mittlere Achse nach den bisherigen Schritten sein. So summieren sich kleine Fehler nicht. Weicht die
        wirkliche Lage deutlich ab, gilt sie."""
        lage = fahrer.lage()
        c, soll = erkundung.achse(lage), self.lauf.get("soll")
        if not soll or math.hypot(soll[0] - c[0], soll[1] - c[1]) > 120 or abs(nav.rund(soll[2] - lage[2])) > KURS_RAD:
            return c[0], c[1], lage[2]
        return soll[0], soll[1], lage[2] + nav.rund(soll[2] - lage[2])

    def _fahrer_takt(self, z, jetzt):
        """True, wenn der Schritt fertig ist oder übersprungen wird."""
        fahrer = self.fahrer
        fahrer.takt(self.lauf["dt"], jetzt)
        if fahrer.unbrauchbar:                       # nächster Takt: anderes Verfahren, mit dem Rest des Schritts
            return False
        if fahrer.fest:
            self.beenden("Automation abgebrochen: Das Fahrzeug steckt fest.")
            return False
        if fahrer.versperrt:
            self.lauf["soll"] = None
            return self._blockiert(z, jetzt, fahrer.versperrt)
        z.pop("blockiert", None)
        return fahrer.fertig

    def _fahrer_gerade(self, z, jetzt, mm, halt_mm=None):
        """None: noch nicht bereit oder nicht möglich (dann fährt das andere Verfahren), sonst ob der Schritt fertig ist."""
        fahrer = self._fahrer_holen(jetzt)
        if not fahrer:
            return fahrer
        if "befehl" not in z:
            x, y, kurs = self._soll_lage(fahrer)
            ziel = (x + mm * math.sin(kurs), y + mm * math.cos(kurs))
            z["befehl"] = self.lauf["soll"] = (*ziel, kurs)
            fahrer.gerade(ziel, kurs, 1 if mm > 0 else -1, halt_mm)
            return 0
        if not self._fahrer_takt(z, jetzt):
            return 0
        if halt_mm is not None:
            self.lauf["soll"] = None
        elif fahrer.fertig:
            c, (x, y) = erkundung.achse(fahrer.lage()), fahrer.befehl[1]            # bei verdrehtem LiDAR unterwegs korrigiert
            self.lauf["soll"] = (x, y, fahrer.befehl[2])
            dx, dy, kurs = x - c[0], y - c[1], fahrer.befehl[2]
            rest, quer = (dx * math.sin(kurs) + dy * math.cos(kurs)) * (1 if mm > 0 else -1), dx * math.cos(kurs) - dy * math.sin(kurs)
            self._notiz(f"Strecke gemessen, Rest {rest / 10:+.0f} cm" + (f", {abs(quer) / 10:.0f} cm seitlich" if abs(quer) >= 15 else ""))
        return True

    # ---------- Fahren und Drehen, mit Nachmessen ----------

    def _messen(self, z, jetzt):
        """Vergleicht den Scan mit dem vom Anfang der Etappe. Ergebnis in z["ist"]: (dx, dy, Winkel) oder None."""
        if jetzt - z["halt_seit"] < RUHE_S or not self._steht():
            return False
        ab = z["ab"]
        dx, dy, da = self.m["pose_differenz"](ab, self.st.spur_pose)
        if "scan_neu" not in z:
            z["scan_neu"] = self.st.lidar.scan_punkte()
            z["schaetzung"] = (dx, dy, da)
        vergleich = self.m["lage_bestimmen"]         # passt es nicht zur Schätzung, hat es sich vielleicht gar nicht bewegt
        if not self._faden(z, lambda: vergleich(z["scan_neu"], z["scan_ab"], z["schaetzung"]) or vergleich(z["scan_neu"], z["scan_ab"], (0.0, 0.0, 0.0))):
            return False
        ergebnis = z.pop("auftrag")
        z.pop("scan_neu")
        z["ist"] = ergebnis["wert"]
        return True

    def _etappe_beginnen(self, z, jetzt):
        """Ausgangsscan im Stillstand. True, wenn es losgehen kann."""
        if not self._steht():
            self._halt()
            z["halt_seit"] = jetzt
            return False
        if jetzt - z.setdefault("halt_seit", jetzt) < RUHE_S / 2:
            return False
        z["scan_ab"] = self.st.lidar.scan_punkte()
        z["ab"] = tuple(self.st.spur_pose)
        z["etappe_seit"] = jetzt
        return True

    def _lernen(self, name, geschaetzt, gemessen):
        """Die Faktoren stecken in der Fahrspur (_spur_takt), darum nützen sie auch der Rückkehr."""
        if geschaetzt and gemessen / geschaetzt > 0:
            if self.st.fahrspur.folgt:               # der LiDAR hat schon unterwegs gemessen, nur noch speichern
                geschaetzt = gemessen
            wert = getattr(self, name) * (0.4 + 0.6 * gemessen / geschaetzt)
            setattr(self, name, max(0.3, min(3.0, wert)))
            liste = self.liste
            threading.Thread(target=self._merken, args=(liste,), daemon=True).start()

    def _merken(self, liste):
        with self.st.lock:
            if liste is self.liste:
                try:
                    self._schreiben(liste)
                except OSError as e:
                    self.fehler = "Speichern nicht möglich: " + str(e)

    def _fahren(self, s, z, jetzt):
        self.lauf["text"] = f"fährt {abs(s['cm'])} cm {'vorwärts' if s['cm'] > 0 else 'rückwärts'}"
        fertig = self._fahrer_gerade(z, jetzt, s["cm"] * 10.0)
        if fertig is not False:
            return bool(fertig)
        z.setdefault("rest", s["cm"] * 10.0)
        z.setdefault("phase", "beginn")
        return self._gerade(z, jetzt, None)

    def _bis_hindernis(self, s, z, jetzt):
        self.lauf["text"] = f"fährt bis {s['abstand_cm']} cm vor das Hindernis"
        fertig = self._fahrer_gerade(z, jetzt, 5000.0, s["abstand_cm"] * 10.0)
        if fertig is not False:
            return bool(fertig)
        z.setdefault("phase", "beginn")
        z.setdefault("rest", 5000.0)
        return self._gerade(z, jetzt, s["abstand_cm"] * 10.0)

    def _kurs(self):
        """Soll-Richtung des Ablaufs. Kleine Fehler der letzten Drehung summieren sich so nicht über mehrere Schritte."""
        a, kurs = self.st.spur_pose[2], self.lauf.get("kurs")
        if kurs is None or not self.st.fahrspur.folgt or abs(nav.rund(kurs - a)) > KURS_RAD:
            kurs = self.lauf["kurs"] = a
        return a + nav.rund(kurs - a)

    def _auf_der_linie(self, z, tempo):
        """Hält beim Geradeausfahren die Linie vom Anfang der Fahrt, laut LiDAR: Richtung und Abstand zur Seite."""
        if not self.st.fahrspur.folgt:
            return tempo, tempo
        x, y, a = self.st.spur_pose
        x0, y0, kurs = z["linie"]
        quer = (x - x0) * math.cos(kurs) - (y - y0) * math.sin(kurs)            # plus: rechts daneben
        fehler = nav.rund(kurs - a) - math.copysign(1, tempo) * max(-0.3, min(0.3, quer / 500))
        d = max(-0.1, min(0.1, 1.5 * math.degrees(fehler) / self.st.antrieb.DREH_GRAD_S))
        return tempo + d, tempo - d

    def _gerade(self, z, jetzt, ziel_abstand):
        rest, vor = z["rest"], z["rest"] > 0
        if z["phase"] == "beginn":
            if not self._etappe_beginnen(z, jetzt):
                return False
            z["phase"] = "fahrt"
            z.setdefault("linie", (z["ab"][0], z["ab"][1], self._kurs()))
        if z["phase"] == "fahrt":
            frei = self._frei(vor)
            grenze = ziel_abstand if ziel_abstand is not None else ABSTAND_MM
            gefahren = math.hypot(self.st.spur_pose[0] - z["ab"][0], self.st.spur_pose[1] - z["ab"][1])
            steht = self._noch_im_stand(z["etappe_seit"], jetzt)
            if steht:
                gefahren = 0.0
            etappe = min(abs(rest), ETAPPE_MM) if ziel_abstand is None else abs(rest)
            if frei <= grenze:
                if ziel_abstand is not None:
                    return True
                if gefahren < 1 or etappe - gefahren > 20:
                    z["gebremst"] = True
                    if self._blockiert(z, jetzt, "Hindernis " + ("vorne" if vor else "hinten")):
                        return True
                    return False
            z.pop("blockiert", None)
            tempo = self.lauf["a"]["tempo"] / 100
            weg = etappe - gefahren
            if (weg <= abs(self.st.fahrspur.v_n) * AUSLAUF_ROLL_S and not steht) or jetzt - z["etappe_seit"] > 60:
                if ziel_abstand is not None:
                    self._notiz("kein Hindernis auf 5 m")
                    return True
                self._halt()
                z.update(phase="messen", halt_seit=jetzt)
                return False
            # sanft auf das Ziel zu: die letzten 15 cm langsamer, aber nie unter 10 %
            tempo = max(0.1, tempo * min(1.0, min(weg, max(0.0, frei - grenze)) / 150))
            self.st._rk_setzen(*self._auf_der_linie(z, tempo if vor else -tempo))
            return False
        if not self._messen(z, jetzt):               # phase messen
            return False
        ist, roh = z["ist"], z["schaetzung"]
        weg_ist = ist[1] if ist else z["schaetzung"][1]
        if ist and abs(roh[1]) > 150 and not z.get("gebremst"):
            self._lernen("faktor_weg", roh[1], ist[1])
        if not ist:
            self._notiz("Strecke nicht nachmessbar, nur geschätzt")
        z["rest"] = rest - weg_ist
        etappen_ende = abs(z["rest"]) <= 40
        korrektur = abs(rest) <= ETAPPE_MM
        if etappen_ende or (korrektur and z.get("korrigiert")) or (korrektur and not ist):
            self._notiz(f"Strecke {'gemessen' if ist else 'geschätzt'}, Rest {z['rest'] / 10:+.0f} cm")
            return True
        if korrektur:
            z["korrigiert"] = True
        z.update(phase="beginn", halt_seit=jetzt)
        return False

    def _drehen(self, s, z, jetzt):
        self.lauf["text"] = f"dreht {abs(s['grad'])}° nach {'rechts' if s['grad'] > 0 else 'links'}"
        fahrer = self._fahrer_holen(jetzt)
        if fahrer is None:
            return False
        if fahrer:
            if "befehl" not in z:
                x, y, kurs = self._soll_lage(fahrer)
                z["befehl"] = self.lauf["soll"] = (x, y, kurs + math.radians(s["grad"]))
                fahrer.drehen(z["befehl"][2])
                return False
            if not self._fahrer_takt(z, jetzt):
                return False
            if fahrer.fertig:
                self._notiz(f"Drehung gemessen, Rest {math.degrees(z['befehl'][2] - fahrer.lage()[2]):+.0f} Grad")
            return True
        if "rest" not in z:
            kurs = self._kurs()
            z["rest"] = math.radians(s["grad"]) + kurs - self.st.spur_pose[2]
            self.lauf["kurs"] = kurs + math.radians(s["grad"])
        z.setdefault("phase", "beginn")
        rest = z["rest"]
        etappe = max(-math.radians(ETAPPE_GRAD), min(math.radians(ETAPPE_GRAD), rest))
        if z["phase"] == "beginn":
            if not self._platz_zum_drehen(etappe):
                return self._blockiert(z, jetzt, "zu wenig Platz zum Drehen")
            z.pop("blockiert", None)
            if not self._etappe_beginnen(z, jetzt):
                return False
            z["phase"] = "fahrt"
        if z["phase"] == "fahrt":
            steht = self._noch_im_stand(z["etappe_seit"], jetzt)
            gedreht = 0.0 if steht else self.st.spur_pose[2] - z["ab"][2]
            if not self._platz_zum_drehen(etappe - gedreht):
                return self._blockiert(z, jetzt, "zu wenig Platz zum Drehen")
            z.pop("blockiert", None)
            if (abs(gedreht) >= abs(etappe) - math.radians(0.5) - self._dreht_aus() and not steht) or jetzt - z["etappe_seit"] > 30:
                self._halt()
                z.update(phase="messen", halt_seit=jetzt)
                return False
            d = max(self.lauf["a"]["tempo"] / 100, self.m["konfig"]["dreh_tempo_min"])
            d *= 1 if etappe > 0 else -1
            self._drehen_sanft(d, abs(etappe) - abs(gedreht))
            return False
        if not self._messen(z, jetzt):
            return False
        ist, roh = z["ist"], z["schaetzung"]
        if ist and abs(roh[2]) > math.radians(20):
            self._lernen("faktor_dreh", roh[2], ist[2])
        if not ist:
            self._notiz("Drehung nicht nachmessbar, nur geschätzt")
        z["rest"] = rest - (ist[2] if ist else z["schaetzung"][2])
        letzte = abs(rest) <= math.radians(ETAPPE_GRAD)
        if abs(z["rest"]) <= math.radians(4) or (letzte and (not ist or z.get("korrigiert", 0) >= 2)):
            self._notiz(f"Drehung {'gemessen' if ist else 'geschätzt'}, Rest {math.degrees(z['rest']):+.0f} Grad")
            return True
        if letzte:
            z["korrigiert"] = z.get("korrigiert", 0) + 1
        z.update(phase="beginn", halt_seit=jetzt)
        return False

    # ---------- Der Wand entlang ----------

    def _wand(self, s, z, jetzt):
        """Hält mit einer Geraden durch die Wandpunkte den Abstand. An Ecken fährt es in die Richtung, die am
        nächsten bei der Wand liegt und frei ist: innen dreht es weg, aussen um die Ecke herum."""
        seite = 1 if s["seite"] == "rechts" else -1
        soll = s["abstand_cm"] * 10 + SEITE_MM
        x, y, a = self.st.spur_pose
        if "alt" not in z:
            z.update(alt=(x, y, a), weg=0.0, gedreht=0.0, fortschritt=jetzt,
                     ecke=True)     # bis die Wand klar neben dem Fahrzeug liegt, gilt die freie Richtung
        ds = math.hypot(x - z["alt"][0], y - z["alt"][1])
        if not z.get("zurueck") and abs(self.st.fahrspur.v_ist) > 30:            # beim Drehen wandert der LiDAR, aber nicht das Fahrzeug
            z["weg"] += ds
        z["gedreht"] += a - z["alt"][2]
        if ds > 0 or a != z["alt"][2]:
            z["fortschritt"] = jetzt
        z["alt"] = (x, y, a)
        self.lauf["text"] = f"folgt der Wand {s['seite']}, noch {max(0, (s['cm'] * 10 - z['weg']) / 1000):.1f} m".replace(".", ",")
        if z["weg"] >= s["cm"] * 10:
            return True
        if self._ruecksetzen(z):
            return False
        if self.st.lidar.scan_nr != z.get("nr"):
            z["nr"] = self.st.lidar.scan_nr
            punkte = self.st.lidar.scan_punkte()
            z["wand"] = nav.wand_messen(punkte, seite, soll)
            z["richtung"] = nav.wand_richtung(punkte, seite, max(190, soll - 40), self._rand("lidar_front_mm") + 300)
            if z["wand"]:
                if not z.get("gefunden"):            # liegt sie schon neben dem Fahrzeug, fährt es schräg zu ihr hin
                    z.update(gefunden=True, ecke=abs(z["wand"][1]) > math.radians(40) or self._frei(True) < 600)
                if z["weg"] - z.get("weg_wand", -999) > 200:         # auf der Stelle gedreht zählt nicht als gefunden
                    z.update(gedreht=0.0, weg_wand=z["weg"])
        if not z.get("gefunden") and jetzt - self.lauf["seit"] > 1.0:
            self.beenden(f"Automation gestoppt: {s['seite']} ist keine Wand in der Nähe.")
            return False
        if not z.get("gefunden"):
            return False
        if abs(z["gedreht"]) > math.radians(400):
            self.beenden("Automation gestoppt: Wand verloren.")
            return False
        frei = self._frei(True)
        eng = frei <= max(ABSTAND_MM, soll - self._rand("lidar_front_mm"))
        if eng or not z["wand"]:
            z["ecke"] = True
        elif z["richtung"] is not None and abs(z["richtung"]) < 40 and abs(z["wand"][1]) < math.radians(30):
            z["ecke"] = False
        if z["ecke"]:
            if z["richtung"] is None:
                return self._blockiert(z, jetzt, "kein freier Weg an der Wand")
            fehler = math.radians(z["richtung"])
        else:
            abstand, winkel = z["wand"]
            fehler = winkel + seite * max(-0.45, min(0.45, (abstand - soll) / 400))
        if jetzt - z["fortschritt"] > 3:
            return self._blockiert(z, jetzt, "kommt nicht weiter")
        if abs(fehler) > DREHEN_AB or (eng and abs(fehler) > math.radians(5)):
            return self._stelle_drehen(z, jetzt, fehler)
        if frei <= ABSTAND_MM:
            return self._blockiert(z, jetzt, "Hindernis vorne")
        z.pop("blockiert", None)
        self._lenken(fehler, frei)
        return False

    # ---------- Einem Weg folgen (Punkt, Strecke) ----------

    def _strecke(self, s, z, jetzt):
        if not self.lotse and "auftrag" not in z:
            self.lauf["text"] = "lädt die Strecke"
        if not self.lotse:
            datei = self.strecken_ordner / (s["strecke"] + ".json")
            if not self._faden(z, lambda: json.loads(datei.read_text(encoding="utf-8"))):
                return False
            d = z["auftrag"]["wert"]
            if not d:
                self.beenden("Automation gestoppt: Strecke nicht lesbar.")
                return False
            self.lotse = nav.Lotse(self.st, self.m, d["karte"], nav.ursprung_aus((0.0, 0.0, 0.0), self.st.spur_pose), strecke=d["punkte"])
            self.lotse.geortet = False
        return self._folgen(z, jetzt, f"fährt die Strecke «{self.strecken.get(s['strecke'], {}).get('name', '')}»",
                            "Das Fahrzeug steht nicht am Anfang der Strecke. Stelle es dorthin, wo die Aufnahme begonnen hat.")

    def _ziel(self, s, z, jetzt):
        if not self.lotse:
            self.lotse = nav.Lotse(self.st, self.m, s["karte"], s["ursprung"], ziel=(s["x"], s["y"]))
            self.lotse.geortet = False
        fertig = self._folgen(z, jetzt, "fährt zum Punkt", "Das Fahrzeug findet sich in der Karte nicht zurecht. "
                              "Stelle es an den Ausgangsort und tippe «Startpunkt setzen».")
        if self.lotse and self.lotse.geortet and self.lauf["a"]["rahmen"] == "gesamt":
            self.karte_ursprung = self.lotse.ursprung
        return fertig

    def _zu_punkt(self, daten, client):
        """Angetippter Punkt: live (gesehen vom Fahrzeug, x rechts und y vorne in mm) oder in der Gesamtkarte."""
        st = self.st
        x, y = (_zahl(daten.get(k), -12000, 12000, "Punkt") for k in ("x", "y"))
        rahmen = "gesamt" if daten.get("karte") == "gesamt" else "live"
        if nav.np is None:
            raise ValueError("Paket python3-numpy fehlt auf dem Fahrzeug")
        with st.lock:
            if not self._steht():
                raise ValueError("Zuerst anhalten, dann den Punkt antippen")
            if rahmen == "gesamt":
                g = st.gesamtkarte
                with g.lock:
                    karte, orte = [p[:2] for p in g.punkte], [(o["x"], o["y"]) for o in g.standorte]
                if not karte:
                    raise ValueError("Zuerst eine Gesamtkarte messen")
                ursprung = self.karte_ursprung
            else:
                karte, orte = st.lidar.scan_punkte(), [(0.0, 0.0)]
                ursprung = nav.ursprung_aus((0.0, 0.0, 0.0), st.spur_pose)
            scheiben = [l[1] + l[2] for l in st.glas.in_gesamtkarte()] if rahmen == "gesamt" else st.glas.im_fahrzeug()
            if not nav.einsehbar((x, y), orte, karte + [tuple(p) for p in glas.punkte(scheiben, 20.0).tolist()]):
                raise ValueError("Dieser Punkt liegt hinter einem Hindernis oder ausserhalb der Karte")
            self._starten({"id": None, "name": "Zum Punkt", "wiederholen": 1, "hindernis": "warten", "rahmen": rahmen,
                           "tempo": _zahl(daten.get("tempo", 25), 10, 50, "Tempo"),
                           "schritte": [{"art": "ziel", "x": x, "y": y, "karte": karte, "ursprung": ursprung}]}, client)

    # ---------- Strecken aufnehmen ----------

    def _strecken_laden(self):
        for datei in sorted(self.strecken_ordner.glob("*.json")):
            try:
                d = json.loads(datei.read_text(encoding="utf-8"))
                if d["id"] != datei.stem or len(d["punkte"]) < 2:
                    raise ValueError
                self.strecken[d["id"]] = {k: d[k] for k in ("id", "name", "zeit", "laenge_m")}
            except (OSError, ValueError, KeyError, TypeError):
                self.fehler = f"Strecke {datei.name} ist beschädigt und wurde weggelassen."

    def _strecke_loeschen(self, kennung):
        with self.st.lock:
            if kennung not in self.strecken:
                raise ValueError("Diese Strecke gibt es nicht mehr")
            benutzt = [a["name"] for a in self.liste if any(s.get("strecke") == kennung for s in a["schritte"])]
            if benutzt:
                raise ValueError(f"Die Automation «{benutzt[0]}» braucht diese Strecke noch")
            if self.lauf and any(s.get("strecke") == kennung for s in self.lauf["a"]["schritte"]):
                raise ValueError("Diese Strecke wird gerade gefahren")
            (self.strecken_ordner / (kennung + ".json")).unlink(missing_ok=True)
            del self.strecken[kennung]

    def _aufnahme_aktion(self, was, daten, client):
        st = self.st
        with st.lock:
            if was == "aufnahme_start":
                if nav.np is None:
                    raise ValueError("Paket python3-numpy fehlt auf dem Fahrzeug")
                if not st.freigegeben or client != st.aktiver_client:
                    raise ValueError("Zuerst im Bereich Fahren freigeben")
                if self.aufnahme:
                    raise ValueError("Es läuft schon eine Aufnahme")
                if self.lauf or st.ek or st.rueckkehr or not self._steht():
                    raise ValueError("Die Aufnahme beginnt im Stillstand")
                if not st.lidar.daten_frisch:
                    raise ValueError("Ohne LiDAR lässt sich keine Strecke aufnehmen")
                if len(self.strecken) >= MAX_STRECKEN:
                    raise ValueError(f"Höchstens {MAX_STRECKEN} Strecken, zuerst eine löschen")
                name = " ".join(str(daten.get("name") or "").split())[:40] or f"Strecke {len(self.strecken) + 1}"
                karte = [p for p in st.lidar.scan_punkte() if KOERPER_MM < math.hypot(*p) < nav.SICHT_MM]
                if len(karte) < 60:
                    raise ValueError("Der LiDAR sieht hier zu wenig, um den Weg wiederzufinden")
                self.aufnahme = {"name": name, "start": time.monotonic(), "client": client,
                                 "ausgerichtet": st.fahrspur.ausrichtung.bekannt, "lotse": nav.Lotse(
                    st, self.m, karte, nav.ursprung_aus((0.0, 0.0, 0.0), st.spur_pose), aufnahme=True)}
                st.meldung = "Aufnahme läuft. Jetzt die Strecke von Hand fahren."
                st.protokoll.schreiben(f"Aufnahme der Strecke «{name}» gestartet", st, client)
                return None
            if not self.aufnahme or st._anderes_geraet(client):
                raise ValueError("Es läuft keine Aufnahme")
            if was == "aufnahme_stopp" and not self._steht():
                raise ValueError("Zuerst anhalten")
            return self._aufnahme_beenden(was == "aufnahme_stopp")

    def _aufnahme_beenden(self, speichern, grund=""):
        """Aufruf mit gesperrtem st.lock."""
        a, self.aufnahme = self.aufnahme, None
        st, lotse = self.st, a["lotse"]
        lotse.stopp()
        lotse._ablegen(lotse.ursprung)
        punkte, laenge = lotse.punkte, nav.laenge(lotse.punkte)
        if not speichern or laenge < STRECKE_MIN_MM:
            st.meldung = grund + ("Aufnahme verworfen." if not speichern else "Strecke zu kurz, nicht gespeichert.")
            st.protokoll.schreiben(st.meldung, st)
            return None
        d = {"id": uuid.uuid4().hex[:8], "name": a["name"], "zeit": datetime.now().isoformat(timespec="seconds"),
             "laenge_m": round(laenge / 1000, 1), "unsicher_m": round(lotse.unsicher_mm / 1000, 1),
             "punkte": [[round(x), round(y)] for x, y in punkte],
             "karte": [[round(x), round(y)] for x, y in nav.ausduennen(lotse.karte, 50).tolist()]}
        self.strecken_ordner.mkdir(parents=True, exist_ok=True)
        neu = self.strecken_ordner / (d["id"] + ".neu")
        with open(neu, "w", encoding="utf-8") as f:
            json.dump(d, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(neu, self.strecken_ordner / (d["id"] + ".json"))
        self.strecken[d["id"]] = {k: d[k] for k in ("id", "name", "zeit", "laenge_m")}
        st.meldung = grund + f"Strecke «{d['name']}» gespeichert, {d['laenge_m']:.1f} m.".replace(".", ",", 1) + (
            " Ein Teil ist nur geschätzt, weil der LiDAR den Ort nicht sicher erkannt hat." if d["unsicher_m"] > 1 else "")
        st.protokoll.schreiben(st.meldung, st)
        return d["id"]

    # ---------- Gesamtkarte und Fahrspur ----------

    def spur_neu(self):
        """Aufruf, kurz bevor die Fahrspur neu bei null beginnt."""
        self.schreiber.spur_neu()
        self.karte_ursprung = nav.plus(self.karte_ursprung, self.st.spur_pose)
        if self.aufnahme:
            self.aufnahme["lotse"].neuer_ursprung()

    def lage_uebernehmen(self, lage):
        """Lage in der Gesamtkarte, von der Erkundung gemessen."""
        self.karte_ursprung = nav.ursprung_aus(lage, self.st.spur_pose)

    # ---------- Automatisch zurückkommen ----------

    def nebenbei(self, jetzt):
        """In jedem Regeltakt, auch ohne laufende Automation, mit gesperrtem st.lock."""
        self.schreiber.takt(jetzt)
        a, st = self.aufnahme, self.st
        if a:
            zu_lang = nav.laenge(a["lotse"].punkte) > STRECKE_MAX_M * 1000 if jetzt - a.get("geprueft", 0) > 1 else False
            if jetzt - a.get("geprueft", 0) > 1:
                a["geprueft"] = jetzt
            if zu_lang or jetzt - a["start"] > AUFNAHME_MAX_S:
                self._aufnahme_beenden(True, "Aufnahme beendet, zu lang. ")
            elif not st.lidar.daten_frisch and not self._steht():
                self._aufnahme_beenden(False, "LiDAR fehlt. ")
        self._heim_takt(jetzt)

    def _heim_grund(self, jetzt):
        """("akku" oder "wlan", Text) oder None."""
        k, st = self.m["konfig"], self.st
        dbm = st.wlan_dbm
        schwach = dbm is not None and dbm < k["heim_wlan_dbm"]
        self.wlan_schwach_seit = (self.wlan_schwach_seit or jetzt) if schwach else None
        if dbm is not None and dbm >= k["heim_wlan_dbm"] + 5:
            self.heim_ruhe.discard("wlan")
        if k["heim_akku"]:
            prozent = st.akku.stand()["prozent"]
            if prozent > k["heim_akku_prozent"] + 5:
                self.heim_ruhe.discard("akku")
            if prozent <= k["heim_akku_prozent"] and "akku" not in self.heim_ruhe:
                return "akku", f"Akku noch etwa {prozent} %"
        if k["heim_wlan"] and schwach and "wlan" not in self.heim_ruhe and jetzt - self.wlan_schwach_seit >= HEIM_WLAN_S:
            return "wlan", f"WLAN schwach, {dbm} dBm"
        return None

    def _heim_takt(self, jetzt):
        """Kündigt die Rückkehr an und startet sie nach 10 s, in denen niemand von Hand fährt."""
        st = self.st
        if jetzt - getattr(self, "_heim_geprueft", 0.0) < 0.2:
            return
        self._heim_geprueft = jetzt
        x, y, _ = st.spur_pose
        unterwegs = st.ek and st.ek["modus"] == "heimweg"
        moeglich = (st.freigegeben and (not st.signalverlust or st._faehrt_ohne_app()) and not st.rueckkehr and not unterwegs and not st.testfahrt_bis
                    and st.lidar.daten_frisch and len(st.spur) > 1 and math.hypot(x, y) > HEIM_AB_MM)
        grund = self._heim_grund(jetzt) if moeglich else None
        if not grund:
            self.heim = None
            return
        art, text = grund
        if not self.heim or self.heim["art"] != art:
            self.heim = {"art": art, "text": text, "bis": jetzt + HEIM_WARTEN_S}
            st.protokoll.schreiben(f"{text}: fährt in {HEIM_WARTEN_S:.0f} s zurück", st)
        self.heim["text"] = text
        if st.richtung != "stopp":                   # von Hand gefahren: die Frist beginnt neu
            self.heim["bis"] = jetzt + HEIM_WARTEN_S
        if jetzt < self.heim["bis"]:
            return
        if st.ek and st.ek["phase"] in ("start", "einmessen", "messen", "abgleich"):
            return                                   # Messung oder Abgleich zuerst fertig
        self.heim = None
        self.heim_ruhe.add(art)
        if self.lauf:
            self.beenden(f"Automation beendet: {text}, fährt zurück.")
        if self.aufnahme:
            self._aufnahme_beenden(True, f"{text}. ")
        if st.ek:
            st._erkunden_beenden(f"Erkundung beendet: {text}, fährt zurück.")
        st._rueckkehr_starten(text)
        st.meldung = f"{text}. Fährt zum Startpunkt zurück. Joystick oder Not-Stopp brechen ab."

    # ---------- Übrige Schritte ----------

    def _warten(self, s, z, jetzt):
        ab = z.setdefault("ab", jetzt)
        self.lauf["text"] = f"wartet noch {max(0, math.ceil(s['s'] - (jetzt - ab)))} s"
        return jetzt - ab >= s["s"]

    def _kamera(self, s, z, jetzt):
        if "ab" not in z:
            z["ab"] = jetzt
            self.st.schwenken.setzen(s["schwenken"])
            self.st.neigen.setzen(s["neigen"])
            self.lauf["text"] = "richtet die Kamera aus"
        return jetzt - z["ab"] >= 1.2

    def _still(self, z, jetzt):
        """Vor Foto und Messung ausrollen lassen."""
        if not self._steht():
            z["still"] = jetzt
        return jetzt - z.setdefault("still", jetzt) >= 0.4

    def _foto(self, s, z, jetzt):
        self.lauf["text"] = "macht ein Foto"
        client = self.lauf["client"]
        if not self._still(z, jetzt) or not self._faden(z, lambda: self.st.foto(client)):
            return False
        if not z["auftrag"]["wert"]:
            self._notiz("Foto nicht möglich" + (": " + z["auftrag"]["fehler"] if z["auftrag"]["fehler"] else ""))
        return True

    def _markierung(self, s, z, jetzt):
        self.lauf["text"] = "setzt eine Markierung"
        text, client = "Automation " + self.lauf["a"]["name"], self.lauf["client"]
        return self._still(z, jetzt) and self._faden(z, lambda: self.st.markierung(text, client))

    def _video_start(self, s, z, jetzt):
        lauf = self.lauf
        lauf["text"] = "startet das Video"
        if "auftrag" not in z:
            z["lief"] = self.st.video.aktiv
            if not z["lief"]:
                lauf["video"] = True
        return z["lief"] or self._faden(z, lambda: self.st.video_aktion("start", lauf["client"]))

    def _video_stopp(self, s, z, jetzt):
        lauf = self.lauf
        lauf["text"] = "stoppt das Video"
        if not self._faden(z, lambda: self.st.video_aktion("stopp", lauf["client"])):
            return False
        lauf["video"] = False
        return True

    def _karte(self, s, z, jetzt):
        self.lauf["text"] = "misst die LiDAR-Karte"
        if not z.get("misst"):
            if self._still(z, jetzt):
                if self.st.lidar.mittel_starten():
                    z["misst"] = jetzt
                elif jetzt - z["still"] > 10:
                    self._notiz("Karte nicht möglich")
                    return True
            return False
        if self.st.lidar.mittel is None:
            return True
        if jetzt - z["misst"] > 30:
            self.st.lidar.mittel_abbrechen("dauert zu lange")
            return True
        return False

    def _wache(self, s, z, jetzt):
        """Steht still und vergleicht jede Umdrehung mit dem Ruhezustand. Kommt etwas näher: Foto in diese Richtung."""
        ab = z.setdefault("ab", jetzt)
        rest = s["minuten"] * 60 - (jetzt - ab)
        if rest <= 0:
            return True
        self.lauf["text"] = f"hält Wache, noch {int(rest // 60)}:{int(rest % 60):02d}"
        if z.get("alarm") is not None:
            if jetzt - z["alarm"] < 1.0:             # Kamera dreht sich hin
                return False
            client = self.lauf["client"]
            if not self._faden(z, lambda: self.st.foto(client)) or jetzt - z["alarm"] < WACHE_PAUSE_S:
                return False
            z.pop("auftrag")
            z.update(alarm=None, ruhe=[], treffer=0)
        if self.st.lidar.scan_nr == z.get("nr"):
            return False
        z["nr"] = self.st.lidar.scan_nr
        sektoren = {}
        for x, y in self.st.lidar.scan_punkte():
            d = math.hypot(x, y)
            if d > KOERPER_MM:
                k = int(math.degrees(math.atan2(x, y)) % 360 // WACHE_SEKTOR)
                sektoren.setdefault(k, []).append(d)
        sektoren = {k: sorted(v)[len(v) // 2] for k, v in sektoren.items()}
        ruhe = z.setdefault("ruhe", [])
        if len(ruhe) < 15:                           # 1,5 s Ruhezustand lernen
            ruhe.append(sektoren)
            if len(ruhe) == 15:
                z["basis"] = {}
                for k in set().union(*ruhe):
                    werte = sorted(r[k] for r in ruhe if k in r)
                    if len(werte) >= 8:
                        z["basis"][k] = werte[len(werte) // 4]
            return False
        naeher = [k for k, d in sektoren.items() if k in z["basis"] and z["basis"][k] - d > WACHE_NAEHER_MM]
        z["treffer"] = z.get("treffer", 0) + 1 if naeher else 0
        if z["treffer"] < 3:
            return False
        k = min(naeher, key=lambda n: sektoren[n])
        grad = ((k + 0.5) * WACHE_SEKTOR + 180) % 360 - 180
        self.lauf["alarme"] += 1
        text = f"Bewegung {abs(grad):.0f}° {'rechts' if grad > 0 else 'links'}, {sektoren[k] / 1000:.1f} m".replace(".", ",")
        self.st.meldung = "Wache: " + text
        self._notiz(text)
        self.st.schwenken.setzen(grad)               # begrenzt sich selbst auf die Kameragrenzen
        z["alarm"] = jetzt
        return False

    def _rueckkehr(self, s, z, jetzt):
        """Letzter Schritt: übergibt an die bestehende Rückkehr zum Startpunkt."""
        self._halt()
        st, client = self.st, self.lauf["client"]
        if not self._still(z, jetzt):
            return False
        self.beenden(f"Automation «{self.lauf['a']['name']}» fertig, fährt zurück.")
        if len(st.spur) >= 2:
            st._rueckkehr_starten("Automation", client)
        return False

    def _erkunden(self, s, z, jetzt):
        """Letzter Schritt: übergibt an «Raum selbst erfassen»."""
        self._halt()
        st, client = self.st, self.lauf["client"]
        if not self._still(z, jetzt):
            return False
        self.beenden(f"Automation «{self.lauf['a']['name']}» fertig, erfasst den Raum.")
        st.erkunden_aktion("start", client)
        return False
