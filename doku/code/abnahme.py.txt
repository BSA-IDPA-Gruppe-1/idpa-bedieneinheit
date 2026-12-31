# -*- coding: utf-8 -*-
"""Abnahme: die 19 Tests aus dem Testplan des Pflichtenhefts (Kapitel 3.3), geführt in der App.
IDPA Gruppe 1, mit KI-Unterstützung.

Jeder Test ist eine Klasse. Was das Fahrzeug selbst messen kann, misst es während des Tests (Bewegung mit
dem LiDAR, Fahrzeit, Funk, Bild, Karte). Alles andere wird von Hand abgehakt oder eingetragen. Am Schluss
schlägt das Programm ein Ergebnis vor, entscheiden tut immer die Person, die prüft.

Das Protokoll liegt in ~/erkundung/abnahme/protokoll.json, Fotos daneben. Es übersteht Neustart und leeren
Akku. Wird ein Test wiederholt, bleibt das alte Ergebnis im Verlauf stehen.
Export: HTML zum Drucken, LaTeX (Tabellen wie in der Produktdokumentation), CSV, JSON und alles als ZIP.
"""
import base64
import hashlib
import html
import io
import json
import math
import os
import re
import statistics
import struct
import threading
import time
import zipfile
from collections import deque
from datetime import datetime

import logo
import raumplan
from betrieb import dauer_text, json_ablegen, zahl

try:
    import numpy as np
except ImportError:
    np = None

# Vorgaben aus dem Pflichtenheft 1.1, Tabellen 3 bis 6
MASSE_MAX_CM = {"laenge": 28.0, "breite": 21.0, "hoehe": 20.0}      # NF02
GEWICHT_MAX_KG = 3.0                                                # NF03
PREIS_CHF = (1000, 1500)                                            # NF07
REICHWEITE_M = 10.0                                                 # NF08
LAUFZEIT_S = 30 * 60                                                # NF11
QS_PERSONEN = 4                                                     # alle vier bestätigen einstimmig

# Eigene Vorschläge, wo das Pflichtenheft keine Zahl nennt. In der App sind sie so gekennzeichnet.
F01_WEG_MM, F01_GRAD = 30, 8
F03_FAHRT_S = 60
F06_FAHRT_S, F06_HELL_MIN, F06_KONTRAST_MIN = 20, 25, 15
F07_ABWEICHUNG_CM = 6.0             # zwei Wände zu je 3 cm Toleranz laut Datenblatt
NF02_FAHRT_S = 60
NF05_FAHRTEN = 5
NF08_FAHRT_S = 60
NF09_MESSUNGEN, NF09_DISTANZEN, NF09_STREUUNG_MM, NF09_UMDREHUNGEN = 5, 3, 10.0, 20
F02_STRECKE_MM = 2000

FOTO_MAX_BYTES = 3_000_000
FOTOS_MAX = 12
PAKET_VIDEO_MAX = 200_000_000
VORSCHLAG = "eigener Vorschlag, das Pflichtenheft nennt keine Zahl"


def lidar_toleranz(mm):
    """Genauigkeit laut Datenblatt STL-19P: 1 cm bis 0,5 m, 2 cm bis 2 m, 3 cm darüber."""
    return 10 if mm <= 500 else 20 if mm <= 2000 else 30


def jetzt_text():
    return datetime.now().isoformat(timespec="seconds")


def zeit_text(iso):
    try:
        return datetime.fromisoformat(iso).strftime("%d.%m.%Y, %H:%M")
    except (TypeError, ValueError):
        return ""


# ---------- Bilder ----------

def bild_grau(jpeg, groesse=(160, 120)):
    from PIL import Image
    return np.asarray(Image.open(io.BytesIO(jpeg)).convert("L").resize(groesse), float)


def bildverschiebung(a, b):
    """Um wie viel ist Bild b gegenüber a verschoben? (rechts %, unten %, Güte). Phasenkorrelation:
    Güte über 7 heisst, dass dieselbe Szene sicher wiedererkannt wurde."""
    a, b = bild_grau(a), bild_grau(b)
    fenster = np.outer(np.hanning(a.shape[0]), np.hanning(a.shape[1]))
    fa, fb = np.fft.fft2((a - a.mean()) * fenster), np.fft.fft2((b - b.mean()) * fenster)
    r = fb * np.conj(fa)
    k = np.real(np.fft.ifft2(r / (np.abs(r) + 1e-9)))
    y, x = np.unravel_index(int(np.argmax(k)), k.shape)
    h, w = k.shape
    y, x = y - h if y > h / 2 else y, x - w if x > w / 2 else x
    return 100 * x / w, 100 * y / h, float((k.max() - k.mean()) / (k.std() + 1e-12))


def bildwerte(jpeg):
    """Mittlere Helligkeit und Kontrast (Streuung) auf der Skala 0 bis 255."""
    g = bild_grau(jpeg)
    return float(g.mean()), float(g.std())


# ---------- Bewegung mit dem LiDAR nachweisen (F01) ----------

class Bewegung:
    """Vergleicht den Scan vor und nach 0,7 s Fahrbefehl: Hat sich das Fahrzeug wirklich so bewegt?"""

    FENSTER_S = 0.7

    def __init__(self, st, m):
        self.st, self.m = st, m
        self.richtung, self.seit, self.scan, self.pose = "stopp", 0.0, [], (0.0, 0.0, 0.0)
        self.rechnet = False
        self.fertig = deque()              # (Gerät, Richtung, Text, stimmt)

    def takt(self, jetzt, noch_offen):
        """noch_offen(Gerät, Richtung): lohnt sich der Vergleich noch?"""
        st = self.st
        richtung = st.richtung if st.links.signal or st.rechts.signal else "stopp"
        if richtung == self.richtung and (richtung == "stopp" or jetzt - self.seit < self.FENSTER_S):
            return
        alt = (self.richtung, self.scan, self.pose)
        dauer = jetzt - self.seit
        self.richtung, self.seit = richtung, jetzt
        self.scan, self.pose = st.lidar.scan_punkte(), tuple(st.spur_pose)
        geraet = st.aktiver_client
        if alt[0] == "stopp" or dauer < self.FENSTER_S * 0.95:
            return
        self.fertig.append((geraet, alt[0], "", None))              # Befehl kam an
        if st.fahrspur.folgt:                        # der LiDAR hat die Bewegung schon unterwegs gemessen
            self._werten(geraet, alt[0], self.m["pose_differenz"](alt[2], self.pose))
        elif alt[1] and self.scan and np is not None and not self.rechnet and noch_offen(geraet, alt[0]):
            self.rechnet = True
            schaetzung = self.m["pose_differenz"](alt[2], self.pose)
            threading.Thread(target=self._vergleichen, args=(geraet, alt[0], alt[1], self.scan, schaetzung), daemon=True).start()

    def _vergleichen(self, geraet, richtung, vorher, nachher, schaetzung):
        try:
            lage = self.m["lage_bestimmen"](nachher, vorher, schaetzung)
        except Exception as e:                       # nur eine Zusatzprüfung, nie ein Grund zum Anhalten
            print("Bewegung nicht messbar:", e)
            lage = None
        self.rechnet = False
        if lage is not None:
            self._werten(geraet, richtung, lage)

    def _werten(self, geraet, richtung, lage):
        weg, grad = lage[1], math.degrees(lage[2])
        if richtung in ("vor", "zurueck"):
            s = weg if richtung == "vor" else -weg
            grenze, text = F01_WEG_MM, f"{abs(weg) / 10:.0f} cm"
        else:
            s = grad if richtung == "rechts" else -grad
            grenze, text = F01_GRAD, f"{abs(grad):.0f}°"
        if abs(s) >= grenze:
            self.fertig.append((geraet, richtung, text, s > 0))


# ---------- Tests ----------

class Test:
    nr = titel = methode = vorgehen = ""
    primaer = True
    fahrt = False              # Während des Tests wird gefahren: Die App zeigt die Testleiste im Bereich Fahren
    hinweise = ()
    haken = {}                 # Kennung: Text, von Hand bestätigt
    felder = {}                # Kennung: (Titel, Einheit, kleinster, grösster Wert) oder (Titel, "", Beispiel) für Text

    def __init__(self, ab):
        self.ab, self.st, self.m = ab, ab.st, ab.m

    @property
    def d(self):
        """Zwischenstand, wird laufend gespeichert."""
        return self.ab.arbeit(self.nr)

    @property
    def z(self):
        return self.d["zaehler"]

    def feld(self, name):
        return self.d["felder"].get(name)

    def neu(self):
        """Vorbereitung beim Start, einmal pro Durchgang."""

    def takt(self, jetzt, dt):
        """50-mal pro Sekunde mit gesperrtem st.lock, darf nie warten."""

    def ereignis(self, text):
        """Jeder Eintrag im Fahrprotokoll, während der Test läuft."""

    def schritte(self):
        return self.haken_schritte()

    def haken_schritte(self, *nur):
        return [schritt(k, t, "ok" if self.d["haken"].get(k) else "offen", haken=True)
                for k, t in self.haken.items() if not nur or k in nur]

    def werte(self):
        return []

    def tabelle(self):
        return None

    def bild(self):
        return None

    def aktionen(self):
        return []

    def aktion(self, name, daten, client):
        raise ValueError("Unbekannte Aktion")

    def messwert(self):
        return ""

    def vorschlag(self):
        s = self.schritte()
        falsch = [x for x in s if x["stand"] == "fehler"]
        offen = [x for x in s if x["stand"] in ("offen", "teil")]
        if falsch:
            return False, falsch[0]["text"] + (": " + falsch[0]["wert"] if falsch[0]["wert"] else "")
        if offen:
            return None, f"Noch offen: {offen[0]['text']}" + (f" und {len(offen) - 1} weitere" if len(offen) > 1 else "")
        return True, "Alle Punkte sind erfüllt."


def schritt(kennung, text, stand, wert="", haken=False):
    """stand: ok, offen, teil (Befehl kam an, Wirkung nicht gemessen) oder fehler."""
    return {"id": kennung, "text": text, "stand": stand, "wert": wert, "haken": haken}


def ab(wert, grenze):
    return "ok" if wert >= grenze else "offen"


class F01(Test):
    nr, titel, methode = "F01", "Fernsteuerung", "Praktischer Test"
    vorgehen = "Fahrzeug mit Handy und mit Tablet vorwärts, rückwärts, links und rechts steuern. Das Fahrzeug folgt allen Befehlen."
    fahrt = True
    hinweise = ("Am Boden fahren, nicht aufgebockt: Der LiDAR misst nach, ob sich das Fahrzeug wirklich so bewegt.",
                "Jede Richtung etwa eine Sekunde halten. Danach dasselbe mit dem anderen Gerät.")
    haken = {"gesehen": "Das Fahrzeug folgt allen Befehlen"}
    RICHTUNGEN = {"vor": "vorwärts", "zurueck": "rückwärts", "links": "links", "rechts": "rechts"}

    def __init__(self, ab_):
        super().__init__(ab_)
        self.bewegung = Bewegung(self.st, self.m)

    def _eintrag(self, geraet, richtung):
        return self.d.setdefault("geraete", {}).setdefault(self.ab.geraete.get(geraet, "unbekannt"), {}).get(richtung)

    def takt(self, jetzt, dt):
        self.bewegung.takt(jetzt, lambda g, r: (self._eintrag(g, r) or {}).get("stand") != "ok")
        while self.bewegung.fertig:
            geraet, richtung, text, stimmt = self.bewegung.fertig.popleft()
            alt = self._eintrag(geraet, richtung)
            art = self.ab.geraete.get(geraet, "unbekannt")
            if stimmt is None:
                if alt is None:
                    self.d["geraete"][art][richtung] = {"stand": "teil", "wert": "Befehl kam an"}
                    self.ab.geaendert()
            elif stimmt or (alt or {}).get("stand") != "ok":
                self.d["geraete"][art][richtung] = {"stand": "ok" if stimmt else "fehler",
                                                    "wert": text if stimmt else text + " in die falsche Richtung"}
                self.ab.geaendert()

    def schritte(self):
        s = []
        for art, name in (("handy", "Handy"), ("tablet", "Tablet")):
            stand = self.d.get("geraete", {}).get(art, {})
            for r, text in self.RICHTUNGEN.items():
                e = stand.get(r, {"stand": "offen", "wert": ""})
                # Ohne LiDAR oder aufgebockt gilt die Bestätigung von Hand
                fertig = e["stand"] == "teil" and self.d["haken"].get("gesehen")
                s.append(schritt(f"{art}_{r}", f"{name} {text}", "ok" if fertig else e["stand"], e["wert"]))
        return s + self.haken_schritte()

    def messwert(self):
        t = []
        for art, name in (("handy", "Handy"), ("tablet", "Tablet"), ("computer", "Computer")):
            stand = self.d.get("geraete", {}).get(art, {})
            if stand:
                gemessen = sum(e["stand"] == "ok" for e in stand.values())
                t.append(f"{name} {len(stand)} von 4 Richtungen" + (f", {gemessen} mit LiDAR bestätigt" if gemessen else ""))
        return "; ".join(t)


