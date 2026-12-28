# -*- coding: utf-8 -*-
"""Bericht nach jeder selbständigen Fahrt als PDF, dazu alle Messwerte als CSV (IDPA Gruppe 1, mit KI-Unterstützung).

Fahrtenschreiber  schreibt während einer Automation und während «Raum selbst erfassen» mit: Weg, Abstand, Akku, WLAN,
                  Schritte, Fotos, LiDAR-Karten und Ereignisse. takt() läuft im Regeltakt und tut darum nur das Nötigste.
bericht_pdf()     zeichnet daraus den Bericht. Das macht ein eigener Prozess (python3 bericht.py daten.json), damit das
                  Rechnen die Steuerung nie aufhält und ein Fehler im Bericht das Fahrzeug nicht betrifft.

Die PDF und die CSV liegen dort, wo auch die Fotos liegen: im laufenden Einsatz, sonst unter «Ohne Einsatz».
"""
import csv
import io
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
import uuid
import zlib
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import raumplan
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
LISTE_MAX = 200
ROHDATEN_MAX = 30

SPALTEN = ("Zeit_s", "X_mm", "Y_mm", "Blickrichtung_Grad", "Strecke_mm", "Gas_links_%", "Gas_rechts_%", "Abstand_vorne_mm",
           "Akku_geschaetzt_%", "WLAN_dBm", "CPU_C", "Schritt")
T, X, Y, GRAD, WEG, LINKS, RECHTS, VORNE, AKKU, WLAN, CPU, SCHRITT = range(12)

HINDERNIS_TEXT = {"warten": "10 s warten", "weiter": "nächster Schritt", "stopp": "sofort stoppen"}


def rund(w):
    return (w + math.pi) % (2 * math.pi) - math.pi


