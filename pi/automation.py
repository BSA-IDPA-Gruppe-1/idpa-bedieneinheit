# -*- coding: utf-8 -*-
"""Automationen: selbst zusammengestellte Abläufe aus einzelnen Schritten (IDPA Gruppe 1, mit KI-Unterstützung).

Ein Ablauf ist eine Liste von Schritten (fahren, drehen, Foto, Karte messen, Wache ...). Erstellt und
gestartet wird er in der App im Bereich «Automation», gespeichert in ~/erkundung/automationen.json.

Sicherheit: läuft nur mit Freigabe, nur vom Steuergerät aus und nur mit laufendem LiDAR. Joystick,
Stopp-Taste, Not-Stopp, Sperren und Signalverlust (0,5 s) brechen sofort ab.
Genauigkeit: Es gibt keine Radsensoren. Strecke und Winkel werden zuerst aus den Reglersignalen
geschätzt. Nach jeder Fahrt und Drehung vergleicht das Programm den LiDAR-Scan mit dem vorher,
bessert einmal nach und lernt daraus, wie weit das Fahrzeug wirklich fährt und dreht.
"""
import json
import math
import os
import threading
import time
import uuid

MAX_AUTOMATIONEN = 30
MAX_SCHRITTE = 30
MAX_S = 3600                 # eine Automation dauert höchstens eine Stunde
FRONT_ANNAHME_MM = 250       # LiDAR-Mitte bis Front und bis Heck, solange nicht gemessen (aus Foto geschätzt)
ABSTAND_MM = 150             # so viel Platz bleibt mindestens vor einem Hindernis
HALBBREITE_MM = 180          # halbe Fahrzeugbreite mit Rand
DREH_RAND_MM = 30            # so viel Platz braucht es beim Drehen rundum zusätzlich
KOERPER_MM = 100             # nähere Punkte gehören zum Fahrzeug selbst
RUHE_S = 0.6                 # stillstehen, bevor ein Scan verglichen wird
WARTEN_HINDERNIS_S = 10.0    # so lange wartet «warten» auf einen freien Weg
ETAPPE_MM = 1000             # längere Fahrten in Etappen, dazwischen misst der LiDAR nach
ETAPPE_GRAD = 60
WACHE_SEKTOR = 5             # Grad
WACHE_NAEHER_MM = 300        # so viel näher als der Ruhezustand gilt als Bewegung
WACHE_PAUSE_S = 6.0          # nach einem Alarm