class F02(Test):
    nr, titel, methode, primaer, fahrt = "F02", "Rückkehrfunktion", "Praktischer Test", False, True
    vorgehen = "Funkverbindung während der Fahrt trennen. Das Fahrzeug kehrt selbständig zum Ausgangsort zurück."
    hinweise = ("Zuerst am freien Boden mit dem Knopf «Zurück zum Startpunkt» üben.",
                "«Verbindung trennen» unterbricht nur die Fahrbefehle. Der Not-Stopp in der App wirkt weiter. "
                "Wird stattdessen das WLAN am Handy ausgeschaltet, wirkt er nicht mehr.",
                "Den Startpunkt am Boden markieren und am Schluss den Abstand mit dem Massband messen.")
    felder = {"abstand": ("Abstand zum Startpunkt am Schluss", "cm", 0, 1000)}

    def neu(self):
        self.d["ablauf"] = {}

    def ereignis(self, text):
        a = self.d.setdefault("ablauf", {})
        if text.startswith("Startpunkt gesetzt"):
            self.d["ablauf"] = {"start": True}
        elif text.startswith("Rückkehr gestartet (Signalverlust)"):
            a.update(rueckweg=True, beginn=time.monotonic(), weg_m=round(self.st.status_rueckweg_m(), 1))
        elif text.startswith("Startpunkt erreicht") and a.get("rueckweg"):
            a["dauer_s"] = round(time.monotonic() - a.pop("beginn", time.monotonic()))
            a["da"] = True
        elif text.startswith("Rückkehr abgebrochen") and a.get("rueckweg"):
            a["abbruch"] = text
        else:
            return
        self.ab.geaendert()

    def takt(self, jetzt, dt):
        a = self.d.setdefault("ablauf", {})
        if self.st.links.signal or self.st.rechts.signal:
            self.zuletzt_gefahren = jetzt
        if a.get("da") and "lidar_mm" not in a and self.st.heimweg.abweichung_mm is not None:
            a["lidar_mm"] = round(self.st.heimweg.abweichung_mm)
            self.ab.geaendert()
        if a.get("start") and not a.get("getrennt"):
            weg = self.st.status_rueckweg_m()
            if weg * 1000 >= F02_STRECKE_MM and not a.get("weit"):
                a["weit"] = True
                self.ab.geaendert()
            if self.st.signalverlust and a.get("weit"):
                a["getrennt"] = "während der Fahrt" if jetzt - getattr(self, "zuletzt_gefahren", 0) < 1.5 else "im Stillstand"
                self.ab.geaendert()

    def schritte(self):
        a, ein = self.d.get("ablauf", {}), self.m["konfig"]["rueckkehr_signalverlust"]
        g = a.get("getrennt")
        s = [schritt("ein", "Rückkehr bei Signalverlust eingeschaltet", "ok" if ein or a.get("da") else "offen"),
             schritt("start", "Startpunkt gesetzt", "ok" if a.get("start") else "offen"),
             schritt("weit", f"Mindestens {F02_STRECKE_MM // 1000} m weit gefahren", "ok" if a.get("weit") else "offen",
                     f"{zahl(self.st.status_rueckweg_m())} m" if a.get("start") and not a.get("getrennt") else ""),
             schritt("getrennt", "Funkverbindung während der Fahrt getrennt", "ok" if g else "offen", g or ""),
             schritt("zurueck", "Fahrzeug kehrt selbst zurück", "ok" if a.get("rueckweg") else "offen",
                     f"{zahl(a['weg_m'])} m Weg" if a.get("rueckweg") else ""),
             schritt("da", "Am Startpunkt angekommen", "ok" if a.get("da") else "fehler" if a.get("abbruch") else "offen",
                     a.get("abbruch") or (f"nach {dauer_text(a['dauer_s'])}" if a.get("da") else ""))]
        return s + [schritt("abstand", "Abstand zum Startpunkt gemessen", "ok" if self.feld("abstand") is not None else "offen",
                            f"{zahl(self.feld('abstand'), 0)} cm" if self.feld("abstand") is not None else "")]

    def werte(self):
        a = self.d.get("ablauf", {})
        return [wert("Abweichung laut LiDAR", f"{a['lidar_mm'] / 10:.0f} cm")] if a.get("lidar_mm") is not None else []

    def aktionen(self):
        ein = self.m["konfig"]["rueckkehr_signalverlust"]
        a = [] if ein else [aktion("einschalten", "Rückkehr einschalten", True)]
        return a + [aktion("startpunkt", "Startpunkt setzen", ein), aktion("trennen", "Verbindung trennen", app=True)]

    def aktion(self, name, daten, client):
        if name == "einschalten":
            self.st.konfig_aendern({"werte": {"rueckkehr_signalverlust": True}}, client)
        elif name == "startpunkt":
            self.st.ausgangsort_setzen(client)
        else:
            super().aktion(name, daten, client)

    def messwert(self):
        a, t = self.d.get("ablauf", {}), []
        if a.get("da"):
            t.append(f"{zahl(a['weg_m'])} m Rückweg in {dauer_text(a['dauer_s'])}")
        if self.feld("abstand") is not None:
            t.append(f"Abstand {zahl(self.feld('abstand'), 0)} cm")
        if a.get("lidar_mm") is not None:
            t.append(f"laut LiDAR {a['lidar_mm'] / 10:.0f} cm")
        return ", ".join(t)


class F03(Test):
    nr, titel, methode, fahrt = "F03", "Fahren", "Praktischer Test", True
    vorgehen = "Fahrt über unebenen Untergrund. Das Fahrzeug bleibt fahrfähig und kippt nicht."
    hinweise = (f"Mindestens {F03_FAHRT_S} s Fahrt ({VORSCHLAG}).",)
    felder = {"untergrund": ("Untergrund", "", "z. B. Kies, Teppichkante, Kabel")}
    haken = {"kippt": "Das Fahrzeug ist nicht gekippt", "faehrt": "Es fährt danach in alle Richtungen"}

    def schritte(self):
        return [schritt("fahrt", "Über unebenen Untergrund gefahren", ab(self.z["fahrt_s"], F03_FAHRT_S), dauer_text(self.z["fahrt_s"])),
                schritt("untergrund", "Untergrund eingetragen", "ok" if self.feld("untergrund") else "offen")] + self.haken_schritte()

    def werte(self):
        return [wert("Fahrzeit", dauer_text(self.z["fahrt_s"])), wert("Strecke, geschätzt", f"{zahl(self.z['strecke_m'])} m")]

    def messwert(self):
        return f"{dauer_text(self.z['fahrt_s'])}, etwa {zahl(self.z['strecke_m'], 0)} m" + (f", {self.feld('untergrund')}" if self.feld("untergrund") else "")


class F04(Test):
    nr, titel, methode, fahrt = "F04", "Hindernisse", "Praktischer Test", True
    vorgehen = "Kabelkanal, Balken und Unebenheit nacheinander anfahren. Alle Hindernisse werden überwunden."
    hinweise = ("Hindernisse unter der Höhe des LiDAR sieht der Kollisionsschutz nicht. Sperrt er trotzdem, hilft im Bereich Fahren der "
                "Hindernismodus (30 s).", "Höhe jedes Hindernisses messen, sie gehört ins Protokoll.")
    felder = {"kabelkanal": ("Höhe Kabelkanal", "mm", 1, 200), "balken": ("Höhe Balken", "mm", 1, 200),
              "unebenheit": ("Höhe Unebenheit", "mm", 1, 200)}
    haken = {"kabelkanal_ok": "Kabelkanal überwunden", "balken_ok": "Balken überwunden", "unebenheit_ok": "Unebenheit überwunden"}

    def schritte(self):
        s = self.haken_schritte()
        for x in s:
            hoehe = self.feld(x["id"][:-3])
            x["wert"] = f"{zahl(hoehe, 0)} mm hoch" if hoehe else ""
        return s + [schritt("hoehen", "Alle drei Höhen eingetragen", "ok" if all(self.feld(f) for f in self.felder) else "offen")]

    def messwert(self):
        t = [f"{n.split()[1]} {zahl(self.feld(f), 0)} mm" for f, (n, *_) in self.felder.items() if self.feld(f)]
        return ", ".join(t)


class F05(Test):
    nr, titel, methode = "F05", "Kamera", "Praktischer Test"
    vorgehen = "Kamera über die App horizontal und vertikal schwenken. Beide Achsen bewegen sich, das Livebild wird angezeigt."
    hinweise = ("«Automatisch prüfen» fährt beide Achsen ab und vergleicht die Bilder. Die Kamera sollte dabei etwas mit Struktur sehen, "
                "nicht nur eine weisse Wand.",)
    haken = {"bild": "Livebild in der App sichtbar", "achsen": "Beide Achsen bewegen sich, von Auge geprüft"}

    def schritte(self):
        k = self.d.get("kamera", {})
        von_auge = self.d["haken"].get("achsen")
        s = []
        for achse, name in (("schwenken", "Kamera schwenkt horizontal"), ("neigen", "Kamera neigt vertikal")):
            e = k.get(achse)
            stand = "ok" if von_auge or (e and e["bewegt"]) else "teil" if e else "offen"
            s.append(schritt(achse, name, stand, e["text"] if e else ""))
        return s + self.haken_schritte()

    def werte(self):
        k = self.d.get("kamera", {})
        return [wert("Livebild", f"{zahl(k['fps'], 0)} Bilder pro Sekunde")] if k.get("fps") else []

    def aktionen(self):
        return [aktion("pruefen", "Automatisch prüfen", True)]

    def aktion(self, name, daten, client):
        if name != "pruefen":
            return super().aktion(name, daten, client)
        self.ab.im_hintergrund("Kamera fährt beide Achsen ab", self._pruefen)

    def _fahren(self, servo, winkel):
        with self.st.lock:
            servo.setzen(winkel)
        ende = time.monotonic() + 3
        while abs(servo.lage - servo.ziel) > 0.1 and time.monotonic() < ende:
            time.sleep(0.03)
        time.sleep(0.35)

    def _bild(self):
        lb = self.st.livebild
        nummer, ende = lb.puffer.nummer, time.monotonic() + 2
        while lb.puffer.nummer < nummer + 2 and time.monotonic() < ende:     # sicher ein Bild von nach der Bewegung
            time.sleep(0.02)
        return lb.bild

    def _pruefen(self):
        st, lb = self.st, self.st.livebild
        if not lb.verfuegbar:
            raise ValueError("Keine Kamera erkannt")
        if st.servo_fehler:
            raise ValueError(st.servo_fehler)
        lb.anfordern()
        ergebnis = {}
        try:
            if not lb.warten_auf_bild(3.0):
                raise ValueError("Die Kamera liefert kein Bild")
            n0, t0 = lb.puffer.nummer, time.monotonic()
            for achse, servo in (("schwenken", st.schwenken), ("neigen", st.neigen)):
                unten, oben = servo.grenzen
                self._fahren(servo, 0)
                a = self._bild()
                self._fahren(servo, min(12, oben))
                b = self._bild()
                e = {"bewegt": False, "text": "Bild nicht vergleichbar, bitte von Auge prüfen"}
                if np is not None and self.m["pil_vorhanden"]():
                    rechts, runter, guete = bildverschiebung(a, b)
                    weit = abs(rechts) if achse == "schwenken" else abs(runter)
                    if guete > 7 and weit >= 5:
                        e = {"bewegt": True, "text": f"{unten} bis {oben}°, Bild verschiebt sich um {weit:.0f} %"}
                    elif guete > 7:
                        e["text"] = "Bild bewegt sich nicht, Servo und Stecker prüfen"
                for w in (unten, oben, 0):
                    self._fahren(servo, w)
                ergebnis[achse] = e
            ergebnis["fps"] = (lb.puffer.nummer - n0) / (time.monotonic() - t0)
        finally:
            lb.loslassen()
        ergebnis["grenzen"] = [list(st.schwenken.grenzen), list(st.neigen.grenzen)]
        self.d["kamera"] = ergebnis

    def messwert(self):
        k = self.d.get("kamera")
        if not k:
            return ""
        (a, b), (c, e) = k["grenzen"]
        return f"Schwenken {a} bis {b}°, Neigen {c} bis {e}°, Livebild {zahl(k['fps'], 0)} Bilder pro Sekunde"