def zahl(wert, stellen=0):
    return f"{wert:.{stellen}f}".replace(".", ",").replace("-", "–" if wert < 0 else "-")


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
        st, m, k = self.st, self.m, self.m["konfig"]
        a = lauf["a"] if lauf else None
        einsatz = m["einsaetze"].stand()
        self.fahrt = f = {
            "id": uuid.uuid4().hex[:8], "art": art, "lauf": lauf, "luft": None, "start": jetzt, "probe": -math.inf, "stand": False,
            "T": ursprung_aus((0.0, 0.0, 0.0), st.spur_pose), "T_karte": None, "ort": None, "weg": 0.0, "dreh": 0.0, "blick": 0.0,
            "bild": None, "karte_info": st.lidar.karte_info, "misst": None, "schluss": None, "ab": time.time(),
            "ordner": str(m["ablage_ordner"]()), "gesamt": art == "erkunden", "nur_raum": art == "erkunden",
            "daten": {
                "name": a["name"] if a else "Raum selbst erfassen", "zeit": m["datetime"].now().isoformat(timespec="seconds"),
                "einsatz": einsatz and einsatz["name"], "simulation": bool(st.livebild.sim), "version": m.get("VERSION", ""),
                "proben": [], "schritte": [], "ereignisse": [], "fotos": [], "karten": [], "bilder": [], "gesamtkarte": None,
                "teile": [],
                "einstellungen": ([["Tempo der Automation", f"{a['tempo']} %"], ["Durchgänge", str(a["wiederholen"])],
                                   ["Bei Hindernis", HINDERNIS_TEXT.get(a["hindernis"], a["hindernis"])]] if a else []) +
                                 [["Ausrichtung des LiDAR am Anfang", f"{zahl(k['lidar_offset'], 1)}°"],
                                  ["LiDAR-Mitte bis Front", f"{zahl(k['lidar_front_mm'] / 10)} cm" if k["lidar_front_mm"] else "nicht gemessen, geschätzt"]]}}
        f["daten"]["sperre_mm"], f["daten"]["warnung_mm"] = k["kollision_stopp_mm"], k["kollision_warnung_mm"]
        if art == "erkunden":
            f["T"] = f["T_karte"] = (0.0, 0.0, 0.0)
        self.letzter = None
        self._schritt(f, art, lauf, jetzt)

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
            neu = {"art": s["art"], "text": schritt_text(s, self.st.automation.strecken), "runde": lauf["runde"], "nr": lauf["i"] + 1}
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

    def _lage(self, f):
        return plus(f["T"], self.st.spur_pose)

    def _bewegt(self, f):
        """Strecke und Drehung nachführen. Kleines Zittern der Ortung zählt nicht."""
        x, y, a = self._lage(f)
        if f["ort"] is None:
            f["ort"], f["blick"] = (x, y), a
        weit = math.dist(f["ort"], (x, y))
        if weit >= SCHRITT_MM:
            f["weg"] += weit
            f["ort"] = (x, y)
        d = rund(a - f["blick"])
        if abs(d) >= 0.02:
            f["dreh"] += d
            f["blick"] = a
        return x, y, a

    def _messen(self, f, jetzt, steht):
        st = self.st
        x, y, a = self._bewegt(f)
        vorne = st.lidar.abstand_vorne
        f["daten"]["proben"].append([round(jetzt - f["start"], 2), round(x), round(y), round(math.degrees(rund(a)), 1), round(f["weg"]),
                                     st.links.prozent(), st.rechts.prozent(), None if vorne is None else round(vorne),
                                     st.akku.stand()["prozent"], st.wlan_dbm, self.m["cpu_temperatur"]() or None,
                                     len(f["daten"]["schritte"])])
        b, bilder = f["bild"], f["daten"]["bilder"]
        if st.ek or not st.lidar.daten_frisch or len(bilder) >= BILDER_MAX:
            return                           # «Raum selbst erfassen» zeichnet seine eigene Karte
        if b and math.dist(b[:2], (x, y)) < BILD_MM and abs(rund(a - b[2])) < BILD_RAD:
            return
        if not steht and (abs(st.links.prozent() - st.rechts.prozent()) > 12 or not b):
            return                           # beim Drehen ist eine Umdrehung verzerrt
        f["bild"] = (x, y, a)
        bilder.append({"lage": [round(x, 1), round(y, 1), round(a, 4)],
                       "punkte": [[round(px), round(py)] for px, py in st.lidar.scan_punkte() if KOERPER_MM < math.hypot(px, py) < SICHT_MM]})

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
            f["daten"]["karten"].append({"name": info["name"], "zeit": info["zeit"], "streuung_mm": info["streuung_mm"],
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
                                        "vorne_mm": None if vorne is None else round(vorne)})
        f["daten"]["ereignisse"].append({"t": t, "text": text, "lage": lage})

    def spur_neu(self):
        """Aufruf, kurz bevor die Fahrspur neu bei null beginnt. Der Bericht zeichnet in seiner eigenen Karte weiter."""
        f = self.fahrt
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
        zeit = datetime.fromisoformat(d["zeit"])
        teil = re.sub(r"[^A-Za-z0-9]+", "-", d["name"].translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue"}))).strip("-")[:30] or "Fahrt"
        kopf = {"id": f["id"], "name": d["name"], "zeit": d["zeit"], "dauer_s": round(d["dauer_s"]), "weg_m": round(f["weg"] / 1000, 1),
                "fotos": len(d["fotos"]), "ok": all(t["ok"] for t in d["teile"]), "text": " ".join(t["text"] for t in d["teile"]),
                "ordner": f["ordner"], "datei": f"bericht_{zeit:%Y%m%d_%H%M%S}_{teil}"}
        self.letzter = dict(kopf, stand="schreibt", seit=self.m["time"].monotonic())
        faden = threading.Thread(target=self._schreiben, args=(kopf, d, f["ab"]), daemon=True)
        self.faeden = [t for t in self.faeden if t.is_alive()] + [faden]
        faden.start()

    def _schreiben(self, kopf, d, ab):
        ziel = Path(kopf["ordner"]) / kopf["datei"]
        fehler = None
        try:
            d["dateien"] = sorted([p.name, p.stat().st_size] for p in Path(kopf["ordner"]).iterdir()
                                  if p.is_file() and p.stat().st_mtime >= ab and not p.name.startswith((".", "fahrprotokoll", "bericht_", "einsatz")))
            self.ordner.mkdir(parents=True, exist_ok=True)
            roh = self.ordner / (kopf["datei"] + ".json")
            roh.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            p = subprocess.run([sys.executable, os.path.abspath(__file__), str(roh), str(ziel)], capture_output=True, text=True,
                               timeout=RECHNEN_MAX_S)
            if p.returncode:
                fehler = (p.stderr.strip().splitlines() or ["unbekannter Fehler"])[-1]
            else:
                self._eintragen(kopf)
            for alt in sorted(self.ordner.glob("bericht_*.json"))[:-ROHDATEN_MAX]:
                alt.unlink()
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            fehler = str(e)
        with self.st.lock:
            if self.letzter and self.letzter["id"] == kopf["id"]:
                self.letzter.update(stand="fehler" if fehler else "fertig")
            self.st.protokoll.schreiben(f"Bericht nicht geschrieben: {fehler}" if fehler else f"Bericht {kopf['datei']}.pdf", self.st)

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


# =====================================================================
# PDF
# =====================================================================

SCHWARZ, GRAU, HELL, LINIE, FLAECHE = (0.07, 0.07, 0.08), (0.36, 0.38, 0.41), (0.62, 0.64, 0.67), (0.84, 0.85, 0.87), (0.95, 0.955, 0.96)
BLAU, ROT, BODEN = (0.16, 0.42, 0.78), (0.78, 0.15, 0.12), (0.93, 0.95, 0.97)
BREITE, HOEHE, RAND = 210, 297, 14
INNEN = BREITE - 2 * RAND
OBEN, UNTEN = HOEHE - 30, 20           # Platz für den Inhalt ab Seite 2


def _breiten(text):
    aus = {}
    for teil in text.split():
        zeichen, breite = teil.rsplit("=", 1)
        aus.update(dict.fromkeys(zeichen, int(breite)))
    return aus


# Breiten von Helvetica in 1/1000 der Schriftgrösse (Adobe Font Metrics), FETT enthält nur die Unterschiede
NORMAL = _breiten(
    '\'=191 ijl‚‘’=222 |¦=260 !,./:;I[\\]ft·ÌÍÎÏìíîï=278 ()-`r„ˆ‹“”˜›¡¨¯²³´¸¹=333 {}=334 •=350 "=355 º=365 ª=370 '
    '*=389 °=400 ^=469 Jcksvxyzšžçýÿ=500 ¶=537 '
    '#$0123456789?L_abdeghnopqu€ƒ†‡–¢£¤¥§«µ»àáâãäåèéêëðñòóôõöùúûüþ=556 +<=>~¬±×÷=584 FTZŽ¿ßø=611 '
    '&ABEKPSVXYŠŸÀÁÂÃÄÅÈÉÊËÝÞ=667 CDHNRUwÇÐÑÙÚÛÜ=722 ©®=737 \x7f=761 GOQÒÓÔÕÖØ=778 Mm=833 ¼½¾=834 %æ=889 Wœ=944 '
    '…‰Œ—™Æ=1000 @=1015 ')
FETT = _breiten(
    '\'=238 ijl‚‘’=278 |¦=280 !:;[]ft=333 r{}=389 "=474 „“”=500 Jcksvxyš¶çýÿ=556 ^=584 '
    '?Lbdghnopquµðñòóôõöùúûüþ=611 &ABKÀÁÂÃÄÅ=722 w=778 m=889 @=975 ')
NORMAL[" "] = 278
FETT = {**NORMAL, **FETT}


class Seite(raumplan.Pdf):
    """Eine Seite A4 hoch. Koordinaten in mm ab unten links."""

    def __init__(self):
        super().__init__(BREITE, HOEHE)
        self.bilder = []

    @staticmethod
    def textbreite(text, gross, fett=False):
        tab = FETT if fett else NORMAL
        return sum(tab.get(z, 600) for z in str(text)) / 1000 * gross

    def text(self, x, y, text, gross=3.2, fett=False, mitte=False, winkel=0.0, farbe=SCHWARZ, rechts=False):
        b = self.textbreite(text, gross, fett)
        a = math.radians(winkel)
        weg = b if rechts else b / 2 if mitte else 0
        super().text(x - weg * math.cos(a), y - weg * math.sin(a), text, gross, fett, False, winkel, farbe)

    def kuerzen(self, text, breite, gross=3.2, fett=False):
        text = " ".join(str(text).split())
        if self.textbreite(text, gross, fett) <= breite:
            return text
        while text and self.textbreite(text + "...", gross, fett) > breite:
            text = text[:-1]
        return text.rstrip() + "..."

    def umbruch(self, text, breite, gross=3.2, fett=False):
        zeilen, jetzt = [], ""
        for wort in str(text).split():
            probe = (jetzt + " " + wort).strip()
            if self.textbreite(probe, gross, fett) <= breite or not jetzt:
                jetzt = probe
            else:
                zeilen.append(jetzt)
                jetzt = wort
        return [self.kuerzen(z, breite, gross, fett) for z in zeilen + [jetzt]]

    def absatz(self, x, y, text, breite, gross=3.2, farbe=SCHWARZ, abstand=1.45):
        """Text mit Zeilenumbruch. Gibt die Höhe unter der letzten Zeile zurück."""
        for zeile in self.umbruch(text, breite, gross):
            self.text(x, y, zeile, gross, farbe=farbe)
            y -= gross * abstand
        return y

    def rechteck(self, x, y, b, h, fuellung=None, rand=None, dicke=0.2):
        m = raumplan.MM
        weg = f"{x * m:.2f} {y * m:.2f} {b * m:.2f} {h * m:.2f} re"
        if fuellung:
            self.t.append(f"{self._farbe(fuellung)} rg {weg} f")
        if rand:
            self.t.append(f"{self._farbe(rand)} RG {dicke * m:.2f} w {weg} S")

    def zug(self, punkte, dicke=0.5, farbe=BLAU):
        if len(punkte) > 1:
            m = raumplan.MM
            weg = " ".join(f"{x * m:.2f} {y * m:.2f} {'l' if i else 'm'}" for i, (x, y) in enumerate(punkte))
            self.t.append(f"{self._farbe(farbe)} RG {dicke * m:.2f} w 1 J 1 j {weg} S 0 J 0 j")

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
        self.text(x, y - 0.85, text, 2.5, True, True, farbe=(1, 1, 1))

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


def pdf_zusammensetzen(seiten, titel):
    """Mehrere Seiten mit Bildern in eine Datei, nur mit der Standardbibliothek."""
    schrift = "<< /Type /Font /Subtype /Type1 /BaseFont /{} /Encoding /WinAnsiEncoding >>"
    titel = titel.encode("cp1252", "replace").decode("latin-1").replace("\\", "").replace("(", "").replace(")", "")
    teile = [None, None, schrift.format("Helvetica").encode(), schrift.format("Helvetica-Bold").encode(),
             f"<< /Title ({titel}) /Producer (Erkundungsfahrzeug IDPA Gruppe 1) >>".encode("latin-1")]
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
                     f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> /XObject << {' '.join(namen)} >> >> >>".encode())
        kinder.append(f"{len(teile)} 0 R")
    teile[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    teile[1] = f"<< /Type /Pages /Kids [{' '.join(kinder)}] /Count {len(kinder)} >>".encode()
    aus, stellen = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"), []
    for i, teil in enumerate(teile, 1):
        stellen.append(len(aus))
        aus += f"{i} 0 obj\n".encode() + teil + b"\nendobj\n"
    anfang = len(aus)
    aus += f"xref\n0 {len(teile) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{s:010d} 00000 n \n".encode() for s in stellen)
    aus += f"trailer\n<< /Size {len(teile) + 1} /Root 1 0 R /Info 5 0 R >>\nstartxref\n{anfang}\n%%EOF\n".encode()
    return bytes(aus)


# ---------- Karte ----------

def karte_vorbereiten(d):
    """Alle LiDAR-Punkte in der Karte der Fahrt: (Punkte mit Nummer des Standorts, Standorte, Grundriss)."""
    punkte, standorte = [], []
    g = d.get("gesamtkarte")
    if g and g["punkte"]:
        lage = tuple(g["lage"])
        orte = in_karte(lage, [(o["x"], o["y"]) for o in g["standorte"]]) if g["standorte"] else []
        standorte += [{"x": float(o[0]), "y": float(o[1]), "winkel": 0.0} for o in orte]
        punkte += [(float(x), float(y), int(p[2])) for (x, y), p in zip(in_karte(lage, [p[:2] for p in g["punkte"]]), g["punkte"])]
    for b in d["karten"] + ([] if g and g["punkte"] else d["bilder"]):
        if len(b["punkte"]) > 5:
            nr = len(standorte)
            standorte.append({"x": b["lage"][0], "y": b["lage"][1], "winkel": 0.0})
            punkte += [(float(x), float(y), nr) for x, y in in_karte(tuple(b["lage"]), b["punkte"])]
    return punkte, standorte, raumplan.grundriss(punkte, standorte)


def karte_zeichnen(s, kasten, punkte, standorte, g, weg=(), fotos=(), marken=(), blick=0.0, masse=True):
    """Karte im grössten passenden Massstab in den Kasten (x, y, b, h) zeichnen, Wände parallel zum Blatt. Gibt den Massstab zurück."""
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
    luft = 11 if masse and g and g["ecken"] else 4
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
    for nr, o in enumerate(orte):
        sicht = sorted((math.atan2(p[0] - o[0], p[1] - o[1]), p) for p in alle if p[2] == nr)
        s.flaeche([ort(p) for _, p in sicht], BODEN)
    raster = {(round(SX(p[0]) / 0.3), round(SY(p[1]) / 0.3)) for p in alle}
    if raster:
        s.punkte([(a * 0.3, b * 0.3) for a, b in raster], 0.32, HELL)
    for a, b in waende:
        s.zug([ort(a), ort(b)], 0.7, SCHWARZ)
    s.ausschnitt_zu()
    if masse and g and g["ecken"]:
        for a, b, text in raumplan.masslinien(g, 6 * massstab):
            (ax, ay), (bx, by) = blatt(a), blatt(b)
            s.linie(ax, ay, bx, by, 0.2, GRAU)
            for px, py in ((ax, ay), (bx, by)):
                s.linie(px - 1, py - 1, px + 1, py + 1, 0.3, GRAU)
            if abs(bx - ax) > abs(by - ay):
                s.text((ax + bx) / 2, max(ay, by) + 1.2, text, 3.2, True, True)
            else:
                s.text(min(ax, bx) - 1.2, (ay + by) / 2, text, 3.2, True, True, 90)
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
    return massstab


def massstab_zeichnen(s, x, y, massstab):
    schritt = next(k for k in (100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000) if k / massstab >= 16)
    s.linie(x, y, x + schritt / massstab, y, 0.7, SCHWARZ)
    for k in (x, x + schritt / massstab):
        s.linie(k, y - 0.9, k, y + 0.9, 0.3, SCHWARZ)
    s.text(x + schritt / massstab + 2, y - 1, f"{schritt / 1000:g} m".replace(".", ",") + f"   Massstab 1:{massstab}", 2.8, farbe=GRAU)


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


def diagramm(s, y, h, titel, einheit, werte, dauer, schritte, grenzen=(), unten=None, oben=None, zeitachse=False, stellen=0, schluss=""):
    """Eine Messgrösse über der Zeit. werte: [(s, Wert oder None)]."""
    x, b = RAND + 12, INNEN - 12
    X_ = lambda t: x + b * t / max(1.0, dauer)
    s.text(RAND, y + h + 3.2, titel, 3.5, True)
    s.text(RAND + s.textbreite(titel, 3.5, True) + 2, y + h + 3.2, einheit, 3.0, farbe=GRAU)
    if schluss:
        s.text(BREITE - RAND, y + h + 3.2, schluss, 3.0, farbe=GRAU, rechts=True)
    for i, st in enumerate(schritte):
        if i % 2 == 0:
            s.rechteck(X_(st["ab"]), y, max(0.1, X_(st["bis"]) - X_(st["ab"])), h, FLAECHE)
    zahlen = [w for _, w in werte if w is not None]
    if not zahlen:
        s.rechteck(x, y, b, h, None, LINIE)
        s.text(x + b / 2, y + h / 2 - 1, "keine Messwerte", 3.2, mitte=True, farbe=GRAU)
        return
    achse = stufen(min(zahlen) if unten is None else unten, max(max(zahlen), *(g for g, _ in grenzen), -1e9) if oben is None else oben, 3 if h < 25 else 4)
    Y_ = lambda w: y + h * (min(max(w, achse[0]), achse[-1]) - achse[0]) / (achse[-1] - achse[0])
    komma = 1 if any(abs(a - round(a)) > 1e-6 for a in achse) else 0
    for a in achse:
        s.linie(x, Y_(a), x + b, Y_(a), 0.15, LINIE)
        s.text(x - 1.5, Y_(a) - 0.9, zahl(a, komma), 2.6, farbe=GRAU, rechts=True)
    for g, text in grenzen:                      # die Sperre liegt tiefer, ihr Name steht darum unter der Linie
        s.linie(x, Y_(g), x + b, Y_(g), 0.3, ROT)
        s.text(x + b - 0.8, Y_(g) + (-2.2 if text == "Sperre" else 0.7), text, 2.4, farbe=GRAU, rechts=True)
    teil = []
    for t, w in ausgeduennt(werte) + [(0, None)]:
        if w is None:
            if len(teil) == 1:
                s.scheibe(*teil[0], 0.4, BLAU)
            s.zug(teil, 0.45)
            teil = []
        else:
            teil.append((X_(t), Y_(w)))
    s.linie(x, y, x + b, y, 0.25, HELL)
    if zeitachse:
        for t in zeitstufen(dauer):
            s.linie(X_(t), y, X_(t), y - 1, 0.2, HELL)
            s.text(X_(t), y - 4, f"{int(t) // 60}:{int(t) % 60:02d}", 2.6, mitte=True, farbe=GRAU)
        s.text(RAND, y - 4, "min:s", 2.6, farbe=GRAU)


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


# ---------- Bericht ----------

class Bericht:
    def __init__(self, d):
        self.d = d
        self.seiten = []
        self.zeit = datetime.fromisoformat(d["zeit"])
        self.y = 0.0

    def seite(self, titel):
        s = Seite()
        self.seiten.append(s)
        s.text(RAND, HOEHE - 17, titel, 5.4, True)
        s.text(BREITE - RAND, HOEHE - 17, s.kuerzen(f"{self.d['name']}, {self.zeit:%d.%m.%Y %H:%M}", 80, 3.0), 3.0, farbe=GRAU, rechts=True)
        s.linie(RAND, HOEHE - 21, BREITE - RAND, HOEHE - 21, 0.3, SCHWARZ)
        self.y = OBEN
        return s

    def alles(self):
        d = self.d
        self.punkte, self.standorte, self.g = karte_vorbereiten(d)
        self.uebersicht()
        if len(d["proben"]) > 1:
            self.verlauf()
        if d["karten"]:
            self.lidarkarten()
        if d["fotos"]:
            self.fotos()
        self.ablauf()
        self.ereignisse()
        self.messung()
        n = len(self.seiten)
        for i, s in enumerate(self.seiten, 1):
            s.linie(RAND, 13, BREITE - RAND, 13, 0.2, LINIE)
            s.text(RAND, 8.5, "Erkundungsfahrzeug, IDPA Gruppe 1. Automatisch erstellt vom Fahrzeug" + (", SIMULATION ohne echtes Fahrzeug" if d["simulation"] else ""), 2.6, farbe=GRAU)
            s.text(BREITE - RAND, 8.5, f"Seite {i} von {n}", 2.6, farbe=GRAU, rechts=True)
        return pdf_zusammensetzen(self.seiten, f"Bericht {d['name']} {self.zeit:%d.%m.%Y %H:%M}")

    def uebersicht(self):
        d, s = self.d, Seite()
        self.seiten.append(s)
        s.text(RAND, HOEHE - 16, "Bericht der Automation" + (" (Simulation)" if d["simulation"] else ""), 3.4, farbe=GRAU)
        s.text(RAND, HOEHE - 25, s.kuerzen(d["name"], INNEN, 8, True), 8, True)
        s.text(RAND, HOEHE - 31.5, f"{self.zeit:%d.%m.%Y, %H:%M} Uhr" + (f", Einsatz «{d['einsatz']}»" if d["einsatz"] else ""), 3.4, farbe=GRAU)
        # Ausgang
        gut = all(t["ok"] for t in d["teile"])
        y = HOEHE - 40
        if gut:
            s.scheibe(RAND + 2.2, y + 1.1, 2.2, SCHWARZ)
            s.zug([(RAND + 1.2, y + 1.1), (RAND + 1.95, y + 0.3), (RAND + 3.3, y + 2.0)], 0.5, (1, 1, 1))
        else:
            s.scheibe(RAND + 2.2, y + 1.1, 2.2, ROT)
            s.text(RAND + 2.2, y + 0.1, "!", 3.2, True, True, farbe=(1, 1, 1))
        s.text(RAND + 6.5, y, "Abgeschlossen" if gut else "Nicht vollständig", 4.0, True)
        y -= 5
        for t in d["teile"]:
            y = s.absatz(RAND + 6.5, y, t["text"], INNEN - 7, 3.1, GRAU, 1.4)
        # Kennzahlen
        vorne = [p[VORNE] for p in d["proben"] if p[VORNE] is not None]
        akku = [p[AKKU] for p in d["proben"] if p[AKKU] is not None]
        werte = [("Dauer", dauer_text(d["dauer_s"])), ("Gefahrene Strecke", f"{zahl(d['weg_mm'] / 1000, 1)} m"),
                 ("Kleinster Abstand vorne", f"{zahl(min(vorne) / 10)} cm" if vorne else "–"),
                 ("Einsehbare Fläche", f"{zahl(self.g['flaeche_m2'], 1)} m²" if self.g else "–"),
                 ("Fotos / Karten", f"{len(d['fotos'])} / {len(d['karten']) + bool(d['gesamtkarte'] and d['gesamtkarte']['punkte'])}"),
                 ("Akku, geschätzt", f"{akku[0]} – {akku[-1]} %" if akku and akku[0] != akku[-1] else f"{akku[0]} %" if akku else "–")]
        y -= 15
        b = INNEN / len(werte)
        s.linie(RAND, y + 13, BREITE - RAND, y + 13, 0.3, SCHWARZ)
        for i, (name, wert) in enumerate(werte):
            s.text(RAND + i * b, y + 8.4, name, 2.6, farbe=GRAU)
            s.text(RAND + i * b, y + 2.4, wert, 4.6, True)
        s.linie(RAND, y - 0.5, BREITE - RAND, y - 0.5, 0.3, SCHWARZ)
        # Karte
        s.text(RAND, y - 7.5, "Karte und gefahrener Weg", 4.2, True)
        masse = raumplan.masse_text(self.g)
        if masse:
            s.text(BREITE - RAND, y - 7.5, "Raum " + masse.split(",  ")[0].split(", einsehbar")[0], 3.2, farbe=GRAU, rechts=True)
        unten = 33
        weg = [(p[X], p[Y]) for p in d["proben"] if p[X] is not None]
        kasten = (RAND, unten, INNEN, y - 11 - unten)
        if self.punkte or len(weg) > 1:
            marken = [(chr(65 + i % 26), k["lage"][:2]) for i, k in enumerate(d["karten"])]
            fotos = [(str(i), k["lage"][:2]) for i, k in enumerate(d["fotos"], 1)]
            letzte = next((p for p in reversed(d["proben"]) if p[X] is not None), None)
            m = karte_zeichnen(s, kasten, self.punkte, self.standorte, self.g, weg, fotos[:40], marken, math.radians(letzte[GRAD]) if letzte else 0.0)
            massstab_zeichnen(s, RAND, 28, m)
            self.legende(s, 21, bool(weg), bool(fotos), bool(marken))
        else:
            s.rechteck(*kasten, None, LINIE)
            s.text(BREITE / 2, kasten[1] + kasten[3] / 2, "Keine LiDAR-Daten aufgezeichnet", 3.4, mitte=True, farbe=GRAU)

    @staticmethod
    def legende(s, y, weg, fotos, marken):
        x = RAND
        def eintrag(text, zeichnen, breite):
            nonlocal x
            zeichnen(x)
            s.text(x + breite, y - 1, text, 2.8, farbe=GRAU)
            x += breite + s.textbreite(text, 2.8) + 6
        if weg:
            eintrag("Start", lambda a: s.kreis(a + 1.5, y, 1.5, 0.6, BLAU), 4.5)
            eintrag("Weg und Ende", lambda a: (s.zug([(a, y), (a + 5, y)], 0.7, BLAU), s.flaeche([(a + 8.6, y), (a + 5, y + 1.7), (a + 6, y), (a + 5, y - 1.7)], BLAU)), 10)
        eintrag("Wand", lambda a: s.linie(a, y, a + 5, y, 0.7, SCHWARZ), 6.5)
        eintrag("LiDAR-Punkt", lambda a: s.punkte([(a + k * 0.9, y + (k % 2) * 0.5) for k in range(5)], 0.32, HELL), 5.5)
        if fotos:
            eintrag("Foto", lambda a: s.nummer(a + 2, y, "1"), 5.5)
        if marken:
            eintrag("Gemessene LiDAR-Karte", lambda a: s.nummer(a + 2, y, "A", GRAU), 5.5)

    def verlauf(self):
        d, proben, dauer = self.d, self.d["proben"], self.d["dauer_s"]
        s = self.seite("Messwerte im Verlauf")
        schritte = [x for x in d["schritte"] if x["bis"] is not None]
        b = INNEN - 12
        letzt = -9.0
        for i, st in enumerate(schritte, 1):         # Nummern der Schritte über den Diagrammen
            mitte = RAND + 12 + b * (st["ab"] + st["bis"]) / 2 / max(1.0, dauer)
            if mitte - letzt > 3.6 + (i > 9) * 1.2:
                s.text(mitte, HOEHE - 27, str(i), 2.8, True, True)
                letzt = mitte
        s.text(RAND, HOEHE - 27, "Schritt", 2.6, farbe=GRAU)
        tempo = tempo_verlauf(proben)
        vorne = [(p[T], None if p[VORNE] is None else min(p[VORNE], 3000) / 10) for p in proben]
        zahlen = [w for _, w in vorne if w is not None]
        fahrend = [w for _, w in tempo if w > 0]
        akku = [(p[T], p[AKKU]) for p in proben]
        wlan = [(p[T], p[WLAN]) for p in proben]
        cpu = [(p[T], p[CPU] if isinstance(p[CPU], (int, float)) else None) for p in proben]
        def rahmen(w, luft):                          # nicht auf Rauschen zoomen
            z = [v for _, v in w if v is not None]
            return (min(z) - luft, max(z) + luft) if z else (0, 1)
        grenzen = [(g / 10, t) for g, t in ((d.get("sperre_mm"), "Sperre"), (d.get("warnung_mm"), "Warnung")) if g]
        akku_r = rahmen(akku, 5)
        reihe = [
            ("Tempo", "cm/s", tempo, {"unten": 0, "schluss": f"im Fahren {zahl(sum(fahrend) / len(fahrend))} cm/s, höchstens {zahl(max(fahrend))} cm/s" if fahrend else ""}),
            ("Abstand vorne", "cm, über 3 m abgeschnitten", vorne, {"unten": 0, "grenzen": grenzen if zahlen and max(zahlen) < 400 else (),
                                          "schluss": f"kleinster Wert {zahl(min(zahlen))} cm" if zahlen else ""}),
            ("Gefahrene Strecke", "m", [(p[T], p[WEG] / 1000) for p in proben], {"unten": 0, "schluss": f"{zahl(d['weg_mm'] / 1000, 2)} m"}),
            ("Akku", "%, geschätzt aus dem Verbrauch, nicht gemessen", akku, {"unten": max(0, akku_r[0]), "oben": min(100, akku_r[1])}),
            ("WLAN-Empfang", "dBm, höher ist besser", wlan, dict(zip(("unten", "oben"), rahmen(wlan, 5)))),
            ("Temperatur des Raspberry Pi", "°C", cpu, dict(zip(("unten", "oben"), rahmen(cpu, 5))))]
        reihe = [r for r in reihe if r[0] not in ("WLAN-Empfang", "Temperatur des Raspberry Pi") or any(w is not None for _, w in r[2])]
        platz = HOEHE - 30 - 24
        hoch = min(46, platz / len(reihe))
        y = HOEHE - 30
        for i, (titel, einheit, werte, mehr) in enumerate(reihe):
            y -= hoch
            diagramm(s, y, hoch - 11, titel, einheit, werte, dauer, schritte, zeitachse=i == len(reihe) - 1, **mehr)

    # Tabellen über mehrere Seiten
    def tabelle(self, titel, spalten, zeilen, neu=True):
        """spalten: [(Kopf, Breite, rechtsbündig)]. Der letzte Text einer Zeile darf umbrechen."""
        s = self.seite(titel) if neu else self.seiten[-1]
        gross = 3.0
        def kopf():
            x = RAND
            for name, breite, rechts in spalten:
                s.text(x + breite - 2 if rechts else x, self.y, name, 2.7, farbe=GRAU, rechts=rechts)
                x += breite
            s.linie(RAND, self.y - 1.8, BREITE - RAND, self.y - 1.8, 0.25, SCHWARZ)
            self.y -= 6.2
        kopf()
        for z in zeilen:
            felder = [s.umbruch(t, b - 2, gross) for t, (_, b, _) in zip(z, spalten)]
            hoch = max(len(f) for f in felder) * 4.3
            if self.y - hoch < UNTEN - 2:
                s = self.seite(titel + " (Fortsetzung)")
                kopf()
            x = RAND
            for f, (_, b, rechts) in zip(felder, spalten):
                for i, text in enumerate(f):
                    s.text(x + b - 2 if rechts else x, self.y - i * 4.3, text, gross, rechts=rechts)
                x += b
            self.y -= hoch + 2.2
            s.linie(RAND, self.y + 3.9, BREITE - RAND, self.y + 3.9, 0.12, LINIE)

    def zwischentitel(self, titel, platz=30):
        if self.y - platz < UNTEN:
            self.seite(titel)
            return
        self.y -= 8
        self.seiten[-1].text(RAND, self.y, titel, 4.2, True)
        self.y -= 7

    def ablauf(self):
        d = self.d
        mehrere = any((s["runde"] or 1) > 1 for s in d["schritte"])
        zeilen = []
        for i, s in enumerate(d["schritte"], 1):
            bewegt = s["weg_mm"] >= 50
            zeilen.append([str(i), s["text"] + (f" (Durchgang {s['runde']})" if mehrere and s["runde"] else ""), f"{int(s['ab']) // 60}:{int(s['ab']) % 60:02d}",
                           f"{zahl(s['bis'] - s['ab'], 1)} s", f"{zahl(s['weg_mm'] / 10)} cm" if bewegt else "–",
                           f"{zahl(abs(s['grad']))}° {'rechts' if s['grad'] > 0 else 'links'}" if abs(s["grad"]) >= 3 else "–"])
        self.tabelle("Ablauf", [("Nr.", 10, False), ("Schritt", 88, False), ("Beginn", 18, True), ("Dauer", 20, True), ("Strecke", 22, True), ("Drehung", 24, True)], zeilen)
        if any("LiDAR eingemessen" in e["text"] for e in d["ereignisse"]):
            self.y = self.seiten[-1].absatz(RAND, self.y, "Vor dem ersten Fahrschritt fuhr es kurz vor und zurück, um die Ausrichtung des LiDAR zu messen. "
                                            "Dieser Weg ist in der Strecke enthalten.", INNEN, 2.8, GRAU)
        self.zwischentitel("Einstellungen", 45)
        s = self.seiten[-1]
        for name, wert in d["einstellungen"] + [["Programmversion", str(d["version"])]]:
            s.text(RAND, self.y, name, 3.0, farbe=GRAU)
            s.text(RAND + 62, self.y, s.kuerzen(wert, INNEN - 62, 3.0), 3.0)
            self.y -= 5

    def messung(self):
        self.zwischentitel("So wurde gemessen", 45)
        s = self.seiten[-1]
        for text in ("Weg, Strecke und Drehung bestimmt das Fahrzeug aus dem LiDAR, zwischen zwei Umdrehungen und ohne LiDAR aus den Reglersignalen. Radsensoren hat es keine.",
                     "Der LiDAR misst nur auf seiner Höhe. Flache oder überhängende Gegenstände fehlen in der Karte. Genauigkeit laut Datenblatt: 1 cm bis 0,5 m, 2 cm bis 2 m, darüber 3 cm.",
                     "Der Akkustand ist aus dem Verbrauch geschätzt. Alle Messwerte stehen in der CSV-Datei mit dem gleichen Namen."):
            self.y = s.absatz(RAND, self.y, text, INNEN, 3.0, GRAU) - 1.2

    def lidarkarten(self):
        s, karten = None, self.d["karten"]
        hoch = 112
        for i, k in enumerate(karten):
            if i % 2 == 0:
                s = self.seite("Gemessene LiDAR-Karten")
                y = OBEN
            punkte = [(float(a), float(b), 0) for a, b in k["punkte"]]
            orte = [{"x": 0.0, "y": 0.0, "winkel": 0.0}]
            g = raumplan.grundriss(punkte, orte)
            s.nummer(RAND + 2, y + 0.4, chr(65 + i % 26), GRAU)
            s.text(RAND + 6, y - 0.8, k["name"], 3.4, True)
            masse = raumplan.masse_text(g)
            s.text(RAND, y - 6.5, f"{k['zeit']} Uhr, {k['umdrehungen']} Umdrehungen gemittelt, {len(punkte)} Punkte, Streuung {zahl(k['streuung_mm'], 1)} mm", 2.9, farbe=GRAU)
            s.text(RAND, y - 11, "Raum " + masse if masse else "Raummasse nicht bestimmt, weil nicht alle vier Wände sichtbar sind.", 2.9, farbe=GRAU)
            m = karte_zeichnen(s, (RAND, y - hoch + 4, INNEN, hoch - 18), punkte, orte, g, weg=[(0.0, 0.0)], blick=0.0)
            massstab_zeichnen(s, RAND, y - hoch, m)
            y -= hoch + 12

    def fotos(self):
        abstand = 6
        b, je = (INNEN - abstand) / 2, 6
        for ab in range(0, len(self.d["fotos"]), je):
            s = self.seite("Fotos" + (" (Fortsetzung)" if ab else ""))
            teil = [(f, foto_laden(f["datei"])) for f in self.d["fotos"][ab:ab + je]]
            h = min(68, max(b * bild[2] / bild[1] if bild else b * 0.5 for _, bild in teil))
            for i, (f, bild) in enumerate(teil):
                x, y = RAND + (i % 2) * (b + abstand), OBEN + 3 - h - (i // 2) * (h + 17)
                if bild:
                    k = min(b / bild[1], h / bild[2])
                    s.bild(bild[0], x, y, bild[1] * k, bild[2] * k)
                else:
                    s.rechteck(x, y, b, h, None, LINIE)
                    s.text(x + b / 2, y + h / 2, "Bild nicht lesbar", 3.0, mitte=True, farbe=GRAU)
                s.nummer(x + 2, y - 4.6, str(ab + i + 1))
                s.text(x + 6, y - 4.2, f"nach {dauer_text(f['t'])}, " + (f"Abstand vorne {zahl(f['vorne_mm'] / 10)} cm" if f["vorne_mm"] is not None else "Abstand nicht gemessen"), 2.8)
                s.text(x + 6, y - 8, f"Ort x {zahl(f['lage'][0] / 1000, 2)} m, y {zahl(f['lage'][1] / 1000, 2)} m, Fahrzeug {zahl(math.degrees(rund(f['lage'][2])))}°", 2.6, farbe=GRAU)

    def ereignisse(self):
        d = self.d
        zeilen = [[f"{int(max(0, e['t'])) // 60}:{int(max(0, e['t'])) % 60:02d}", e["text"]] for e in d["ereignisse"]]
        self.zwischentitel("Ereignisse", 60)
        self.tabelle("Ereignisse", [("Zeit", 16, False), ("Ereignis", INNEN - 16, False)], zeilen or [["–", "keine"]], neu=False)
        if d.get("dateien"):
            self.zwischentitel("Gespeicherte Dateien", 40)
            self.tabelle("Gespeicherte Dateien", [("Name", 130, False), ("Grösse", INNEN - 130, True)],
                         [[n, f"{zahl(g / 1024)} kB" if g < 1024 * 1024 else f"{zahl(g / 1024 / 1024, 1)} MB"] for n, g in d["dateien"]], neu=False)


def bericht_pdf(d):
    return Bericht(d).alles()


def bericht_csv(d):
    puffer = io.StringIO()
    schreiber = csv.writer(puffer, delimiter=";", lineterminator="\r\n")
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
