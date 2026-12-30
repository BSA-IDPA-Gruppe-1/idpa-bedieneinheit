# -*- coding: utf-8 -*-
"""Messbericht als PDF, dazu alle Messwerte als CSV: nach jeder selbständigen Fahrt, über jeden ganzen Einsatz und
nach Fahrten von Hand ohne Einsatz (IDPA Gruppe 1, mit KI-Unterstützung).

Fahrtenschreiber  schreibt während einer Automation und während «Raum selbst erfassen» mit: Weg, Abstand, Akku, WLAN,
                  Schritte, Fotos, LiDAR-Karten und Ereignisse. takt() läuft im Regeltakt und tut darum nur das Nötigste.
Einsatzschreiber  schreibt daneben den ganzen Einsatz mit, auch wenn von Hand gefahren wird.
bericht_pdf()     zeichnet daraus den Bericht. Das macht ein eigener Prozess (python3 bericht.py daten.json), damit das
                  Rechnen die Steuerung nie aufhält und ein Fehler im Bericht das Fahrzeug nicht betrifft.

Die PDF und die CSV liegen dort, wo auch die Fotos liegen: im laufenden Einsatz, sonst unter «Ohne Einsatz».
"""
import base64
import bisect
import csv
import heapq
import io
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zlib
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import einsatzkarte
import glas
import erkundung
import logo
import raumplan
from berichtschrift import SCHRIFTEN
from navigation import in_karte, plus, ursprung_aus

PROBE_S = 0.2                # Abstand der Messwerte beim Fahren
PROBE_STEHT_S = 1.0          # im Stillstand
SCHRITT_MM = 20              # kleinere Bewegungen zählen nicht zur Strecke
BILD_MM = 500                # nach so viel Weg oder Drehung kommt ein LiDAR-Bild in die Karte
BILD_RAD = 0.6
BILDER_MAX = 60
SICHT_MM = 8000
KOERPER_MM = 250             # nähere Punkte können das Fahrzeug selbst sein
NACHLAUF_S = 3.0             # so lange wartet er nach dem Ende auf Fotos, Karten und das Nachmessen
KURZ_S = 3.0                 # kürzere Fahrten ohne Weg, Foto und Karte bekommen keinen Bericht
RECHNEN_MAX_S = 180
EXPORT_WARTEN_S = 40         # so lange wartet der Export auf einen Bericht, danach bricht der Browser ab
LISTE_MAX = 200
ROHDATEN_MAX = 30
# Bericht über einen ganzen Einsatz oder eine Fahrt von Hand
PAUSE_S = 15.0               # so lange ohne Bewegung zählt noch als dieselbe Fahrt von Hand
RUHE_S = 60.0                # ohne Einsatz endet die Fahrt von Hand nach so langem Stillstand
HAND_KURZ_S, HAND_KURZ_MM = 10.0, 300      # kürzeres Rangieren ohne Einsatz bekommt keinen Bericht
CSV_TAKT_S = 5.0             # so oft wandern die Messwerte des laufenden Einsatzes auf die microSD
PROBEN_VOLL, PROBEN_HALB = 9000, 20000     # nach 30 min Fahrt jede Sekunde messen, nach 20000 Werten alle 5 s
EREIGNISSE_MAX, EREIGNISSE_PDF = 3000, 300
FOTOS_PDF = 40

SPALTEN = ("Zeit_s", "X_mm", "Y_mm", "Blickrichtung_Grad", "Strecke_mm", "Gas_links_%", "Gas_rechts_%", "Abstand_vorne_mm",
           "Akku_geschaetzt_%", "WLAN_dBm", "CPU_C", "Schritt", "Abstand_hinten_mm", "Naechstes_Hindernis_mm",
           "Naechstes_Hindernis_Grad", "Leistung_geschaetzt_W", "LiDAR_Hz", "LiDAR_Punkte", "Kamera_schwenken_Grad", "Kamera_neigen_Grad")
T, X, Y, GRAD, WEG, LINKS, RECHTS, VORNE, AKKU, WLAN, CPU, SCHRITT, HINTEN, NAH, NAH_GRAD, LEISTUNG, HZ, PUNKTE, SCHWENKEN, NEIGEN = range(20)
SPALTEN_TEXT = ("Zeit seit Beginn", "Ort quer zur Blickrichtung am Start, nach rechts positiv", "Ort in der Blickrichtung am Start",
                "Blickrichtung, 0 am Start, nach rechts positiv", "gefahrene Strecke, vorwärts und rückwärts gezählt",
                "Stellsignal des linken Motorreglers", "Stellsignal des rechten Motorreglers", "Abstand vorne, Bereich ±15° (Kapitel 2.1)",
                "Akkustand, geschätzt", "Empfang des WLAN", "Temperatur des Raspberry Pi", "Nummer des Schritts (Tabelle 2)",
                "Abstand hinten, Bereich ±15° (Kapitel 2.1)", "nächster Messpunkt rundum, ab LiDAR-Mitte", "Richtung dazu, 0 vorne, im Uhrzeigersinn",
                "Leistung, geschätzt aus den Stellsignalen", "Umdrehungen des LiDAR pro Sekunde", "gültige Messpunkte der letzten Umdrehung",
                "Kamera schwenken", "Kamera neigen")
EIGEN_MM = 100               # nähere Messpunkte gehören zum Fahrzeug

HINDERNIS_TEXT = {"warten": "10 s warten", "weiter": "nächster Schritt", "stopp": "sofort stoppen"}


def rund(w):
    return (w + math.pi) % (2 * math.pi) - math.pi


def zahl(wert, stellen=0):
    text = f"{wert:.{stellen}f}".replace(".", ",")
    return text.replace("-", "–" if text.strip("-0,") else "")       # kein «–0»