class F06(Test):
    nr, titel, methode, fahrt = "F06", "Beleuchtung", "Praktischer Test", True
    vorgehen = "Fahrt in einem abgedunkelten Raum. Die Umgebung ist im Kamerabild gut erkennbar."
    hinweise = ("Die IR LEDs schalten selbst ein, sobald es dunkel ist. Hilft das nicht, den Nachtmodus einschalten.",
                f"Mindestens {F06_FAHRT_S} s Fahrt im Dunkeln ({VORSCHLAG}).")
    haken = {"dunkel": "Der Raum ist abgedunkelt", "erkennbar": "Die Umgebung ist im Kamerabild gut erkennbar"}

    def schritte(self):
        b = self.d.get("bild")
        s = self.haken_schritte("dunkel")
        s.append(schritt("fahrt", "Im Dunkeln gefahren", ab(self.z["fahrt_s"], F06_FAHRT_S), dauer_text(self.z["fahrt_s"])))
        gut = b and b["hell"] >= F06_HELL_MIN and b["kontrast"] >= F06_KONTRAST_MIN
        s.append(schritt("bild", "Bild im Dunkeln aufgenommen", "ok" if gut else "teil" if b else "offen",
                         "" if not b else f"Helligkeit {b['hell']:.0f}, Kontrast {b['kontrast']:.0f} von 255" + ("" if gut else ", sehr dunkel")))
        return s + self.haken_schritte("erkennbar")

    def aktionen(self):
        nacht = self.st.livebild.einstellungen["nacht"]
        return [aktion("bild", "Bild aufnehmen und messen", True),
                aktion("nacht", "Nachtmodus aus" if nacht else "Nachtmodus ein")]

    def aktion(self, name, daten, client):
        if name == "nacht":
            self.st.kamera_einstellen({"nacht": not self.st.livebild.einstellungen["nacht"]}, client)
        elif name == "bild":
            jpeg = self.ab.fahrzeugfoto(self.nr, client)
            hell, kontrast = bildwerte(jpeg) if np is not None and self.m["pil_vorhanden"]() else (F06_HELL_MIN, F06_KONTRAST_MIN)
            self.d["bild"] = {"hell": round(hell, 1), "kontrast": round(kontrast, 1), "nacht": self.st.livebild.einstellungen["nacht"]}
        else:
            super().aktion(name, daten, client)

    def messwert(self):
        b = self.d.get("bild")
        return dauer_text(self.z["fahrt_s"]) + " im Dunkeln" + (f", Bildhelligkeit {b['hell']:.0f} und Kontrast {b['kontrast']:.0f} von 255"
                                                                 + (", Nachtmodus" if b["nacht"] else "") if b else "")


class F07(Test):
    nr, titel, methode = "F07", "Umgebungskarte", "Praktischer Test"
    vorgehen = "Einen bekannten Raum scannen. Die Karte in der App entspricht dem Grundriss des Raums."
    hinweise = ("Länge und Breite des Raums mit dem Massband messen, von Wand zu Wand auf der Höhe des LiDAR.",
                "Das Fahrzeug so stellen, dass es alle vier Wände sieht. Sonst mehrere Standorte aufnehmen.",
                f"Höchstens {F07_ABWEICHUNG_CM:.0f} cm Abweichung ({VORSCHLAG}: 3 cm Toleranz je Wand laut Datenblatt).")
    felder = {"laenge": ("Länge mit Massband", "m", 0.3, 24), "breite": ("Breite mit Massband", "m", 0.3, 24)}
    haken = {"grundriss": "Die Karte zeigt denselben Grundriss wie der Raum"}

    def _abweichung(self):
        g = self.ab.grundriss()
        a, b = self.feld("laenge"), self.feld("breite")
        if not g or not g["laenge_mm"] or a is None or b is None:
            return None
        a, b = max(a, b), min(a, b)
        return max(abs(g["laenge_mm"] - a * 1000), abs(g["breite_mm"] - b * 1000)) / 10

    def schritte(self):
        g, w = self.ab.grundriss(), self._abweichung()
        beide = self.feld("laenge") is not None and self.feld("breite") is not None
        return [schritt("karte", "Raum gescannt", "ok" if self.ab.karte()[0] else "offen"),
                schritt("masse", "Alle vier Wände in der Karte erkannt", "ok" if g and g["laenge_mm"] else "offen",
                        raumplan.masse_text(g) or ""),
                schritt("band", "Raum mit dem Massband gemessen", "ok" if beide else "offen"),
                schritt("abweichung", f"Abweichung höchstens {F07_ABWEICHUNG_CM:.0f} cm",
                        "offen" if w is None else "ok" if w <= F07_ABWEICHUNG_CM else "fehler", "" if w is None else f"{zahl(w)} cm")
                ] + self.haken_schritte()

    def bild(self):
        return f"/karte/export.png?v={self.ab.karte()[2]}" if self.ab.karte()[0] else None

    def aktionen(self):
        m = self.st.lidar.mittel_stand()
        return [aktion("messen", f"misst, {m['scans']} von {m['von']}" if m else "Karte messen", True, gesperrt=bool(m)),
                aktion("plan", "Grundriss als PDF", app=True, link="/karte/export.pdf")]

    def aktion(self, name, daten, client):
        if name != "messen":
            return super().aktion(name, daten, client)
        if not self.st.lidar.verfuegbar:
            raise ValueError("Der LiDAR liefert keine Daten")
        self.st.lidar_aktion("mitteln", client)

    def messwert(self):
        g, w = self.ab.grundriss(), self._abweichung()
        if w is None:
            return ""
        a, b = sorted((self.feld("laenge"), self.feld("breite")), reverse=True)
        return (f"Karte {raumplan.meter(g['laenge_mm'])} x {raumplan.meter(g['breite_mm'])} m, Massband {zahl(a, 2)} x {zahl(b, 2)} m, "
                f"grösste Abweichung {zahl(w)} cm")


class F08(Test):
    nr, titel, methode = "F08", "Auswertung", "Funktionstest"
    vorgehen = "Aufnahmen und Karte speichern, exportieren und am Computer öffnen. Alle Daten sind vollständig lesbar."
    hinweise = ("Zuerst im Bereich Fahren ein Foto, ein kurzes Video und eine Karte aufnehmen, am besten in einem Einsatz.",
                "Dann das Testpaket auf den Computer laden und jede Datei öffnen. INHALT.txt sagt, womit.")
    haken = {"foto_pc": "Foto am Computer geöffnet", "video_pc": "Video am Computer abgespielt",
             "karte_pc": "Karte am Computer geöffnet", "daten_pc": "Messdaten (CSV) am Computer geöffnet"}

    def schritte(self):
        e = self.d.get("exporte")
        if not e:
            return [schritt("exporte", "Alle Exporte vom Fahrzeug geprüft", "offen")] + self.haken_schritte()
        return [schritt("x_" + n, n, x["stand"], x["text"]) for n, x in e.items()] + self.haken_schritte()

    def aktionen(self):
        return [aktion("pruefen", "Exporte prüfen", True), aktion("paket", "Testpaket laden", app=True, link="/abnahme/testpaket.zip")]

    def aktion(self, name, daten, client):
        if name != "pruefen":
            return super().aktion(name, daten, client)
        self.ab.im_hintergrund("Exporte werden erstellt und wieder gelesen", self._pruefen)

    def _pruefen(self):
        e = {}
        for name, pruefung in Exporte(self.ab).alle():
            try:
                text = pruefung()
                e[name] = {"stand": "ok" if text else "offen", "text": text or "noch keine Aufnahme gespeichert"}
            except ImportError as f:
                e[name] = {"stand": "teil", "text": f"nicht prüfbar, Paket {f.name} fehlt"}
            except Exception as f:
                e[name] = {"stand": "fehler", "text": str(f) or type(f).__name__}
        self.d["exporte"] = e

    def messwert(self):
        e = self.d.get("exporte")
        return f"{sum(x['stand'] == 'ok' for x in e.values())} von {len(e)} Exporten vollständig lesbar" if e else ""


class NF01(Test):
    nr, titel, methode, primaer, fahrt = "NF01", "Bedienbarkeit", "Benutzertest", False, True
    vorgehen = "Eine nicht beteiligte Person steuert das Fahrzeug ohne Schulung. Die Bedienung gelingt ohne Hilfe."
    hinweise = ("Die Person bekommt nur das Gerät und liest die Aufgaben auf der Leiste oben. Nichts erklären, nur zuschauen.",
                "Das Fahrzeug erkennt selbst, wann eine Aufgabe erledigt ist.")
    felder = {"person": ("Person (ohne Namen)", "", "z. B. Person A"), "hilfe": ("So oft brauchte sie Hilfe", "mal", 0, 50)}
    haken = {"fremd": "Die Person war nicht am Projekt beteiligt und bekam keine Schulung"}
    AUFGABEN = (("freigabe", "Fahrzeug freigeben", ("Freigabe, Gerät",)), ("vor", "Vorwärts fahren", ("Vorwärts",)),
                ("drehen", "Nach links oder rechts drehen", ("Links drehen", "Rechts drehen")), ("kamera", "Kamera schwenken", ("Kamera",)),
                ("foto", "Ein Foto machen", ("Foto ",)), ("karte", "Eine LiDAR Karte messen", ("LiDAR Karte gespeichert",)),
                ("stopp", "Fahrzeug sperren oder Not-Stopp", ("Freigabe aufgehoben", "Not-Stopp")))

    def ereignis(self, text):
        fertig = self.d.setdefault("aufgaben", {})
        for kennung, _, anfaenge in self.AUFGABEN:
            if kennung in fertig or not text.startswith(anfaenge):
                continue
            if kennung == "stopp" and len(fertig) < len(self.AUFGABEN) - 1:       # erst als letzte Aufgabe
                continue
            fertig[kennung] = round(self.z["dauer_s"])
            self.ab.geaendert()

    def schritte(self):
        fertig, hilfe = self.d.get("aufgaben", {}), self.feld("hilfe")
        s = [schritt(k, t, "ok" if k in fertig else "offen", f"nach {dauer_text(fertig[k])}" if k in fertig else "")
             for k, t, _ in self.AUFGABEN]
        return s + [schritt("hilfe", "Ohne Hilfe geschafft", "offen" if hilfe is None else "ok" if hilfe == 0 else "fehler",
                            "" if hilfe is None else f"{hilfe:.0f}-mal Hilfe")] + self.haken_schritte()

    def messwert(self):
        fertig = self.d.get("aufgaben", {})
        if not fertig:
            return ""
        return ((self.feld("person") + ": " if self.feld("person") else "") + f"{len(fertig)} von {len(self.AUFGABEN)} Aufgaben in "
                + dauer_text(max(fertig.values())) + (f", {self.feld('hilfe'):.0f}-mal Hilfe" if self.feld("hilfe") is not None else ""))


class NF02(Test):
    nr, titel, methode, fahrt = "NF02", "Abmessungen", "Messung und Praxistest", True
    vorgehen = ("Aussenmasse messen und Probefahrt in einem Hohlboden oder Nachbau. Die Masse liegen innerhalb der Vorgabe, das Fahrzeug "
                "manövriert, ohne stecken zu bleiben.")
    hinweise = ("Vorgabe: Grundfläche höchstens 28 x 21 cm, Gesamthöhe inklusive Aufbauten höchstens 20 cm.",
                "Mit allem messen, was vorsteht: Kamera in Mittelstellung, Halterung, LiDAR, Kabel und Räder.",
                f"Probefahrt mindestens {NF02_FAHRT_S} s ({VORSCHLAG}).")
    felder = {"laenge": ("Länge", "cm", 5, 100), "breite": ("Breite", "cm", 5, 100), "hoehe": ("Höhe", "cm", 3, 100)}
    haken = {"hohlboden": "Fahrt im Hohlboden oder Nachbau", "steckt": "Nicht stecken geblieben"}

    def schritte(self):
        s = []
        for f, (name, *_) in self.felder.items():
            w, g = self.feld(f), MASSE_MAX_CM[f]
            s.append(schritt(f, f"{name} höchstens {g:.0f} cm", "offen" if w is None else "ok" if w <= g else "fehler",
                             "" if w is None else f"{zahl(w)} cm"))
        return s + [schritt("fahrt", "Probefahrt", ab(self.z["fahrt_s"], NF02_FAHRT_S), dauer_text(self.z["fahrt_s"]))] + self.haken_schritte()

    def messwert(self):
        if any(self.feld(f) is None for f in self.felder):
            return ""
        return " x ".join(zahl(self.feld(f)) for f in self.felder) + f" cm, Probefahrt {dauer_text(self.z['fahrt_s'])}"


