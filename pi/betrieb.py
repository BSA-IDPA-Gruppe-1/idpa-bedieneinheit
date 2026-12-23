# -*- coding: utf-8 -*-
"""Zuverlässigkeit (NF05): Betriebsbuch, Taktwächter und sicheres Ausschalten.
IDPA Gruppe 1, mit KI-Unterstützung.

Betriebsbuch   Jeder Programmlauf steht mit Fahrten und Störungen in ~/erkundung/betrieb.json. Fehlt beim
               nächsten Start das saubere Ende, war es ein Absturz (gleicher Systemstart) oder der Strom
               war weg (neuer Systemstart).
Taktwächter    Die Regelschleife hat ihren eigenen Watchdog. Bleibt sie selbst hängen, behielten die Regler
               den letzten Wert. Ein zweiter Faden setzt sie dann auf Neutral, ohne auf eine Sperre zu warten.
Neustart       Nach einem Absturz startet waechter.py das Programm neu, nach einem gewollten Ende nicht.
"""
import json
import math
import os
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

MAX_LAEUFE = 60
SPEICHERN_S = 5.0
HAENGER_S = 0.5            # so lange darf ein Takt der Regelschleife ausbleiben (sonst 0,02 s)
HAENGER_ENDE_S = 10.0      # hängt sie so lange, beendet sich das Programm, und waechter.py startet es neu
FAHRT_AB_S = 3.0           # so lange Bewegung zählt als Fahrt
FAHRT_PAUSE_S = 5.0        # nach so viel Stillstand beginnt die nächste Fahrt
CPU_GRENZE = 80            # °C, darüber drosselt der Pi
SHUTDOWN = "/usr/sbin/shutdown"
ZAEHLER = ("fahrten", "fahrzeit_s", "strecke_m", "programmfehler", "haenger", "signalverluste", "lidar_ausfaelle")


def systemstart():
    """Kennung, die sich nur beim Neustart des Pi ändert. Leer, wenn es sie nicht gibt (Laptop)."""
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        return ""


def _jetzt():
    return datetime.now().isoformat(timespec="seconds")