def dauer_text(s):
    s = int(round(s))
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d} h" if s >= 3600 else f"{s // 60}:{s % 60:02d} min"


def schritt_text(s, strecken=None):
    """Ein Schritt der Automation als kurzer Satz."""
    art = s["art"]
    if art == "fahren":
        return f"{abs(s['cm'])} cm {'rückwärts' if s['cm'] < 0 else 'vorwärts'} fahren"
    if art == "bis_hindernis":
        return f"Fahren bis {s['abstand_cm']} cm vor ein Hindernis"
    if art == "wand":
        return f"{zahl(s['cm'] / 100, 1)} m der Wand {s['seite']} entlang, Abstand {s['abstand_cm']} cm"
    if art == "strecke":
        return f"Strecke «{(strecken or {}).get(s['strecke'], {}).get('name', '?')}» abfahren"
    if art == "ziel":
        return "Zum angetippten Punkt fahren"
    if art == "drehen":
        return f"{abs(s['grad'])}° nach {'links' if s['grad'] < 0 else 'rechts'} drehen"
    if art == "warten":
        return f"{s['s']} s warten"
    if art == "kamera":
        return f"Kamera ausrichten: schwenken {zahl(s['schwenken'])}°, neigen {zahl(s['neigen'])}°"
    if art == "wache":
        return f"{s['minuten']} min Wache halten"
    return {"foto": "Foto machen", "video_start": "Video starten", "video_stopp": "Video stoppen", "karte": "LiDAR-Karte messen",
            "markierung": "Markierung setzen", "rueckkehr": "Zurück zum Startpunkt fahren",
            "erkunden": "Raum selbst erfassen"}.get(art, art)


# =====================================================================
# Mitschreiben
# =====================================================================

class Fahrtenschreiber:
    """takt(), beenden() und spur_neu() laufen mit gesperrtem st.lock."""

    def __init__(self, st, m, ordner):
        self.st, self.m, self.ordner = st, m, ordner
        self.fahrt = None                    # läuft gerade
        self.letzter = None                  # Stand des letzten Berichts für die App
        self.gestoert = False                # nach einem Fehler erst die nächste Fahrt wieder aufzeichnen
        self.faeden = []
        self.lock = threading.Lock()         # für die Liste
        st.protokoll.beobachter.append(self._ereignis)
        self.einsatz = None if isinstance(self, Einsatzschreiber) else Einsatzschreiber(st, m, ordner, self)

    # ---------- Beginn und Ende ----------

    def _art(self):
        st = self.st
        return "automation" if st.automation.lauf else "erkunden" if st.ek else "rueckkehr" if st.rueckkehr else None

    def takt(self, jetzt):
        """Ein Fehler beim Mitschreiben darf die Fahrt nicht stören."""
        try:
            if self.gestoert:
                self.gestoert = self._art() is not None
            else:
                self._takt(jetzt)
        except Exception as e:
            self.fahrt, self.gestoert = None, True
            self.letzter = {"id": None, "name": "", "stand": "fehler", "text": f"Bericht nicht möglich: {e}", "seit": jetzt}
            self.st.protokoll.schreiben(f"Bericht nicht möglich: {type(e).__name__} {e}", self.st)
        if self.einsatz:
            self.einsatz.takt(jetzt)

    def _takt(self, jetzt):
        f, st, art = self.fahrt, self.st, self._art()
        lauf = st.automation.lauf
        if f and (f["luft"] is not None and art or art == "automation" and f["lauf"] is not lauf):
            self._abschliessen()             # schon die nächste Fahrt
            f = None
        if f is None:
            if art in ("automation", "erkunden"):
                self._beginnen(art, lauf, jetzt)
            return
        if art != f["art"]:
            self._teil_fertig(f, jetzt)
            f["art"] = art
            if art is None:
                f["luft"] = jetzt
        if art is None:
            self._karte_neu(f)
            if jetzt - f["luft"] >= NACHLAUF_S and st.lidar.mittel is None:
                self._abschliessen()
            return
        self._schritt(f, art, lauf, jetzt)
        steht = not (st.links.signal or st.rechts.signal)
        if jetzt - f["probe"] >= (PROBE_STEHT_S if steht and f["stand"] else PROBE_S):
            f["probe"], f["stand"] = jetzt, steht
            self._messen(f, jetzt, steht)
        self._karte_neu(f)

    def _beginnen(self, art, lauf, jetzt):
        a = lauf["a"] if lauf else None
        einsatz = self.m["einsaetze"].stand()
        self.fahrt = f = self._leer(art, a["name"] if a else "Raum selbst erfassen", einsatz and einsatz["name"], a, jetzt)
        f.update(lauf=lauf, gesamt=art == "erkunden", nur_raum=art == "erkunden")
        if art == "erkunden":
            f["T"] = f["T_karte"] = (0.0, 0.0, 0.0)
        self.letzter = None
        self._schritt(f, art, lauf, jetzt)

    def _leer(self, art, name, einsatz, a, jetzt):
        st, m, k = self.st, self.m, self.m["konfig"]
        return {
            "id": uuid.uuid4().hex[:8], "art": art, "lauf": None, "luft": None, "start": jetzt, "probe": -math.inf, "stand": False,
            "T": ursprung_aus((0.0, 0.0, 0.0), st.spur_pose), "T_karte": None, "ort": None, "weg": 0.0, "dreh": 0.0, "blick": 0.0,
            "bild": None, "bild_mm": BILD_MM, "karte_info": st.lidar.karte_info, "misst": None, "schluss": None, "ab": time.time(),
            "ordner": str(m["ablage_ordner"]()), "gesamt": False, "nur_raum": False,
            "daten": {
                "art": art, "name": name, "zeit": m["datetime"].now().isoformat(timespec="seconds"),
                "einsatz": einsatz, "simulation": bool(st.livebild.sim), "version": m.get("VERSION", ""),
                "proben": [], "schritte": [], "ereignisse": [], "fotos": [], "karten": [], "bilder": [], "gesamtkarte": None,
                "teile": [], "einstellungen": self._einstellungen(a),
                "sperre_mm": k["kollision_stopp_mm"], "warnung_mm": k["kollision_warnung_mm"],
                "eingemessen": {"front": k["lidar_front_mm"] > 0, "heck": k["lidar_heck_mm"] > 0}}}

    def _einstellungen(self, a):
        """Was für diese Fahrt eingestellt war: [(Name, Wert)]."""
        st, k = self.st, self.m["konfig"]
        mass = lambda n, sonst: f"{zahl(k[n] / 10, 1)} cm" if k[n] else f"nicht gemessen, gerechnet mit {zahl(sonst / 10)} cm"
        aus = [["Tempo der Automation", f"{a['tempo']} % des Stellsignals"], ["Durchgänge", str(a["wiederholen"])],
               ["Bei einem Hindernis", HINDERNIS_TEXT.get(a["hindernis"], a["hindernis"])]] if a else []
        aus += [["Kollisionsschutz", f"Warnung unter {zahl(k['kollision_warnung_mm'] / 10)} cm, Sperre unter {zahl(k['kollision_stopp_mm'] / 10)} cm"],
                ["LiDAR-Mitte bis Front", mass("lidar_front_mm", erkundung.FRONT_MM)],
                ["LiDAR-Mitte bis Heck", mass("lidar_heck_mm", erkundung.HECK_MM)],
                ["Ausrichtung des LiDAR am Anfang", f"{zahl(k['lidar_offset'], 1)}°"],
                ["Akku", f"{k['akku_kapazitaet_mah']:.0f} mAh, {zahl(k['akku_spannung_v'], 1)} V, davon {k['akku_nutzbar']:.0f} % nutzbar"],
                ["Annahme für den Verbrauch", f"Grundlast {zahl(k['akku_grundlast_w'])} W, Motoren {zahl(k['akku_motoren_w'])} W bei vollem Signal"]]
        kamera, bild = st.livebild.typ.get("name"), st.livebild.einstellungen
        if kamera:
            aus.append(["Kamera", kamera + (f", {bild['aufloesung']}" if bild.get("aufloesung") else "")])
        return aus

    def _teil_fertig(self, f, jetzt):
        """Automation, Raumerfassung oder Rückkehr ist zu Ende: Wie ging sie aus?"""
        d = f["daten"]
        seit = f.get("teil_ab", 0)
        texte = [e["text"] for e in d["ereignisse"][seit:]]
        f["teil_ab"] = len(d["ereignisse"])
        muster = {"automation": r"Automation «.*» fertig|Automation (abgebrochen|beendet|gestoppt)|Signalverlust: Auto|.*Hindernis|.*[Pp]latz|.*fährt zurück",
                  "erkunden": r"Erkundung|.*fährt zurück", "rueckkehr": r"Startpunkt erreicht|Rückkehr (?!gestartet)"}[f["art"]]
        text = f["schluss"] or next((t for t in reversed(texte) if re.match(muster, t)), None) or (texte[-1] if texte else "Beendet.")
        f["schluss"] = None
        gut = bool(re.search(r"fertig|^Startpunkt erreicht", text))
        if "Not-Stopp" in texte:
            text, gut = "Mit dem Not-Stopp angehalten.", False
        d["teile"].append({"art": f["art"], "text": text, "ok": gut})
        if d["schritte"] and d["schritte"][-1]["bis"] is None:
            self._schritt_zu(f, jetzt)

    def beenden(self, text):
        """Aufruf aus automation.beenden(), dort steht der genaue Grund."""
        if self.fahrt and self.fahrt["art"] == "automation" and self.fahrt["lauf"] and self.fahrt["schluss"] is None:
            self.fahrt["schluss"] = text

    # ---------- Laufend ----------

    def _schritt(self, f, art, lauf, jetzt):
        liste = f["daten"]["schritte"]
        if art == "automation":
            a, wo = lauf["a"], (lauf["runde"], lauf["i"])
            if f.get("wo") == wo:
                return
            s = a["schritte"][lauf["i"]]
            neu = {"art": s["art"], "text": schritt_text(s, self.st.automation.strecken), "runde": lauf["runde"], "nr": lauf["i"] + 1,
                   "soll": {"fahren": s.get("cm"), "drehen": s.get("grad"), "bis_hindernis": s.get("abstand_cm")}.get(s["art"])}
        else:
            wo = art
            if f.get("wo") == wo:
                return
            if liste and liste[-1]["art"] == art:             # der letzte Schritt der Automation, jetzt läuft er wirklich
                liste[-1]["bis"], f["wo"] = None, wo
                return
            neu = {"art": art, "text": schritt_text({"art": art}), "runde": None, "nr": None}
        if liste and liste[-1]["bis"] is None:
            self._schritt_zu(f, jetzt)
        f["wo"] = wo
        liste.append(dict(neu, ab=round(jetzt - f["start"], 1), bis=None, weg=f["weg"], dreh=f["dreh"]))

    def _schritt_zu(self, f, jetzt):
        s = f["daten"]["schritte"][-1]
        self._bewegt(f)
        s.update(bis=round(jetzt - f["start"], 1), weg_mm=round(f["weg"] - s["weg"]), grad=round(math.degrees(f["dreh"] - s["dreh"])))
        if s["art"] == "bis_hindernis":
            frei = self.st.automation._frei(True)    # gleich gemessen wie beim Anhalten: ab Front, auf der Breite des Fahrzeugs
            s["abstand_mm"] = round(frei) if frei < 6000 else None

    def _lage(self, f):
        return plus(f["T"], self.st.spur_pose)

    def _bewegt(self, f):
        """Strecke und Drehung nachführen. Kleines Zittern der Ortung zählt nicht. Gemessen wird in der Mitte des Fahrzeugs: Der LiDAR
        sitzt weiter hinten und schwenkt beim Drehen auf der Stelle zur Seite."""
        x, y, a = self._lage(f)
        mitte = erkundung.achse((x, y, a))
        if f["ort"] is None:
            f["ort"], f["blick"] = mitte, a
        weit = math.dist(f["ort"], mitte)
        if weit >= SCHRITT_MM:
            f["weg"] += weit
            f["ort"] = mitte
        d = rund(a - f["blick"])
        if abs(d) >= 0.02:
            f["dreh"] += d
            f["blick"] = a
        return x, y, a

    def _umfeld(self):
        """(Abstand hinten, nächster Punkt rundum, seine Richtung, Anzahl Punkte) aus der letzten Umdrehung."""
        lidar = self.st.lidar
        if not lidar.daten_frisch:
            return None, None, None, 0
        with lidar.lock:
            scan = lidar.scan
        nah = heapq.nsmallest(2, ((d, w) for w, d, _ in scan if d > EIGEN_MM))     # der zweite Punkt, ein einzelner kann ein Fehler sein
        hinten = lidar.sektor_mm(165, 195)
        heck = self.m["konfig"]["lidar_heck_mm"]                             # 0: noch nicht eingemessen, dann ab LiDAR-Mitte wie vorne
        return (None if hinten is None else round(max(0, hinten - heck)), *((round(nah[-1][0]), round(nah[-1][1])) if nah else (None, None)), len(scan))

    def _messen(self, f, jetzt, steht):
        st = self.st
        x, y, a = self._bewegt(f)
        vorne = st.lidar.abstand_vorne
        hinten, nah, nah_grad, punkte = self._umfeld()
        f["daten"]["proben"].append([round(jetzt - f["start"], 2), round(x), round(y), round(math.degrees(rund(a)), 1), round(f["weg"]),
                                     st.links.prozent(), st.rechts.prozent(), None if vorne is None else round(vorne),
                                     st.akku.stand()["prozent"], st.wlan_dbm, self.m["cpu_temperatur"]() or None,
                                     len(f["daten"]["schritte"]), hinten, nah, nah_grad,
                                     round(st.akku.leistung(st.links.prozent() / 100, st.rechts.prozent() / 100), 1),
                                     round(st.lidar.frequenz, 1), punkte, round(st.schwenken.winkel), round(st.neigen.winkel)])
        b, bilder = f["bild"], f["daten"]["bilder"]
        if not self._bild_noetig(f) or not st.lidar.daten_frisch:
            return
        if b and math.dist(b[:2], (x, y)) < f["bild_mm"] and abs(rund(a - b[2])) < BILD_RAD:
            return
        if not steht and (abs(st.links.prozent() - st.rechts.prozent()) > 12 or not b):
            return                           # beim Drehen ist eine Umdrehung verzerrt
        f["bild"] = (x, y, a)
        bilder.append({"t": round(jetzt - f["start"], 1), "lage": [round(x, 1), round(y, 1), round(a, 4)],
                       "punkte": [[round(px), round(py)] for px, py in st.lidar.scan_punkte() if KOERPER_MM < math.hypot(px, py) < SICHT_MM]})

    def _bild_noetig(self, f):
        return not self.st.ek and len(f["daten"]["bilder"]) < BILDER_MAX       # «Raum selbst erfassen» zeichnet seine eigene Karte

    def _karte_neu(self, f):
        """Fertig gemessene LiDAR-Karte (40 Umdrehungen) übernehmen."""
        lidar = self.st.lidar
        if lidar.mittel is not None:
            f["misst"] = self._lage(f)
        info = lidar.karte_info
        if info is f["karte_info"]:
            return
        f["karte_info"] = info
        if info and f["misst"]:
            x, y, a = f["misst"]
            f["daten"]["karten"].append({"t": round(self.m["time"].monotonic() - f["start"], 1), "name": info["name"], "zeit": info["zeit"], "streuung_mm": info["streuung_mm"],
                                         "umdrehungen": info["scans"], "lage": [round(x, 1), round(y, 1), round(a, 4)],
                                         "punkte": [[round(k) for k in self.m["polar_zu_xy"](w, d)] for w, d in list(lidar.karte)
                                                    if KOERPER_MM < d < SICHT_MM]})

    def _ereignis(self, text):
        """Jeder Eintrag des Fahrprotokolls. Läuft in dem Faden, der ihn schreibt, und darf ihn nie aufhalten."""
        f = self.fahrt
        if f:
            try:
                self._merken(f, text)
            except Exception:
                self.gestoert, self.fahrt = True, None

    def _merken(self, f, text):
        lage = [round(k, 3) for k in self._lage(f)]
        t = round(self.m["time"].monotonic() - f["start"], 1)
        foto = re.match(r"Foto (foto_\S+\.jpg)$", text)
        if foto:
            vorne = self.st.lidar.abstand_vorne
            f["daten"]["fotos"].append({"datei": str(Path(self.m["ablage_ordner"]()) / foto[1]), "t": t, "lage": lage,
                                        "vorne_mm": None if vorne is None else round(vorne),
                                        "kamera": [round(self.st.schwenken.winkel), round(self.st.neigen.winkel)]})
        rest = re.search(r"(?:Strecke|Drehung) (gemessen|geschätzt), Rest ([+-]?\d+)", text)
        if rest and f["daten"]["schritte"]:              # Soll minus Ist, die Automation hat mit dem LiDAR nachgemessen
            f["daten"]["schritte"][-1].update(rest=int(rest[2]), nachgemessen=rest[1] == "gemessen")
        f["daten"]["ereignisse"].append({"t": t, "text": text, "lage": lage})

    def spur_neu(self):
        """Aufruf, kurz bevor die Fahrspur neu bei null beginnt. Der Bericht zeichnet in seiner eigenen Karte weiter."""
        f = self.fahrt
        if self.einsatz:
            self.einsatz.spur_neu()
        if not f:
            return
        if self.st.ek and not self.st.gesamtkarte.standorte:      # die Raumerfassung beginnt ihre Karte erst jetzt
            if f["nur_raum"]:
                f["T"], f["ort"] = (0.0, 0.0, 0.0), None
                for p in f["daten"]["proben"]:
                    p[X] = p[Y] = None
            else:
                f["T"] = plus(f["T"], self.st.spur_pose)
            f["T_karte"], f["gesamt"] = f["T"], True
            return
        f["T"] = plus(f["T"], self.st.spur_pose)

    # ---------- Bericht schreiben ----------

    def _abschliessen(self):
        f, self.fahrt = self.fahrt, None
        st, d = self.st, f["daten"]
        if f["art"] is not None:
            self._teil_fertig(f, self.m["time"].monotonic())
        if d["schritte"][-1]["bis"] < KURZ_S and f["weg"] < 50 and not d["fotos"] and not d["karten"]:
            return
        d["dauer_s"], d["weg_mm"] = d["schritte"][-1]["bis"], round(f["weg"])
        if f["gesamt"] and f["T_karte"]:
            g = st.gesamtkarte
            with g.lock:
                d["gesamtkarte"] = {"lage": list(f["T_karte"]), "punkte": list(g.punkte), "standorte": [dict(o) for o in g.standorte]}
        self._auftrag(f, self._dateiname(d, d["name"]))

    @staticmethod
    def _dateiname(d, name):
        teil = re.sub(r"[^A-Za-z0-9]+", "-", name.translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue"}))).strip("-")[:30] or "Fahrt"
        return f"bericht_{datetime.fromisoformat(d['zeit']):%Y%m%d_%H%M%S}_{teil}"

    def _auftrag(self, f, datei):
        """In einem eigenen Faden schreiben lassen."""
        d = f["daten"]
        kopf = {"id": f["id"], "name": d["name"], "zeit": d["zeit"], "dauer_s": round(d["dauer_s"]), "weg_m": round(f["weg"] / 1000, 1),
                "fotos": len(d["fotos"]), "ok": all(t["ok"] for t in d["teile"]), "text": " ".join(t["text"] for t in d["teile"]),
                "ordner": f["ordner"], "datei": datei}
        self.letzter = dict(kopf, stand="schreibt", seit=self.m["time"].monotonic())
        faden = threading.Thread(target=self._schreiben, args=(kopf, d, f["ab"]), daemon=True)
        faden.ordner = f["ordner"]
        self.faeden = [t for t in self.faeden if t.is_alive()] + [faden]
        faden.start()

    def _schreiben(self, kopf, d, ab):
        ziel = Path(kopf["ordner"]) / kopf["datei"]
        fehler = None
        try:
            d["dateien"] = self._dateien(kopf, ab)
            self.ordner.mkdir(parents=True, exist_ok=True)
            fehler = self._rechnen(d, self.ordner / (kopf["datei"] + ".json"), ziel)
            if not fehler:
                self._eintragen(kopf)
            for alt in sorted(self.ordner.glob("bericht_*.json"))[:-ROHDATEN_MAX]:
                alt.unlink()
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            fehler = str(e)
        with self.st.lock:
            if self.letzter and self.letzter["id"] == kopf["id"]:
                self.letzter.update(stand="fehler" if fehler else "fertig")
            self.st.protokoll.schreiben(f"Bericht nicht geschrieben: {fehler}" if fehler else f"Bericht {kopf['datei']}.pdf", self.st)

    def _dateien(self, kopf, ab):
        """Was während der Fahrt gespeichert wurde: [[Name, Grösse]]."""
        return sorted([p.name, p.stat().st_size] for p in Path(kopf["ordner"]).iterdir()
                      if p.is_file() and p.stat().st_mtime >= ab and not p.name.startswith((".", "fahrprotokoll", "bericht_", "einsatz")))

    @staticmethod
    def _rechnen(d, roh, ziel):
        """PDF und CSV in einem eigenen Prozess rechnen. Gibt den Fehler zurück, sonst None."""
        with open(roh, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)          # schreibt stückweise und lässt der Regelschleife ihre Zeit
        p = subprocess.run([sys.executable, os.path.abspath(__file__), str(roh), str(ziel)], capture_output=True, text=True,
                           timeout=RECHNEN_MAX_S)
        return (p.stderr.strip().splitlines() or ["unbekannter Fehler"])[-1] if p.returncode else None

    # ---------- Alles exportieren ----------

    def fuer_export(self, ordner, latex=None, plaene=()):
        """Was im ZIP eines Einsatzes zu den Dateien im Ordner dazukommt: {Name: Bytes}. latex(ordner) liefert das LaTeX-Projekt,
        plaene sind die Grundrisse mit Massen: [(Name, Bytes)]."""
        ordner = Path(ordner)
        dazu, fehlt = self._messbericht_abwarten(ordner), []
        dazu.update(plaene)
        try:
            dazu.update({f"latex/{n}": b for n, b in (latex(ordner) if latex else {}).items()})
        except Exception as e:                       # ohne PIL oder mit einem defekten Bild: der Rest kommt trotzdem
            fehlt.append(f"Das LaTeX-Projekt liess sich nicht erstellen ({e}).")
        namen = {p.name for p in ordner.iterdir() if p.is_file() and not p.name.startswith(".")} | set(dazu)
        if not any(re.match(r"bericht_\d{8}_\d{6}_Einsatz.*\.pdf$", n) for n in namen):
            fehlt.append("Zu diesem Einsatz gibt es keinen Messbericht (PDF). Er entsteht am Ende des Einsatzes, bei Einsätzen vor diesem Programmstand gar nicht. "
                         "Temperatur und Signale zu jedem Ereignis stehen in fahrprotokoll.csv.")
        dazu["INHALT.txt"] = export_inhalt(ordner, namen, fehlt).encode("utf-8-sig")
        return dazu

    def _messbericht_abwarten(self, ordner, hoechstens=EXPORT_WARTEN_S):
        """Wartet, bis die Berichte dieses Ordners fertig sind. Läuft der Einsatz noch, kommt ein Zwischenstand zurück: {Name: Bytes}."""
        ordner, ende, e = str(ordner), time.monotonic() + hoechstens, self.einsatz
        def offen():
            with self.st.lock:
                laeuft = self.m["einsaetze"].aktiv
                laeuft = bool(laeuft) and Path(ordner).name == laeuft["id"]
                fahrten = [] if laeuft else [s for s in (self, e) if s.fahrt and s.fahrt["ordner"] == ordner]
                return laeuft, bool(fahrten) or any(t.is_alive() and t.ordner == ordner for s in (self, e) for t in s.faeden)
        laeuft, warten = offen()
        while warten and time.monotonic() < ende:
            time.sleep(0.2)
            laeuft, warten = offen()
        return e.zwischenstand() if laeuft else {}

    # ---------- Liste für die App ----------

    def _lesen(self):
        try:
            liste = json.loads((self.ordner / "liste.json").read_text(encoding="utf-8"))
            return [k for k in liste if isinstance(k, dict) and "datei" in k and "ordner" in k]
        except (OSError, ValueError, TypeError):
            return []

    def _eintragen(self, kopf):
        with self.lock:
            neu = self.ordner / "liste.neu"
            with open(neu, "w", encoding="utf-8") as f:
                json.dump((self._lesen() + [kopf])[-LISTE_MAX:], f, ensure_ascii=False, indent=1)
                f.flush()
                os.fsync(f.fileno())
            os.replace(neu, self.ordner / "liste.json")

    def _fuer_app(self, k):
        ordner = Path(k["ordner"])
        basis = "/daten/" if ordner == Path(self.m["DATENORDNER"]) else "/einsatz/" + quote(ordner.name) + "/"
        return dict({n: k[n] for n in ("id", "name", "zeit", "dauer_s", "weg_m", "fotos", "ok", "text")},
                    pdf=basis + quote(k["datei"]) + ".pdf", csv=basis + quote(k["datei"]) + ".csv")

    def liste(self, anzahl=20):
        """Die neusten Berichte, deren Datei noch da ist."""
        aus = []
        for k in reversed(self._lesen()):
            if (Path(k["ordner"]) / (k["datei"] + ".pdf")).is_file():
                aus.append(self._fuer_app(k))
                if len(aus) == anzahl:
                    break
        return aus

    def stand(self, jetzt):
        """Bericht zur letzten Fahrt, zehn Minuten lang."""
        k = self.letzter
        if not k or jetzt - k["seit"] > 600:
            return None
        if k["id"] is None:
            return {"id": None, "name": "", "stand": "fehler", "text": k["text"]}
        return dict(self._fuer_app(k), stand=k["stand"])


def export_inhalt(ordner, namen, fehlt=()):
    """INHALT.txt im ZIP: was welche Datei ist, das Wichtigste zuerst."""
    try:
        e = json.loads((ordner / "einsatz.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        e = {}
    arten = (("Messbericht über den ganzen Einsatz (PDF)", r"bericht_\d+_\d+_Einsatz.*\.pdf"),
             ("Alle Messwerte des Einsatzes als Tabelle, mit Zeit, Ort, Abständen, Temperatur und Akku (für Excel)", r"bericht_\d+_\d+_Einsatz.*\.csv"),
             ("Messberichte der einzelnen selbständigen Fahrten (PDF) und ihre Messwerte (CSV)", r"bericht_\d.*\.(pdf|csv)"),
             ("Einsatzbericht mit Fotos, Markierungen und Karten samt Massen, im Browser öffnen", r"bericht\.html"),
             ("Grundrisse mit Massen im Massstab (PDF), in der App mit «Messen» ausmessbar", r"grundriss_.*\.pdf"),
             ("Karten aus «Raum selbst erfassen»: Grundriss (PDF), Bild (PNG, SVG), für CAD (DXF), alle Messpunkte (CSV)", r"raumkarte_.*"),
             ("Fahrprotokoll: jedes Ereignis mit Zeit, Signalen und Temperatur", r"fahrprotokoll.*"),
             ("Fotos, «_original» ohne Einblendung", r"foto_.*"), ("Videos", r".*\.(avi|mp4)"),
             ("LiDAR-Karten und Scans, als Bild und mit allen Messpunkten", r"lidar_.*"),
             ("LaTeX-Projekt des Einsatzberichts, zum Beispiel für Overleaf (latex/bericht.tex)", r"latex/.*"),
             ("Angaben, Markierungen und Einstellungen des Einsatzes", r"einsatz\.json"), ("Weitere Dateien", r".*"))
    zeilen = ["Einsatz " + str(e.get("name", ordner.name)), "Beginn " + str(e.get("start", "")).replace("T", ", "), ""]
    rest = set(namen) | {"bericht.html"}
    for titel, muster in arten:
        treffer = sorted(n for n in rest if re.fullmatch(muster, n))
        rest -= set(treffer)
        if treffer:
            zeilen += [titel + ":"] + ["  " + n for n in treffer] + [""]
    return "\r\n".join(zeilen + [f"Hinweis: {f}" for f in fehlt] + [""])


class Einsatzschreiber(Fahrtenschreiber):
    """Schreibt den ganzen Einsatz mit, auch die Fahrten von Hand. Ohne Einsatz jede Fahrt von Hand für sich.
    Die Schritte im Bericht sind hier die Abschnitte: von Hand, Automation, Stillstand."""

    def __init__(self, st, m, ordner, haupt):
        super().__init__(st, m, ordner)
        self.haupt = haupt
        self.csv_faden = None

    def takt(self, jetzt):
        aktiv = self.m["einsaetze"].aktiv            # ohne Sperre: beim Speichern des Einsatzes darf hier nichts warten
        faehrt = bool(self.st.links.signal or self.st.rechts.signal)
        if self.gestoert:
            self.gestoert = bool(aktiv) or faehrt
            return
        try:
            self._takt_einsatz(aktiv, faehrt, jetzt)
        except Exception as e:
            self.fahrt, self.gestoert = None, True
            self.st.protokoll.schreiben(f"Messbericht nicht möglich: {type(e).__name__} {e}", self.st)

    def _takt_einsatz(self, aktiv, faehrt, jetzt):
        f, art, kennung = self.fahrt, self.haupt._art(), aktiv["id"] if aktiv else None
        if f and (f["kennung"] != kennung or kennung is None and (art or jetzt - f["hand"] > RUHE_S)):
            self._ende(f, jetzt)
            f = None
        if f is None:
            if kennung is None and (art or not faehrt):
                return
            f = self._anfang(aktiv, jetzt)
        if faehrt and not art:
            f["hand"] = jetzt
        self._abschnitt(f, art or ("hand" if jetzt - f["hand"] < PAUSE_S else "stand"), jetzt)
        n = len(f["daten"]["proben"])
        if jetzt - f["probe"] >= (5.0 if n > PROBEN_HALB else 1.0 if n > PROBEN_VOLL or not faehrt and f["stand"] else PROBE_S):
            f["probe"], f["stand"] = jetzt, not faehrt
            self._messen(f, jetzt, not faehrt)
        self._karte_neu(f)
        if kennung and jetzt - f["csv_zeit"] >= CSV_TAKT_S and not (self.csv_faden and self.csv_faden.is_alive()):
            f["csv_zeit"], teil = jetzt, f["daten"]["proben"][f["csv_n"]:]
            self.csv_faden = threading.Thread(target=self._csv_weiter, args=(f, teil), daemon=True)
            f["csv_n"] += len(teil)
            self.csv_faden.start()

    def _anfang(self, aktiv, jetzt):
        name = aktiv["name"] if aktiv else "Fahrt von Hand"
        self.fahrt = f = self._leer("einsatz" if aktiv else "hand", name, aktiv and name, None, jetzt)
        f.update(kennung=aktiv["id"] if aktiv else None, hand=-math.inf, csv_zeit=jetzt, csv_n=0,
                 datei=self._dateiname(f["daten"], "Einsatz-" + name if aktiv else name))
        for k in ("objekt", "bediener", "notiz"):
            f["daten"][k] = aktiv.get(k, "") if aktiv else ""
        return f

    def _abschnitt(self, f, art, jetzt):
        lauf, liste = self.st.automation.lauf, f["daten"]["schritte"]
        wo = (art, id(lauf) if art == "automation" else 0)
        if f.get("wo") == wo:
            return
        ab = jetzt
        if liste:
            if art == "stand" and liste[-1]["art"] == "hand":      # der Stillstand begann schon mit der letzten Bewegung
                ab = max(f["hand"], f["start"] + liste[-1]["ab"])
            self._schritt_zu(f, ab)
        f["wo"] = wo
        text = {"hand": "Fahrt von Hand", "stand": "Stillstand", "automation": f"Automation «{lauf['a']['name']}»" if lauf else ""}.get(art)
        liste.append({"art": art, "text": text or schritt_text({"art": art}), "runde": None, "nr": None,
                      "ab": round(ab - f["start"], 1), "bis": None, "weg": f["weg"], "dreh": f["dreh"]})

    def _bild_noetig(self, f):
        """Auch ein langer Einsatz soll überall Aufnahmen haben: Ist die Liste voll, bleibt jede zweite, und die neuen liegen weiter auseinander."""
        bilder = f["daten"]["bilder"]
        if len(bilder) >= BILDER_MAX:
            del bilder[1::2]
            f["bild_mm"] *= 2
        return True

    def _merken(self, f, text):
        if len(f["daten"]["ereignisse"]) < EREIGNISSE_MAX:
            super()._merken(f, text)

    def spur_neu(self):
        f = self.fahrt
        if f:
            f["T"] = plus(f["T"], self.st.spur_pose)

    def _ende(self, f, jetzt):
        self.fahrt, d = None, f["daten"]
        if f["kennung"] is None:                     # der Stillstand am Schluss gehört nicht mehr zur Fahrt
            if d["schritte"][-1]["art"] == "stand":
                d["schritte"].pop()
            else:
                self._schritt_zu(f, jetzt)
            d["proben"] = [p for p in d["proben"] if p[T] <= d["schritte"][-1]["bis"] + 1]
            if d["schritte"][-1]["bis"] < HAND_KURZ_S or f["weg"] < HAND_KURZ_MM:
                return
        else:
            self._schritt_zu(f, jetzt)
        d["teile"].append({"art": f["art"], "text": "Einsatz beendet." if f["kennung"] else "Fahrt beendet.", "ok": True})
        d["dauer_s"], d["weg_mm"] = d["schritte"][-1]["bis"], round(f["weg"])
        self._auftrag(f, f["datei"])

    def _csv_weiter(self, f, teil):
        """Messwerte laufend anhängen: Geht der Strom aus, bleiben sie erhalten. Am Schluss schreibt der Bericht die Datei neu."""
        try:
            pfad = Path(f["ordner"]) / (f["datei"] + ".csv")
            neu = not pfad.exists()
            with open(pfad, "a", encoding="utf-8-sig" if neu else "utf-8", newline="") as datei:
                datei.write(bericht_csv({"proben": teil}, neu))
                datei.flush()
                os.fsync(datei.fileno())
        except OSError:
            pass                                     # das Fahrprotokoll meldet eine volle Karte bereits

    def _schreiben(self, kopf, d, ab):
        if self.csv_faden:
            self.csv_faden.join(30)
        super()._schreiben(kopf, d, ab)

    def _eintragen(self, kopf):
        self.haupt._eintragen(kopf)                  # eine Liste für alle Berichte

    def _dateien(self, kopf, ab):
        return sorted([p.name, p.stat().st_size] for p in Path(kopf["ordner"]).iterdir()
                      if p.is_file() and p.stat().st_mtime >= ab and p.stem != kopf["datei"] and not p.name.startswith((".", "einsatz")))

    def zwischenstand(self):
        """PDF und CSV des laufenden Einsatzes, ohne ihn zu beenden: {Name: Bytes}."""
        with self.st.lock:
            f = self.fahrt
            if not f or not f["kennung"] or not f["daten"]["schritte"]:
                return {}
            d = {k: list(v) if isinstance(v, list) else v for k, v in f["daten"].items()}
            jetzt = self.m["time"].monotonic() - f["start"]
            letzter = dict(d["schritte"][-1])
            letzter.update(bis=round(jetzt, 1), weg_mm=round(f["weg"] - letzter["weg"]), grad=round(math.degrees(f["dreh"] - letzter["dreh"])))
            d["schritte"][-1] = letzter
            d.update(dauer_s=letzter["bis"], weg_mm=round(f["weg"]), laeuft=True,
                     teile=[{"art": "einsatz", "text": "Zwischenstand, der Einsatz läuft noch.", "ok": True}])
            datei, ab = f["datei"], f["ab"]
        try:
            d["dateien"] = self._dateien({"ordner": f["ordner"], "datei": datei}, ab)
            with tempfile.TemporaryDirectory() as t:
                if self._rechnen(d, Path(t) / "roh.json", Path(t) / datei):
                    return {}
                return {datei + e: (Path(t) / (datei + e)).read_bytes() for e in (".pdf", ".csv")}
        except (OSError, ValueError, subprocess.SubprocessError):
            return {}


# =====================================================================
# PDF
# =====================================================================
# Aufbau und Schrift wie im Pflichtenheft: Latin Modern, nummerierte Kapitel, Abbildungen und Tabellen.

SCHWARZ, GRAU, HELL, LINIE, FLAECHE = (0.07, 0.07, 0.08), (0.36, 0.38, 0.41), (0.62, 0.64, 0.67), (0.84, 0.85, 0.87), (0.95, 0.955, 0.96)
BLAU, ORANGE, ROT, BODEN = (0.165, 0.42, 0.78), (0.76, 0.34, 0.10), (0.78, 0.15, 0.12), (0.93, 0.95, 0.97)
BREITE, HOEHE, RAND = 210, 297, 26
INNEN = BREITE - 2 * RAND
OBEN, UNTEN = HOEHE - 30, 25           # Platz für den Inhalt
GROSS, ZEILE = 3.45, 4.5               # Grundschrift und Zeilenabstand in mm
KLEIN = 3.05                           # Tabellen und Bildunterschriften
NORMAL, FETT, KURSIV, KAPITAELCHEN = "F1", "F2", "F3", "F4"
BREITEN = {k: {bytes([32 + i]).decode("cp1252", "ignore"): b for i, b in enumerate(s[1])} for k, s in SCHRIFTEN.items()}


class Seite(raumplan.Pdf):
    """Eine Seite A4 hoch. Koordinaten in mm ab unten links."""

    def __init__(self):
        super().__init__(BREITE, HOEHE)
        self.bilder = []

    @staticmethod
    def textbreite(text, gross, art=NORMAL):
        tab = BREITEN[art]
        return sum(tab.get(z, 500) for z in str(text)) / 1000 * gross

    def text(self, x, y, text, gross=GROSS, art=NORMAL, mitte=False, winkel=0.0, farbe=SCHWARZ, rechts=False, sperren=0.0):
        """sperren: zusätzliche Breite je Leerzeichen in mm, für Blocksatz."""
        art = FETT if art is True else NORMAL if art is False else art              # raumplan kennt nur fett oder nicht
        b = self.textbreite(text, gross, art)
        a, m = math.radians(winkel), raumplan.MM
        weg = b if rechts else b / 2 if mitte else 0
        x, y = x - weg * math.cos(a), y - weg * math.sin(a)
        roh = str(text).encode("cp1252", "replace").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)").decode("latin-1")
        self.t.append(f"{self._farbe(farbe)} rg BT /{art} {gross * m:.2f} Tf {sperren * m:.3f} Tw {math.cos(a):.4f} {math.sin(a):.4f} "
                      f"{-math.sin(a):.4f} {math.cos(a):.4f} {x * m:.2f} {y * m:.2f} Tm ({roh}) Tj ET")

    def kuerzen(self, text, breite, gross=GROSS, art=NORMAL):
        text = " ".join(str(text).split())
        if self.textbreite(text, gross, art) <= breite:
            return text
        while text and self.textbreite(text + "...", gross, art) > breite:
            text = text[:-1]
        return text.rstrip() + "..."

    def umbruch(self, text, breite, gross=GROSS, art=NORMAL):
        zeilen, jetzt = [], ""
        for wort in str(text).split():
            probe = (jetzt + " " + wort).strip()
            if self.textbreite(probe, gross, art) <= breite or not jetzt:
                jetzt = probe
            else:
                zeilen.append(jetzt)
                jetzt = wort
        return [self.kuerzen(z, breite, gross, art) for z in zeilen + [jetzt]]

    def rechteck(self, x, y, b, h, fuellung=None, rand=None, dicke=0.2):
        m = raumplan.MM
        weg = f"{x * m:.2f} {y * m:.2f} {b * m:.2f} {h * m:.2f} re"
        if fuellung:
            self.t.append(f"{self._farbe(fuellung)} rg {weg} f")
        if rand:
            self.t.append(f"{self._farbe(rand)} RG {dicke * m:.2f} w {weg} S")

    def zug(self, punkte, dicke=0.5, farbe=BLAU, strich=None):
        if len(punkte) > 1:
            m = raumplan.MM
            weg = " ".join(f"{x * m:.2f} {y * m:.2f} {'l' if i else 'm'}" for i, (x, y) in enumerate(punkte))
            muster = f"[{strich * m:.2f} {strich * m:.2f}] 0 d " if strich else ""
            self.t.append(f"{self._farbe(farbe)} RG {dicke * m:.2f} w {'0 J' if strich else '1 J'} 1 j {muster}{weg} S 0 J 0 j [] 0 d")

    def scheibe(self, x, y, r, farbe):
        k, m = 0.5523 * r, raumplan.MM
        c = [(x + r, y), (x + r, y + k), (x + k, y + r), (x, y + r), (x - k, y + r), (x - r, y + k), (x - r, y),
             (x - r, y - k), (x - k, y - r), (x, y - r), (x + k, y - r), (x + r, y - k), (x + r, y)]
        c = [f"{a * m:.2f} {b * m:.2f}" for a, b in c]
        self.t.append(f"{self._farbe(farbe)} rg {c[0]} m " + " ".join(f"{c[i]} {c[i + 1]} {c[i + 2]} c" for i in (1, 4, 7, 10)) + " f")

    def nummer(self, x, y, text, farbe=SCHWARZ, r=2.0):
        """Zahl in einem Kreis mit weissem Rand, damit sie sich vom Weg abhebt."""
        self.scheibe(x, y, r + 0.4, (1, 1, 1))
        self.scheibe(x, y, r, farbe)
        self.text(x, y - 0.9, text, 2.6, FETT, True, farbe=(1, 1, 1))

    def pfeil(self, x1, y1, x2, y2, farbe=SCHWARZ, dicke=0.25):
        self.linie(x1, y1, x2, y2, dicke, farbe)
        a = math.atan2(y2 - y1, x2 - x1)
        self.flaeche([(x2 + 0.4 * math.cos(a), y2 + 0.4 * math.sin(a))] + [(x2 - 1.6 * math.cos(a + k), y2 - 1.6 * math.sin(a + k)) for k in (0.38, -0.38)], farbe)

    def ausschnitt(self, x, y, b, h):
        m = raumplan.MM
        self.t.append(f"q {x * m:.2f} {y * m:.2f} {b * m:.2f} {h * m:.2f} re W n")

    def ausschnitt_zu(self):
        self.t.append("Q")

    def bild(self, jpeg, x, y, b, h):
        m = raumplan.MM
        self.bilder.append(jpeg)
        self.t.append(f"q {b * m:.2f} 0 0 {h * m:.2f} {x * m:.2f} {y * m:.2f} cm /B{len(self.bilder)} Do Q")


def jpeg_masse(daten):
    """(Breite, Höhe, Farbkanäle) aus dem Kopf der Datei, None wenn es kein lesbares JPEG ist."""
    i = 2
    while daten[:2] == b"\xff\xd8" and i + 9 < len(daten):
        if daten[i] != 0xFF:
            return None
        art = daten[i + 1]
        if art == 0xFF:
            i += 1
            continue
        if 0xC0 <= art <= 0xCF and art not in (0xC4, 0xC8, 0xCC):
            return int.from_bytes(daten[i + 7:i + 9], "big"), int.from_bytes(daten[i + 5:i + 7], "big"), daten[i + 9]
        i += 2 + int.from_bytes(daten[i + 2:i + 4], "big")
    return None


def foto_laden(pfad, breite=1000):
    """(JPEG, Breite, Höhe) verkleinert, ohne PIL in voller Grösse. None, wenn das Bild fehlt oder defekt ist."""
    try:
        roh = Path(pfad).read_bytes()
    except OSError:
        return None
    try:
        from PIL import Image
        with Image.open(io.BytesIO(roh)) as b:
            b = b.convert("RGB")
            b.thumbnail((breite, breite))
            puffer = io.BytesIO()
            b.save(puffer, "JPEG", quality=82)
            roh = puffer.getvalue()
    except ImportError:
        pass
    except Exception:
        return None
    masse = jpeg_masse(roh)
    return (roh, masse[0], masse[1]) if masse and masse[2] in (1, 3) else None


def schrift_teile(nr):
    """Die Schriften als PDF-Objekte ab Nummer nr: (Objekte, Verweise für die Seiten). Nur die Zeichen von cp1252 sind dabei."""
    teile, namen = [], []
    for kurz, (name, breiten, masse, cff) in SCHRIFTEN.items():
        daten = base64.b64decode(cff)            # schon mit zlib gepackt
        teile.append(f"<< /Filter /FlateDecode /Subtype /Type1C /Length {len(daten)} >>\nstream\n".encode() + daten + b"\nendstream")
        x0, y0, x1, y1, auf, ab, versal, schraeg = masse
        teile.append(f"<< /Type /FontDescriptor /FontName /IDPAAA+{name} /Flags {96 if schraeg else 32} /FontBBox [{x0} {y0} {x1} {y1}] /ItalicAngle {schraeg:.1f} "
                     f"/Ascent {auf} /Descent {ab} /CapHeight {versal} /StemV {120 if 'Bold' in name else 70} /FontFile3 {nr + len(teile) - 1} 0 R >>".encode())
        teile.append(f"<< /Type /Font /Subtype /Type1 /BaseFont /IDPAAA+{name} /FirstChar 32 /LastChar 255 /Widths [{' '.join(map(str, breiten))}] "
                     f"/FontDescriptor {nr + len(teile) - 1} 0 R /Encoding /WinAnsiEncoding >>".encode())
        namen.append(f"/{kurz} {nr + len(teile) - 1} 0 R")
    return teile, " ".join(namen)


def pdf_zusammensetzen(seiten, titel):
    """Mehrere Seiten mit Bildern in eine Datei, nur mit der Standardbibliothek."""
    titel = titel.encode("cp1252", "replace").decode("latin-1").replace("\\", "").replace("(", "").replace(")", "")
    teile = [None, None, f"<< /Title ({titel}) /Producer (Erkundungsfahrzeug IDPA Gruppe 1) >>".encode("latin-1")]
    schriften, schriftnamen = schrift_teile(len(teile) + 1)
    teile += schriften
    kinder = []
    for s in seiten:
        namen = []
        for i, jpeg in enumerate(s.bilder, 1):
            b, h, farben = jpeg_masse(jpeg)
            teile.append(f"<< /Type /XObject /Subtype /Image /Width {b} /Height {h} /ColorSpace /{'DeviceRGB' if farben == 3 else 'DeviceGray'} "
                         f"/BitsPerComponent 8 /Filter /DCTDecode /Length {len(jpeg)} >>\nstream\n".encode() + jpeg + b"\nendstream")
            namen.append(f"/B{i} {len(teile)} 0 R")
        inhalt = zlib.compress("\n".join(s.t).encode("latin-1"), 6)
        teile.append(f"<< /Length {len(inhalt)} /Filter /FlateDecode >>\nstream\n".encode() + inhalt + b"\nendstream")
        teile.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {s.breite * raumplan.MM:.2f} {s.hoehe * raumplan.MM:.2f}] /Contents {len(teile)} 0 R "
                     f"/Resources << /Font << {schriftnamen} >> /XObject << {' '.join(namen)} >> >> >>".encode())
        kinder.append(f"{len(teile)} 0 R")
    teile[0] = b"<< /Type /Catalog /Pages 2 0 R /Lang (de-CH) >>"
    teile[1] = f"<< /Type /Pages /Kids [{' '.join(kinder)}] /Count {len(kinder)} >>".encode()
    aus, stellen = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"), []
    for i, teil in enumerate(teile, 1):
        stellen.append(len(aus))
        aus += f"{i} 0 obj\n".encode() + teil + b"\nendobj\n"
    anfang = len(aus)
    aus += f"xref\n0 {len(teile) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{s:010d} 00000 n \n".encode() for s in stellen)
    aus += f"trailer\n<< /Size {len(teile) + 1} /Root 1 0 R /Info 3 0 R >>\nstartxref\n{anfang}\n%%EOF\n".encode()
    return bytes(aus)