# Art: (Titel, {Feld: (Minimum, Maximum, Standard)})
ARTEN = {
    "fahren": ("Fahren", {"cm": (-500, 500, 50)}),
    "bis_hindernis": ("Fahren bis Hindernis", {"abstand_cm": (15, 200, 40)}),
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
        for feld, (unten, oben, standard) in felder.items():
            neu[feld] = _zahl(s.get(feld, standard), unten, oben, f"Schritt {i + 1}, {titel}")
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


class Automation:
    """st: Steuerung. m: Namensraum von fahrzeug.py (globals()), dort liegen konfig, freie_strecke usw.
    takt() läuft im Regeltakt (50 Hz) mit gesperrtem st.lock, langsame Dinge laufen in eigenen Fäden."""

    def __init__(self, st, m, datei):
        self.st, self.m, self.datei = st, m, datei
        self.lauf = None
        self.liste = []
        self.faktor_weg = self.faktor_dreh = 1.0     # wirklich / geschätzt, gelernt
        self.fehler = None
        self._laden()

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
        for n in ("faktor_weg", "faktor_dreh"):
            w = roh.get(n)
            if isinstance(w, (int, float)) and 0.3 <= w <= 3.0:
                setattr(self, n, float(w))

    def _schreiben(self, liste):
        self.datei.parent.mkdir(parents=True, exist_ok=True)
        neu = self.datei.with_suffix(".neu")
        with open(neu, "w", encoding="utf-8") as f:
            json.dump({"automationen": liste, "faktor_weg": round(self.faktor_weg, 3),
                       "faktor_dreh": round(self.faktor_dreh, 3)}, f, indent=1, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(neu, self.datei)

    def daten(self):
        with self.st.lock:
            return {"automationen": list(self.liste), "fehler": self.fehler,
                    "faktor_weg": round(self.faktor_weg, 2), "faktor_dreh": round(self.faktor_dreh, 2),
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
            with self.st.lock:
                a = next((a for a in self.liste if a["id"] == daten.get("id")), None)
                if a is None:
                    raise ValueError("Diese Automation gibt es nicht mehr")
                self._starten(a, client)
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
        st._alles_neutral()
        if lauf["schritt"].get("misst") and st.lidar.mittel is not None:
            st.lidar.mittel_abbrechen("Automation beendet")
        if lauf["video"]:                            # nur das eigene Video, nicht das des Bedieners
            threading.Thread(target=st.video_aktion, args=("stopp", lauf["client"]), daemon=True).start()
        st.meldung = text
        st.protokoll.schreiben(text, st, client)

    def stand(self):
        l = self.lauf
        if not l:
            return None
        return {"id": l["a"]["id"], "name": l["a"]["name"], "schritt": l["i"] + 1, "von": len(l["a"]["schritte"]),
                "runde": l["runde"], "runden": l["a"]["wiederholen"], "text": l["text"],
                "dauer_s": int(time.monotonic() - l["start"]), "alarme": l["alarme"]}

    # ---------- Ablauf ----------

    def takt(self, jetzt):
        l, st = self.lauf, self.st
        if not st.freigegeben:
            return self.beenden("Automation abgebrochen: Freigabe aufgehoben.")
        if not st.lidar.daten_frisch:
            return self.beenden("Automation abgebrochen: LiDAR fehlt.")
        if jetzt - l["start"] > MAX_S:
            return self.beenden("Automation beendet: länger als eine Stunde.")
        schritt = l["a"]["schritte"][l["i"]]
        if getattr(self, "_" + schritt["art"])(schritt, l["schritt"], jetzt) and self.lauf is l:
            self._weiter(jetzt)

    def _weiter(self, jetzt):
        l = self.lauf
        self._halt()
        l["i"] += 1
        if l["i"] >= len(l["a"]["schritte"]):
            if l["runde"] >= l["a"]["wiederholen"]:
                zusatz = f" {l['alarme']} Bewegungen erkannt." if l["alarme"] else ""
                return self.beenden(f"Automation «{l['a']['name']}» fertig.{zusatz}")
            l["runde"] += 1
            l["i"] = 0
        l.update(schritt={}, seit=jetzt)

    def _halt(self):
        self.st._rk_setzen(0.0, 0.0)

    def _steht(self):
        return not self.st.links.signal and not self.st.rechts.signal

    def _notiz(self, text):
        self.st.protokoll.schreiben("Automation: " + text, self.st)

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

    # ---------- Abstände ----------

    def _rand(self, name):
        return self.m["konfig"][name] or FRONT_ANNAHME_MM

    def _frei(self, vorwaerts):
        """Freier Weg ab Front oder Heck in mm, auf der Breite des Fahrzeugs."""
        punkte = self.st.lidar.scan_punkte()
        frei = self.m["freie_strecke"](punkte, 0 if vorwaerts else 180, HALBBREITE_MM, 6000.0)
        return frei - self._rand("lidar_front_mm" if vorwaerts else "lidar_heck_mm")

    def _platz_zum_drehen(self):
        nah = sorted(d for x, y in self.st.lidar.scan_punkte() if (d := math.hypot(x, y)) > KOERPER_MM)
        radius = max(self._rand("lidar_front_mm"), self._rand("lidar_heck_mm")) + DREH_RAND_MM
        return not nah or nah[min(1, len(nah) - 1)] >= radius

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
        self.beenden(f"Automation gestoppt: {was}.")
        return False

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
        if not self._faden(z, lambda: self.m["lage_bestimmen"](z["scan_neu"], z["scan_ab"], z["schaetzung"])):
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
        z.setdefault("rest", s["cm"] * 10.0)
        z.setdefault("phase", "beginn")
        self.lauf["text"] = f"fährt {abs(s['cm'])} cm {'vorwärts' if s['cm'] > 0 else 'rückwärts'}"
        return self._strecke(z, jetzt, None)

    def _bis_hindernis(self, s, z, jetzt):
        self.lauf["text"] = f"fährt bis {s['abstand_cm']} cm vor das Hindernis"
        z.setdefault("phase", "beginn")
        z.setdefault("rest", 5000.0)
        return self._strecke(z, jetzt, s["abstand_cm"] * 10.0)

    def _strecke(self, z, jetzt, ziel_abstand):
        rest, vor = z["rest"], z["rest"] > 0
        if z["phase"] == "beginn":
            if not self._etappe_beginnen(z, jetzt):
                return False
            z["phase"] = "fahrt"
        if z["phase"] == "fahrt":
            frei = self._frei(vor)
            grenze = ziel_abstand if ziel_abstand is not None else ABSTAND_MM
            gefahren = math.hypot(self.st.spur_pose[0] - z["ab"][0], self.st.spur_pose[1] - z["ab"][1])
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
            if weg <= 0 or jetzt - z["etappe_seit"] > 60:
                if ziel_abstand is not None:
                    self._notiz("kein Hindernis auf 5 m")
                    return True
                self._halt()
                z.update(phase="messen", halt_seit=jetzt)
                return False
            # sanft auf das Ziel zu: die letzten 15 cm langsamer, aber nie unter 10 %
            tempo = max(0.1, tempo * min(1.0, min(weg, max(0.0, frei - grenze)) / 150))
            tempo = tempo if vor else -tempo
            self.st._rk_setzen(tempo, tempo)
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
        z.setdefault("rest", math.radians(s["grad"]))
        z.setdefault("phase", "beginn")
        rest = z["rest"]
        if z["phase"] == "beginn":
            if not self._platz_zum_drehen():
                return self._blockiert(z, jetzt, "zu wenig Platz zum Drehen")
            z.pop("blockiert", None)
            if not self._etappe_beginnen(z, jetzt):
                return False
            z["phase"] = "fahrt"
        etappe = max(-math.radians(ETAPPE_GRAD), min(math.radians(ETAPPE_GRAD), rest))
        if z["phase"] == "fahrt":
            if not self._platz_zum_drehen():
                return self._blockiert(z, jetzt, "zu wenig Platz zum Drehen")
            z.pop("blockiert", None)
            gedreht = self.st.spur_pose[2] - z["ab"][2]
            if abs(gedreht) >= abs(etappe) - math.radians(1) or jetzt - z["etappe_seit"] > 30:
                self._halt()
                z.update(phase="messen", halt_seit=jetzt)
                return False
            d = max(self.lauf["a"]["tempo"] / 100, self.m["konfig"]["dreh_tempo_min"])
            d *= 1 if etappe > 0 else -1
            self.st._rk_setzen(d, -d)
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
