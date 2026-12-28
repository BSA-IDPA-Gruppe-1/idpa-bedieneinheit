#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Schliesst Abnahme, Betriebsbuch, Grundriss, Rückkehr mit LiDAR und MP4 an fahrzeug.py an
(23.12.2026, IDPA Gruppe 1, mit KI-Unterstützung).

Die Funktionen selbst stehen in eigenen Dateien neben fahrzeug.py (abnahme.py, betrieb.py, raumplan.py,
heimweg.py, videos.py). Eigene Werte des Pi wie Pins, Drehrichtung und Kamera-Mitte bleiben unverändert.

Aufruf:  python3 abnahme_einbau.py fahrzeug.py [--pruefen]
Braucht vorher automation_einbau.py. Ende: 0 geändert, 1 passt nicht (nichts geändert), 2 schon drin.
"""
import difflib
import sys
from pathlib import Path

# (bisher, neu). Jede Stelle muss genau einmal vorkommen.
# --- Stellen Anfang ---
PY = [
('''import argparse
import csv
import hashlib
import hmac
''',
 '''import abnahme
import argparse
import betrieb
import csv
import hashlib
import fahrspur
import heimweg
import hmac
'''),
('''import queue
import re
''',
 '''import queue
import raumplan
import re
'''),
('''import time
import zipfile
''',
 '''import time
import videos
import zipfile
'''),
('''from urllib.parse import parse_qs, quote, unquote, urlparse

''',
 '''from urllib.parse import parse_qs, quote, unquote, urlparse

try:                       # nur Linux: wie viel liegt noch im Sendepuffer (Livebild)
    import fcntl
    import termios
except ImportError:
    fcntl = termios = None

'''),
('''RUECKKEHR_KEIN_FORTSCHRITT_S = 30.0   # so lange kein Wegpunkt erreicht: Abbruch
# Raum selbst erfassen: Karte messen, Standort in die Gesamtkarte, neue freie Richtung wählen, fahren
''',
 '''RUECKKEHR_KEIN_FORTSCHRITT_S = 30.0   # so lange kein Wegpunkt erreicht: Abbruch
RUECKKEHR_VERSUCHE = 3               # so oft versucht es den Rückweg bei einem Signalverlust
RUECKKEHR_PAUSE = 10.0               # s zwischen zwei Versuchen
# Raum selbst erfassen: Karte messen, Standort in die Gesamtkarte, neue freie Richtung wählen, fahren
'''),
('''KAMERA_NACHT_VERSTAERKUNG = 8.0  # Nachtmodus: feste höhere Verstärkung
KAMERA_AUFLOESUNGEN = ("320x240", "640x480", "800x600")
''',
 '''KAMERA_NACHT_VERSTAERKUNG = 8.0  # Nachtmodus: feste höhere Verstärkung
KAMERA_DUNKEL_US = 66_666        # im Dunkeln darf ein Bild so lange belichtet werden (15 Bilder/s), sonst gilt die Bildrate
KAMERA_NACHT_US = 120_000        # Nachtmodus: noch länger (8 Bilder/s). Grenzen der Automatik laut Kameradatei ov5647.json
KAMERA_AUFLOESUNGEN = ("320x240", "640x480", "800x600")
'''),
('''            (ordner / "lidar_gesamtkarte.svg").write_text(karte_svg(self.punkte, self.standorte), encoding="utf-8")
            (ordner / "lidar_gesamtkarte.csv").write_text(karte_csv(self.punkte, self.standorte), encoding="utf-8-sig")
''',
 '''            (ordner / "lidar_gesamtkarte.svg").write_text(karte_svg(self.punkte, self.standorte, False), encoding="utf-8")
            (ordner / "lidar_gesamtkarte.csv").write_text(karte_csv(self.punkte, self.standorte, False), encoding="utf-8-sig")
'''),
('''def karte_svg(punkte, standorte):
    x0, x1, y0, y1 = _grenzen(punkte)
''',
 '''def karte_grundriss(punkte, standorte):
    """Wände und Raummasse für die Exporte. Ohne numpy oder bei einem Fehler nur die Punkte."""
    try:
        return raumplan.grundriss(punkte, standorte)
    except Exception as e:
        print("Grundriss nicht berechnet:", e)
        return None


def karte_svg(punkte, standorte, mit_waenden=True):
    x0, x1, y0, y1 = _grenzen(punkte)
'''),
('''        t.append(f'<circle cx="{X(p[0]):.1f}" cy="{Y(p[1]):.1f}" r="2.4" fill="#000"/>')
    for nummer, st in enumerate(standorte):
''',
 '''        t.append(f'<circle cx="{X(p[0]):.1f}" cy="{Y(p[1]):.1f}" r="2.4" fill="#000"/>')
    g = karte_grundriss(punkte, standorte) if mit_waenden else None
    if g:
        for w in g["waende"]:
            t.append(f'<line x1="{X(w["a"][0]):.1f}" y1="{Y(w["a"][1]):.1f}" x2="{X(w["b"][0]):.1f}" y2="{Y(w["b"][1]):.1f}" '
                     f'stroke="#000" stroke-width="3"><title>{raumplan.meter(w["laenge_mm"])} m</title></line>')
        if g["laenge_mm"]:
            t.append(f'<text x="{breite - rand}" y="{hoehe - 28}" font-size="28" text-anchor="end">Raum {raumplan.masse_text(g)}</text>')
    for nummer, st in enumerate(standorte):
'''),
('''def karte_csv(punkte, standorte):
    z = [f"# {KARTE_TEXT}, Massstab 1:1", f"# Standorte: {len(standorte)}", "X_m;Y_m;Standort"]
    z += [f"{p[0] / 1000:.3f};{p[1] / 1000:.3f};{(p[2] if len(p) > 2 else 0) + 1}" for p in punkte]
''',
 '''def karte_csv(punkte, standorte, mit_waenden=True):
    z = [f"# {KARTE_TEXT}, Massstab 1:1", f"# Standorte: {len(standorte)}", "X_m;Y_m;Standort"]
    masse = raumplan.masse_text(karte_grundriss(punkte, standorte)) if mit_waenden else None
    if masse:
        z.insert(2, f"# Raum: {masse}")
    z += [f"{p[0] / 1000:.3f};{p[1] / 1000:.3f};{(p[2] if len(p) > 2 else 0) + 1}" for p in punkte]
'''),
('''    def text(x, y, inhalt, ebene="BESCHRIFTUNG", hoehe=0.08):
        add((0, "TEXT"), (8, ebene), (10, f"{x:.3f}"), (20, f"{y:.3f}"), (30, "0.0"), (40, hoehe), (1, inhalt))
''',
 '''    def text(x, y, inhalt, ebene="BESCHRIFTUNG", hoehe=0.08, winkel=0.0):
        add((0, "TEXT"), (8, ebene), (10, f"{x:.3f}"), (20, f"{y:.3f}"), (30, "0.0"), (40, hoehe), (1, inhalt), (50, f"{winkel:.1f}"))
'''),
('''    add((0, "SECTION"), (2, "TABLES"), (0, "TABLE"), (2, "LAYER"), (70, 3))
    for name, farbe in (("PUNKTE", 7), ("STANDORTE", 1), ("BESCHRIFTUNG", 3)):
''',
 '''    add((0, "SECTION"), (2, "TABLES"), (0, "TABLE"), (2, "LAYER"), (70, 5))
    for name, farbe in (("PUNKTE", 8), ("WAENDE", 7), ("MASSE", 5), ("STANDORTE", 1), ("BESCHRIFTUNG", 3)):
'''),
('''        add((0, "POINT"), (8, "PUNKTE"), (10, f"{p[0] / 1000:.3f}"), (20, f"{p[1] / 1000:.3f}"), (30, "0.0"))
    for nummer, st in enumerate(standorte):
''',
 '''        add((0, "POINT"), (8, "PUNKTE"), (10, f"{p[0] / 1000:.3f}"), (20, f"{p[1] / 1000:.3f}"), (30, "0.0"))
    g = karte_grundriss(punkte, standorte)
    for w in g["waende"] if g else []:
        linie(w["a"][0] / 1000, w["a"][1] / 1000, w["b"][0] / 1000, w["b"][1] / 1000, "WAENDE")
    for a, b, mass in raumplan.masslinien(g):
        linie(a[0] / 1000, a[1] / 1000, b[0] / 1000, b[1] / 1000, "MASSE")
        text((a[0] + b[0]) / 2000, (a[1] + b[1]) / 2000, mass, "MASSE", 0.1, math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])))
    for nummer, st in enumerate(standorte):
'''),
('''        g.ellipse((X(p[0]) - 2, Y(p[1]) - 2, X(p[0]) + 2, Y(p[1]) + 2), fill="black")
    for nummer, st in enumerate(standorte):
''',
 '''        g.ellipse((X(p[0]) - 2, Y(p[1]) - 2, X(p[0]) + 2, Y(p[1]) + 2), fill="black")
    plan = karte_grundriss(punkte, standorte)
    if plan:
        for w in plan["waende"]:
            g.line((X(w["a"][0]), Y(w["a"][1]), X(w["b"][0]), Y(w["b"][1])), fill="black", width=5)
        if plan["laenge_mm"]:
            masse = "Raum " + raumplan.masse_text(plan)
            g.text((breite - rand - g.textlength(masse, font=schrift), hoehe - 58), masse, fill="black", font=schrift)
    for nummer, st in enumerate(standorte):
'''),
('''KARTE_FORMATE = {"png": ("image/png", karte_png), "svg": ("image/svg+xml", karte_svg),
                 "csv": ("text/csv; charset=utf-8", karte_csv), "ply": ("text/plain; charset=utf-8", karte_ply),
''',
 '''def karte_pdf(punkte, standorte):
    return raumplan.plan_pdf(punkte, standorte, datetime.now().strftime("%d.%m.%Y %H:%M"))


KARTE_FORMATE = {"pdf": ("application/pdf", karte_pdf), "png": ("image/png", karte_png), "svg": ("image/svg+xml", karte_svg),
                 "csv": ("text/csv; charset=utf-8", karte_csv), "ply": ("text/plain; charset=utf-8", karte_ply),
'''),
('''    "rueckkehr_signalverlust": (RUECKKEHR_AKTIV, None, None, None, "Rückkehr bei Signalverlust (F02)", "", "Fahren"),
    "erkunden_tempo": (0.25, 0.1, 0.5, 0.05, "Tempo der Erkundung", "%", "Fahren"),
''',
 '''    "rueckkehr_signalverlust": (RUECKKEHR_AKTIV, None, None, None, "Rückkehr bei Signalverlust (F02)", "", "Fahren"),
    "rueckkehr_lidar": (True, None, None, None, "Rückkehr mit LiDAR: denselben Weg zurück, ohne zu wenden", "", "Fahren"),
    "erkunden_tempo": (0.25, 0.1, 0.5, 0.05, "Tempo der Erkundung", "%", "Fahren"),
'''),
('''    "video_qualitaet": (KAMERA_QUALITAET, 30, 95, 5, "Videoqualität", "%", "Kamera"),
    "lidar_offset": (LIDAR_OFFSET, -180, 180, 1, "LiDAR Ausrichtung", "°", "LiDAR"),
    "lidar_uhrzeigersinn": (LIDAR_UHRZEIGERSINN, None, None, None, "LiDAR dreht im Uhrzeigersinn", "", "LiDAR"),
    "akku_kapazitaet_mah": (AKKU_KAPAZITAET_MAH, 500, 10000, 100, "Kapazität", "mAh", "Akku"),
''',
 '''    "video_qualitaet": (KAMERA_QUALITAET, 30, 95, 5, "Videoqualität", "%", "Kamera"),
    "video_mp4": (True, None, None, None, "Videos auch als MP4 speichern", "", "Kamera"),
    "lidar_offset": (LIDAR_OFFSET, -180, 180, 1, "LiDAR Ausrichtung", "°", "LiDAR"),
    "lidar_uhrzeigersinn": (LIDAR_UHRZEIGERSINN, None, None, None, "LiDAR dreht im Uhrzeigersinn", "", "LiDAR"),
    "lidar_korrektur_mm": (LIDAR_KORREKTUR_MM, -100, 100, 1, "Korrektur jeder Distanz (aus dem Massbandvergleich)", "mm", "LiDAR"),
    "akku_kapazitaet_mah": (AKKU_KAPAZITAET_MAH, 500, 10000, 100, "Kapazität", "mAh", "Akku"),
'''),
('''class Livebild:
    """MJPEG Livebild mit picamera2 an CAM/DISP 0, OV5647 oder Camera Module 3. Optional.