# ---------- Karte ----------

def einpassen(np, p, karte, normalen, lage):
    """Punkte (N x 2, vom Fahrzeug aus) auf die Karte schieben und drehen, Abstand zu den Wänden so klein wie möglich. Gibt die Lage oder None zurück."""
    x, y, a = lage
    for grenze in (350, 350, 250, 250, 160, 160, 110, 110, 80, 80):
        c, s = math.cos(a), math.sin(a)
        rel = np.column_stack((p[:, 0] * c + p[:, 1] * s, -p[:, 0] * s + p[:, 1] * c))
        q = rel + (x, y)
        weit = ((q[:, None] - karte[None]) ** 2).sum(2)
        i = weit.argmin(1)
        gut = weit[np.arange(len(q)), i] < grenze ** 2
        if gut.sum() < max(30, 0.4 * len(q)):
            return None
        n, fehlt = normalen[i[gut]], q[gut] - karte[i[gut]]
        r = (n * fehlt).sum(1)
        A = np.column_stack((n, n[:, 0] * rel[gut, 1] - n[:, 1] * rel[gut, 0]))      # Drehung im Uhrzeigersinn
        g = 1 / (1 + (r / 40) ** 2)                                                 # Ausreisser zählen wenig
        dx, dy, da = np.linalg.solve(A.T @ (A * g[:, None]) + np.diag((1.0, 1.0, 1e4)), -(A * g[:, None]).T @ r)
        x, y, a = x + float(dx), y + float(dy), a + float(da)
    return (x, y, a) if float(np.median(np.abs(r))) < 40 else None