def json_ablegen(datei, daten):
    """Schreibt erst daneben und tauscht dann: Eine halb geschriebene Datei gibt es so nie."""
    datei.parent.mkdir(parents=True, exist_ok=True)
    neu = datei.with_suffix(".neu")
    with open(neu, "w", encoding="utf-8") as f:
        json.dump(daten, f, indent=1, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(neu, datei)


class Betrieb:
    """takt() läuft im Regeltakt mit gesperrtem st.lock, geschrieben wird in einem eigenen Faden."""

    def __init__(self, st, m, datei):
        self.st, self.m, self.datei = st, m, datei
        self.fehler = None
        self.laeufe = self._laden()
        boot = systemstart()
        vorher = self.laeufe[-1] if self.laeufe else None
        if vorher and vorher["art"] == "laeuft":     # kein sauberes Ende
            vorher["art"] = "absturz" if boot and vorher.get("boot") == boot else "strom"
            vorher["ende"] = vorher.get("lebt") or vorher["beginn"]
        self.vorher = vorher
        self.lauf = {"beginn": _jetzt(), "ende": None, "art": "laeuft", "lebt": _jetzt(), "boot": boot,
                     "pid": os.getpid(), "befehl": [sys.executable] + sys.argv, "ordner": os.getcwd(),
                     "simulation": st.sim, "cpu_max": None, "unterspannung": False, "takt_max_ms": 0,
                     **{z: 0 for z in ZAEHLER}}
        self.laeufe = (self.laeufe + [self.lauf])[-MAX_LAEUFE:]
        self._datei_lock = threading.Lock()           # nie zwei Fäden gleichzeitig an der Datei
        self.schlag = 0.0
        self.puls = None                              # Zeit des letzten Takts
        self.haengt = False
        self._fahrt_s = 0.0
        self._steht_seit = 0.0
        self._gezaehlt = False
        self._war = {"signal": False, "lidar": None, "fehler": None}
        self.darf_ausschalten = st.sim                # beim echten Pi unten geprüft
        self.sim_system = None                        # Simulation: was ausgelöst worden wäre
        self.speichern()
        threading.Thread(target=self._speicher_schleife, daemon=True).start()
        threading.Thread(target=self._waechter, daemon=True).start()

    # ---------- Datei ----------

    def _laden(self):
        try:
            roh = json.loads(self.datei.read_text(encoding="utf-8"))
            return [dict(l) for l in roh["laeufe"] if isinstance(l, dict) and "beginn" in l and "art" in l]
        except FileNotFoundError:
            return []
        except (OSError, ValueError, KeyError, TypeError) as e:
            self.fehler = "Betriebsbuch nicht lesbar, beginnt neu: " + str(e)
            return []

    def speichern(self):
        with self._datei_lock:
            self._speichern()

    def _speichern(self):
        with self.st.lock:
            self.lauf["lebt"] = _jetzt()
            daten = {"laeufe": [dict(l) for l in self.laeufe]}
        for l in daten["laeufe"]:
            for z in ("fahrzeit_s", "strecke_m"):
                l[z] = round(l.get(z, 0), 1)
        try:
            json_ablegen(self.datei, daten)
            self.fehler = None
        except OSError as e:
            self.fehler = "Betriebsbuch nicht gespeichert: " + str(e)

    def _speicher_schleife(self):
        if not self.st.sim:
            self.darf_ausschalten = self._shutdown_erlaubt()
        while self.st.laeuft:
            time.sleep(SPEICHERN_S)
            if self.st.laeuft:
                cpu = self.m["cpu_temperatur"]()
                if cpu != "":
                    self.lauf["cpu_max"] = max(self.lauf["cpu_max"] or 0, cpu)
                if not self.st.sim:
                    spannung = self.st._spannung_lesen()
                    self.lauf["unterspannung"] = bool(self.lauf["unterspannung"] or (spannung and spannung & 0x1))
                self.speichern()

    def ende(self):
        """Beim gewollten Beenden: Danach startet der Wächter das Programm nicht neu."""
        self.lauf["art"], self.lauf["ende"] = "beendet", _jetzt()
        self.speichern()

    # ---------- Regelschleife ----------

    def takt(self, dt, jetzt):
        st, l = self.st, self.lauf
        if self.puls is not None:
            l["takt_max_ms"] = max(l["takt_max_ms"], round((jetzt - self.puls) * 1000))
        self.puls = jetzt
        self.schlag = time.monotonic()               # eigene Uhr: Simulationen geben eine künstliche Zeit vor
        if st.links.signal or st.rechts.signal:
            l["fahrzeit_s"] += dt
            l["strecke_m"] += abs(st.links.ist + st.rechts.ist) / 2 * self.m["SPUR_VMAX_MM_S"] * st.automation.faktor_weg * dt / 1000
            self._fahrt_s += dt
            self._steht_seit = jetzt
            if not self._gezaehlt and self._fahrt_s >= FAHRT_AB_S:
                self._gezaehlt = True
                l["fahrten"] += 1
        elif self._fahrt_s and jetzt - self._steht_seit >= FAHRT_PAUSE_S:
            self._fahrt_s, self._gezaehlt = 0.0, False
        war = self._war
        if st.signalverlust and not war["signal"]:
            l["signalverluste"] += 1
        war["signal"] = st.signalverlust
        frisch = st.lidar.daten_frisch
        if war["lidar"] and not frisch:
            l["lidar_ausfaelle"] += 1
        war["lidar"] = frisch
        if st.fehler and st.fehler != war["fehler"]:
            l["programmfehler"] += 1
        war["fehler"] = st.fehler

    def _waechter(self):
        """Läuft neben der Regelschleife. Wartet nie auf st.lock, denn genau das könnte hängen."""
        while self.st.laeuft:
            time.sleep(0.1)
            if self.puls is None:
                continue
            alter = time.monotonic() - self.schlag
            if alter > HAENGER_S and not self.haengt:
                self.haengt = True
                for regler in (self.st.links, self.st.rechts):
                    try:
                        regler.sofort_neutral()
                    except Exception as e:
                        print("Taktwächter: Neutral nicht möglich an", regler.name, e)
                self.lauf["haenger"] += 1
                self.st.protokoll.schreiben(f"Fehler: Regelschleife steht seit {alter:.1f} s, Regler auf Neutral", self.st)
            elif alter > HAENGER_ENDE_S:
                print(f"Taktwächter: Regelschleife steht seit {alter:.0f} s, Programm beendet sich", flush=True)
                os._exit(3)                           # ohne sauberes Ende, zählt also als Absturz
            elif alter < HAENGER_S / 2:
                self.haengt = False

    # ---------- Auswertung ----------

    def seit(self, beginn):
        """Summe aller Läufe, die nach beginn (ISO Zeit) endeten, plus Abstürze und Stromausfälle dazwischen."""
        summe = {z: 0 for z in ZAEHLER}
        summe.update(abstuerze=0, strom=0, laeufe=0, cpu_max=None)
        with self.st.lock:
            for l in self.laeufe:
                if (l.get("ende") or l.get("lebt") or l["beginn"]) < beginn:
                    continue
                for z in ZAEHLER:
                    summe[z] += l.get(z, 0)
                summe["laeufe"] += 1
                summe["abstuerze"] += l["art"] == "absturz"
                summe["strom"] += l["art"] == "strom"
                if l.get("cpu_max") is not None:
                    summe["cpu_max"] = max(summe["cpu_max"] or 0, l["cpu_max"])
        return summe

    def punkt(self):
        """Prüfpunkt für den Startcheck."""
        v = self.vorher
        if v is None:
            return {"name": "Letzter Betrieb", "stufe": "ok", "wert": "erster Start", "tun": ""}
        wann = v["ende"][8:10] + "." + v["ende"][5:7] + ". " + v["ende"][11:16] if v.get("ende") else ""
        if v["art"] == "absturz":
            return {"name": "Letzter Betrieb", "stufe": "warnung", "wert": f"Programm abgestürzt, {wann}",
                    "tun": "Es läuft wieder. Kommt das öfter vor, das Fahrprotokoll und waechter.log sichern."}
        if v["art"] == "strom":
            return {"name": "Letzter Betrieb", "stufe": "ok", "wert": f"ohne Herunterfahren getrennt, {wann}",
                    "tun": "Schont die microSD: vor dem Trennen im Bereich System «Fahrzeug ausschalten» drücken."}
        return {"name": "Letzter Betrieb", "stufe": "ok", "wert": f"sauber beendet, {wann}", "tun": ""}

    # ---------- Ausschalten ----------

    @staticmethod
    def _shutdown_erlaubt():
        """Darf dieser Benutzer ohne Passwort herunterfahren? Das Einspiel-Skript richtet es ein."""
        try:
            return subprocess.run(["sudo", "-n", SHUTDOWN, "--help"], capture_output=True, timeout=5).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def system(self, aktion, client):
        """Pi herunterfahren oder neu starten. Nur im Stillstand, das Programm endet dabei sauber."""
        st = self.st
        texte = {"ausschalten": ("-h", "Fahrzeug fährt herunter. Warten, bis die grüne LED am Pi aus ist, dann die "
                                       "Regler aus und den Akku trennen."),
                 "neustart": ("-r", "Fahrzeug startet neu. In etwa einer Minute ist die App wieder da.")}
        if aktion not in texte:
            raise ValueError("Unbekannte Aktion")
        if not self.darf_ausschalten:
            raise ValueError("Ausschalten ist auf diesem Pi noch nicht eingerichtet")
        with st.lock:
            if st.links.signal or st.rechts.signal:
                raise ValueError("Zuerst anhalten")
            st._alles_neutral()
            st.rueckkehr = False
            st.freigegeben = False
            schalter, st.meldung = texte[aktion]
            st.protokoll.schreiben("Fahrzeug ausschalten" if aktion == "ausschalten" else "Fahrzeug neu starten", st, client)
        if st.sim:
            self.sim_system = aktion
            return
        # Eine Sekunde warten, damit die App die Antwort noch bekommt
        threading.Timer(1.0, lambda: subprocess.run(["sudo", "-n", SHUTDOWN, schalter, "now"], timeout=30)).start()


def dauer_text(sekunden):
    minuten, s = divmod(int(sekunden), 60)
    if minuten >= 60:
        return f"{minuten // 60} h {minuten % 60:02d} min"
    return f"{minuten} min {s:02d} s" if minuten else f"{s} s"


def zahl(wert, stellen=1):
    """Zahl mit Komma, wie überall in der App."""
    return "–" if wert is None or not math.isfinite(wert) else f"{wert:.{stellen}f}".replace(".", ",")
