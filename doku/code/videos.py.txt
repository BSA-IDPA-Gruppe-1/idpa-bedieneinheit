# -*- coding: utf-8 -*-
"""Videos zusätzlich als MP4 (H.264), IDPA Gruppe 1, mit KI-Unterstützung.

Aufgenommen wird weiterhin AVI aus einzelnen JPEG Bildern: Das kostet fast keine Rechenzeit, und jedes Bild ist
sofort gespeichert. Handys und Browser spielen AVI aber nicht ab. Darum wandelt dieses Modul fertige Videos im
Hintergrund um, solange das Fahrzeug steht. Das AVI bleibt als Original liegen.

Braucht das Paket PyAV (python3-av). Auf dem Pi ist es mit picamera2 schon installiert, ohne bleibt es bei AVI.
"""
import os
import re
import threading
import time
from collections import deque

QUALITAET = "23"             # H.264 CRF: kleiner ist besser und grösser, 23 ist üblich
FAEDEN = 2                   # zwei der vier Kerne bleiben immer frei
NACHHOLEN = 10               # so viele ältere Videos ohne MP4 werden nach einem Neustart nachgeholt


def verfuegbar():
    try:
        import av
        return "libx264" in av.codecs_available
    except ImportError:
        return False


def umwandeln(avi, mp4, warten=lambda: None):
    """Schreibt mp4 aus avi und gibt die Anzahl Bilder zurück. warten() wird vor jedem Bild aufgerufen."""
    import av
    neu, anzahl = mp4.with_suffix(".teil"), 0
    try:
        with av.open(str(avi)) as ein, av.open(str(neu), "w", format="mp4", options={"movflags": "+faststart"}) as aus:
            quelle = ein.streams.video[0]
            ziel = aus.add_stream("libx264", rate=quelle.average_rate or 30, options={"crf": QUALITAET, "preset": "veryfast"})
            ziel.width, ziel.height, ziel.pix_fmt = quelle.width // 2 * 2, quelle.height // 2 * 2, "yuv420p"
            ziel.codec_context.thread_count = FAEDEN
            for paket in ein.demux(quelle):
                warten()
                try:
                    bilder = paket.decode()
                except av.error.InvalidDataError:            # ein beschädigtes Bild überspringen
                    continue
                for bild in bilder:
                    bild = bild.reformat(ziel.width, ziel.height, "yuv420p")
                    bild.pts = None                          # gleichmässig, wie im AVI
                    aus.mux(ziel.encode(bild))
                    anzahl += 1
            aus.mux(ziel.encode(None))
        if not anzahl:
            raise ValueError("keine Bilder")
        zeit = avi.stat().st_mtime
        os.utime(neu, (zeit, zeit))                          # gehört zum selben Zeitpunkt wie das Original
        os.replace(neu, mp4)
        return anzahl
    finally:
        neu.unlink(missing_ok=True)


class Umwandler:
    """Arbeitet fertige Videos nacheinander ab. darf(): Im Moment ist Rechenzeit frei."""

    def __init__(self, darf, ein=lambda: True):
        self.darf, self.ein = darf, ein
        self.offen = deque()
        self.arbeitet = None         # Name des Videos, das gerade umgewandelt wird
        self.fehler = None
        self._neu = threading.Event()
        self.bereit = verfuegbar()
        if self.bereit:
            threading.Thread(target=self._lauf, daemon=True).start()

    def dazu(self, avi):
        if self.bereit and self.ein():
            self.offen.append(avi)
            self._neu.set()

    def nachholen(self, ordner):
        """Videos, deren Umwandlung ein Neustart unterbrochen hat. ordner: Liste der Ordner."""
        dateien = [d for o in ordner if o.is_dir() for d in o.glob("video_*.avi") if not d.with_suffix(".mp4").exists()]
        for avi in sorted(dateien, key=lambda d: d.stat().st_mtime, reverse=True)[:NACHHOLEN]:
            self.dazu(avi)
        for o in ordner:
            for rest in o.glob("video_*.teil") if o.is_dir() else ():
                rest.unlink(missing_ok=True)

    def _warten(self):
        while not self.darf():
            time.sleep(0.5)

    def _lauf(self):
        try:
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 15)      # Fahren und Livebild gehen vor
        except (AttributeError, OSError):
            pass
        while True:
            self._neu.wait()
            self._neu.clear()
            while self.offen:
                avi = self.offen.popleft()
                self._warten()
                self.arbeitet = avi.name
                try:
                    if avi.is_file():
                        umwandeln(avi, avi.with_suffix(".mp4"), self._warten)
                    self.fehler = None
                except Exception as e:                       # das AVI bleibt, darum nie ein Grund zum Anhalten
                    self.fehler = f"{avi.name}: {e}"
                    print("MP4 nicht möglich:", self.fehler)
                self.arbeitet = None


def bereich(kopf, groesse):
    """Range aus der HTTP Anfrage: (erstes, letztes Byte) oder None. iPhones spielen Videos nur so ab."""
    treffer = re.fullmatch(r"bytes=(\d*)-(\d*)", (kopf or "").strip())
    if not treffer or treffer[0] == "bytes=-" or not groesse:
        return None
    a, b = treffer[1], treffer[2]
    if not a:
        return max(0, groesse - int(b)), groesse - 1
    a, b = int(a), min(int(b), groesse - 1) if b else groesse - 1
    return (a, b) if a <= b else None