class NF03(Test):
    nr, titel, methode, primaer = "NF03", "Gewicht", "Wägung und Tragtest", False
    vorgehen = ("Fahrzeug wägen, dann von einer Person tragen und platzieren lassen. Das Gewicht liegt unter 3 kg, das Platzieren gelingt "
                "ohne Hilfsmittel.")
    hinweise = ("Mit eingebautem Akku wägen.",)
    felder = {"gewicht": ("Gewicht", "kg", 0.1, 20)}
    haken = {"tragen": "Eine Person trägt und platziert das Fahrzeug ohne Hilfsmittel"}

    def schritte(self):
        g = self.feld("gewicht")
        return [schritt("gewicht", "Gewicht unter 3 kg", "offen" if g is None else "ok" if g < GEWICHT_MAX_KG else "fehler",
                        "" if g is None else f"{zahl(g, 2)} kg")] + self.haken_schritte()

    def messwert(self):
        return f"{zahl(self.feld('gewicht'), 2)} kg" if self.feld("gewicht") is not None else ""


class NF04(Test):
    nr, titel, methode, primaer, fahrt = "NF04", "Robustheit", "Sichtprüfung", False, True
    vorgehen = "Fahrzeug nach einer Fahrt in staubiger Umgebung und leichten Stössen prüfen. Keine Schäden, alle Funktionen intakt."
    haken = {"staub": "Fahrt in staubiger Umgebung", "stoss": "Leichte Stösse", "schaden": "Keine Schäden sichtbar"}

    def schritte(self):
        c = self.d.get("check")
        return self.haken_schritte() + [schritt("check", "Alle Funktionen intakt (Startcheck)", "offen" if not c else "ok" if c["gut"] else "fehler",
                                                c["text"] if c else "")]

    def aktionen(self):
        return [aktion("check", "Startcheck danach", True)]

    def aktion(self, name, daten, client):
        if name != "check":
            return super().aktion(name, daten, client)
        self.d["check"] = self.ab.startcheck()

    def messwert(self):
        c = self.d.get("check")
        return f"{dauer_text(self.z['fahrt_s'])} Fahrt" + (f", {c['text']}" if c else "")


class NF05(Test):
    nr, titel, methode, fahrt = "NF05", "Zuverlässigkeit", "Dauertest", True
    vorgehen = "Mehrere Fahrten hintereinander durchführen. Es treten keine Ausfälle oder Abstürze auf."
    hinweise = (f"Mindestens {NF05_FAHRTEN} Fahrten ({VORSCHLAG}). Eine neue Fahrt zählt nach 5 s Stillstand.",
                "Der Test läuft weiter, auch wenn das Programm neu startet. Ein Absturz wird so gezählt.")

    def _stoerungen(self):
        b = self.st.betrieb.seit(self.d["beginn"])
        return b["abstuerze"], self.z["fehler"] + self.z["haenger"], self.z["lidar_ausfaelle"]

    def schritte(self):
        absturz, fehler, lidar = self._stoerungen()
        f = self.z["fahrten"]
        def null(kennung, text, n):
            return schritt(kennung, text, "fehler" if n else "ok" if f else "offen", str(n))
        return [schritt("fahrten", f"Mindestens {NF05_FAHRTEN} Fahrten", ab(f, NF05_FAHRTEN), f"{f} Fahrten, {dauer_text(self.z['fahrt_s'])}"),
                null("absturz", "Keine Abstürze", absturz), null("fehler", "Keine Programmfehler", fehler),
                null("lidar", "Keine Ausfälle des LiDAR", lidar)]

    def werte(self):
        n = self.z["signalverluste"]
        w = [wert("Fahrten", str(self.z["fahrten"])), wert("Signalverluste", str(n), "warnung" if n else "")]
        cpu = self.st.betrieb.seit(self.d["beginn"])["cpu_max"]
        return w + ([wert("CPU höchstens", f"{cpu:.0f} °C", "warnung" if cpu >= 80 else "")] if cpu is not None else [])

    def messwert(self):
        absturz, fehler, lidar = self._stoerungen()
        n = self.z["signalverluste"]
        return (f"{self.z['fahrten']} Fahrten, {dauer_text(self.z['fahrt_s'])}, {absturz} Abstürze, {fehler + lidar} Ausfälle, "
                f"{n} {'kurzer Signalverlust' if n == 1 else 'kurze Signalverluste'}")


class NF06(Test):
    nr, titel, methode, fahrt = "NF06", "Einsatz", "Praktischer Test", True
    vorgehen = "Einsatz in einem Hohlraum über eine bestehende Öffnung. Es ist kein baulicher Eingriff nötig."
    hinweise = ("Zum Beispiel eine Bodenplatte des Hohlbodens oder eine Revisionsöffnung. Ein Foto der Öffnung gehört ins Protokoll.",)
    felder = {"oeffnung": ("Öffnung und Grösse", "", "z. B. Bodenplatte, 60 x 60 cm")}
    haken = {"rein": "Fahrzeug durch die bestehende Öffnung eingesetzt und wieder herausgeholt", "eingriff": "Kein baulicher Eingriff nötig"}

    def schritte(self):
        return [schritt("oeffnung", "Öffnung eingetragen", "ok" if self.feld("oeffnung") else "offen"),
                schritt("fahrt", "Im Hohlraum gefahren", ab(self.z["fahrt_s"], 1), dauer_text(self.z["fahrt_s"]))] + self.haken_schritte()

    def messwert(self):
        return ", ".join(t for t in (self.feld("oeffnung"), f"{dauer_text(self.z['fahrt_s'])} Fahrt" if self.z["fahrt_s"] >= 1 else "") if t)


class NF07(Test):
    nr, titel, methode, primaer = "NF07", "Kosten", "Dokumentprüfung", False
    vorgehen = "Materialkosten anhand der Stückliste zusammenrechnen. Ein Verkaufspreis im Zielbereich ist möglich."
    hinweise = ("Zielbereich: CHF 1000 bis 1500, Ziel etwa CHF 1000.",
                "Nur Preise mit Beleg eintragen. Teile ohne Preis (z. B. Servos, Halterung, 3D-Druck) gehören ins zweite Feld.")
    felder = {"material": ("Total der Stückliste", "CHF", 1, 10000), "weiteres": ("Teile, die in der Stückliste fehlen", "CHF", 0, 5000)}
    haken = {"vollstaendig": "Alle eingebauten Teile sind berücksichtigt"}

    def _total(self):
        return None if self.feld("material") is None else self.feld("material") + (self.feld("weiteres") or 0)

    def schritte(self):
        t = self._total()
        return [schritt("preis", "Material kostet weniger als der höchste Verkaufspreis", "offen" if t is None else "ok" if t < PREIS_CHF[1] else "fehler",
                        "" if t is None else f"CHF {t:.2f}")] + self.haken_schritte()

    def werte(self):
        t = self._total()
        return [] if t is None else [wert(f"Bleibt bei CHF {p} für Arbeit und Gewinn", f"CHF {p - t:.2f}", "" if p > t else "warnung") for p in PREIS_CHF]

    def messwert(self):
        t = self._total()
        return "" if t is None else f"Material CHF {t:.2f}, bei CHF {PREIS_CHF[1]} bleiben CHF {PREIS_CHF[1] - t:.2f}"


class NF08(Test):
    nr, titel, methode, fahrt = "NF08", "Funkverbindung", "Praktischer Test", True
    vorgehen = "Fahrzeug in 10 m Entfernung hinter einer Wand oder Decke steuern. Die Funkverbindung bleibt bestehen."
    hinweise = ("Zuerst das Fahrzeug hinter die Wand stellen und die Distanz messen, dann «Ab hier messen» drücken.",
                "Kommt das WLAN vom Handy, bleibt dieses Handy bei dir. Gemessen wird die Strecke zwischen Handy und Fahrzeug.",
                f"Mindestens {NF08_FAHRT_S} s Fahrt an diesem Ort ({VORSCHLAG}).")
    felder = {"distanz": ("Distanz", "m", 1, 200), "wand": ("Dazwischen", "", "z. B. Betonwand, 20 cm")}

    def schritte(self):
        d, z = self.feld("distanz"), self.z
        n = z["signalverluste"]
        return [schritt("distanz", "Mindestens 10 m Entfernung", "offen" if d is None else "ok" if d >= REICHWEITE_M else "fehler",
                        "" if d is None else f"{zahl(d)} m"),
                schritt("wand", "Wand oder Decke dazwischen", "ok" if self.feld("wand") else "offen", self.feld("wand") or ""),
                schritt("fahrt", "An diesem Ort gefahren", ab(z["fahrt_s"], NF08_FAHRT_S), dauer_text(z["fahrt_s"])),
                schritt("funk", "Verbindung bleibt bestehen", "fehler" if n else ab(z["fahrt_s"], NF08_FAHRT_S),
                        f"{n} Unterbrüche" if n != 1 else "1 Unterbruch")]

    def werte(self):
        z = self.z
        w = [wert("Längste Pause zwischen zwei Lebenszeichen", f"{z['luecke_ms']} ms", "warnung" if z["luecke_ms"] > 500 else "")]
        if z["wlan_n"]:
            w.append(wert("WLAN, Mittel und schwächster Wert", f"{z['wlan_summe'] / z['wlan_n']:.0f} und {z['wlan_min']} dBm",
                          "warnung" if z["wlan_min"] < -75 else ""))
        return w

    def aktionen(self):
        return [aktion("hier", "Ab hier messen", True)]

    def aktion(self, name, daten, client):
        if name != "hier":
            return super().aktion(name, daten, client)
        self.d["zaehler"] = zaehler_neu()

    def messwert(self):
        z, d = self.z, self.feld("distanz")
        if d is None:
            return ""
        return (f"{zahl(d)} m" + (f", {self.feld('wand')}" if self.feld("wand") else "") + f", {dauer_text(z['fahrt_s'])} Fahrt, "
                f"{z['signalverluste']} Unterbrüche" + (f", WLAN mindestens {z['wlan_min']} dBm" if z["wlan_n"] else ""))


class NF09(Test):
    nr, titel, methode, primaer = "NF09", "Messgenauigkeit", "Messung", False
    vorgehen = "LiDAR Distanzen mehrfach mit einem Massband vergleichen. Die Abweichungen sind klein und bleiben gleich."
    hinweise = ("Das Fahrzeug gerade vor eine glatte Wand stellen. Das Massband beginnt in der Mitte des LiDAR, die Distanz zählt nach vorne.",
                f"Mindestens {NF09_MESSUNGEN} Vergleiche mit {NF09_DISTANZEN} verschiedenen Distanzen ({VORSCHLAG}), zum Beispiel 0,5 m, 1 m und 3 m.",
                "Ist die Abweichung immer etwa gleich gross, lässt sie sich mit «Korrektur übernehmen» ausgleichen. Danach zur Kontrolle neu messen.")
    felder = {"soll": ("Distanz mit Massband", "cm", 5, 1200)}

    def neu(self):
        self.d["messungen"] = []

    def _abweichungen(self):
        return [m["ist"] - m["soll"] for m in self.d.get("messungen", [])]

    def schritte(self):
        m, a = self.d.get("messungen", []), self._abweichungen()
        orte = len({round(x["soll"] / 100) for x in m})
        genug = len(m) >= NF09_MESSUNGEN and orte >= NF09_DISTANZEN
        zu_weit = [x for x in m if abs(x["ist"] - x["soll"]) > lidar_toleranz(x["soll"])]
        streuung = statistics.pstdev(a) if a else 0
        return [schritt("genug", f"{NF09_MESSUNGEN} Vergleiche mit {NF09_DISTANZEN} Distanzen", "ok" if genug else "offen",
                        f"{len(m)} mit {orte} Distanzen"),
                schritt("klein", "Abweichungen in der Toleranz des Datenblatts", "offen" if not m else "fehler" if zu_weit else "ok",
                        f"höchstens {max(abs(x) for x in a):.0f} mm" if a else ""),
                schritt("gleich", f"Abweichungen bleiben gleich, Streuung höchstens {NF09_STREUUNG_MM:.0f} mm",
                        "offen" if len(a) < 2 else "ok" if streuung <= NF09_STREUUNG_MM else "fehler", f"{zahl(streuung)} mm" if len(a) > 1 else "")]

    def tabelle(self):
        return {"kopf": ["Massband", "LiDAR", "Abweichung", "Erlaubt"],
                "zeilen": [[f"{zahl(m['soll'] / 10)} cm", f"{zahl(m['ist'] / 10)} cm", f"{m['ist'] - m['soll']:+.0f} mm", f"±{lidar_toleranz(m['soll'])} mm"]
                           for m in self.d.get("messungen", [])]}

    def werte(self):
        a = self._abweichungen()
        w = [wert("Mittlere Abweichung", f"{statistics.fmean(a):+.1f} mm".replace(".", ","))] if a else []
        k = self.m["konfig"]["lidar_korrektur_mm"]
        return w + [wert("Eingestellte Korrektur", f"{k:+d} mm" if k else "keine")]

    def aktionen(self):
        a = self._abweichungen()
        weg = bool(a)
        gross = len(a) >= 3 and abs(statistics.fmean(a)) >= 1.5
        return [aktion("messen", "Mit LiDAR messen", True)] + ([aktion("weg", "Letzte löschen")] if weg else []) + (
            [aktion("korrektur", f"Korrektur {-statistics.fmean(a):+.0f} mm übernehmen")] if gross else [])

    def aktion(self, name, daten, client):
        if name == "messen":
            soll = self.feld("soll")
            if soll is None:
                raise ValueError("Zuerst die Distanz mit dem Massband eintragen")
            if self.st.links.signal or self.st.rechts.signal:
                raise ValueError("Nur im Stillstand")
            self.ab.im_hintergrund("LiDAR misst, bitte nicht bewegen", lambda: self._messen(soll * 10))
        elif name == "weg":
            if self.d["messungen"]:
                self.d["messungen"].pop()
        elif name == "korrektur":
            a = self._abweichungen()
            alt = self.m["konfig"]["lidar_korrektur_mm"]
            self.st.konfig_aendern({"werte": {"lidar_korrektur_mm": alt - round(statistics.fmean(a))}}, client)
            self.d.setdefault("vor_korrektur", []).append({"korrektur": alt, "messungen": self.d["messungen"]})
            self.d["messungen"] = []
        else:
            super().aktion(name, daten, client)

    def _messen(self, soll):
        lidar, werte, letzte = self.st.lidar, [], None
        ende = time.monotonic() + 8
        while len(werte) < NF09_UMDREHUNGEN:
            if time.monotonic() > ende:
                raise ValueError("Der LiDAR liefert vorne keine Daten")
            nr, punkte = lidar.letzter_scan()
            if nr != letzte:
                letzte = nr
                vorne = [d * math.cos(math.radians(w)) for w, d, _ in punkte if w <= 2.5 or w >= 357.5]
                if vorne:
                    werte.append(statistics.median(vorne))
            time.sleep(0.02)
        self.d.setdefault("messungen", []).append({"soll": round(soll, 1), "ist": round(statistics.fmean(werte), 1),
                                                   "streuung": round(statistics.pstdev(werte), 1), "zeit": jetzt_text()})
        self.d["felder"].pop("soll", None)

    def messwert(self):
        a = self._abweichungen()
        if not a:
            return ""
        k = self.m["konfig"]["lidar_korrektur_mm"]
        return (f"{len(a)} Vergleiche, Abweichung im Mittel {statistics.fmean(a):+.1f} mm, höchstens {max(abs(x) for x in a):.0f} mm, "
                f"Streuung {statistics.pstdev(a):.1f} mm").replace(".", ",") + (f", Korrektur {k:+d} mm" if k else "")