def aufnahmen_ausrichten(aufnahmen):
    """Über einen langen Einsatz wandert die Ortung. Jede Aufnahme wird darum an die davor angelegt, gleiche Wände liegen dann aufeinander.
    aufnahmen: [(lage, punkte)] in der Reihenfolge der Zeit. Gibt die korrigierten Lagen zurück."""
    try:
        import numpy as np
    except ImportError:
        return [tuple(l) for l, _ in aufnahmen]
    neu, teile, vor = [], [], None
    for lage, punkte in aufnahmen:
        lage = tuple(lage)
        schaetzung = plus(neu[-1], ursprung_relativ(vor, lage)) if neu else lage
        p = np.asarray(punkte, float).reshape(-1, 2)
        p = p[np.argsort(np.arctan2(p[:, 0], p[:, 1]))]
        ergebnis = None
        if teile and len(p) >= 30:
            nah = sorted(range(len(teile)), key=lambda i: (i < len(teile) - 2, math.dist(neu[teile[i][2]][:2], schaetzung[:2])))[:8]
            ergebnis = einpassen(np, p, np.vstack([teile[i][0] for i in nah]), np.vstack([teile[i][1] for i in nah]), schaetzung)
            if ergebnis and (math.dist(ergebnis[:2], schaetzung[:2]) > 400 or abs(rund(ergebnis[2] - schaetzung[2])) > 0.35):
                ergebnis = None                      # so weit wandert sie zwischen zwei Aufnahmen nicht
        neu.append(ergebnis or schaetzung)
        vor = lage
        if len(p) >= 30:                             # Wandrichtung aus den Nachbarn, Kanten und Einzelpunkte fallen weg
            v = np.roll(p, -2, 0) - np.roll(p, 2, 0)
            lang = np.hypot(*v.T)
            ok = (lang > 5) & (lang < 400)
            if ok.sum() >= 20:
                x, y, a = neu[-1]
                c, s = math.cos(a), math.sin(a)
                dreh = np.array([[c, -s], [s, c]])
                n = np.column_stack((-v[ok, 1], v[ok, 0])) / lang[ok, None]
                teile.append((p[ok] @ dreh + (x, y), n @ dreh, len(neu) - 1))
    return neu


def ursprung_relativ(a, b):
    """Lage b von der Lage a aus gesehen: plus(a, ursprung_relativ(a, b)) == b."""
    dx, dy, c, s = b[0] - a[0], b[1] - a[1], math.cos(a[2]), math.sin(a[2])
    return dx * c - dy * s, dx * s + dy * c, rund(b[2] - a[2])


def karte_ausrichten(d):
    """Aufnahmen, Karten, Weg und Fotos eines langen Einsatzes in eine gemeinsame, ausgerichtete Karte legen (nur für die Zeichnung)."""
    alle = sorted((b for b in d["karten"] + d["bilder"] if len(b["punkte"]) > 5 and "t" in b), key=lambda b: b["t"])
    if len(alle) < 2:
        return
    zeiten, alt = [b["t"] for b in alle], [tuple(b["lage"]) for b in alle]
    neu = aufnahmen_ausrichten([(b["lage"], b["punkte"]) for b in alle])
    def lage(t, l):                                  # zwischen zwei Aufnahmen gleitend
        i = bisect.bisect_right(zeiten, t) - 1
        a, b = max(0, i), min(len(alle) - 1, i + 1)
        pa, pb = (plus(neu[k], ursprung_relativ(alt[k], l)) for k in (a, b))
        k = min(1.0, max(0.0, (t - zeiten[a]) / (zeiten[b] - zeiten[a]))) if zeiten[b] > zeiten[a] else 0.0
        return [pa[0] + (pb[0] - pa[0]) * k, pa[1] + (pb[1] - pa[1]) * k, pa[2] + rund(pb[2] - pa[2]) * k]
    for b, l in zip(alle, neu):
        b["lage"] = list(l)
    d["weg"] = [lage(p[T], (p[X], p[Y], math.radians(p[GRAD]))) for p in d["proben"] if p[X] is not None]
    d["fotos"] = [dict(f, karte=lage(f["t"], f["lage"])) for f in d["fotos"]]