''',
 '''def belichtung_werte():
    """Werte für AeExposureMode Normal und Long."""
    try:
        from libcamera import controls
        return controls.AeExposureModeEnum.Normal, controls.AeExposureModeEnum.Long
    except Exception:
        return 0, 2


class Livebild:
    """MJPEG Livebild mit picamera2 an CAM/DISP 0, OV5647 oder Camera Module 3. Optional.
'''),
('''        dauer = int(1_000_000 / self.einstellungen.get("bildrate", KAMERA_FPS))
''',
 '''        dauer = int(1_000_000 / self.einstellungen.get("bildrate", KAMERA_FPS))
        laengste = max(dauer, KAMERA_NACHT_US if self.einstellungen["nacht"] else KAMERA_DUNKEL_US)
'''),
# Nur dieser Wert: Der Pi hat in create_video_configuration noch die Drehung der Kamera um 180 Grad
('''"FrameDurationLimits": (dauer, dauer)''', '''"FrameDurationLimits": (dauer, laengste)'''),
('''        regler = {"Brightness": e["helligkeit"], "Contrast": e["kontrast"],
                  "ExposureValue": e["belichtung"]}
''',
 '''        regler = {"Brightness": e["helligkeit"], "Contrast": e["kontrast"],
                  "ExposureValue": e["belichtung"], "AeExposureMode": belichtung_werte()[bool(e["nacht"])]}
'''),
('''        self.thread = None

''',
 '''        self.thread = None
        self.fertig = None                 # Funktion, bekommt den Pfad jedes fertigen Videos

'''),
('''                if schreiber and time.monotonic() - schreiber.start >= VIDEO_MAX_SEKUNDEN:
                    schreiber.schliessen()
''',
 '''                if schreiber and time.monotonic() - schreiber.start >= VIDEO_MAX_SEKUNDEN:
                    self._abschliessen(schreiber)
'''),
('''                try:
                    schreiber.schliessen()
''',
 '''                try:
                    self._abschliessen(schreiber)
'''),
('''                    self.hinweis = "Video nicht vollständig: " + str(e)

''',
 '''                    self.hinweis = "Video nicht vollständig: " + str(e)

    def _abschliessen(self, schreiber):
        schreiber.schliessen()
        if self.fertig:
            self.fertig(schreiber.pfad)

'''),
('''                        aktuell.append((round(self._ausrichten(w), 1),
                                        d + LIDAR_KORREKTUR_MM, inten))
''',
 '''                        aktuell.append((round(self._ausrichten(w), 1),
                                        d + konfig["lidar_korrektur_mm"], inten))
'''),
('''def lage_bestimmen(scan, karte, schaetzung):
    """Lage des Fahrzeugs in der Gesamtkarte aus einem einzelnen Scan, ausgehend von der Schätzung
    (x, y mm, Winkel rad im Uhrzeigersinn). Gibt (x, y, Winkel) zurück oder None, wenn es nicht
    sicher passt (zu wenig Überlappung, zu grosser Restfehler oder zu weit weg von der Schätzung)."""
''',
 '''def lage_bestimmen(scan, karte, schaetzung, drehungen=(-20, 0, 20)):
    """Lage des Fahrzeugs in der Gesamtkarte aus einem einzelnen Scan, ausgehend von der Schätzung
    (x, y mm, Winkel rad im Uhrzeigersinn). Gibt (x, y, Winkel) zurück oder None, wenn es nicht
    sicher passt (zu wenig Überlappung, zu grosser Restfehler oder zu weit weg von der Schätzung).
    drehungen: so viel Grad neben der Schätzung beginnt je ein Versuch."""
'''),
('''    beste = None
    for dw in (-20, 0, 20):
''',
 '''    beste = None
    for dw in drehungen:
'''),
('''        self.ereignisse = deque(maxlen=50)
        self.warteschlange = queue.SimpleQueue()
''',
 '''        self.ereignisse = deque(maxlen=50)
        self.beobachter = []        # bekommen jeden Eintrag sofort, dürfen nicht warten
        self.warteschlange = queue.SimpleQueue()
'''),
('''                                    "art": art, "stufe": stufe})
        self.warteschlange.put([
''',
 '''                                    "art": art, "stufe": stufe})
        for beobachter in self.beobachter:
            beobachter(ereignis)
        self.warteschlange.put([
'''),
('''        self.video = Videoaufnahme(self.livebild)
        self.lock = threading.RLock()
''',
 '''        self.video = Videoaufnahme(self.livebild)
        self.umwandler = videos.Umwandler(self._zeit_fuer_mp4, lambda: konfig["video_mp4"])
        self.video.fertig = self.umwandler.dazu
        self.lock = threading.RLock()
'''),
('''        self.rueckkehr = False
        self.ek = None                     # Erkundung: Zustand, None wenn keine läuft
        self.automation = automation.Automation(self, globals(), DATENORDNER.parent / "automationen.json")

''',
 '''        self.rueckkehr = False
        self.rk_versuche = 0               # misslungene Rückfahrten seit dem Signalverlust
        self.ek = None                     # Erkundung: Zustand, None wenn keine läuft
        self.front_schaetzung_mm = 0       # gilt, solange lidar_front_mm nicht gemessen ist
        self.automation = automation.Automation(self, globals(), DATENORDNER.parent / "automationen.json")
        self.heimweg = heimweg.Heimweg(self, globals())
        self.fahrspur = fahrspur.Spurmesser(self, globals())
        self.antrieb = fahrspur.Antrieb(self, globals())

'''),
('''        self._signal_unterdrueckt = 0
        self.protokoll.schreiben("Start, Neutral 1500 us", self)
        threading.Thread(target=self._ueberwachung, daemon=True).start()
''',
 '''        self._signal_unterdrueckt = 0
        self.betrieb = betrieb.Betrieb(self, globals(), DATENORDNER.parent / "betrieb.json")
        self.abnahme = abnahme.Abnahme(self, globals(), DATENORDNER.parent / "abnahme")
        self.protokoll.schreiben("Start, Neutral 1500 us", self)
        self.umwandler.nachholen([DATENORDNER] + sorted(EINSATZ_ORDNER.glob("*")))
        threading.Thread(target=self._ueberwachung, daemon=True).start()
'''),
('''                if self.rueckkehr and self.rk.get("heim"):
                    self._signal_ereignis("Signal wieder da", client)
                elif self.rueckkehr:
                    self._rueckkehr_beenden("Rückkehr abgebrochen, Verbindung wieder da", client)
                else:
                    self.meldung = "Verbindung wieder hergestellt."
                    self._signal_ereignis("Signal wieder da", client)
''',
 '''                self.rk_versuche = 0
                # Eine laufende Rückkehr geht weiter: Bei schwachem Funk käme das Fahrzeug sonst nie an
                self.meldung = ("Verbindung wieder da. Fährt weiter zum Startpunkt, der Joystick übernimmt." if self.rueckkehr
                                else "Verbindung wieder hergestellt.")
                self._signal_ereignis("Signal wieder da", client)
'''),
('''            self.rueckkehr = False
            self.signalverlust = False
''',
 '''            self.rueckkehr = False
            self.rk_versuche = 0
            self.signalverlust = False
'''),
('''        with self.lock:
            self._befehl_ausfuehren(0.0, 0.0, client, seq, True)
''',
 '''        with self.lock:
            if self.rueckkehr and self.freigegeben and client and client == self.aktiver_client:
                self._rueckkehr_beenden("Rückkehr gestoppt.", client)
            self._befehl_ausfuehren(0.0, 0.0, client, seq, True)
'''),
('''            self.warte_auf_druck = False
        if self.automation.lauf:
''',
 '''            self.warte_auf_druck = False
        elif self.rueckkehr:    # nur losgelassen, zum Beispiel verspätet nach einem Signalverlust
            return
        if self.automation.lauf:
'''),
('''            punkte.append({"name": "Unterspannung", "stufe": "ok", "wert": "keine", "tun": ""})
        return punkte
''',
 '''            punkte.append({"name": "Unterspannung", "stufe": "ok", "wert": "keine", "tun": ""})
        if raumplan.np is None:
            punkte.append({"name": "Rechenpaket", "stufe": "warnung", "wert": "python3-numpy fehlt",
                           "tun": "Ohne dieses Paket gibt es keine Gesamtkarte, keine Raummasse und keine genaue Rückkehr."})
        if datetime.now().year < 2026:     # der Pi hat keine Uhr mit Batterie
            punkte.append({"name": "Uhrzeit", "stufe": "warnung", "wert": datetime.now().strftime("%d.%m.%Y %H:%M"),
                           "tun": "Die Uhr stimmt nicht, sie stellt sich mit Internet von selbst. Bis dahin haben Dateien ein falsches Datum."})
        punkte.append(self.betrieb.punkt())
        return punkte
'''),
('''                "warnung_mm": konfig["kollision_warnung_mm"], "stopp_mm": konfig["kollision_stopp_mm"],
                "front_mm": konfig["lidar_front_mm"]}
''',
 '''                "warnung_mm": konfig["kollision_warnung_mm"], "stopp_mm": konfig["kollision_stopp_mm"],
                "front_mm": konfig["lidar_front_mm"] or self.front_schaetzung_mm}
'''),
('''    def video_aktion(self, aktion, client):
        if aktion == "start":
''',
 '''    def _zeit_fuer_mp4(self):
        """Umgewandelt wird nur im Stillstand, ohne laufendes Video, mit genug Platz und nicht zu warm."""
        warm = cpu_temperatur() or 0       # leer, wenn nicht messbar
        return (self.laeuft and not (self.links.signal or self.rechts.signal or self.video.aktiv or self.rueckkehr)
                and not self.speicher_knapp() and warm < 75)

    def video_aktion(self, aktion, client):
        if aktion == "start":
'''),
('''        self.rueckkehr = False
        self._alles_neutral()
''',
 '''        self.rueckkehr = False
        if self.signalverlust:             # misslungen: nach einer Pause noch einmal versuchen
            self.rk_versuche += 1
            self.signalverlust_seit = time.monotonic() + RUECKKEHR_PAUSE - RUECKKEHR_WARTEZEIT
        self._alles_neutral()
'''),
('''            self.automation.spur_neu()     # merkt sich, wo das in der Gesamtkarte ist
        self.spur_pose = [0.0, 0.0, 0.0]   # x mm, y mm, Winkel rad im Uhrzeigersinn ab +y
        self.spur = [[0.0, 0.0]]
''',
 '''            self.automation.spur_neu()     # merkt sich, wo das in der Gesamtkarte ist
        if hasattr(self, "heimweg"):
            self.heimweg.neu()
        self.spur_pose = [0.0, 0.0, 0.0]   # x mm, y mm, Winkel rad im Uhrzeigersinn ab +y
        if hasattr(self, "fahrspur"):
            self.fahrspur.neu()
        self.spur = [[0.0, 0.0]]
'''),
('''    def _spur_takt(self, dt):
        # Bahngeschwindigkeit beider Seiten aus dem Signal nach der Rampe (ohne Invertierung)
        vl = self.links.ist * SPUR_VMAX_MM_S
        vr = self.rechts.ist * SPUR_VMAX_MM_S
        if vl == 0 and vr == 0:
            return
''',
 '''    def _spur_takt(self, dt, jetzt):
        """Lage seit dem Startpunkt nachführen: aus dem LiDAR, ohne ihn aus den Reglersignalen geschätzt."""
        self.fahrspur.takt(dt, jetzt)
'''),
('''        # Faktoren: wirklich gefahren / geschätzt, gelernt in den Automationen aus dem LiDAR
        p[2] += (vl - vr) / SPURBREITE_MM * dt * self.automation.faktor_dreh
        v = (vl + vr) / 2 * self.automation.faktor_weg
        p[0] += v * math.sin(p[2]) * dt
        p[1] += v * math.cos(p[2]) * dt
''',
 ''''''),
('''            self.spur_version += 1

''',
 '''            self.spur_version += 1

    def status_rueckweg_m(self):
        """Länge des gespeicherten Wegs seit dem Startpunkt."""
        return (len(self.spur) - 1) * SPUR_ABSTAND_MM / 1000

    def karte_daten(self):
        """(Punkte, Standorte, Kennung) der Gesamtkarte, sonst der letzten gemittelten Karte."""
        g = self.gesamtkarte
        with g.lock:
            if g.punkte:
                return list(g.punkte), list(g.standorte), f"gesamt{g.version}"
        info = self.lidar.karte_info
        punkte = [polar_zu_xy(w, d) + (0,) for w, d in self.lidar.karte]
        return punkte, [{"x": 0.0, "y": 0.0, "winkel": 0.0}] if punkte else [], info["name"] if info else "leer"

'''),
('''        """Wegpunkte: die Fahrspur rückwärts, alle 10 cm ein Punkt, zuletzt der Startpunkt."""
        punkte = self.spur[::-1]
''',
 '''        """Wegpunkte: die Fahrspur rückwärts, alle 10 cm ein Punkt, zuletzt der Startpunkt."""
        if self.ek:                        # sonst bliebe sie im Hintergrund stehen und führe danach weiter
            self._erkunden_beenden(f"Erkundung beendet: {grund}, fährt zurück.")
        punkte = self.spur[::-1]
'''),
('''        self.protokoll.schreiben(f"Rückkehr gestartet ({grund}), Weg etwa {weg:.1f} m", self, client)

''',
 '''        self.protokoll.schreiben(f"Rückkehr gestartet ({grund}), Weg etwa {weg:.1f} m", self, client)
        self.heimweg.starten()             # kennt der LiDAR den Weg, führt er

    def rueckkehr_nach_spur(self, ziele):
        """Der Weg mit dem LiDAR ist versperrt: den Rest mit Ausweichen fahren. ziele: Wegpunkte in der Fahrspur."""
        jetzt = time.monotonic()
        self.rk.update(ziele=ziele[::2] + ziele[-1:], i=0, phase="fahren", phase_seit=jetzt, fortschritt=jetzt)
        self.meldung = "Rückkehr: Weg versperrt, sucht einen anderen. Joystick, Not-Stopp oder der Knopf brechen ab."

    def _rueckkehr_offen(self):
        """F02: Das Fahrzeug steht ohne Verbindung und soll den Rückweg (noch einmal) versuchen."""
        return (konfig["rueckkehr_signalverlust"] and self.freigegeben and self.signalverlust and not self.rueckkehr
                and len(self.spur) > 1 and self.rk_versuche < RUECKKEHR_VERSUCHE)

'''),
('''        self.links.soll = max(-1.0, min(1.0, links))
        self.rechts.soll = max(-1.0, min(1.0, rechts))
''',
 '''        """Selbständig fahren: Anteile des Tempos je Seite, der Antrieb macht daraus Gas."""
        links, rechts = self.antrieb.setzen(max(-1.0, min(1.0, links)), max(-1.0, min(1.0, rechts)))
        self.links.soll, self.rechts.soll = links, rechts
'''),
('''            self._rueckkehr_beenden("Rückkehr abgebrochen: LiDAR fehlt, ohne Hindernis-Erkennung fährt es nicht selbst.")
            return
''',
 '''            self._rueckkehr_beenden("Rückkehr abgebrochen: LiDAR fehlt, ohne Hindernis-Erkennung fährt es nicht selbst.")
            return
        if self.heimweg.lauf:
            self.heimweg.takt(jetzt)
            return
'''),
('''        if rk["i"] == len(ziele) - 1 and dist < RUECKKEHR_ENDE_MM:
            self._rueckkehr_beenden("Startpunkt erreicht.")
''',
 '''        if rk["i"] == len(ziele) - 1 and dist < RUECKKEHR_ENDE_MM:
            self.heimweg.nachmessen()
            self._rueckkehr_beenden("Startpunkt erreicht.")
'''),
('''        grenze = math.radians(RUECKKEHR_DREHEN_GRAD)
        vorne = self.lidar.vorne_mm
''',
 '''        grenze = math.radians(RUECKKEHR_DREHEN_GRAD)
        vorne = min(6000 if self.lidar.vorne_mm is None else self.lidar.vorne_mm, self.heimweg._frei(True))    # auch vor den Rädern
        if self.antrieb.haengt:
            self._rueckkehr_beenden("Rückkehr abgebrochen: Das Fahrzeug steckt fest.")
            return
'''),
('''            if (konfig["rueckkehr_signalverlust"] and self.freigegeben and self.signalverlust
                    and not self.rueckkehr and len(self.spur) > 1 and self.lidar.daten_frisch
                    and jetzt - self.signalverlust_seit > RUECKKEHR_WARTEZEIT):
''',
 '''            offen = self._rueckkehr_offen()
            if offen and self.lidar.daten_frisch and jetzt - self.signalverlust_seit > RUECKKEHR_WARTEZEIT:
'''),
('''            # Gerät neu freigeben kann. Kommt es innerhalb STEUERGERAET_HALTEN zurück, fährt es weiter.
            if (self.freigegeben and self.signalverlust and not self.rueckkehr
                    and jetzt - self.letzter_kontakt.get(self.aktiver_client, 0.0) > STEUERGERAET_HALTEN):
''',
 '''            # Gerät neu freigeben kann. Kommt es innerhalb STEUERGERAET_HALTEN zurück, fährt es weiter.
            # Ist noch ein Versuch der Rückkehr offen, wartet es darauf höchstens eine Minute (LiDAR fehlt).
            if (self.freigegeben and self.signalverlust and not self.rueckkehr
                    and not (offen and jetzt - self.signalverlust_seit < 60)
                    and jetzt - self.letzter_kontakt.get(self.aktiver_client, 0.0) > STEUERGERAET_HALTEN):
'''),
('''            self.automation.nebenbei(jetzt)

''',
 '''            self.automation.nebenbei(jetzt)
            self.heimweg.nebenbei(jetzt)

'''),
('''            self.rechts.takt(dt, jetzt)
            self._spur_takt(dt)
''',
 '''            self.rechts.takt(dt, jetzt)
            self._spur_takt(dt, jetzt)
'''),
('''            self.akku.takt(dt, self.links.ist * self.links.trimm, self.rechts.ist * self.rechts.trimm)

''',
 '''            self.akku.takt(dt, self.links.ist * self.links.trimm, self.rechts.ist * self.rechts.trimm)
            self.betrieb.takt(dt, jetzt)
            self.abnahme.takt(dt, jetzt)

'''),
('''                "automation_neben": self.automation.stand_neben(),
                "fahrspur": {"version": self.spur_version, "punkte": len(self.spur),
''',
 '''                "automation_neben": self.automation.stand_neben(),
                "abnahme": self.abnahme.stand(),
                "ausschalten": self.betrieb.darf_ausschalten,
                "fahrspur": {"version": self.spur_version, "punkte": len(self.spur),
'''),
('''                "rueckkehr": self.rueckkehr,
                "rueckweg_m": round((len(self.spur) - 1) * SPUR_ABSTAND_MM / 1000, 1),
''',
 '''                "rueckkehr": self.rueckkehr,
                "rueckweg_m": round(self.status_rueckweg_m(), 1),
'''),
('''        self.laeuft = False
        with self.lock:
''',
 '''        self.laeuft = False
        self.betrieb.ende()                # gewolltes Ende, kein Absturz
        with self.lock:
'''),
('''    return png

''',
 r'''    return png


def ungesendet(verbindung):
    """Bytes, die noch auf das WLAN warten. Ohne diese Zahl (Windows) gilt 0.

    Der Sendepuffer fasst mehrere Bilder. Ist das WLAN schwach, lägen sie dort Schlange, und das
    Livebild hinkte immer weiter nach. So wartet höchstens ein Bild, das nächste ist immer aktuell."""
    if termios is None:
        return 0
    try:
        return struct.unpack("i", fcntl.ioctl(verbindung, termios.TIOCOUTQ, b"\0" * 4))[0]
    except OSError:
        return 0

'''),
('''                self._json(steuerung.automation.daten())
            elif url.path == "/api/konfig":
''',
 '''                self._json(steuerung.automation.daten())
            elif url.path == "/api/abnahme":
                test = parse_qs(url.query).get("test", [""])[0]
                try:
                    self._json(steuerung.abnahme.ansicht(test) if test else steuerung.abnahme.uebersicht())
                except ValueError as e:
                    self._json({"fehler": str(e)}, 404)
            elif url.path.startswith("/abnahme/"):
                self._abnahme(unquote(url.path[len("/abnahme/"):]))
            elif url.path == "/api/raumplan":
                punkte, standorte, kennung = steuerung.karte_daten()
                self._json(dict(steuerung.abnahme.grundriss() or {}, kennung=kennung))
            elif url.path == "/api/konfig":
'''),
('''            # Andere Geräte schauen nur zu, nur die Übernahme dürfen sie anfragen
            if steuerung._anderes_geraet(client) and pfad not in ("/api/uebernahme", "/api/sim"):
''',
 '''            # Andere Geräte schauen nur zu, nur die Übernahme dürfen sie anfragen
            if steuerung._anderes_geraet(client) and pfad not in ("/api/uebernahme", "/api/sim", "/api/abnahme"):
'''),
('''                    antwort["automation_id"] = steuerung.automation.aktion(daten, client)
                elif pfad == "/api/foto":
''',
 '''                    antwort["automation_id"] = steuerung.automation.aktion(daten, client)
                elif pfad == "/api/abnahme":
                    steuerung.abnahme.aktion(daten, client)
                elif pfad == "/api/system":
                    steuerung.betrieb.system(str(daten.get("aktion", "")), client)
                elif pfad == "/api/foto":
'''),
(r'''                    letztes = nummer
                    self.wfile.write(b"--BILD\r\nContent-Type: image/jpeg\r\n"
''',
 r'''                    letztes = nummer
                    if ungesendet(self.connection) > len(bild):     # WLAN kommt nicht nach: Bild auslassen
                        continue
                    self.wfile.write(b"--BILD\r\nContent-Type: image/jpeg\r\n"
'''),
('''        def _karte_export(self, art):
            g = steuerung.gesamtkarte
''',
 '''        def _karte_export(self, art):
'''),
('''            with g.lock:
                punkte, standorte = list(g.punkte), list(g.standorte)
            if not punkte:      # Noch keine Gesamtkarte: die letzte gemittelte Karte
                punkte = [polar_zu_xy(w, d) + (0,) for w, d in steuerung.lidar.karte]
                standorte = [{"x": 0.0, "y": 0.0, "winkel": 0.0}] if punkte else []
''',
 '''            punkte, standorte, _ = steuerung.karte_daten()
'''),
('''            self.send_header("Content-Disposition", f'attachment; filename="{name}"')
            self.end_headers()
''',
 '''            self.send_header("Content-Disposition", f'attachment; filename="{name}"')
            self.end_headers()
            self.wfile.write(inhalt)

        def _abnahme(self, name):
            datei = steuerung.abnahme.abruf(name)
            if datei is None:
                self._text("Nicht gefunden", "text/plain; charset=utf-8", 404)
                return
            inhalt, typ, anhang = datei
            self.send_response(200)
            self.send_header("Content-Type", typ)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(inhalt)))
            if anhang:
                stamm, endung = os.path.splitext(os.path.basename(name))
                self.send_header("Content-Disposition",
                                 f'attachment; filename="{stamm}{"" if endung == ".tex" else datetime.now().strftime("_%Y%m%d")}{endung}"')
            self.end_headers()
'''),
('''            typ = {".csv": "text/csv; charset=utf-8", ".jpg": "image/jpeg",
                   ".svg": "image/svg+xml", ".avi": "video/x-msvideo",
''',
 '''            typ = {".csv": "text/csv; charset=utf-8", ".jpg": "image/jpeg",
                   ".svg": "image/svg+xml", ".avi": "video/x-msvideo", ".mp4": "video/mp4",
'''),
('''                groesse = os.fstat(f.fileno()).st_size
                self.send_response(200)
                self.send_header("Content-Type", typ)
                self.send_header("Content-Length", str(groesse))
''',
 '''                groesse = os.fstat(f.fileno()).st_size
                teil = videos.bereich(self.headers.get("Range"), groesse)
                a, b = teil or (0, groesse - 1)
                self.send_response(206 if teil else 200)
                self.send_header("Content-Type", typ)
                self.send_header("Content-Length", str(b - a + 1))
                self.send_header("Accept-Ranges", "bytes")
                if teil:
                    self.send_header("Content-Range", f"bytes {a}-{b}/{groesse}")
'''),
('''                self.end_headers()
                shutil.copyfileobj(f, self.wfile, 256 * 1024)
''',
 '''                self.end_headers()
                f.seek(a)
                rest = b - a + 1
                while rest > 0 and (stueck := f.read(min(256 * 1024, rest))):
                    self.wfile.write(stueck)
                    rest -= len(stueck)
'''),
('''    steuerung = Steuerung(sim=args.sim)      # lädt auch die Einstellungen samt PIN
    if PIN_AKTIV:
''',
 '''    steuerung = Steuerung(sim=args.sim)      # lädt auch die Einstellungen samt PIN
    if "erkunden_max" in KONFIG_SCHEMA:      # Abstände zählen ab der geschätzten Kameraspitze, auch die Kreise im Radar
        steuerung.front_schaetzung_mm = erkundung.FRONT_MM
    if PIN_AKTIV:
'''),
]

# Stand 24.12.2026, kommt nach PY: LiDAR-Ausrichtung auch für die Rückkehr, Not-Stopp, Stopp und Kollisionsschutz in
# seltenen Abfolgen. Steht PY schon in fahrzeug.py, kommt nur noch das dazu.
SICHER = [
('''            self.hindernis_bis = 0.0
            self.warte_auf_druck = True
            self._alles_neutral()
            self.rueckkehr = False
''',
 '''            self.hindernis_bis = 0.0
            self.warte_auf_druck = True
            self._alles_neutral()
            # Freigabe gleich nach einem Not-Stopp: Was von selbst fuhr, darf nicht weiterfahren
            if self.automation.lauf:
                self.automation.beenden("Automation abgebrochen: neu freigegeben.", client)
            if self.ek:
                self._erkunden_beenden("Erkundung abgebrochen: neu freigegeben.", client)
            self.rueckkehr = False
'''),
('''        """Stopp im Steuerkreuz und Leertaste: ohne Bremsrampe."""
        with self.lock:
            if self.rueckkehr and self.freigegeben and client and client == self.aktiver_client:
                self._rueckkehr_beenden("Rückkehr gestoppt.", client)
            self._befehl_ausfuehren(0.0, 0.0, client, seq, True)
            if client and client == self.aktiver_client and not self.testfahrt_bis:
''',
 '''        """Stopp im Steuerkreuz und Leertaste: ohne Bremsrampe. Gilt immer, auch verspätet und in der Testfahrt."""
        with self.lock:
            if self.rueckkehr and self.freigegeben and client and client == self.aktiver_client:
                self._rueckkehr_beenden("Rückkehr gestoppt.", client)
            if self.testfahrt_bis and client and client == self.aktiver_client:
                self._alles_neutral()
                self.protokoll.schreiben("Testfahrt abgebrochen", self, client)
            self._befehl_ausfuehren(0.0, 0.0, client, seq, True)
            if self.automation.lauf and client and client == self.aktiver_client:       # Laufnummer war veraltet
                self.automation.beenden("Automation abgebrochen, manuelle Steuerung", client)
            if self.ek and client and client == self.aktiver_client:
                self._erkunden_beenden("Erkundung abgebrochen, manuelle Steuerung", client)
            if client and client == self.aktiver_client:
'''),
('''        elif not frisch:
            self.kollision_sperre = False
            zustand = "inaktiv"
''',
 '''        elif not frisch:
            # Fällt der LiDAR genau vor dem Hindernis aus, bleibt vorne gesperrt, bis der Joystick losgelassen wird
            self.kollision_sperre = vorher and self.richtung != "stopp"
            zustand = "inaktiv"
'''),
('''            self.freigegeben = False
            self.rueckkehr = False
            self.richtung = "stopp"
            self.fehler = text
''',
 '''            self.freigegeben = False
            self.rueckkehr = False
            self.testfahrt_bis = 0.0
            self.richtung = "stopp"
            self.eingabe = (0.0, 0.0)      # sonst führe es los, sobald sich der Kollisionsschutz ändert
            self.fehler = text
'''),
('''        links, rechts = self.eingabe
        tempo = min(self.tempo, TESTFAHRT_TEMPO) if self.testfahrt_bis else self.tempo
''',
 '''        links, rechts = self.eingabe if self.freigegeben else (0.0, 0.0)
        tempo = min(self.tempo, TESTFAHRT_TEMPO) if self.testfahrt_bis else self.tempo
'''),
('''                    with steuerung.lock:
                        steuerung.spur_loeschen()
''',
 '''                    steuerung.fahrspur_loeschen(client)
'''),
('''    def rueckkehr_aktion(self, aktion, client):
''',
 '''    def fahrspur_loeschen(self, client):
        """Knopf «Spur löschen». Nicht während es selbst fährt: Der Startpunkt läge sonst plötzlich hier."""
        with self.lock:
            if self.rueckkehr or self.ek or self.automation.lauf:
                self.meldung = "Während das Fahrzeug selbst fährt, lässt sich die Fahrspur nicht löschen."
                return
            self.spur_loeschen()

    def rueckkehr_aktion(self, aktion, client):
'''),
('''            return
        if self.heimweg.lauf:
            self.heimweg.takt(jetzt)
''',
 '''            return
        if self.fahrspur.ausrichtung.haelt_an():       # LiDAR war verdreht, wird im Stillstand korrigiert
            rk["fortschritt"] = jetzt
            return
        if self.heimweg.lauf:
            self.heimweg.takt(jetzt)
'''),
]
# --- Stellen Ende ---


def einbauen(t, stellen):
    """Gibt den neuen Text zurück, None, wenn etwas nicht passt."""
    fehlt = [alt for alt, _ in stellen if t.count(alt) != 1]
    if fehlt:
        print(f"FEHLER, nichts geändert. {len(fehlt)} von {len(stellen)} Stellen passen nicht:")
        for alt in fehlt:
            erste = next((z for z in alt.splitlines() if z.strip()), "?")
            print("  " + erste.strip()[:100])
            zeilen = t.splitlines()                     # zeigt, was an dieser Stelle wirklich steht
            nah = difflib.get_close_matches(erste, zeilen, 1, 0.5)
            if nah:
                i = zeilen.index(nah[0])
                print(f"  Im Programm ab Zeile {i + 1}:")
                print("\n".join("    | " + z for z in zeilen[i:i + len(alt.splitlines()) + 2]))
        return None
    for alt, neu in stellen:
        t = t.replace(alt, neu)
    return t


def main():
    argumente = [a for a in sys.argv[1:] if not a.startswith("--")]
    datei = Path(argumente[0] if argumente else "fahrzeug.py")
    t = datei.read_text(encoding="utf-8")
    if "def fahrspur_loeschen(" in t:
        print("Abnahme ist schon eingebaut.")
        return 2
    if "automation.Automation(" not in t:
        print("FEHLER: Zuerst «Automation» einspielen. Nichts geändert.")
        return 1
    if "abnahme.Abnahme(" not in t:
        t = einbauen(t, PY)
    t = t and einbauen(t, SICHER)
    if not t:
        return 1
    compile(t, str(datei), "exec")
    if "--pruefen" not in sys.argv:
        datei.write_text(t, encoding="utf-8")
    print("Abnahme " + ("passt." if "--pruefen" in sys.argv else "eingebaut."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