class NF10(Test):
    nr, titel, methode = "NF10", "Stromversorgung", "Funktionstest"
    vorgehen = "Akku mit dem mitgelieferten Ladegerät laden. Das Fahrzeug ist danach betriebsbereit."
    hinweise = ("«Laden beginnt» drücken, das Fahrzeug ausschalten, den Akku ausbauen und laden. Nach dem Einbau «Voll geladen» drücken. "
                "Die Zeiten bleiben gespeichert.", "LiPo Akkus nie unbeaufsichtigt laden.")
    haken = {"ladegeraet": "Mit dem mitgelieferten Ladegerät geladen"}

    def schritte(self):
        l, c = self.d.get("laden", {}), self.d.get("check")
        gefahren = l.get("ende") and self.z["fahrt_s"] >= 3
        return [schritt("beginn", "Laden begonnen", "ok" if l.get("beginn") else "offen", zeit_text(l.get("beginn"))),
                schritt("ende", "Akku voll geladen", "ok" if l.get("ende") else "offen", zeit_text(l.get("ende"))),
                schritt("check", "Startcheck danach ohne Fehler", "offen" if not c else "ok" if c["gut"] else "fehler", c["text"] if c else ""),
                schritt("fahrt", "Fahrzeug fährt danach", "ok" if gefahren else "offen")] + self.haken_schritte()

    def aktionen(self):
        l = self.d.get("laden", {})
        return [aktion("beginn", "Laden beginnt", not l.get("beginn")), aktion("ende", "Voll geladen", bool(l.get("beginn")) and not l.get("ende")),
                aktion("check", "Startcheck", bool(l.get("ende")))]

    def aktion(self, name, daten, client):
        l = self.d.setdefault("laden", {})
        if name == "beginn":
            l.clear()
            l["beginn"] = jetzt_text()
        elif name == "ende":
            l["ende"] = jetzt_text()
            self.d["zaehler"] = zaehler_neu()
            self.st.akku.geladen()
        elif name == "check":
            self.d["check"] = self.ab.startcheck()
        else:
            super().aktion(name, daten, client)

    def messwert(self):
        l = self.d.get("laden", {})
        if not (l.get("beginn") and l.get("ende")):
            return ""
        s = (datetime.fromisoformat(l["ende"]) - datetime.fromisoformat(l["beginn"])).total_seconds()
        c = self.d.get("check")
        return (f"Ladezeit {dauer_text(s)}" if s > 0 else "geladen") + (f", {c['text']}" if c else "")


class NF11(Test):
    nr, titel, methode, fahrt = "NF11", "Nutzungsdauer", "Messung", True
    vorgehen = "Laufzeit mit voll geladenem Akku bei Dauerfahrt messen. Das Fahrzeug fährt mindestens 30 min."
    hinweise = ("Mit vollem Akku «Akku ist voll» drücken und losfahren. Gezählt wird nur die Zeit, in der die Motoren laufen.",
                "Von selbst fährt es im Bereich Automation mit der Vorlage «Patrouille» hin und her.",
                "Der Stand wird alle paar Sekunden gespeichert, auch ein leerer Akku löscht ihn nicht. Piept ein Regler oder wird das Fahrzeug "
                "deutlich langsamer: anhalten, LiPo Zellen nicht tiefentladen.")
    haken = {"voll": "Der Akku war beim Start voll geladen", "leer": "Bis zum leeren Akku gefahren (freiwillig, für die Akku-Schätzung)"}

    def schritte(self):
        f = self.z["fahrt_s"]
        return self.haken_schritte("voll") + [schritt("zeit", "30 min Fahrt mit einer Ladung", ab(f, LAUFZEIT_S), dauer_text(f))]

    def werte(self):
        z, akku = self.z, self.st.akku.stand(self.st.tempo)
        return [wert("Gefahren", dauer_text(z["fahrt_s"])), wert("Pausen", dauer_text(max(0, z["dauer_s"] - z["fahrt_s"]))),
                wert("Strecke, geschätzt", f"{z['strecke_m']:.0f} m"), wert("Akku, geschätzt", f"{akku['prozent']} %")]

    def _anpassung(self):
        """Neuer Wert für «Motoren bei Vollgas», mit dem die Schätzung den leeren Akku getroffen hätte."""
        akku, konfig = self.st.akku, self.m["konfig"]
        grund = konfig["akku_grundlast_w"] * self.z["dauer_s"] / 3600
        motoren = akku.verbraucht_wh - grund
        if self.z["fahrt_s"] < 300 or motoren <= 0.5:
            return None
        neu = konfig["akku_motoren_w"] * (akku.nutzbar_wh() - grund) / motoren
        return round(max(5.0, min(150.0, neu)))

    def aktionen(self):
        a = [aktion("voll", "Akku ist voll", self.z["fahrt_s"] < 1)]
        neu = self._anpassung() if self.d["haken"].get("leer") else None
        return a + ([aktion("anpassen", f"Akku-Schätzung anpassen (Motoren {neu} W)")] if neu else []) + [
            aktion("leer", "Akku ist leer" if not self.d["haken"].get("leer") else "Akku war doch nicht leer")]

    def aktion(self, name, daten, client):
        if name == "voll":
            self.st.akku.geladen()
            self.d["zaehler"] = zaehler_neu()
            self.d["haken"]["voll"] = True
        elif name == "leer":
            self.d["haken"]["leer"] = not self.d["haken"].get("leer")
        elif name == "anpassen":
            neu = self._anpassung()
            if neu is None:
                raise ValueError("Zu kurz gefahren für eine Anpassung")
            self.st.konfig_aendern({"werte": {"akku_motoren_w": float(neu)}}, client)
        else:
            super().aktion(name, daten, client)

    def messwert(self):
        f = self.z["fahrt_s"]
        return f"{dauer_text(f)} gefahren, etwa {self.z['strecke_m']:.0f} m" + (", Akku leer" if self.d["haken"].get("leer") else "") if f >= 1 else ""


TESTS = (F01, F03, F04, F05, F06, F07, F08, NF02, NF05, NF06, NF08, NF10, NF11, F02, NF01, NF03, NF04, NF07, NF09)


def wert(name, text, stufe=""):
    return {"name": name, "wert": text, "stufe": stufe}


def aktion(kennung, titel, haupt=False, gesperrt=False, app=False, link=None):
    """app: Die App führt sie selbst aus. link: Datei zum Herunterladen."""
    return {"id": kennung, "titel": titel, "haupt": bool(haupt), "gesperrt": gesperrt, "app": app, "link": link}


def zaehler_neu():
    return {"dauer_s": 0.0, "fahrt_s": 0.0, "strecke_m": 0.0, "fahrten": 0, "signalverluste": 0, "lidar_ausfaelle": 0, "fehler": 0,
            "haenger": 0, "luecke_ms": 0, "wlan_min": None, "wlan_summe": 0, "wlan_n": 0}


# ---------- Exporte prüfen (F08) ----------

class Exporte:
    """Erstellt jeden Export und liest ihn wieder ein. Jede Prüfung gibt einen Text zurück, None ohne Daten."""

    def __init__(self, ab_):
        self.ab, self.m = ab_, ab_.m

    def alle(self):
        return [("Karte PNG", self.png), ("Karte SVG", self.svg), ("Karte PDF, Grundriss", self.pdf), ("Karte DXF (CAD)", self.dxf),
                ("Karte CSV (Tabelle)", self.csv), ("Karte PLY (3D)", self.ply), ("Foto", self.foto), ("Video", self.video),
                ("Fahrprotokoll", self.protokoll), ("Bericht eines Einsatzes", self.bericht)]

    def karte(self, art):
        punkte, standorte, _ = self.ab.karte()
        if not punkte:
            return None, 0
        inhalt = self.m["KARTE_FORMATE"][art][1](punkte, standorte)
        return (inhalt.encode("utf-8") if isinstance(inhalt, str) else inhalt), len(punkte)

    def png(self):
        inhalt, n = self.karte("png")
        if inhalt:
            from PIL import Image
            with Image.open(io.BytesIO(inhalt)) as b:
                b.load()
                return f"{b.width} x {b.height} Pixel"

    def svg(self):
        inhalt, n = self.karte("svg")
        if inhalt:
            import xml.etree.ElementTree as et
            kreise = len(et.fromstring(inhalt).findall("{http://www.w3.org/2000/svg}circle"))
            muss(kreise >= n, f"nur {kreise} von {n} Punkten")
            return f"{n} Punkte"

    def pdf(self):
        inhalt, n = self.karte("pdf")
        if inhalt:
            stelle = int(re.search(rb"startxref\s+(\d+)\s+%%EOF\s*$", inhalt)[1])
            muss(inhalt.startswith(b"%PDF-") and inhalt[stelle:stelle + 4] == b"xref", "Aufbau der Datei stimmt nicht")
            return raumplan.masse_text(self.ab.grundriss()) or f"{n} Punkte"

    def dxf(self):
        inhalt, n = self.karte("dxf")
        if inhalt:
            z = inhalt.decode("utf-8").split("\n")
            paare = list(zip(z[0::2], z[1::2]))
            muss(paare[-1] == ("0", "EOF"), "Ende der Datei fehlt")
            punkte = paare.count(("0", "POINT"))
            muss(punkte == n, f"nur {punkte} von {n} Punkten")
            return f"{n} Punkte, {paare.count(('8', 'WAENDE'))} Wände"

    def csv(self):
        inhalt, n = self.karte("csv")
        if inhalt:
            zeilen = [z.split(";") for z in inhalt.decode("utf-8").splitlines() if z[:1].isdigit() or z[:1] == "-"]
            muss(len(zeilen) == n and all(len(z) == 3 and math.isfinite(float(z[0]) + float(z[1])) for z in zeilen), "Zeilen fehlen")
            return f"{n} Zeilen"

    def ply(self):
        inhalt, n = self.karte("ply")
        if inhalt:
            kopf, koerper = inhalt.decode("utf-8").split("end_header\n")
            muss(f"element vertex {n}\n" in kopf and len(koerper.splitlines()) == n, "Punkte fehlen")
            return f"{n} Punkte"

    def foto(self):
        d = self.neueste("foto_*.jpg")
        if d:
            from PIL import Image
            with Image.open(d) as b:
                b.load()
                return f"{d.name}, {b.width} x {b.height}"

    def video(self):
        d = self.neueste("video_*.avi")
        if not d:
            return None
        bilder, sekunden = avi_pruefen(d)
        mp4 = d.with_suffix(".mp4")
        return f"{d.name}, {bilder} Bilder, {zahl(sekunden)} s" + (", auch als MP4" if mp4.is_file() and mp4.stat().st_size else "")

    def protokoll(self):
        d = self.neueste("fahrprotokoll*.csv")
        if d:
            zeilen = d.read_text(encoding="utf-8-sig").splitlines()
            muss(zeilen and zeilen[0].startswith("Zeit;Ereignis"), "Kopfzeile fehlt")
            return f"{len(zeilen) - 1} Einträge"

    def bericht(self):
        liste = self.m["einsaetze"].liste()
        if liste:
            ordner = self.m["einsaetze"]._ordner_von(liste[0]["id"])
            text = self.m["einsatz_bericht"](ordner)
            muss("</html>" in text, "Bericht ist unvollständig")
            return f"«{liste[0]['name']}»"

    def neueste(self, muster):
        """Neueste Datei aus dem Datenordner und allen Einsätzen."""
        ordner = [self.m["DATENORDNER"]] + [d for d in self.m["EINSATZ_ORDNER"].glob("*") if d.is_dir()]
        dateien = [d for o in ordner for d in o.glob(muster) if d.is_file() and d.stat().st_size]
        return max(dateien, key=lambda d: d.stat().st_mtime, default=None)

    def paket(self, ziel):
        """Schreibt das Testpaket: von jeder Art eine Datei, dazu INHALT.txt mit Prüfsummen."""
        womit = {".png": "Bildanzeige", ".jpg": "Bildanzeige", ".svg": "Browser", ".pdf": "PDF-Anzeige", ".dxf": "CAD, z. B. LibreCAD",
                 ".csv": "Excel oder LibreOffice", ".ply": "3D, z. B. MeshLab", ".avi": "VLC", ".mp4": "jeder Videoplayer", ".html": "Browser"}
        inhalt = []
        with zipfile.ZipFile(ziel, "w", zipfile.ZIP_STORED) as z:
            def dazu(name, daten):
                z.writestr(name, daten)
                inhalt.append((name, len(daten), hashlib.sha256(daten).hexdigest()))
            for art in self.m["KARTE_FORMATE"]:
                try:
                    daten, n = self.karte(art)
                except ImportError:
                    continue
                if daten:
                    dazu("karte." + art, daten)
            for muster in ("foto_*.jpg", "video_*.avi", "video_*.mp4", "fahrprotokoll*.csv"):
                d = self.neueste(muster)
                if d and d.stat().st_size <= PAKET_VIDEO_MAX:
                    dazu(d.name, d.read_bytes())
            liste = self.m["einsaetze"].liste()
            if liste:
                dazu("bericht.html", self.m["einsatz_bericht"](self.m["einsaetze"]._ordner_von(liste[0]["id"])).encode("utf-8"))
            zeilen = ["Testpaket für F08 (Auswertung), erstellt am " + zeit_text(jetzt_text()), "",
                      "Jede Datei am Computer öffnen und in der App unter System > Abnahme > F08 abhaken.", ""]
            zeilen += [f"{n:<42}{g / 1024:>10.1f} kB   {womit.get(os.path.splitext(n)[1], '')}" for n, g, _ in inhalt]
            zeilen += ["", "SHA-256 Prüfsummen"] + [f"{h}  {n}" for n, _, h in inhalt]
            z.writestr("INHALT.txt", "\r\n".join(zeilen) + "\r\n")