def waende_bereinigen(waende, punkte):
    """Aus vielen Aufnahmen während der Fahrt: Linien ohne Messpunkte (Schattenkanten) und mehrfach gefundene Wände weglassen."""
    felder = {(int(p[0] // 60), int(p[1] // 60)) for p in punkte}
    def belegt(w):
        (ax, ay), (bx, by) = w["a"], w["b"]
        n = max(2, int(math.dist(w["a"], w["b"]) / 60))
        orte = [(int((ax + (bx - ax) * i / n) // 60), int((ay + (by - ay) * i / n) // 60)) for i in range(n + 1)]
        return sum(any((x + i, y + j) in felder for i in (-1, 0, 1) for j in (-1, 0, 1)) for x, y in orte) / len(orte)
    aus = []
    for w in sorted(waende, key=lambda w: -math.dist(w["a"], w["b"])):
        if belegt(w) < 0.7:
            continue
        for v in aus:
            lang = math.dist(v["a"], v["b"])
            ex, ey = (v["b"][0] - v["a"][0]) / lang, (v["b"][1] - v["a"][1]) / lang
            neben = [abs((p[0] - v["a"][0]) * ey - (p[1] - v["a"][1]) * ex) for p in (w["a"], w["b"])]
            entlang = [(p[0] - v["a"][0]) * ex + (p[1] - v["a"][1]) * ey for p in (w["a"], w["b"])]
            if max(neben) < 160 and min(neben) < 90 and min(entlang) > -120 and max(entlang) < lang + 120:
                break
        else:
            aus.append(w)
    return aus


def karte_vorbereiten(d):
    """Alle LiDAR-Punkte in der Karte der Fahrt: (Punkte mit Nummer des Standorts, Standorte, Grundriss)."""
    punkte, standorte = [], []
    g = d.get("gesamtkarte")
    if g and g["punkte"]:
        lage = tuple(g["lage"])
        orte = in_karte(lage, [(o["x"], o["y"]) for o in g["standorte"]]) if g["standorte"] else []
        standorte += [{"x": float(o[0]), "y": float(o[1]), "winkel": 0.0, "dicht": bool(k.get("dicht"))} for o, k in zip(orte, g["standorte"])]
        punkte += [(float(x), float(y), int(p[2])) for (x, y), p in zip(in_karte(lage, [p[:2] for p in g["punkte"]]), g["punkte"])]
        if scheiben := glas.der_karte(g["standorte"]):
            standorte[0]["glas"] = in_karte(lage, [e for l in scheiben for e in (l[:2], l[2:])]).reshape(-1, 4).tolist()
    for b in d["karten"] + ([] if g and g["punkte"] else d["bilder"]):
        if len(b["punkte"]) > 5:
            nr = len(standorte)
            standorte.append({"x": b["lage"][0], "y": b["lage"][1], "winkel": 0.0})
            punkte += [(float(x), float(y), nr) for x, y in in_karte(tuple(b["lage"]), b["punkte"])]
    return punkte, standorte, raumplan.grundriss(punkte, standorte)


def karte_zeichnen(s, kasten, punkte, standorte, g, weg=(), fotos=(), marken=(), blick=0.0, masse=True):
    """Karte im grössten passenden Massstab in den Kasten (x, y, b, h) zeichnen, Wände parallel zum Blatt. Gibt (Massstab, Drehung der Karte in Grad) zurück."""
    kx, ky, kb, kh = kasten
    w = -(g["winkel"] if g else 0.0)
    dreh = lambda p: raumplan._gedreht(p, w)
    alle = [dreh(p) + (p[2],) for p in punkte]
    orte = [dreh((o["x"], o["y"])) for o in standorte]
    weg = [dreh(p) for p in weg]
    waende = [(dreh(v["a"]), dreh(v["b"])) for v in g["waende"]] if g else []
    # Einzelne weit entfernte Punkte (Blick durch eine Tür) sollen die Karte nicht klein machen
    xs, ys = sorted(p[0] for p in alle), sorted(p[1] for p in alle)
    ab = len(xs) // 100
    if xs:
        xs, ys = xs[ab:len(xs) - ab], ys[ab:len(ys) - ab]
    fest = weg + orte + ([dreh(p) for p in g["ecken"]] if g and g["ecken"] else [])
    xs, ys = xs + [p[0] for p in fest] + [-400, 400], ys + [p[1] for p in fest] + [-400, 400]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    luft = 12 if masse and g else 4
    quer = (x1 - x0) > (y1 - y0) * 1.15 and kh > kb * 1.15 or (y1 - y0) > (x1 - x0) * 1.15 and kb > kh * 1.15
    if quer:                                         # hochkant liegende Räume drehen, damit die Karte gross wird
        dq = lambda p: (-p[1], p[0]) + tuple(p[2:])
        alle, orte, weg, waende = [dq(p) for p in alle], [dq(p) for p in orte], [dq(p) for p in weg], [(dq(a), dq(b)) for a, b in waende]
        x0, x1, y0, y1 = -y1, -y0, x0, x1
        w += 90
    stufen = (10, 15, 20, 25, 30, 40, 50, 75, 100, 150, 200, 300, 500)
    massstab = next((k for k in stufen if (x1 - x0) / k <= kb - 2 * luft and (y1 - y0) / k <= kh - 2 * luft), stufen[-1])
    SX = lambda x: kx + kb / 2 + (x - (x0 + x1) / 2) / massstab
    SY = lambda y: ky + kh / 2 + (y - (y0 + y1) / 2) / massstab
    ort = lambda p: (SX(p[0]), SY(p[1]))
    blatt = lambda p: ort(raumplan._gedreht(p, w))
    s.ausschnitt(kx, ky, kb, kh)
    for feld in g["sicht"] if g else []:
        s.flaeche([blatt(p) for p in feld], BODEN)
    raster = {(round(SX(p[0]) / 0.3), round(SY(p[1]) / 0.3)) for p in alle}
    if raster:
        s.punkte([(a * 0.3, b * 0.3) for a, b in raster], 0.32, HELL)
    for a, b in waende:
        s.zug([ort(a), ort(b)], 0.7, SCHWARZ)
    for l in glas.der_karte(standorte):
        s.zug([blatt(l[:2]), blatt(l[2:])], 1.2, raumplan.GLAS)
    s.ausschnitt_zu()
    if masse and g:
        for a, b, text in raumplan.masslinien(g, 6 * massstab):
            (ax, ay), (bx, by) = blatt(a), blatt(b)
            s.linie(ax, ay, bx, by, 0.2, GRAU)
            for px, py in ((ax, ay), (bx, by)):
                s.linie(px - 1, py - 1, px + 1, py + 1, 0.3, GRAU)
            if abs(bx - ax) > abs(by - ay):
                s.text((ax + bx) / 2, min(ay, by) - 4.0, text, 3.2, FETT, True)
            else:
                s.text(min(ax, bx) - 1.2, (ay + by) / 2, text, 3.2, FETT, True, 90)
    if weg:
        s.zug([ort(p) for p in weg], 0.7, BLAU)
        (ax, ay), (ex, ey) = ort(weg[0]), ort(weg[-1])
        if len(weg) > 1:
            s.scheibe(ax, ay, 1.9, (1, 1, 1))
            s.kreis(ax, ay, 1.5, 0.6, BLAU)
        a = blick - math.radians(w)                  # Pfeil: Blickrichtung am Ende
        vx, vy = math.sin(a), math.cos(a)
        form = lambda r: [(ex + r * 1.25 * vx, ey + r * 1.25 * vy), (ex - r * vx - r * 0.85 * vy, ey - r * vy + r * 0.85 * vx),
                          (ex - r * 0.5 * vx, ey - r * 0.5 * vy), (ex - r * vx + r * 0.85 * vy, ey - r * vy - r * 0.85 * vx)]
        s.flaeche(form(2.7), (1, 1, 1))
        s.flaeche(form(2.1), BLAU)
    belegt, nummern = [ort(weg[0]), ort(weg[-1])] if weg else [], []
    for liste, farbe in ((marken, GRAU), (fotos, SCHWARZ)):
        for text, p in liste:                        # Nummern neben Start, Ende und andere Nummern setzen, mit Strich zum Ort
            ox, oy = x, y = blatt(p)
            for i in range(60):
                if all(math.dist((x, y), q) >= 5 for q in belegt):
                    break
                r, w0 = 5.2 + 2.6 * (i // 8), math.radians(45 * i + 45)
                x, y = ox + r * math.sin(w0), oy + r * math.cos(w0)
            if (x, y) != (ox, oy):
                s.linie(ox, oy, x, y, 0.25, farbe)
                s.scheibe(ox, oy, 0.5, farbe)
            belegt.append((x, y))
            nummern.append((x, y, text, farbe))
    for n in nummern:
        s.nummer(*n)
    return massstab, w


def massstab_zeichnen(s, x, y, massstab, w=None):
    """Massstab links, rechts die Richtung der Achsen x und y (w: so weit ist die Karte gedreht)."""
    schritt = next(k for k in (100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000) if k / massstab >= 16)
    s.linie(x, y, x + schritt / massstab, y, 0.5, SCHWARZ)
    for k in (x, x + schritt / massstab):
        s.linie(k, y - 0.9, k, y + 0.9, 0.3, SCHWARZ)
    s.text(x + schritt / massstab + 2, y - 1, f"{schritt / 1000:g} m".replace(".", ",") + f"   (Massstab 1:{massstab})", KLEIN)
    if w is not None:
        ox, oy = x + INNEN - 12, y + 4
        for name, p in (("x", (1.0, 0.0)), ("y", (0.0, 1.0))):
            vx, vy = raumplan._gedreht(p, w)
            s.pfeil(ox, oy, ox + 7 * vx, oy + 7 * vy)
            s.text(ox + 9.6 * vx, oy + 9.6 * vy - 0.9, name, KLEIN, KURSIV, True)


# ---------- Diagramme ----------

def stufen(unten, oben, n=4):
    """Runde Werte für eine Achse."""
    spanne = max(1e-9, oben - unten)
    roh = spanne / n
    zehner = 10 ** math.floor(math.log10(roh))
    schritt = next(k * zehner for k in (1, 2, 2.5, 5, 10) if k * zehner >= roh)
    a, b = math.floor(unten / schritt + 1e-9), math.ceil(oben / schritt - 1e-9)
    return [i * schritt for i in range(a, max(b, a + 1) + 1)]


def zeitstufen(dauer):
    schritt = next((k for k in (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1200) if dauer / k <= 9), 1800)
    return [i * schritt for i in range(int(dauer // schritt) + 1)]


def ausgeduennt(werte, n=350):
    """Je Zeitabschnitt kleinster und grösster Wert, damit keine Spitze verschwindet. None unterbricht die Linie."""
    if len(werte) <= 2 * n:
        return werte
    aus, gross = [], len(werte) / n
    for i in range(n):
        teil = werte[int(i * gross):int((i + 1) * gross)]
        gut = [w for w in teil if w[1] is not None]
        if not gut:
            aus.append(teil[0])
            continue
        aus += sorted({min(gut, key=lambda w: w[1]), max(gut, key=lambda w: w[1])})
    return aus


def diagramm(s, y, h, titel, einheit, reihen, dauer, schritte, grenzen=(), unten=None, oben=None, achse=None, zeitachse=False):
    """Messgrössen über der Zeit. reihen: [(Name, [(s, Wert oder None)])], höchstens zwei."""
    x, b = RAND + 13, INNEN - 13
    X_ = lambda t: x + b * min(1.0, t / max(1.0, dauer))
    buchstabe, _, rest = titel.partition(" ")
    s.text(x, y + h + 1.6, buchstabe, KLEIN, FETT)
    s.text(x + s.textbreite(buchstabe, KLEIN, FETT) + 1.2, y + h + 1.6, rest, KLEIN)
    s.text(RAND + 3, y + h / 2, einheit, KLEIN, NORMAL, True, 90)
    for i, st in enumerate(schritte):
        if i % 2 == 0 and len(schritte) > 1:
            s.rechteck(X_(st["ab"]), y, max(0.1, X_(st["bis"]) - X_(st["ab"])), h, FLAECHE)
    if len(reihen) > 1:                                       # Legende rechts oben
        rx = x + b
        for (name, _), farbe, strich in reversed(list(zip(reihen, (BLAU, ORANGE), (None, 0.9)))):
            rx -= s.textbreite(name, 2.8)
            s.text(rx, y + h + 1.6, name, 2.8)
            s.zug([(rx - 7, y + h + 2.5), (rx - 1.5, y + h + 2.5)], 0.45, farbe, strich)
            rx -= 11
    zahlen = [w for _, werte in reihen for _, w in werte if w is not None]
    if zahlen:
        achse = achse or stufen(min(zahlen) if unten is None else unten, max(max(zahlen), *(g for g, _ in grenzen), -1e9) if oben is None else oben, 3 if h < 25 else 4)
        Y_ = lambda w: y + h * (min(max(w, achse[0]), achse[-1]) - achse[0]) / (achse[-1] - achse[0])
        komma = 1 if any(abs(a - round(a)) > 1e-6 for a in achse) else 0
        for a in achse:
            s.linie(x, Y_(a), x + b, Y_(a), 0.12, LINIE)
            s.linie(x, Y_(a), x + 1.2, Y_(a), 0.2, SCHWARZ)
            s.text(x - 1.2, Y_(a) - 0.9, zahl(a, komma), 2.7, rechts=True)
        for g, text in grenzen:                               # die Sperre liegt tiefer, ihr Name steht darum unter der Linie
            s.zug([(x, Y_(g)), (x + b, Y_(g))], 0.25, ROT, 1.2)
            s.text(x + b - 0.8, Y_(g) + (-2.4 if text == "Sperre" else 0.7), text, 2.5, KURSIV, rechts=True)
        for (_, werte), farbe, strich in zip(reihen, (BLAU, ORANGE), (None, 0.9)):
            teil = []
            for t, w in ausgeduennt(werte) + [(0, None)]:
                if w is None:
                    if len(teil) == 1:
                        s.scheibe(*teil[0], 0.4, farbe)
                    s.zug(teil, 0.4, farbe, strich)
                    teil = []
                else:
                    teil.append((X_(t), Y_(w)))
    else:
        s.text(x + b / 2, y + h / 2 - 1, "keine Messwerte", KLEIN, KURSIV, True)
    for t in zeitstufen(dauer):
        s.linie(X_(t), y, X_(t), y + 1.2, 0.2, SCHWARZ)
        if zeitachse:
            s.text(X_(t), y - 3.6, f"{int(t) // 60}:{int(t) % 60:02d}", 2.7, mitte=True)
    s.rechteck(x, y, b, h, None, SCHWARZ, 0.2)
    if zeitachse:
        s.text(x + b / 2, y - 7.8, "Zeit seit Beginn in min:s", KLEIN, mitte=True)


def spalte(proben, i, teiler=1.0):
    """[(Zeit, Wert)] einer Spalte. Ältere Rohdaten haben die hinteren Spalten nicht."""
    return [(p[T], p[i] / teiler if len(p) > i and isinstance(p[i], (int, float)) else None) for p in proben]


def tempo_verlauf(proben, fenster=0.7):
    """Tempo in cm/s aus der gefahrenen Strecke, über ein kurzes Zeitfenster gemittelt."""
    aus, j = [], 0
    for i, p in enumerate(proben):
        while proben[j][T] < p[T] - fenster and j < i:
            j += 1
        dt = p[T] - proben[j][T]
        steht = not p[LINKS] and not p[RECHTS]
        aus.append((p[T], 0.0 if steht or not dt else (p[WEG] - proben[j][WEG]) / dt / 10))
    return aus


def ohne_sprung(werte):
    """Die Blickrichtung springt von 180 auf -180 Grad. Dort die Linie unterbrechen statt quer durchzuziehen."""
    aus = []
    for t, w in werte:
        if aus and w is not None and aus[-1][1] is not None and abs(w - aus[-1][1]) > 180:
            aus.append((t, None))
        aus.append((t, w))
    return aus


def statistik(werte, dauer):
    """(n, kleinster, Mittel, grösster, Standardabweichung). Mittel und Abweichung sind nach Zeit gewichtet, weil im Stand seltener gemessen wird."""
    paare = []
    for i, (t, w) in enumerate(werte):
        if w is not None:
            paare.append((w, max(1e-3, min(2.0, (werte[i + 1][0] if i + 1 < len(werte) else max(dauer, t + PROBE_S)) - t))))
    if not paare:
        return None
    summe = sum(g for _, g in paare)
    mittel = sum(w * g for w, g in paare) / summe
    return len(paare), min(w for w, _ in paare), mittel, max(w for w, _ in paare), math.sqrt(sum(g * (w - mittel) ** 2 for w, g in paare) / summe)


# ---------- Bericht ----------

def vorzeichen(wert, stellen=0):
    text = zahl(wert, stellen)
    return text if wert < 0 and float(f"{wert:.{stellen}f}") else "±0" if not float(f"{wert:.{stellen}f}") else "+" + text


def uhr(t):
    return f"{int(max(0, t)) // 60}:{int(max(0, t)) % 60:02d}"


class Bericht:
    def __init__(self, d):
        self.d = d
        self.seiten, self.inhalt = [], []
        self.zeit = datetime.fromisoformat(d["zeit"])
        self.y = 0.0
        self.abb = self.tab = self.kap = self.unter = 0
        self.dauer = d["dauer_s"]
        self.vermessen = d.get("eingemessen") or {}
        self.art = d.get("art")
        self.ganz = self.art in ("einsatz", "hand")       # Abschnitte statt Schritte, nicht nur selbständig gefahren
        self.wort = "Abschnitt" if self.ganz else "Schritt"

    # ----- Satz -----

    @property
    def s(self):
        return self.seiten[-1]

    def seite(self):
        s = Seite()
        self.seiten.append(s)
        s.text(RAND, HOEHE - 18, s.kuerzen(f"Messbericht  |  {self.d['name']}", 105, KLEIN, KAPITAELCHEN), KLEIN, KAPITAELCHEN)
        s.text(BREITE - RAND, HOEHE - 18, ("Simulation  |  " if self.d["simulation"] else "") + f"{self.zeit:%d.%m.%Y, %H:%M}", KLEIN, KAPITAELCHEN, rechts=True)
        s.linie(RAND, HOEHE - 20, BREITE - RAND, HOEHE - 20, 0.2)
        self.y = OBEN
        return s

    def platz(self, h):
        if self.y - h < UNTEN:
            self.seite()

    def kapitel(self, titel, anhang=False, platz=38):
        self.kap, self.unter = self.kap + 1, 0
        nr = self.nr = chr(64 + self.kap - 4) if anhang else str(self.kap)
        self.y -= 4 if self.y < OBEN else 0
        self.platz(platz)
        self.s.text(RAND, self.y, nr, 4.7, FETT)
        self.s.text(RAND + 8, self.y, titel, 4.7, FETT)
        self.inhalt.append((0, nr, titel, len(self.seiten)))
        self.y -= 7.5

    def abschnitt(self, titel, platz=30):
        self.unter += 1
        nr = f"{self.nr}.{self.unter}"
        self.y -= 2.5 if self.y < OBEN else 0
        self.platz(platz)
        self.s.text(RAND, self.y, nr, 3.9, FETT)
        self.s.text(RAND + 10, self.y, titel, 3.9, FETT)
        self.inhalt.append((1, nr, titel, len(self.seiten)))
        self.y -= 6.2

    def absatz(self, text, gross=GROSS, zeile=ZEILE):
        """Blocksatz über die ganze Breite."""
        zeilen = self.s.umbruch(text, INNEN, gross)
        self.platz(min(2, len(zeilen)) * zeile)
        for i, z in enumerate(zeilen):
            self.platz(0)
            luecken = z.count(" ")
            rest = (INNEN - self.s.textbreite(z, gross)) / luecken if luecken and i < len(zeilen) - 1 else 0
            self.s.text(RAND, self.y, z, gross, sperren=rest if rest < 2.2 else 0)
            self.y -= zeile
        self.y -= 1.6

    def beschriftung(self, art, nr, text):
        """«Abbildung 3: Text» zentriert, bei mehreren Zeilen im Blocksatz unter dem Anfang."""
        s, kopf = self.s, f"{art} {nr}:"
        b0 = s.textbreite(kopf, KLEIN, FETT) + 1.2
        zeilen = s.umbruch(text, INNEN - b0 - 8, KLEIN)
        x = BREITE / 2 - (b0 + max(s.textbreite(z, KLEIN) for z in zeilen)) / 2
        s.text(x, self.y, kopf, KLEIN, FETT)
        for z in zeilen:
            s.text(x + b0, self.y, z, KLEIN)
            self.y -= 4.0

    def abbildung(self, text):
        self.abb += 1
        self.beschriftung("Abbildung", self.abb, text)
        self.y -= 4

    def tabelle(self, titel, spalten, zeilen):
        """spalten: [(Kopf, Breite, Ausrichtung l/r/m)]. Eine Zeile, die nur aus einem Text besteht, ist eine Zwischenzeile."""
        self.tab += 1
        breite = sum(b for _, b, _ in spalten)
        x0, hoch = RAND + (INNEN - breite) / 2, 3.9
        def zeile(felder, art=NORMAL):
            x, davor = x0, "l"
            for f, (_, b, aus) in zip(felder, spalten):
                links = 5 if davor == "r" else 1             # Abstand zu einer rechtsbündigen Spalte
                davor = aus
                for i, t in enumerate(f):
                    self.s.text(x + (b - 1 if aus == "r" else b / 2 if aus == "m" else links), self.y - i * hoch, t, KLEIN, art, aus == "m", rechts=aus == "r")
                x += b
        def kopf():
            self.s.linie(x0, self.y + 1.2, x0 + breite, self.y + 1.2, 0.35)
            self.y -= 3.6
            felder = [self.s.umbruch(n, b - 2, KLEIN, FETT) for n, b, _ in spalten]
            zeile(felder, FETT)
            self.y -= (max(len(f) for f in felder) - 1) * hoch + 2
            self.s.linie(x0, self.y, x0 + breite, self.y, 0.18)
            self.y -= 4.4
        felder = [z if isinstance(z, str) else [self.s.umbruch(t, b - (6 if i and aus == "l" and spalten[i - 1][2] == "r" else 2), KLEIN)
                                                for i, (t, (_, b, aus)) in enumerate(zip(z, spalten))] for z in zeilen]
        hoehen = [hoch if isinstance(f, str) else max(len(t) for t in f) * hoch for f in felder]
        ganz = sum(hoehen) + 1.1 * len(hoehen) + 22
        self.y -= 1
        self.platz(ganz if ganz < 120 else 40)               # kurze Tabellen nicht trennen
        self.beschriftung("Tabelle", self.tab, titel)
        kopf()
        for z, h in zip(felder, hoehen):
            if self.y - h + 2 < UNTEN:
                self.s.linie(x0, self.y + 2.4, x0 + breite, self.y + 2.4, 0.35)
                self.seite()
                self.s.text(BREITE / 2, self.y, f"Fortsetzung von Tabelle {self.tab}", KLEIN, KURSIV, True)
                self.y -= 4
                kopf()
            if isinstance(z, str):
                self.s.text(x0 + 1, self.y, z, KLEIN, KURSIV)
            else:
                zeile(z)
            self.y -= h + 1.1
        self.s.linie(x0, self.y + 2.6, x0 + breite, self.y + 2.6, 0.35)
        self.y -= 5

    # ----- Aufbau -----

    def alles(self):
        d = self.d
        if self.ganz:
            karte_ausrichten(d)
        self.punkte, self.standorte, self.g = karte_vorbereiten(d)
        if self.ganz and self.g and not d["gesamtkarte"]:
            self.g["waende"] = waende_bereinigen(self.g["waende"], self.punkte)
        self.werte_vorbereiten()
        self.titelblatt()
        ort = self.verzeichnis_platz()
        self.ablauf()
        self.messeinrichtung()
        self.ergebnisse()
        self.unsicherheit()
        self.anhang()
        self.verzeichnis(*ort)
        n = len(self.seiten)
        for i, s in enumerate(self.seiten, 1):
            s.text(BREITE / 2, 14, f"{i} / {n}", KLEIN, mitte=True)
        return pdf_zusammensetzen(self.seiten, f"Messbericht {d['name']} {self.zeit:%d.%m.%Y %H:%M}")

    def werte_vorbereiten(self):
        """Alles, was an mehreren Stellen im Bericht steht."""
        d, proben = self.d, self.d["proben"]
        self.tempo = tempo_verlauf(proben)
        self.fahrend = [(t, v if v > 0 else None) for t, v in self.tempo]
        self.vorne, self.hinten, self.nah = spalte(proben, VORNE, 10), spalte(proben, HINTEN, 10), spalte(proben, NAH, 10)
        self.leistung = spalte(proben, LEISTUNG)
        self.energie = sum(w * min(2.0, b[0] - a[0]) for a, b in zip(self.leistung, self.leistung[1:]) for w in [a[1]] if w is not None) / 3600
        akku = [w for _, w in spalte(proben, AKKU) if w is not None]
        self.akku = (akku[0], akku[-1]) if akku else None
        self.gut = all(t["ok"] for t in d["teile"])
        # Massgenauigkeit: Soll und Ist je Schritt
        self.genau = []
        for i, st in enumerate(d["schritte"], 1):
            soll, rest = st.get("soll"), st.get("rest")
            if st["art"] in ("fahren", "drehen") and soll is not None and rest is not None:
                self.genau.append((i, st["text"], "cm" if st["art"] == "fahren" else "°", soll, soll - rest, -rest, "LiDAR" if st.get("nachgemessen") else "geschätzt"))
            elif st["art"] == "bis_hindernis" and soll is not None and st.get("abstand_mm") is not None:
                ist = round(st["abstand_mm"] / 10)
                self.genau.append((i, st["text"], "cm", soll, ist, ist - soll, "LiDAR"))
        self.zurueck = next((int(m[1]) for e in reversed(d["ereignisse"]) for m in [re.search(r"laut LiDAR (\d+) cm daneben", e["text"])] if m), None)
        if self.zurueck is not None:
            nr = next((i for i, st in reversed(list(enumerate(d["schritte"], 1))) if st["art"] == "rueckkehr"), len(d["schritte"]))
            self.genau.append((nr, "Rückkehr, Abstand zum Startpunkt", "cm", 0, self.zurueck, self.zurueck, "LiDAR"))
        # Raummasse je Karte
        self.raeume = []
        if self.g and (d["gesamtkarte"] or len(d["karten"]) != 1):
            self.raeume.append(("Gesamte Fahrt", self.g, len(self.punkte), None, None))
        self.einzeln = []
        for i, k in enumerate(d["karten"]):
            punkte = [(float(a), float(b), 0) for a, b in k["punkte"]]
            g = raumplan.grundriss(punkte, [{"x": 0.0, "y": 0.0, "winkel": 0.0}])
            self.einzeln.append((k, punkte, g))
            if g:
                self.raeume.append((f"Karte {chr(65 + i % 26)}", g, len(punkte), k["umdrehungen"], k["streuung_mm"]))

    # ----- Titelseite -----

    def zusammenfassung(self):
        d = self.d
        saetze = self.zusammenfassung_einsatz() if self.ganz else [f"Das Fahrzeug führte am {self.zeit:%d.%m.%Y} um {self.zeit:%H:%M} Uhr {'in der Simulation ' if d['simulation'] else ''}selbständig «{d['name']}» aus."]
        n = len(d["schritte"])
        if self.ganz:
            pass
        elif self.gut:
            saetze.append(f"{'Der einzige Schritt wurde' if n == 1 else f'Alle {n} Schritte wurden'} in {dauer_text(self.dauer)} abgeschlossen.")
        else:
            saetze.append(f"Die Fahrt dauerte {dauer_text(self.dauer)} und wurde nicht vollständig ausgeführt.")
        tempo = statistik(self.fahrend, self.dauer)
        if d["weg_mm"] >= 100:
            saetze.append(f"{'Das Fahrzeug' if self.ganz else 'Es'} legte dabei {zahl(d['weg_mm'] / 1000, 2)} m zurück" + (f", im Fahren im Mittel mit {zahl(tempo[2])} cm/s." if tempo else "."))
        warm = statistik(spalte(d["proben"], CPU), self.dauer)
        if warm:
            saetze.append(f"Der Raspberry Pi war im Mittel {zahl(warm[2])} °C und höchstens {zahl(warm[3])} °C warm.")
        if self.g and self.g["laenge_mm"]:
            saetze.append(f"Aus den LiDAR-Daten ergibt sich ein Raum von {raumplan.meter(self.g['laenge_mm'])} m × {raumplan.meter(self.g['breite_mm'])} m.")
        weg = [abs(g[5]) for g in self.genau if g[2] == "cm" and not g[1].startswith("Rückkehr")]
        if weg:
            saetze.append(f"Die Strecken und Abstände wichen höchstens {zahl(max(weg))} cm vom Sollwert ab.")
        if self.zurueck is not None:
            saetze.append(f"Nach der Rückkehr stand das Fahrzeug {self.zurueck} cm neben dem Startpunkt.")
        return " ".join(saetze)

    def zusammenfassung_einsatz(self):
        d = self.d
        von = f"am {self.zeit:%d.%m.%Y} um {self.zeit:%H:%M} Uhr{' in der Simulation' if d['simulation'] else ''}"
        saetze = [f"Der Einsatz «{d['name']}» begann {von} und dauert{'' if d.get('laeuft') else 'e'} {'bis jetzt ' if d.get('laeuft') else ''}{dauer_text(self.dauer)}."
                  if self.art == "einsatz" else f"Diese Fahrt von Hand begann {von} und dauerte {dauer_text(self.dauer)}."]
        zeiten = {k: sum(s["bis"] - s["ab"] for s in d["schritte"] if s["art"] in arten)
                  for k, arten in (("von Hand", ("hand",)), ("selbständig", ("automation", "erkunden", "rueckkehr")), ("im Stillstand", ("stand",)))}
        teile = [f"{dauer_text(t)} {k}" for k, t in zeiten.items() if t >= 1]
        if len(teile) > 1:
            saetze.append("Davon entfallen " + ", ".join(teile[:-1]) + " und " + teile[-1] + ".")
        return saetze

    def titelblatt(self):
        d = self.d
        s = Seite()
        self.seiten.append(s)
        y = HOEHE - 28
        s.text(RAND, y, "Interdisziplinäre Projektarbeit (IDPA)", GROSS, KAPITAELCHEN)
        s.text(RAND, y - 5.2, "Erkundungsfahrzeug mit LiDAR", GROSS, KAPITAELCHEN)
        s.linie(RAND, y - 9, BREITE - RAND, y - 9, 0.35)
        logo.pdf(s, BREITE - RAND, y + 7, 13.5)
        if d["simulation"]:
            s.text(BREITE - RAND, y - 14, "SIMULATION, ohne echtes Fahrzeug", GROSS, FETT, rechts=True)
        y -= 30
        s.text(RAND, y, "Messbericht", 4.2, KAPITAELCHEN)
        titel = s.umbruch(d["name"], INNEN, 8.2, FETT)[:2]
        for z in titel:
            y -= 9
            s.text(RAND, y, z, 8.2, FETT)
        y -= 7
        s.text(RAND, y, {"einsatz": "Ganzer Einsatz", "hand": "Von Hand gesteuerte Fahrt"}.get(self.art, "Selbständige Fahrt") + ", vom Fahrzeug aufgezeichnet und ausgewertet", GROSS)
        y -= 9
        s.linie(RAND, y, BREITE - RAND, y, 0.35)
        y -= 5.5
        zeilen = [("Gruppe", "1"), ("Datum", f"{self.zeit:%d.%m.%Y, %H:%M} Uhr"), ("Einsatz", d["einsatz"] or "ohne Einsatz"),
                  ("Programmversion", str(d["version"]))]
        if self.ganz:
            zeilen += [(n, " ".join(d[k].split())) for n, k in (("Objekt, Ort", "objekt"), ("Bedienung", "bediener"), ("Notiz", "notiz")) if d.get(k)]
        zeilen.append(("Ausgang", "Zwischenstand" if d.get("laeuft") else "Abgeschlossen" if self.gut else "Nicht vollständig"))
        for name, wert in zeilen:
            s.text(RAND, y, name, GROSS, KAPITAELCHEN)
            s.text(RAND + 40, y, s.kuerzen(wert, INNEN - 40), GROSS, FETT if name == "Ausgang" else NORMAL)
            y -= 5.2
        for t in d["teile"]:
            for z in s.umbruch(t["text"], INNEN - 40):
                s.text(RAND + 40, y, z)
                y -= ZEILE
        s.linie(RAND, y + 1.4, BREITE - RAND, y + 1.4, 0.35)
        self.y = y - 9
        s.text(RAND, self.y, "Zusammenfassung", 4.7, FETT)
        self.y -= 7
        self.absatz(self.zusammenfassung())
        tempo, vorne = statistik(self.fahrend, self.dauer), statistik(self.vorne, self.dauer)
        zeilen = [["Dauer", dauer_text(self.dauer)], ["Gefahrene Strecke", f"{zahl(d['weg_mm'] / 1000, 2)} m"]]
        if tempo:
            zeilen.append(["Tempo im Fahren, Mittel und höchster Wert", f"{zahl(tempo[2])} und {zahl(tempo[3])} cm/s"])
        if vorne:
            zeilen.append(["Kleinster Abstand vorne", f"{zahl(vorne[1])} cm"])
        if self.g:
            zeilen.append(["Einsehbare Fläche", f"{zahl(self.g['flaeche_m2'], 1)} m²"])
        warm = statistik(spalte(d["proben"], CPU), self.dauer)
        if warm:
            zeilen.append(["Temperatur des Raspberry Pi, Mittel und höchster Wert", f"{zahl(warm[2])} und {zahl(warm[3])} °C"])
        zeilen.append(["Fotos und gemessene LiDAR-Karten", f"{len(d['fotos'])} und {len(d['karten'])}"])
        if self.akku:
            zeilen.append(["Akku am Anfang und am Ende, geschätzt", f"{zahl(self.akku[0])} % und {zahl(self.akku[1])} %"])
        self.tabelle("Wichtigste Ergebnisse", [("Grösse", 84, "l"), ("Wert", 45, "r")], zeilen)

    def verzeichnis_platz(self):
        """Inhaltsverzeichnis oben auf Seite 2. Die Seitenzahlen kommen erst am Schluss dazu."""
        d = self.d
        zeilen = 12 + bool(self.genau) + bool(self.raeume) + bool(d["karten"]) + bool(d["fotos"])
        s = self.seite()
        ort = s, self.y
        self.y -= 2.5 + zeilen * 4.6 + 6 * 1.8 + 6
        return ort

    def verzeichnis(self, s, y):
        s.text(RAND, y, "Inhaltsverzeichnis", 4.7, FETT)
        y -= 2.5
        for tiefe, nr, titel, seite in self.inhalt:
            y -= 4.6 + (1.8 if not tiefe else 0)
            art, x = (NORMAL, RAND + 7) if tiefe else (FETT, RAND)
            s.text(x, y, nr, GROSS, art)
            s.text(x + (9 if tiefe else 7), y, titel, GROSS, art)
            s.text(BREITE - RAND, y, str(seite), GROSS, art, rechts=True)
            if tiefe:
                ab = x + 9 + s.textbreite(titel, GROSS) + 3
                for i in range(int(ab // 2.4) + 1, int((BREITE - RAND - 8) // 2.4)):
                    s.text(i * 2.4, y, ".", GROSS)

    # ----- 1 Aufgabe -----

    def ablauf(self):
        d = self.d
        self.kapitel("Aufgabe und Ablauf")
        self.absatz((f"Tabelle {self.tab + 1} teilt die Aufzeichnung in Abschnitte. Ein neuer Abschnitt beginnt, wenn die Art der Steuerung wechselt oder das "
                     f"Fahrzeug länger als {zahl(PAUSE_S)} s stillsteht. Die Zeit zählt ab dem Beginn. " if self.ganz else
                     f"Tabelle {self.tab + 1} zeigt die Schritte in der Reihenfolge, in der das Fahrzeug sie ausgeführt hat. Die Zeit zählt ab dem Start. ")
                    + "Die Strecke zählt vorwärts und rückwärts zusammen, die Drehung ist die Blickrichtung am Ende minus die am Anfang des " + self.wort + "s.")
        mehrere = any((s["runde"] or 1) > 1 for s in d["schritte"])
        zeilen = []
        for i, s in enumerate(d["schritte"], 1):
            zeilen.append([str(i), s["text"] + (f" (Durchgang {s['runde']})" if mehrere and s["runde"] else ""), uhr(s["ab"]), f"{zahl(s['bis'] - s['ab'], 1)}",
                           zahl(s["weg_mm"] / 10) if s["weg_mm"] >= 50 else "–", vorzeichen(s["grad"]) if abs(s["grad"]) >= 3 else "–"])
        self.tabelle("Abschnitte der Aufzeichnung" if self.ganz else "Ausgeführte Schritte", [("Nr.", 10, "m"), (self.wort, 70, "l"), ("Beginn in min:s", 19, "r"), ("Dauer in s", 18, "r"),
                                              ("Strecke in cm", 20, "r"), ("Drehung in Grad", 21, "r")], zeilen)
        satz = "Bei der Drehung bedeutet Plus nach rechts und Minus nach links."
        if self.ganz and any(s["art"] in ("automation", "erkunden") for s in d["schritte"]):
            satz += " Zu jeder selbständigen Fahrt gibt es zusätzlich einen eigenen Messbericht mit allen Schritten."
        elif any("LiDAR eingemessen" in e["text"] for e in d["ereignisse"]):
            satz += (" Vor dem ersten Fahrschritt fuhr das Fahrzeug kurz vor und zurück, um die Ausrichtung des LiDAR zu messen. "
                     "Dieser Weg ist in der Strecke enthalten.")
        self.absatz(satz)

    # ----- 2 Messeinrichtung -----

    def messeinrichtung(self):
        d = self.d
        self.kapitel("Messeinrichtung und Verfahren")
        self.abschnitt("Messgrössen")
        self.absatz(f"Tabelle {self.tab + 1} nennt zu jeder Grösse die Quelle. Gemessen wird im Fahren alle {zahl(PROBE_S, 1)} s, im Stand jede Sekunde"
                    + (", in langen Aufzeichnungen später seltener. " if len(d["proben"]) > PROBEN_VOLL else ". ") +
                    f"Insgesamt sind es {len(d['proben'])} Messreihen.")
        self.tabelle("Messgrössen und ihre Herkunft", [("Grösse", 42, "l"), ("Quelle", 72, "l"), ("Art", 40, "l")], [
            ["Abstand, Karte", "LiDAR D500 (STL-19P), 360°", "gemessen"],
            ["Ort, Strecke, Drehung", "Vergleich aufeinanderfolgender LiDAR-Bilder, dazwischen Stellsignale der Motorregler", "gemessen, kurz geschätzt"],
            ["Tempo", "Strecke durch Zeit, über 0,7 s gemittelt", "berechnet"],
            ["Stellsignal links, rechts", "Ausgabe des Raspberry Pi an die Motorregler", "vorgegeben"],
            ["Akkustand, Leistung", "Modell aus Grundlast und Stellsignalen", "geschätzt"],
            ["WLAN, Temperatur", "Raspberry Pi 5", "gemessen"]])
        front, heck = self.vermessen.get("front"), self.vermessen.get("heck")
        self.absatz("Der Abstand vorne ist der nächste Messpunkt im Bereich ±15° um die Fahrtrichtung, der Abstand hinten dasselbe nach hinten. "
                    + ("Beide zählen ab Front und Heck des Fahrzeugs. " if front and heck else
                       f"{'Beide zählen' if not front and not heck else 'Der Abstand vorne zählt' if not front else 'Der Abstand hinten zählt'} ab der Mitte des LiDAR, weil "
                       f"{'Front und Heck' if not front and not heck else 'die Front' if not front else 'das Heck'} noch nicht eingemessen {'sind' if not front and not heck else 'ist'}. ")
                    + "Das nächste Hindernis rundum zählt immer ab der Mitte des LiDAR.")
        self.abschnitt("Einstellungen", 45)
        self.tabelle("Einstellungen am Anfang der Aufzeichnung" if self.ganz else "Einstellungen während der Fahrt", [("Einstellung", 58, "l"), ("Wert", 96, "l")],
                     [list(e) for e in d["einstellungen"]] + [["Programmversion", str(d["version"])]])
        self.abschnitt("Auswertung")
        self.absatz("Der Ursprung des Koordinatensystems ist der Startpunkt. Die Achse y zeigt in die Blickrichtung am Start, x nach rechts. "
                    "Winkel zählen im Uhrzeigersinn. Wände sind Geraden durch die Messpunkte, die Raummasse sind die Abstände gegenüberliegender Wände. "
                    "Mittelwert und Standardabweichung sind nach der Zeit gewichtet, weil im Stand seltener gemessen wird.")

    # ----- 3 Ergebnisse -----

    def ergebnisse(self):
        d = self.d
        self.kapitel("Ergebnisse", platz=185)
        self.karte_und_weg()
        if self.g and d["gesamtkarte"]:
            self.grundriss()
        if self.genau:
            self.fahrgenauigkeit()
        if self.raeume and (d["karten"] or not d["gesamtkarte"]):       # sonst stehen die Masse schon beim Grundriss
            self.raummasse()
        if d["karten"]:
            self.lidarkarten()
        self.verlauf()
        self.auswertung()
        if d["fotos"]:
            self.fotos()

    def karte_und_weg(self):
        d = self.d
        self.abschnitt("Karte und gefahrener Weg", 125)
        weg = [tuple(p[:2]) for p in d["weg"]] if "weg" in d else [(p[X], p[Y]) for p in d["proben"] if p[X] is not None]
        if not self.punkte and len(weg) < 2:
            self.absatz("Für diese Fahrt sind keine LiDAR-Daten aufgezeichnet.")
            return
        letzte = next((p for p in reversed(d["proben"]) if p[X] is not None), None)
        self.absatz(f"Abbildung {self.abb + 1} zeigt die Messpunkte des LiDAR, die daraus bestimmten Wände und den Weg des Fahrzeugs."
                    + (f" Am Ende stand es bei x = {zahl(letzte[X] / 1000, 2)} m und y = {zahl(letzte[Y] / 1000, 2)} m, gedreht um {vorzeichen(letzte[GRAD])}°." if letzte else ""))
        h = min(150, self.y - UNTEN - 24)
        marken = [(chr(65 + i % 26), k["lage"][:2]) for i, k in enumerate(d["karten"])]
        fotos = [(str(i), k.get("karte", k["lage"])[:2]) for i, k in enumerate(d["fotos"], 1)]
        s = self.s
        self.y -= h - 2
        m, w = karte_zeichnen(s, (RAND, self.y, INNEN, h), self.punkte, self.standorte, self.g, weg, fotos[:40], marken, d["weg"][-1][2] if d.get("weg") else math.radians(letzte[GRAD]) if letzte else 0.0)
        self.y -= 6
        massstab_zeichnen(s, RAND, self.y, m, w)
        self.y -= 6
        self.legende(s, self.y, bool(weg), bool(fotos), bool(marken), bool(glas.der_karte(self.standorte)))
        self.y -= 7
        self.abbildung("Karte in der Draufsicht mit gefahrenem Weg")

    def grundriss(self):
        """Die gleiche Karte ohne Weg, dafür mit allen Massen. Auch darin misst die App."""
        plan = raumplan.Plan(self.punkte, self.standorte, self.g)
        zeilen = einsatzkarte.zeilen(plan, ())
        self.abschnitt("Grundriss mit Massen", 170)
        self.absatz(f"Abbildung {self.abb + 1} zeigt die Wände im Massstab. Die blauen Linien sind lichte Masse von Wand zu Wand durch die Standorte des Fahrzeugs, "
                    f"grau steht die Länge der Wände. Tabelle {self.tab + 1} fasst die Masse zusammen. In der App lassen sich im Grundriss weitere Strecken messen.")
        s, luft = self.s, 14
        h = min(190, self.y - UNTEN - 24)
        m, quer = plan.massstab(INNEN - 2 * luft, h - 2 * luft, einsatzkarte.STUFEN)
        h = min(h, ((plan.x1 - plan.x0) if quer else (plan.y1 - plan.y0)) / m + 2 * luft)
        self.y -= h - 2
        s.ausschnitt(RAND, self.y, INNEN, h)
        plan.lage((RAND + luft, self.y + luft, INNEN - 2 * luft, h - 2 * luft), m, quer)
        plan.zeichnen(s)
        s.ausschnitt_zu()
        self.y -= 6
        massstab_zeichnen(s, RAND, self.y, m)
        self.y -= 6
        self.abbildung("Grundriss mit Massen, Rot: Start und Standorte" + (", Hellblau: Glas" if glas.der_karte(self.standorte) else ""))
        self.tabelle("Masse aus dem Grundriss", [("Mass", 88, "l"), ("Wert", 40, "r")], [[a, b] for a, b in zeilen])

    @staticmethod
    def legende(s, y, weg, fotos, marken, scheiben=False):
        x = RAND
        def eintrag(text, zeichnen, breite):
            nonlocal x
            zeichnen(x)
            s.text(x + breite, y - 1, text, 2.8)
            x += breite + s.textbreite(text, 2.8) + 5
        if weg:
            eintrag("Start", lambda a: s.kreis(a + 1.5, y, 1.5, 0.6, BLAU), 4.5)
            eintrag("Weg und Ende", lambda a: (s.zug([(a, y), (a + 5, y)], 0.7, BLAU), s.flaeche([(a + 8.6, y), (a + 5, y + 1.7), (a + 6, y), (a + 5, y - 1.7)], BLAU)), 10)
        eintrag("Wand", lambda a: s.linie(a, y, a + 5, y, 0.7, SCHWARZ), 6.5)
        if scheiben:
            eintrag("Glas", lambda a: s.linie(a, y, a + 5, y, 1.2, raumplan.GLAS), 6.5)
        eintrag("Messpunkt", lambda a: s.punkte([(a + k * 0.9, y + (k % 2) * 0.5) for k in range(5)], 0.32, HELL), 5.5)
        if fotos:
            eintrag("Foto", lambda a: s.nummer(a + 2, y, "1"), 5.5)
        if marken:
            eintrag("Gemessene LiDAR-Karte", lambda a: s.nummer(a + 2, y, "A", GRAU), 5.5)

    def fahrgenauigkeit(self):
        self.abschnitt("Fahrgenauigkeit", 45)
        self.absatz(f"Nach einer Bewegung misst das Fahrzeug mit dem LiDAR nach. Tabelle {self.tab + 1} vergleicht das Ergebnis mit der Vorgabe. "
                    "Die Abweichung ist der Istwert minus der Sollwert.")
        self.tabelle("Soll und Ist der Bewegungen", [("Nr.", 10, "m"), ("Bewegung", 74, "l"), ("Soll", 18, "r"), ("Ist", 18, "r"), ("Abweichung", 22, "r"), ("Quelle", 16, "l")],
                     [[str(n), t, *(w + (e if e == "°" else " " + e) for w in (zahl(soll), zahl(ist), vorzeichen(ab))), q] for n, t, e, soll, ist, ab, q in self.genau])

    def raummasse(self):
        self.abschnitt("Raummasse", 45)
        zeile = lambda g, n: raumplan.meter(g[n]) if g[n] else "–"
        self.absatz(f"Tabelle {self.tab + 1} enthält die Masse aus den Karten. Ein Strich bedeutet, dass nicht alle vier Wände sichtbar waren oder der Wert dort nicht bestimmt wird.")
        self.tabelle("Raummasse aus den LiDAR-Karten", [("Karte", 32, "l"), ("Länge in m", 21, "r"), ("Breite in m", 21, "r"), ("Einsehbare Fläche in m²", 28, "r"), ("Punkte", 16, "r"),
                                                        ("Umdre- hungen", 20, "r"), ("Streuung in mm", 20, "r")],
                     [[n, zeile(g, "laenge_mm"), zeile(g, "breite_mm"), zahl(g["flaeche_m2"], 1), str(p), str(u) if u else "–", zahl(s, 1) if s is not None else "–"]
                      for n, g, p, u, s in self.raeume])
        laengen = [g["laenge_mm"] for _, g, *_ in self.raeume if g["laenge_mm"]]
        if len(laengen) > 1:
            breiten = [g["breite_mm"] for _, g, *_ in self.raeume if g["laenge_mm"]]
            self.absatz(f"Zwischen den Karten unterscheidet sich die Länge um höchstens {zahl((max(laengen) - min(laengen)) / 10, 1)} cm und die Breite um höchstens "
                        f"{zahl((max(breiten) - min(breiten)) / 10, 1)} cm.")

    def lidarkarten(self):
        self.abschnitt("Gemessene LiDAR-Karten", 128)
        self.absatz("Für jede dieser Karten stand das Fahrzeug still und mittelte mehrere Umdrehungen des LiDAR. Das Dreieck zeigt den Standort und die Blickrichtung.")
        hoch = 112
        for i, (k, punkte, g) in enumerate(self.einzeln):
            self.platz(hoch)
            s = self.s
            self.y -= hoch - 22
            m, w = karte_zeichnen(s, (RAND, self.y, INNEN, hoch - 20), punkte, [{"x": 0.0, "y": 0.0, "winkel": 0.0}], g, weg=[(0.0, 0.0)], blick=0.0)
            self.y -= 6
            massstab_zeichnen(s, RAND, self.y, m, w)
            self.y -= 6.5
            self.abbildung(f"Karte {chr(65 + i % 26)}, «{k['name']}», {k['zeit']} Uhr, Mittel aus {k['umdrehungen']} Umdrehungen")

    def verlauf(self):
        d, proben = self.d, self.d["proben"]
        self.abschnitt("Messwerte im Verlauf", 30 if len(proben) < 2 else 175)
        if len(proben) < 2:
            self.absatz("Für diese Fahrt sind keine Messwerte aufgezeichnet.")
            return
        schritte = [x for x in d["schritte"] if x["bis"] is not None]
        def rahmen(w, luft):                          # nicht auf Rauschen zoomen
            z = [v for _, v in w if v is not None]
            return dict(unten=min(z) - luft, oben=max(z) + luft) if z else {}
        kurz = lambda werte: [(t, None if w is None else min(w, 300)) for t, w in werte]
        akku, wlan, cpu, hz = spalte(proben, AKKU), spalte(proben, WLAN), spalte(proben, CPU), spalte(proben, HZ)
        akku_r = rahmen(akku, 5)
        grenzen = [(g / 10, t) for g, t in ((d.get("sperre_mm"), "Sperre"), (d.get("warnung_mm"), "Warnung")) if g]
        blick = ohne_sprung(spalte(proben, GRAD))
        gross = max((abs(w) for _, w in blick if w is not None), default=0) > 60
        gruppen = [
            ("Bewegung des Fahrzeugs", f"Oben steht die Nummer des {self.wort}s aus Tabelle 2.", [
                ("Tempo", "cm/s", [("", self.tempo)], {"unten": 0}),
                ("Gefahrene Strecke", "m", [("", spalte(proben, WEG, 1000))], {"unten": 0}),
                ("Blickrichtung, 0 am Start, nach rechts positiv", "Grad", [("", blick)], {"achse": [-180, -90, 0, 90, 180]} if gross else rahmen(blick, 10)),
                ("Stellsignal der Motorregler", "%", [("links", spalte(proben, LINKS)), ("rechts", spalte(proben, RECHTS))], {})]),
            ("Abstände zu Hindernissen", "Werte über 3 m sind bei 3 m abgeschnitten.", [
                ("Abstand vorne", "cm", [("", kurz(self.vorne))], {"unten": 0, "grenzen": grenzen}),
                ("Abstand hinten", "cm", [("", kurz(self.hinten))], {"unten": 0}),
                ("Nächstes Hindernis rundum", "cm", [("", kurz(self.nah))], {"unten": 0})]),
            ("Betrieb des Fahrzeugs", "Akkustand und Leistung sind geschätzt.", [
                ("Akku, geschätzt", "%", [("", akku)], {"unten": max(0, akku_r["unten"]), "oben": min(100, akku_r["oben"])} if akku_r else {}),
                ("Leistung, geschätzt", "W", [("", self.leistung)], {"unten": 0}),
                ("Umdrehungen des LiDAR", "Hz", [("", hz)], {"unten": 0}),
                ("WLAN-Empfang", "dBm", [("", wlan)], rahmen(wlan, 5)),
                ("Temperatur des Raspberry Pi", "°C", [("", cpu)], rahmen(cpu, 5))])]
        gruppen = [(a, b, [t for t in c if any(w is not None for _, werte in t[2] for _, w in werte)]) for a, b, c in gruppen]
        gruppen = [g for g in gruppen if g[2]]
        self.absatz((f"Die Abbildungen {self.abb + 1} bis {self.abb + len(gruppen)} zeigen" if len(gruppen) > 1 else f"Abbildung {self.abb + 1} zeigt") + " die Messwerte über der Zeit"
                    + (", beim Abstand vorne auch die Grenzen des Kollisionsschutzes." if d.get("sperre_mm") else "."))
        for titel, hinweis, tafeln in gruppen:
            je = 27
            self.platz(len(tafeln) * (je + 7) + 26)
            if titel != gruppen[-1][0]:                      # die nächste Abbildung hat ohnehin keinen Platz mehr auf der Seite
                je = min(44, (self.y - UNTEN - 26) / len(tafeln) - 7)
            s, y = self.s, self.y - 1
            letzt = -9.0
            for i, st in enumerate(schritte, 1):         # Nummern der Schritte über den Diagrammen
                mitte = RAND + 13 + (INNEN - 13) * (st["ab"] + st["bis"]) / 2 / max(1.0, self.dauer)
                if mitte - letzt > 3.8 + (i > 9) * 1.4:
                    s.text(mitte, y, str(i), 2.8, KURSIV, True)
                    letzt = mitte
            s.text(RAND, y, self.wort, 2.8, KURSIV)
            for i, (name, einheit, reihen, mehr) in enumerate(tafeln):
                y -= je + 7
                diagramm(s, y, je, f"({chr(97 + i)}) {name}", einheit, reihen, self.dauer, schritte, zeitachse=i == len(tafeln) - 1, **mehr)
            self.y = y - 14
            self.abbildung(f"{titel}: " + ", ".join(f"({chr(97 + i)}) {t[0].split(',')[0]}" for i, t in enumerate(tafeln)) + f". {hinweis}")

    def auswertung(self):
        proben = self.d["proben"]
        self.abschnitt("Statistische Auswertung", 90 if len(proben) > 1 else 30)
        zeilen = []
        for name, werte, k in (("Tempo im Fahren in cm/s", self.fahrend, 1), ("Abstand vorne in cm", self.vorne, 1), ("Abstand hinten in cm", self.hinten, 1),
                               ("Nächstes Hindernis rundum in cm", self.nah, 1), ("Leistung in W, geschätzt", self.leistung, 1), ("Umdrehungen des LiDAR in Hz", spalte(proben, HZ), 1),
                               ("Messpunkte je Umdrehung", spalte(proben, PUNKTE), 0), ("WLAN-Empfang in dBm", spalte(proben, WLAN), 0), ("Temperatur Raspberry Pi in °C", spalte(proben, CPU), 1)):
            w = statistik(werte, self.dauer)
            if w:
                zeilen.append([name, str(w[0])] + [zahl(x, k) for x in w[1:4]] + [zahl(w[4], 1)])
        if not zeilen:
            self.absatz("Für diese Fahrt gibt es keine Messwerte zum Auswerten.")
            return
        self.absatz(f"Tabelle {self.tab + 1} fasst die Messwerte {'der ganzen Aufzeichnung' if self.ganz else 'der ganzen Fahrt'} zusammen. n ist die Anzahl der gültigen Werte."
                    + (f" Der geschätzte Energieverbrauch beträgt {zahl(self.energie, 2)} Wh." if self.energie else ""))
        self.tabelle("Kennwerte der Messgrössen", [("Grösse", 60, "l"), ("n", 14, "r"), ("Minimum", 20, "r"), ("Mittelwert", 21, "r"), ("Maximum", 20, "r"), ("Standard- abweichung", 23, "r")], zeilen)

    def fotos(self):
        self.abschnitt("Fotos", 75)
        self.absatz(f"Die Nummern der Fotos stehen auch in der Karte (Kapitel {self.nr}.1). Schwenken und Neigen sind die Winkel der Kamera.")
        luecke = 6
        b, alle = (INNEN - luecke) / 2, self.d["fotos"][:FOTOS_PDF]
        if len(self.d["fotos"]) > len(alle):
            self.absatz(f"Der Bericht zeigt die ersten {len(alle)} von {len(self.d['fotos'])} Fotos, alle liegen als Datei daneben.")
        for ab in range(0, len(alle), 2):
            teil = [(f, foto_laden(f["datei"])) for f in alle[ab:ab + 2]]
            h = min(68, max(b * bild[2] / bild[1] if bild else b * 0.5 for _, bild in teil))
            self.platz(h + 22)
            s = self.s
            y = self.y - h + 2
            for i, (f, bild) in enumerate(teil):
                x = RAND + i * (b + luecke) + (0 if len(teil) == 2 else (b + luecke) / 2)
                if bild:
                    k = min(b / bild[1], h / bild[2])
                    s.bild(bild[0], x, y, bild[1] * k, bild[2] * k)
                else:
                    s.rechteck(x, y, b, h, None, LINIE)
                    s.text(x + b / 2, y + h / 2, "Bild nicht lesbar", KLEIN, KURSIV, True)
                s.nummer(x + 2, y - 4.2, str(ab + i + 1))
                kamera = f.get("kamera")
                s.text(x + 6, y - 4.8, f"nach {dauer_text(f['t'])}, " + (f"Abstand vorne {zahl(f['vorne_mm'] / 10)} cm" if f["vorne_mm"] is not None else "Abstand nicht gemessen"), 2.8)
                s.text(x + 6, y - 8.6, f"x = {zahl(f['lage'][0] / 1000, 2)} m, y = {zahl(f['lage'][1] / 1000, 2)} m, Blick {vorzeichen(math.degrees(rund(f['lage'][2])))}°", 2.8)
                if kamera:
                    s.text(x + 6, y - 12.4, f"Schwenken {zahl(kamera[0])}°, Neigen {zahl(kamera[1])}°", 2.8)
            self.y = y - 19
        self.abbildung(f"{'Aufgenommenes Foto' if len(alle) == 1 else 'Aufgenommene Fotos'} mit Zeit, Ort und Blickrichtung")

    # ----- 4 Unsicherheit -----

    def unsicherheit(self):
        d = self.d
        self.kapitel("Messunsicherheit und Grenzen")
        if d["simulation"]:
            self.absatz("Diese Fahrt stammt aus der Simulation. Die Werte zeigen, wie der Bericht aussieht, sie sagen aber nichts über die Genauigkeit des echten Fahrzeugs aus.")
        self.tabelle("Messabweichung des LiDAR laut Datenblatt", [("Entfernung", 60, "l"), ("Messabweichung", 40, "r")],
                     [["bis 0,5 m", "±1 cm"], ["über 0,5 m bis 2 m", "±2 cm"], ["über 2 m", "±3 cm"]])
        self.absatz("Der LiDAR misst nur in einer waagrechten Ebene auf seiner Höhe. Niedrigere, überhängende, sehr dunkle oder spiegelnde Gegenstände können in der Karte fehlen. "
                    "Radsensoren hat das Fahrzeug nicht. In grossen, leeren oder gleichförmigen Räumen kann die Ortung darum ungenauer sein.")
        if self.ganz:
            self.absatz("Für die Karte werden die Aufnahmen von vielen Orten zusätzlich aneinander ausgerichtet. Orte in Tabellen, Fotos und CSV-Datei stammen direkt aus der "
                        "Ortung während der Fahrt und können davon leicht abweichen. Je länger der Weg, desto grösser kann der Fehler werden.")
        self.absatz("Akkustand, Leistung und Energie sind nicht gemessen, sondern aus den Stellsignalen geschätzt. Sie taugen für den Vergleich zwischen Fahrten, nicht als genaue Werte.")

    # ----- Anhang -----

    def anhang(self):
        d = self.d
        self.kapitel("Ereignisse", True)
        alle, ereignisse = d["ereignisse"], d["ereignisse"][:EREIGNISSE_PDF]
        self.absatz((f"Die ersten {len(ereignisse)} von {len(alle)} Einträgen des Fahrprotokolls" if len(alle) > len(ereignisse) else "Alle Einträge des Fahrprotokolls")
                    + f" während {'der Aufzeichnung' if self.ganz else 'der Fahrt'}, mit der Zeit seit Beginn und dem Ort des Fahrzeugs."
                    + (" Der Rest steht in der Datei fahrprotokoll.csv." if len(alle) > len(ereignisse) else ""))
        ort = lambda e, i: zahl(e["lage"][i] / 1000, 2) if e.get("lage") else "–"
        self.tabelle("Fahrprotokoll", [("Zeit in min:s", 22, "r"), ("x in m", 16, "r"), ("y in m", 16, "r"), ("Ereignis", 104, "l")],
                     [[uhr(e["t"]), ort(e, 0), ort(e, 1), e["text"]] for e in ereignisse] or [["–", "–", "–", "keine"]])
        self.kapitel("Daten", True)
        if d.get("dateien"):
            self.tabelle("Während der Fahrt gespeicherte Dateien", [("Name", 110, "l"), ("Grösse", 30, "r")],
                         [[n, f"{zahl(g / 1024)} kB" if g < 1024 * 1024 else f"{zahl(g / 1024 / 1024, 1)} MB"] for n, g in d["dateien"]])
        self.absatz(f"Alle Messwerte stehen in der CSV-Datei mit dem gleichen Namen wie dieser Bericht. Tabelle {self.tab + 1} erklärt ihre Spalten.")
        self.tabelle("Spalten der CSV-Datei", [("Spalte", 58, "l"), ("Bedeutung", 100, "l")], [list(z) for z in zip(SPALTEN, SPALTEN_TEXT)])


def bericht_pdf(d):
    return Bericht(d).alles()


def bericht_csv(d, kopf=True):
    puffer = io.StringIO()
    schreiber = csv.writer(puffer, delimiter=";", lineterminator="\r\n")
    if kopf:
        schreiber.writerow(SPALTEN)
    schreiber.writerows([["" if w is None else w for w in p] for p in d["proben"]])
    return puffer.getvalue()


def main():
    roh, ziel = Path(sys.argv[1]), sys.argv[2]
    try:
        os.nice(10)                          # die Steuerung geht vor
    except (AttributeError, OSError):
        pass
    d = json.loads(roh.read_text(encoding="utf-8"))
    Path(ziel + ".csv").write_text(bericht_csv(d), encoding="utf-8-sig", newline="")
    neu = Path(ziel + ".neu")
    neu.write_bytes(bericht_pdf(d))
    os.replace(neu, ziel + ".pdf")           # die App sieht nur fertige Dateien


if __name__ == "__main__":
    main()