def muss(bedingung, text):
    if not bedingung:
        raise ValueError(text)


def avi_pruefen(pfad):
    """Liest eine AVI Datei zurück: (Anzahl Bilder, Sekunden). Prüft Index, erstes und letztes Bild."""
    with open(pfad, "rb") as f:
        kopf = f.read(224)
        muss(kopf[:4] == b"RIFF" and kopf[8:12] == b"AVI ", "keine AVI Datei")
        muss(struct.unpack("<I", kopf[4:8])[0] == os.path.getsize(pfad) - 8, "Datei ist nicht abgeschlossen")
        us_pro_bild, bilder = struct.unpack("<I", kopf[32:36])[0], struct.unpack("<I", kopf[48:52])[0]
        movi = kopf.index(b"movi")
        f.seek(movi - 4)
        ende = movi + struct.unpack("<I", f.read(4))[0]
        f.seek(ende)
        muss(f.read(4) == b"idx1", "Index fehlt")
        index = f.read(struct.unpack("<I", f.read(4))[0])
        muss(len(index) == bilder * 16 and bilder > 0, "Bilder fehlen im Index")
        for k in (0, bilder - 1):
            _, _, stelle, laenge = struct.unpack("<4sIII", index[k * 16:k * 16 + 16])
            f.seek(movi + stelle + 8)
            bild = f.read(laenge)
            muss(bild[:2] == b"\xff\xd8" and bild.rstrip(b"\0")[-2:] == b"\xff\xd9", f"Bild {k + 1} ist beschädigt")
    return bilder, bilder * us_pro_bild / 1e6


# ---------- Verwaltung ----------

class Abnahme:
    """Hält das Protokoll und den laufenden Test. takt() läuft im Regeltakt mit gesperrtem st.lock."""

    def __init__(self, st, m, ordner):
        self.st, self.m, self.ordner = st, m, ordner
        self.datei, self.fotos = ordner / "protokoll.json", ordner / "fotos"
        self.fehler = None
        self.version = 0
        self.geraete = {}                       # Gerätekennung: handy, tablet oder computer
        self.beschaeftigt = None                # Text einer laufenden Messung
        self.hinweis = None
        self._grundriss = (None, None)          # (Kennung der Karte, Ergebnis)
        self._hochladen = {}
        self._ereignisse = deque(maxlen=100)
        self._war = {"signal": False, "lidar": False, "fehler": None, "haenger": 0, "fahrt_s": 0.0, "steht": 0.0, "wlan": 0.0}
        self._gespeichert = threading.Event()
        self._letzte_anzeige = 0.0
        self.daten = self._laden()
        self.tests = {t.nr: t(self) for t in TESTS}
        st.protokoll.beobachter.append(self._ereignisse.append)
        threading.Thread(target=self._speicher_schleife, daemon=True).start()

    # ---------- Datei ----------

    def _laden(self):
        leer = {"kopf": {"pruefer": "", "ort": ""}, "tests": {}, "qs": [], "aktiv": None}
        try:
            roh = json.loads(self.datei.read_text(encoding="utf-8"))
            if not isinstance(roh.get("tests"), dict):
                raise ValueError("Tests fehlen")
            return {**leer, **roh}
        except FileNotFoundError:
            return leer
        except (OSError, ValueError, AttributeError) as e:
            self.fehler = "Testprotokoll war beschädigt und beginnt neu, die alte Datei liegt daneben."
            print("Testprotokoll:", e)
            try:
                os.replace(self.datei, self.datei.with_name("protokoll_defekt_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".json"))
            except OSError:
                pass
            return leer

    def geaendert(self, anzeigen=True):
        """Aufruf mit gesperrtem st.lock. Geschrieben wird gleich danach in einem eigenen Faden."""
        if anzeigen:
            self.version += 1
        self._gespeichert.set()

    def _speicher_schleife(self):
        while True:
            self._gespeichert.wait()
            self._gespeichert.clear()
            self.speichern()
            time.sleep(1.0)

    def speichern(self):
        with self.st.lock:
            daten = json.loads(json.dumps(self.daten))
        try:
            json_ablegen(self.datei, daten)
            self.fehler = None
        except OSError as e:
            self.fehler = "Testprotokoll nicht gespeichert: " + str(e)

    def eintrag(self, nr):
        return self.daten["tests"].setdefault(nr, {"ergebnis": None, "verlauf": [], "arbeit": None})

    def arbeit(self, nr):
        e = self.eintrag(nr)
        if not e["arbeit"]:
            e["arbeit"] = {"beginn": jetzt_text(), "haken": {}, "felder": {}, "fotos": [], "zaehler": zaehler_neu()}
        return e["arbeit"]

    @property
    def aktiv(self):
        return self.daten["aktiv"] if self.daten["aktiv"] in self.tests else None

    # ---------- Regelschleife ----------

    def takt(self, dt, jetzt):
        """Ein Fehler hier darf nie das Fahren stören, darum fängt der Aufrufer nichts ab, sondern wir selbst."""
        try:
            self._takt(dt, jetzt)
        except Exception as e:
            self.daten["aktiv"] = None
            self.hinweis = f"Test unterbrochen, Programmfehler: {e}"
            print("Abnahme:", repr(e))

    def _takt(self, dt, jetzt):
        nr = self.aktiv
        if nr is None:
            self._ereignisse.clear()
            return
        t = self.tests[nr]
        self._zaehlen(t.z, dt, jetzt)
        while self._ereignisse:
            t.ereignis(self._ereignisse.popleft())
        t.takt(jetzt, dt)
        if jetzt - self._letzte_anzeige >= 1.0:       # laufende Werte einmal pro Sekunde
            self._letzte_anzeige = jetzt
            self.version += 1
            if int(jetzt) % 3 == 0:
                self.geaendert(False)

    def _zaehlen(self, z, dt, jetzt):
        st, w = self.st, self._war
        z["dauer_s"] += dt
        if st.links.signal or st.rechts.signal:
            z["fahrt_s"] += dt
            z["strecke_m"] += abs(st.fahrspur.v_ist) * dt / 1000
            vorher, w["fahrt_s"], w["steht"] = w["fahrt_s"], w["fahrt_s"] + dt, jetzt
            if vorher < 3.0 <= w["fahrt_s"]:
                z["fahrten"] += 1
        elif w["fahrt_s"] and jetzt - w["steht"] >= 5.0:
            w["fahrt_s"] = 0.0
        if st.signalverlust and not w["signal"]:
            z["signalverluste"] += 1
        w["signal"] = st.signalverlust
        frisch = st.lidar.daten_frisch
        z["lidar_ausfaelle"] += w["lidar"] and not frisch
        w["lidar"] = frisch
        if st.fehler and st.fehler != w["fehler"]:
            z["fehler"] += 1
        w["fehler"] = st.fehler
        haenger = st.betrieb.lauf["haenger"]
        z["haenger"] += max(0, haenger - w["haenger"])
        w["haenger"] = haenger
        if st.freigegeben and st.aktiver_client and not st.signalverlust and not st.rueckkehr:
            z["luecke_ms"] = max(z["luecke_ms"], round((jetzt - st.letzter_kontakt.get(st.aktiver_client, jetzt)) * 1000))
        if st.wlan_dbm is not None and jetzt - w["wlan"] >= 1.0:
            w["wlan"] = jetzt
            z["wlan_min"] = st.wlan_dbm if z["wlan_min"] is None else min(z["wlan_min"], st.wlan_dbm)
            z["wlan_summe"] += st.wlan_dbm
            z["wlan_n"] += 1

    def _zaehler_anfang(self):
        """Was schon vor dem Test war, zählt nicht."""
        st = self.st
        self._war.update(signal=st.signalverlust, lidar=st.lidar.daten_frisch, fehler=st.fehler, haenger=st.betrieb.lauf["haenger"], fahrt_s=0.0)
        self._ereignisse.clear()

    # ---------- gemeinsame Messungen ----------

    def karte(self):
        """(Punkte, Standorte, Kennung) der Gesamtkarte, sonst der letzten gemittelten Karte."""
        return self.st.karte_daten()

    def grundriss(self):
        punkte, standorte, kennung = self.karte()
        if not punkte:
            return None
        if self._grundriss[0] != kennung:
            self._grundriss = (kennung, raumplan.grundriss(punkte, standorte))
        return self._grundriss[1]

    def startcheck(self):
        punkte = self.st.startcheck()
        schlecht = [p for p in punkte if p["stufe"] == "fehler" or (p["name"] in ("LiDAR", "Kamera", "Kameraservos") and p["stufe"] != "ok")]
        return {"gut": not schlecht, "zeit": jetzt_text(),
                "text": "Startcheck ohne Fehler" if not schlecht else "Startcheck: " + ", ".join(f"{p['name']} {p['wert']}" for p in schlecht)}

    def im_hintergrund(self, text, arbeit):
        """Eine Messung nach der anderen, damit die App nicht auf die Antwort wartet."""
        with self.st.lock:
            if self.beschaeftigt:
                raise ValueError("Es läuft schon eine Messung")
            self.beschaeftigt, self.hinweis = text, None
            self.geaendert()

        def lauf():
            try:
                arbeit()
            except ValueError as e:
                self.hinweis = str(e)
            except Exception as e:
                self.hinweis = "Messung nicht möglich: " + str(e)
                print("Abnahme:", repr(e))
            with self.st.lock:
                self.beschaeftigt = None
                self.geaendert()
        threading.Thread(target=lauf, daemon=True).start()

    # ---------- Fotos ----------

    def _foto_ablegen(self, nr, jpeg):
        muss(jpeg[:2] == b"\xff\xd8", "Nur JPEG Bilder")
        muss(len(jpeg) <= FOTO_MAX_BYTES, "Das Bild ist zu gross")
        muss(len(self.arbeit(nr)["fotos"]) < FOTOS_MAX, f"Höchstens {FOTOS_MAX} Fotos pro Test")
        self.fotos.mkdir(parents=True, exist_ok=True)
        name = f"{nr}_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')[:-3]}.jpg"
        (self.fotos / name).write_bytes(jpeg)
        with self.st.lock:
            self.arbeit(nr)["fotos"].append(name)
            e = self.eintrag(nr)["ergebnis"]
            if e:                               # Foto nachgereicht
                e["fotos"] = list(self.arbeit(nr)["fotos"])
            self.geaendert()
        return name

    def fahrzeugfoto(self, nr, client):
        """Foto mit der Kamera des Fahrzeugs, gibt das Bild ohne Einblendung zurück."""
        name = self.st.foto(client)
        if not name:
            raise ValueError("Die Kamera liefert kein Bild")
        ordner = self.m["ablage_ordner"]()
        self._foto_ablegen(nr, (ordner / name).read_bytes())
        original = ordner / name.replace(".jpg", "_original.jpg")
        return (original if original.is_file() else ordner / name).read_bytes()

    def _foto_teil(self, nr, daten, client):
        """Foto vom Handy in Stücken, weil eine Anfrage höchstens 64 kB gross sein darf."""
        i, von = int(daten.get("teil", 0)), int(daten.get("von", 1))
        muss(0 <= i < von <= 100, "Ungültiges Bild")
        teile = self._hochladen.setdefault(client, {}) if i else self._hochladen.update({client: {}}) or self._hochladen[client]
        teile[i] = base64.b64decode(str(daten.get("inhalt", "")), validate=True)
        muss(sum(map(len, teile.values())) <= FOTO_MAX_BYTES, "Das Bild ist zu gross")
        if len(teile) == von:
            self._hochladen.pop(client, None)
            self._foto_ablegen(nr, b"".join(teile[k] for k in range(von)))

    def _foto_loeschen(self, nr, name):
        a = self.arbeit(nr)
        muss(name in a["fotos"], "Dieses Foto gibt es nicht")
        a["fotos"].remove(name)
        e = self.eintrag(nr)["ergebnis"]
        if e and name in e.get("fotos", []):
            e["fotos"].remove(name)
        if not any(name in (v.get("fotos") or []) for v in self.eintrag(nr)["verlauf"]):
            (self.fotos / name).unlink(missing_ok=True)

    # ---------- Befehle aus der App ----------

    def aktion(self, daten, client):
        was, nr = daten.get("aktion"), daten.get("test")
        if was == "geraet":
            if daten.get("art") in ("handy", "tablet", "computer"):
                self.geraete[client] = daten["art"]
            return
        if was == "kopf":
            with self.st.lock:
                for f in ("pruefer", "ort"):
                    if f in daten:
                        self.daten["kopf"][f] = " ".join(str(daten[f]).split())[:120]
                self.geaendert()
            return
        if was == "stopp":
            with self.st.lock:
                self.daten["aktiv"] = None
                self.geaendert()
            return
        if was == "bestaetigen":
            return self._bestaetigen(daten)
        if nr not in self.tests:
            raise ValueError("Unbekannter Test")
        t = self.tests[nr]
        if was in ("start", "neu"):
            return self._starten(t, was == "neu", daten, client)
        if was == "abschliessen":
            return self._abschliessen(t, daten, client)
        if was == "foto":
            return self.fahrzeugfoto(nr, client) and None
        if was == "foto_teil":
            return self._foto_teil(nr, daten, client)
        self.arbeit(nr)
        if was == "tun":
            name = str(daten.get("name", ""))
            if self.st._anderes_geraet(client):
                raise ValueError("Ein anderes Gerät steuert das Fahrzeug")
            if not any(a["id"] == name and not a["gesperrt"] for a in t.aktionen()):
                raise ValueError("Das geht im Moment nicht")
            t.aktion(name, daten, client)
        with self.st.lock:
            if was == "haken":
                muss(daten.get("name") in t.haken, "Unbekannter Punkt")
                t.d["haken"][daten["name"]] = bool(daten.get("an"))
            elif was == "feld":
                self._feld(t, daten)
            elif was == "foto_weg":
                self._foto_loeschen(nr, str(daten.get("name")))
            elif was != "tun":
                raise ValueError("Unbekannte Aktion")
            self.geaendert()

    @staticmethod
    def _feld(t, daten):
        name, roh = daten.get("name"), daten.get("wert")
        muss(name in t.felder, "Unbekanntes Feld")
        titel, einheit, *grenzen = t.felder[name]
        if roh is None or str(roh).strip() == "":
            t.d["felder"].pop(name, None)
        elif not einheit:
            t.d["felder"][name] = " ".join(str(roh).split())[:120]
        else:
            try:
                zahl_ = float(str(roh).replace(",", ".").replace("'", ""))
            except ValueError:
                raise ValueError(f"{titel}: Zahl erwartet")
            muss(math.isfinite(zahl_) and grenzen[0] <= zahl_ <= grenzen[1], f"{titel}: erlaubt sind {grenzen[0]:g} bis {grenzen[1]:g} {einheit}")
            t.d["felder"][name] = zahl_

    def _starten(self, t, neu, daten, client):
        if daten.get("art") in ("handy", "tablet", "computer"):
            self.geraete[client] = daten["art"]
        with self.st.lock:
            e = self.eintrag(t.nr)
            if neu or not e["arbeit"]:
                e["arbeit"] = None
                self.arbeit(t.nr)
                t.neu()
            self._zaehler_anfang()
            self.daten["aktiv"] = t.nr
            self.hinweis = None
            self.st.protokoll.schreiben(f"Abnahme {t.nr} {t.titel} gestartet", self.st, client)
            self.geaendert()

    def _abschliessen(self, t, daten, client):
        erfuellt = daten.get("erfuellt")
        muss(isinstance(erfuellt, bool), "Erfüllt oder nicht erfüllt wählen")
        bemerkung = " ".join(str(daten.get("bemerkung", "")).split())[:600]
        muss(erfuellt or bemerkung, "Bitte kurz begründen. Das Pflichtenheft verlangt es, und der Text kommt ins Projektjournal.")
        with self.st.lock:
            e = self.eintrag(t.nr)
            messwert = " ".join(str(daten.get("messwert") if daten.get("messwert") is not None else t.messwert()).split())[:300]
            if e["ergebnis"]:
                e["verlauf"].append(e["ergebnis"])
            e["ergebnis"] = {"erfuellt": erfuellt, "messwert": messwert, "bemerkung": bemerkung, "zeit": jetzt_text(),
                             "version": self.m["VERSION"], "simulation": self.st.sim, "fotos": list(t.d["fotos"]),
                             "schritte": [{k: s[k] for k in ("text", "stand", "wert")} for s in t.schritte()],
                             "werte": [{k: w[k] for k in ("name", "wert")} for w in t.werte()], "tabelle": t.tabelle()}
            if self.aktiv == t.nr:
                self.daten["aktiv"] = None
            if t.primaer and self.daten["qs"]:           # bestätigt wurde ein anderer Stand
                self.daten["qs"] = []
                self.hinweis = "Ein Primärziel wurde neu geprüft. Die Bestätigung der vier Personen beginnt von vorne."
            self.st.protokoll.schreiben(f"Abnahme {t.nr} {'erfüllt' if erfuellt else 'nicht erfüllt'}: {messwert or 'ohne Messwert'}", self.st, client)
            self.geaendert()

    def _bestaetigen(self, daten):
        kuerzel = " ".join(str(daten.get("kuerzel", "")).split())[:20]
        with self.st.lock:
            if daten.get("weg") is True:
                self.daten["qs"] = [q for q in self.daten["qs"] if q["kuerzel"] != kuerzel]
            else:
                muss(self.primaer_erfuellt(), "Zuerst müssen alle Tests der Primärziele erfüllt sein")
                muss(kuerzel, "Bitte das Kürzel eingeben")
                muss(all(q["kuerzel"].lower() != kuerzel.lower() for q in self.daten["qs"]), "Dieses Kürzel hat schon bestätigt")
                muss(len(self.daten["qs"]) < QS_PERSONEN, "Alle vier haben schon bestätigt")
                self.daten["qs"].append({"kuerzel": kuerzel, "zeit": jetzt_text()})
            self.geaendert()

    # ---------- Anzeige ----------

    def ergebnis(self, nr):
        return (self.daten["tests"].get(nr) or {}).get("ergebnis")

    def primaer_erfuellt(self):
        return all((self.ergebnis(t.nr) or {}).get("erfuellt") for t in self.tests.values() if t.primaer)

    def uebersicht(self):
        with self.st.lock:
            zeilen = []
            for t in self.tests.values():
                e = self.ergebnis(t.nr)
                begonnen = bool((self.daten["tests"].get(t.nr) or {}).get("arbeit"))
                zeilen.append({"id": t.nr, "titel": t.titel, "primaer": t.primaer, "methode": t.methode,
                               "stand": "erfuellt" if e and e["erfuellt"] else "nicht" if e else "begonnen" if begonnen else "offen",
                               "messwert": self._messwert(e), "zeit": zeit_text(e["zeit"]) if e else ""})
            return {"tests": zeilen, "aktiv": self.aktiv, "kopf": self.daten["kopf"], "version": self.version, "fehler": self.fehler,
                    "qs": [dict(q, zeit=zeit_text(q["zeit"])) for q in self.daten["qs"]], "qs_von": QS_PERSONEN,
                    "qs_bereit": self.primaer_erfuellt(), "fertig": self.primaer_erfuellt() and len(self.daten["qs"]) == QS_PERSONEN}

    def ansicht(self, nr):
        t = self.tests.get(nr)
        if t is None:
            raise ValueError("Unbekannter Test")
        self.grundriss()                              # rechnet ausserhalb der Sperre
        with self.st.lock:
            e = self.eintrag(nr)
            erfuellt, grund = t.vorschlag()
            felder = [{"id": f, "titel": x[0], "einheit": x[1], "wert": t.feld(f), "beispiel": x[2] if not x[1] else ""} for f, x in t.felder.items()]
            return {"id": nr, "titel": t.titel, "primaer": t.primaer, "methode": t.methode, "vorgehen": t.vorgehen, "hinweise": list(t.hinweise),
                    "fahrt": t.fahrt, "aktiv": self.aktiv == nr, "schritte": t.schritte(), "felder": felder, "werte": t.werte(), "tabelle": t.tabelle(),
                    "bild": t.bild(), "aktionen": t.aktionen(), "vorschlag": {"erfuellt": erfuellt, "text": grund}, "messwert": t.messwert(),
                    "fotos": list(t.d["fotos"]), "ergebnis": e["ergebnis"] and dict(e["ergebnis"], zeit=zeit_text(e["ergebnis"]["zeit"])),
                    "verlauf": [{"erfuellt": v["erfuellt"], "messwert": v["messwert"], "zeit": zeit_text(v["zeit"])} for v in e["verlauf"]],
                    "beschaeftigt": self.beschaeftigt, "hinweis": self.hinweis, "version": self.version}

    def stand(self):
        """Für die Testleiste und damit die App weiss, wann sie neu laden muss. Aufruf mit gesperrtem st.lock."""
        nr = self.aktiv
        if nr is None:
            return {"version": self.version, "test": None}
        t = self.tests[nr]
        s = t.schritte()
        offen = next((x for x in s if x["stand"] != "ok"), None)
        return {"version": self.version, "test": nr, "titel": t.titel, "fahrt": t.fahrt, "fertig": sum(x["stand"] == "ok" for x in s), "von": len(s),
                "naechstes": offen["text"] if offen else None, "wert": offen["wert"] if offen else "", "haken": offen["id"] if offen and offen["haken"] else None,
                "beschaeftigt": self.beschaeftigt, "trennen": any(a["id"] == "trennen" for a in t.aktionen())}

    # ---------- Export ----------

    def abzug(self):
        with self.st.lock:
            return json.loads(json.dumps(self.daten))

    def _kopfzeilen(self, d):
        tage = sorted({e["ergebnis"]["zeit"][:10] for e in d["tests"].values() if e.get("ergebnis")})
        tage = [datetime.fromisoformat(t).strftime("%d.%m.%Y") for t in tage]
        return [("Testtag", tage[0] if len(tage) == 1 else f"{tage[0]} bis {tage[-1]}" if tage else ""),
                ("Durchgeführt von", d["kopf"].get("pruefer", "")), ("Ort", d["kopf"].get("ort", ""))]

    def _zeilen(self, d, primaer):
        """[(Test, Ergebnis oder None)]"""
        return [(t, (d["tests"].get(t.nr) or {}).get("ergebnis")) for t in self.tests.values() if t.primaer == primaer]

    @staticmethod
    def _ja(e):
        return "" if not e else "ja" if e["erfuellt"] else "nein"

    @staticmethod
    def _messwert(e):
        """Ein Ergebnis aus der Simulation ist überall als solches zu erkennen."""
        return "" if not e else (e["messwert"] + " (Simulation)").strip() if e.get("simulation") else e["messwert"]

    def _fazit(self, d):
        primaer = self._zeilen(d, True)
        if any(e and e.get("simulation") for _, e in primaer):
            return "Achtung: Mindestens ein Ergebnis stammt aus der Simulation und nicht vom Fahrzeug. Dieses Protokoll gilt nicht als Abnahme."
        ja = sum(bool(e and e["erfuellt"]) for _, e in primaer)
        if ja < len(primaer):
            return f"{ja} von {len(primaer)} Tests der Primärziele sind erfüllt. Das Fahrzeug gilt erst als fertig, wenn alle bestanden sind."
        if len(d["qs"]) < QS_PERSONEN:
            return f"Alle Tests der Primärziele sind erfüllt. Bestätigt haben {len(d['qs'])} von {QS_PERSONEN} Personen."
        return "Alle Tests der Primärziele sind erfüllt, und die Gruppe hat das Ergebnis einstimmig bestätigt. Das Fahrzeug gilt als fertig."

    def tex_tabellen(self, d=None):
        """Nur die beiden Tabellen, gleich aufgebaut wie in der Produktdokumentation (\\input{testprotokoll_tabellen})."""
        d, tex = d or self.abzug(), self.m["tex"]
        z = ["% Testprotokoll aus der App, erzeugt am " + zeit_text(jetzt_text()),
             r"\providecommand{\testkopf}{\textbf{Nr.} & \textbf{Prüf\-methode} & \textbf{Vorgehen und erwartetes Ergebnis} & \textbf{Messwert} & \textbf{Erfüllt} \\}"]
        for primaer, titel, marke in ((True, "Testprotokoll Primärziele", "tab:primaer"), (False, "Testprotokoll Sekundärziele", "tab:sekundaer")):
            z += [rf"\subsection{{Tests der {'Primärziele' if primaer else 'Sekundärziele'}}}", "",
                  r"\begin{longtable}{@{}C{0.9cm}L{2.4cm}L{5.9cm}L{2.8cm}C{1.3cm}@{}}", rf"  \caption{{{titel}}}\label{{{marke}}}\\",
                  r"  \toprule \testkopf \midrule", r"  \endfirsthead", r"  \multicolumn{5}{@{}l}{\textit{Fortsetzung von Tabelle \thetable}}\\",
                  r"  \toprule \testkopf \midrule", r"  \endhead", r"  \bottomrule", r"  \endlastfoot"]
            funktional = True
            for t, e in self._zeilen(d, primaer):
                if funktional and t.nr.startswith("NF"):
                    z.append(r"  \addlinespace[2pt]")
                    funktional = False
                vorgehen = re.sub(r"(\d) (m|kg|min)\b", r"\1\\,\2", tex(t.vorgehen))
                methode = tex(t.methode).replace("Dokumentprüfung", r"Dokument\-prüfung")
                z.append(f"  {t.nr} & {methode} & {vorgehen} & {tex(self._messwert(e))} & {self._ja(e)} \\\\")
            z += [r"\end{longtable}", ""]
        return "\n".join(z)

    def tex_dokument(self, d=None):
        d, tex = d or self.abzug(), self.m["tex"]
        kopf = self._kopfzeilen(d)
        z = [r"% Testprotokoll des Erkundungsfahrzeugs. Mit pdfLaTeX zweimal übersetzen.", r"\documentclass[11pt,a4paper]{article}", r"\input{preambel}",
             r"\fancyhead[L]{\footnotesize\textsc{Testprotokoll\ \ |\ \ Erkundungsfahrzeug}}", r"\fancyhead[R]{\footnotesize\textsc{Gruppe 1}}",
             r"\setlength{\headheight}{14pt}", r"\begin{document}", r"\noindent\hfill" + logo.tex(11), r"\vspace{-\baselineskip}", r"\section{Testprotokoll}",
             "Das Protokoll folgt dem Testplan aus Kapitel 3.3 des Pflichtenhefts.", "", r"\noindent", r"\begin{tabular}{@{}L{4.2cm}L{10.5cm}@{}}", r"  \toprule"]
        z += [rf"  \textbf{{{tex(k)}}} & {tex(w)} \\" for k, w in kopf] + [r"  \bottomrule", r"\end{tabular}", "", r"\medskip", tex(self._fazit(d)), "",
                                                                                       r"\input{testprotokoll_tabellen}"]
        abweichungen = [(t, e) for p in (True, False) for t, e in self._zeilen(d, p) if e and (e["bemerkung"] or not e["erfuellt"])]
        if abweichungen:
            z += [r"\subsection{Abweichungen und Bemerkungen}", r"\begin{itemize}"]
            z += [rf"  \item \textbf{{{t.nr} {tex(t.titel)}, {'erfüllt' if e['erfuellt'] else 'nicht erfüllt'}:}} {tex(e['bemerkung'])}" for t, e in abweichungen]
            z += [r"\end{itemize}"]
        if d["qs"]:
            z += [r"\subsection{Bestätigung durch die Gruppe}",
                  ", ".join(f"{tex(q['kuerzel'])} am {tex(zeit_text(q['zeit']))}" for q in d["qs"]) + "."]
        bilder = [(t, f) for p in (True, False) for t, e in self._zeilen(d, p) if e for f in e.get("fotos", []) if (self.fotos / f).is_file()]
        if bilder:
            z.append(r"\subsection{Fotos}")
            for i in range(0, len(bilder), 2):
                z.append(r"\begin{figure}[H]\centering")
                for t, f in bilder[i:i + 2]:
                    z += [r"\begin{minipage}[t]{0.48\textwidth}\centering", rf"\includegraphics[width=\linewidth,height=6cm,keepaspectratio]{{fotos/{f}}}",
                          rf"\caption{{{t.nr} {tex(t.titel)}}}", r"\end{minipage}\hfill"]
                z.append(r"\end{figure}")
        return "\n".join(z + [r"\end{document}", ""])

    def csv(self, d=None):
        d = d or self.abzug()
        def feld(x):
            x = str(x)
            return '"' + x.replace('"', '""') + '"' if any(k in x for k in ';"\n') else x
        z = [["Nr", "Titel", "Ziel", "Pruefmethode", "Vorgehen und erwartetes Ergebnis", "Messwert", "Erfuellt", "Bemerkung", "Zeit"]]
        for p in (True, False):
            for t, e in self._zeilen(d, p):
                z.append([t.nr, t.titel, "Primär" if p else "Sekundär", t.methode, t.vorgehen, self._messwert(e), self._ja(e),
                          e["bemerkung"] if e else "", zeit_text(e["zeit"]) if e else ""])
        return "\ufeff" + "\r\n".join(";".join(feld(x) for x in zeile) for zeile in z) + "\r\n"

    def html(self, d=None, fotos="foto/"):
        d, h = d or self.abzug(), html.escape
        t = ["<!doctype html><html lang='de'><meta charset='utf-8'><meta name='viewport' content='width=device-width'><title>Testprotokoll</title><style>",
             "body{font:15px/1.45 system-ui,sans-serif;color:#111;max-width:1000px;margin:0 auto;padding:24px}h1{margin:0 0 4px}h2{margin:32px 0 8px}",
             "table{border-collapse:collapse;width:100%}th,td{text-align:left;vertical-align:top;padding:8px 10px;border-bottom:1px solid #ccc}",
             "thead th{border-bottom:2px solid #111}.ja{color:#0a7a32;font-weight:700}.nein{color:#b3261e;font-weight:700}.klein{color:#555;font-size:13px}",
             "ul{margin:6px 0 0;padding-left:18px}.fotos{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}.fotos img{height:150px;border-radius:4px}",
             "@media print{body{padding:0;max-width:none;font-size:11px}tr{break-inside:avoid}@page{size:A4 landscape;margin:12mm}}",
             "@media(max-width:700px){thead{display:none}tr,td{display:block;border:0;padding:2px 0}tr{border-bottom:1px solid #ccc;padding:12px 0}}</style>",
             logo.svg("56px", "float:right;margin-left:16px"),
             "<h1>Testprotokoll Erkundungsfahrzeug</h1><p class='klein'>IDPA Gruppe 1, Testplan aus Kapitel 3.3 des Pflichtenhefts</p><p>"]
        t += [f"<b>{h(k)}:</b> {h(w) or '–'}<br>" for k, w in self._kopfzeilen(d)] + [f"</p><p><b>{h(self._fazit(d))}</b></p>"]
        for p in (True, False):
            t.append(f"<h2>Tests der {'Primärziele' if p else 'Sekundärziele'}</h2><table><thead><tr><th>Nr.<th>Prüfmethode<th>Vorgehen und erwartetes "
                     "Ergebnis<th>Messwert<th>Erfüllt</tr></thead><tbody>")
            for x, e in self._zeilen(d, p):
                mehr = ""
                if e:
                    punkte = "".join(f"<li>{'✓' if s['stand'] == 'ok' else '–'} {h(s['text'])}" + (f": {h(s['wert'])}" if s["wert"] else "") for s in e["schritte"])
                    mehr = f"<ul class='klein'>{punkte}</ul>"
                    if e.get("tabelle") and e["tabelle"]["zeilen"]:
                        mehr += "<table class='klein'><tr>" + "".join(f"<th>{h(k)}" for k in e["tabelle"]["kopf"]) + "".join(
                            "<tr>" + "".join(f"<td>{h(k)}" for k in zeile) for zeile in e["tabelle"]["zeilen"]) + "</table>"
                    if e["bemerkung"]:
                        mehr += f"<p><b>Bemerkung:</b> {h(e['bemerkung'])}</p>"
                    bilder = "".join(f"<img src='{h(fotos + f)}' alt='{x.nr}'>" for f in e.get("fotos", []))
                    mehr += f"<div class='fotos'>{bilder}</div>" if bilder else ""
                t.append(f"<tr><td><b>{x.nr}</b><td>{h(x.methode)}<td>{h(x.vorgehen)}{mehr}<td>{h(self._messwert(e))}"
                         f"<div class='klein'>{h(zeit_text(e['zeit'])) if e else ''}</div><td class='{self._ja(e)}'>{self._ja(e) or '–'}</tr>")
            t.append("</tbody></table>")
        t.append("<h2>Bestätigung durch die Gruppe</h2><p>" + (", ".join(f"{h(q['kuerzel'])} ({h(zeit_text(q['zeit']))})" for q in d["qs"]) or
                                                               "Noch keine Bestätigung.") + "</p>")
        return "".join(t) + "</html>"

    def zip(self):
        d, puffer = self.abzug(), io.BytesIO()
        with zipfile.ZipFile(puffer, "w", zipfile.ZIP_STORED) as z:
            z.writestr("testprotokoll.html", self.html(d, "fotos/"))
            z.writestr("testprotokoll.csv", self.csv(d))
            z.writestr("testprotokoll.json", json.dumps(d, indent=1, ensure_ascii=False))
            z.writestr("testprotokoll.tex", self.tex_dokument(d))
            z.writestr("testprotokoll_tabellen.tex", self.tex_tabellen(d))
            preambel = self.m["STATIC"] / "latex" / "preambel.tex"
            if preambel.is_file():
                z.write(preambel, "preambel.tex")
            if self.fotos.is_dir():
                for f in sorted(self.fotos.glob("*.jpg")):
                    z.write(f, "fotos/" + f.name)
        return puffer.getvalue()

    def abruf(self, name):
        """Datei für den Browser: (Inhalt, Typ, als Anhang). None, wenn es sie nicht gibt."""
        if name == "testprotokoll.html":
            return self.html().encode("utf-8"), "text/html; charset=utf-8", False
        if name == "testprotokoll.csv":
            return self.csv().encode("utf-8"), "text/csv; charset=utf-8", True
        if name == "testprotokoll_tabellen.tex":
            return self.tex_tabellen().encode("utf-8"), "application/x-tex; charset=utf-8", True
        if name == "testprotokoll.zip":
            return self.zip(), "application/zip", True
        if name == "testpaket.zip":
            puffer = io.BytesIO()
            Exporte(self).paket(puffer)
            return puffer.getvalue(), "application/zip", True
        if name.startswith("foto/") and re.fullmatch(r"[A-Za-z0-9_]+\.jpg", name[5:]) and (self.fotos / name[5:]).is_file():
            return (self.fotos / name[5:]).read_bytes(), "image/jpeg", False
        return None
