#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Feiner fahren: Regler-Kennlinie, Lenkdämpfung, Freigabe nach Signalverlust
IDPA Gruppe 1, 21.12.2026

1. Regler-Kennlinie: fahrzeug.py kann Tempo und Joystick auf den Bereich verteilen, in dem der
   Regler wirklich steuert: von «Anlaufwert» (Motor dreht gerade) bis «Regler voll bei»
   (schneller wird er nicht). Standard 0 % und 100 %, also keine Umrechnung.
   Beide Werte in der App unter Einstellungen → Fahren. Die Neutralschwelle sinkt von 4 % auf 1 %,
   damit auch kleine Joystick-Ausschläge ankommen.
2. Lenkdämpfung: Je weiter der Joystick nach vorne zeigt, desto schwächer lenkt er.
   Ganz seitlich dreht er weiterhin voll auf der Stelle.
3. Freigabe nach Signalverlust: Ist das Steuergerät länger als 10 s weg, wird die
   Freigabe aufgehoben, damit ein anderes Gerät neu freigeben kann.
4. Regler über lgpio: gpiozero gab statt 1500 us rund 1400 us aus und rundete auf
   200-us-Stufen (gemessen 21.12.2026). Neu steuert lgpio.tx_pwm die Regler direkt.
   WICHTIG: Danach lernen die Regler Neutral neu. Vor dem Neustart von fahrzeug.py
   beide Regler AUSschalten, erst danach wieder ein.
5. Drehtempo mindestens (35 %): Der Drehanteil bekommt mindestens dieses Tempo, auch wenn
   das eingestellte Tempo tiefer ist. Am 21.12. drehte das Fahrzeug unter 25 % kaum.
6. Rückkehr zum Startpunkt (F02): Knopf «Startpunkt» und «Zurück zum Startpunkt». Das Fahrzeug
   fährt die Wegpunkte der Fahrspur rückwärts an und weicht Hindernissen mit dem LiDAR aus.
   Bei Signalverlust nur, wenn «Rückkehr bei Signalverlust» eingeschaltet ist (Standard aus).

Aufruf:  python3 fahren_einspielen.py            einbauen (mit Sicherung)
         python3 fahren_einspielen.py --pruefen  nur prüfen, nichts ändern
Passt eine Stelle nicht genau, wird nichts geändert."""
import shutil, subprocess, sys, time
from pathlib import Path

args = [a for a in sys.argv[1:] if not a.startswith("--")]
nur_pruefen = "--pruefen" in sys.argv
kandidaten = [Path(a) for a in args] or [Path.home() / "fahrzeug.py", Path("/home/niklas/fahrzeug.py"),
                                         Path.home() / "erkundung" / "fahrzeug.py"]
datei = next((k for k in kandidaten if k.is_file()), None)
if datei is None:
    gefunden = [Path(p) for p in subprocess.run(["find", str(Path.home()), "-name", "fahrzeug.py", "-not", "-path", "*sicherung*"],
                                                 capture_output=True, text=True).stdout.split()]
    if len(gefunden) != 1:
        sys.exit("fahrzeug.py nicht eindeutig gefunden: " + (", ".join(map(str, gefunden)) or "keine") +
                 "\nPfad angeben: python3 fahren_einspielen.py /pfad/zu/fahrzeug.py")
    datei = gefunden[0]
text = datei.read_text(encoding="utf-8")

if "lenk_daempfung" in text and "regler_voll" not in text:
    sys.exit("In fahrzeug.py steckt schon die erste Lenkungs-Änderung (lenkung_einspielen.py).\n"
             "Zuerst die Sicherung fahrzeug_sicherung_*_vor_lenkung.py zurückkopieren, dann dieses Skript.")

TEIL_FAHREN = [
("Neutralschwelle",
"""TOTBEREICH = 0.04          # Werte darunter gelten als Neutral
""", """TOTBEREICH = 0.01          # Werte darunter gelten als Neutral. Klein, weil die Joystick-Totzone die
                           # Mitte abdeckt und die Regler-Kennlinie kleine Befehle auf den Anlaufwert hebt.
"""),
("Konstanten",
"""JOYSTICK_TOTZONE = 0.08    # Ausschlag darunter gilt als Mitte
""", """JOYSTICK_TOTZONE = 0.08    # Ausschlag darunter gilt als Mitte
LENK_DAEMPFUNG = 0.80      # Lenkanteil beim Fahren dämpfen: 0 = wie bisher, 0.8 = bei vollem
                           # Vorwärtsausschlag wirkt nur noch 20 % der Lenkung. Drehen auf der Stelle bleibt voll.
ANLAUF = 0.00              # Regler-Kennlinie: kleinster Reglerwert, bei dem die Motoren drehen (5 % = 1525 us)
REGLER_VOLL = 1.00         # Reglerwert, ab dem die Motoren nicht mehr schneller werden (1.00 = 2000 us).
                           # Tempo und Joystick werden auf ANLAUF bis REGLER_VOLL verteilt.
                           # Standard 0 und 1: keine Umrechnung. Am Fahrzeug in der App einstellen.
"""),
("Einstellungen",
"""    "rampe": (RAMPE, 0.5, 5.0, 0.1, "Anfahrrampe", "pro s", "Fahren"),
""", """    "rampe": (RAMPE, 0.5, 5.0, 0.1, "Anfahrrampe", "pro s", "Fahren"),
    "lenk_daempfung": (LENK_DAEMPFUNG, 0.0, 1.0, 0.05, "Lenkdämpfung beim Fahren", "%", "Fahren"),
    "anlauf": (ANLAUF, 0.0, 0.3, 0.01, "Anlaufwert der Regler", "%", "Fahren"),
    "regler_voll": (REGLER_VOLL, 0.1, 1.0, 0.01, "Regler voll bei", "%", "Fahren"),
"""),
("Prüfung Einstellungen",
"""        if werte["kollision_stopp_mm"] >= werte["kollision_warnung_mm"]:
            raise ValueError("Die Sperre muss unter der Warnung liegen")
""", """        if werte["kollision_stopp_mm"] >= werte["kollision_warnung_mm"]:
            raise ValueError("Die Sperre muss unter der Warnung liegen")
        if werte["anlauf"] >= werte["regler_voll"]:
            raise ValueError("Der Anlaufwert muss unter «Regler voll bei» liegen")
"""),
("Mischung Beschreibung",
"""    danach Panzerlenkung l = y + x, r = y - x. Das Tempo begrenzt erst die Steuerung.\"\"\"""",
"""    danach Panzerlenkung l = y + x, r = y - x. Das Tempo begrenzt erst die Steuerung.
    Lenkdämpfung: Je weiter der Joystick nach vorne oder hinten zeigt, desto schwächer
    wirkt der Lenkanteil. So entstehen sanfte Kurven statt Drehen um eine Seite.
    Ganz seitlich (y = 0) bleibt das Drehen auf der Stelle voll erhalten.\"\"\""""),
("Mischung Lenkdämpfung",
"""    x, y = kennlinie(x), kennlinie(y)
    return max(-1.0, min(1.0, y + x)), max(-1.0, min(1.0, y - x))""",
"""    vorwaerts = min(1.0, abs(float(y)))      # Ausschlag vor der Kennlinie
    x, y = kennlinie(x), kennlinie(y)
    x *= 1.0 - konfig["lenk_daempfung"] * vorwaerts
    return max(-1.0, min(1.0, y + x)), max(-1.0, min(1.0, y - x))"""),
("Regler-Kennlinie",
"""        signal = self.ist * self.trimm * (-1.0 if self.invertiert else 1.0)
""", """        signal = self.ist * self.trimm * (-1.0 if self.invertiert else 1.0)
        # Regler-Kennlinie: 0 bis 100 % Fahrbefehl auf den Bereich verteilen, in dem der Regler
        # die Motoren wirklich steuert (Anlaufwert bis «Regler voll bei»). Neutral bleibt Neutral.
        if abs(signal) >= TOTBEREICH:
            anlauf, voll = konfig["anlauf"], konfig["regler_voll"]
            signal = math.copysign(anlauf + (voll - anlauf) * min(1.0, abs(signal)), signal)
"""),
("Anzeige Prozent",
"""        return int(round(self.signal * 100 * (-1 if self.invertiert else 1)))""",
"""        # Fahrbefehl in Prozent des nutzbaren Bereichs (nicht des RC-Signals), positiv vorwärts
        return int(round(self.ist * self.trimm * 100))"""),
]

TEIL_FREIGABE = [
("Freigabe nach Signalverlust",
"""                self.rueckkehr = True
                self.meldung = "Rückkehr zum Ausgangsort läuft."
                self.protokoll.schreiben("Rückkehr gestartet", self)
""", """                self.rueckkehr = True
                self.meldung = "Rückkehr zum Ausgangsort läuft."
                self.protokoll.schreiben("Rückkehr gestartet", self)

            # Steuergerät nach Signalverlust endgültig weg: Freigabe aufheben, damit ein anderes
            # Gerät neu freigeben kann. Kommt es innerhalb STEUERGERAET_HALTEN zurück, fährt es weiter.
            if (self.freigegeben and self.signalverlust and not self.rueckkehr
                    and jetzt - self.letzter_kontakt.get(self.aktiver_client, 0.0) > STEUERGERAET_HALTEN):
                self._alles_neutral()
                self.freigegeben = False
                self.signalverlust = False
                self.hindernis_bis = 0.0
                self.meldung = "Steuergerät getrennt, Freigabe aufgehoben. Zum Weiterfahren neu freigeben."
                self.protokoll.schreiben("Freigabe aufgehoben nach Signalverlust (Steuergerät getrennt)", self)
"""),
]

TEIL_PWM = [
("Regler über lgpio",
"""        self.pwm = servo_klasse(pin, initial_value=0, min_pulse_width=0.001,
                                max_pulse_width=0.002, frame_width=0.02)
""", """        self.pwm, self.pwm_art = regler_pwm_erzeugen(pin, servo_klasse)
"""),
("Klasse LgpioRegler",
"""class Regler:
""", """class LgpioRegler:
    \"\"\"Reglersignal direkt mit lgpio.tx_pwm (50 Hz, Pulslänge auf Bruchteile von µs).

    Gemessen am 21.12.2026 auf dem Pi: gpiozero gab statt 1500 us rund 1400 us aus und
    rundete die Pulslänge auf ganze Prozent der 20 ms Periode (200 us Stufen). Der Regler
    kannte dadurch nur Neutral, voll vorwärts und voll rückwärts. lgpio.tx_pwm mit
    Kommawert lieferte 1498,6 us bei 1,7 us Streuung. Schnittstelle wie gpiozero.Servo.\"\"\"
    FREQUENZ = 50

    def __init__(self, pin):
        import lgpio
        self.lgpio, self.pin, self.h = lgpio, pin, None
        fehler = None
        for chip in (0, 4):                 # Pi 5: gpiochip0 (neuere Kernel) oder gpiochip4
            try:
                h = lgpio.gpiochip_open(chip)
            except Exception as e:
                fehler = e
                continue
            try:
                lgpio.gpio_claim_output(h, pin, 0)
                self.h = h
                break
            except Exception as e:
                fehler = e
                lgpio.gpiochip_close(h)
        if self.h is None:
            raise RuntimeError(f"GPIO{pin} nicht verfügbar: {fehler}")
        self._wert = None
        self.value = 0.0

    @property
    def value(self):
        return self._wert

    @value.setter
    def value(self, wert):
        wert = max(-1.0, min(1.0, float(wert)))
        puls_us = 1500.0 + wert * 500.0
        self.lgpio.tx_pwm(self.h, self.pin, self.FREQUENZ, puls_us * self.FREQUENZ / 10000.0)
        self._wert = wert

    def close(self):
        if self.h is None:
            return
        try:
            self.lgpio.tx_pwm(self.h, self.pin, self.FREQUENZ, 0)
            self.lgpio.gpio_free(self.h, self.pin)
            self.lgpio.gpiochip_close(self.h)
        except Exception:
            pass
        self.h = None


def regler_pwm_erzeugen(pin, servo_klasse):
    \"\"\"lgpio direkt, sonst gpiozero (grob, 200 us Stufen) oder die Simulation.\"\"\"
    if servo_klasse is SimPWM:
        return SimPWM(pin, initial_value=0), "Simulation"
    try:
        return LgpioRegler(pin), "lgpio tx_pwm"
    except Exception as e:
        print(f"Regler GPIO{pin}: lgpio nicht nutzbar ({verstaendlich(e)}), gpiozero als Ersatz")
        return servo_klasse(pin, initial_value=0, min_pulse_width=0.001,
                            max_pulse_width=0.002, frame_width=0.02), "gpiozero (grob)"


class Regler:
"""),
]

TEIL_DREH = [
("Konstante Drehtempo",
"""DREH_FAKTOR = 1.00         # Drehen auf der Stelle relativ zum Tempo
""", """DREH_FAKTOR = 1.00         # Drehen auf der Stelle relativ zum Tempo
DREH_TEMPO_MIN = 0.35      # Drehanteil mindestens so stark, auch bei tieferem Tempo. Drehen auf der Stelle
                           # braucht mehr Kraft als Geradeausfahren (die Räder rutschen seitlich).
                           # Gemessen 21.12.2026: unter 25 % drehte das Fahrzeug kaum.
"""),
("Einstellung Drehtempo",
"""    "rampe": (RAMPE, 0.5, 5.0, 0.1, "Anfahrrampe", "pro s", "Fahren"),
""", """    "rampe": (RAMPE, 0.5, 5.0, 0.1, "Anfahrrampe", "pro s", "Fahren"),
    "dreh_tempo_min": (DREH_TEMPO_MIN, 0.1, 1.0, 0.05, "Drehtempo mindestens", "%", "Fahren"),
"""),
("Drehanteil",
"""        self.links.soll = links * tempo
        self.rechts.soll = rechts * tempo
""", """        # Vorwärtsanteil mit dem Tempo, Drehanteil mindestens mit dem Drehtempo (nicht in der Testfahrt)
        vor, dreh = (links + rechts) / 2, (links - rechts) / 2
        dreh_tempo = tempo if self.testfahrt_bis else max(tempo, konfig["dreh_tempo_min"])
        self.links.soll = max(-1.0, min(1.0, vor * tempo + dreh * dreh_tempo))
        self.rechts.soll = max(-1.0, min(1.0, vor * tempo - dreh * dreh_tempo))
"""),
]

TEIL_RUECKKEHR = [
("Konstanten Rückkehr",
"""RUECKKEHR_WARTEZEIT = 3.0  # s nach Signalverlust, bevor die Rückfahrt beginnt
""", """RUECKKEHR_WARTEZEIT = 3.0  # s nach Signalverlust, bevor die Rückfahrt beginnt
# Rückkehr zum Startpunkt über Wegpunkte der Fahrspur, mit Ausweichen (LiDAR)
RUECKKEHR_PUNKT_SCHRITT = 5      # jeder 5. Spurpunkt (2 cm Abstand) ist ein Wegpunkt, also alle 10 cm
RUECKKEHR_ZIEL_MM = 100          # Wegpunkt gilt als erreicht
RUECKKEHR_ENDE_MM = 100          # Startpunkt gilt als erreicht
RUECKKEHR_DREHEN_GRAD = 35       # grösserer Richtungsfehler: zuerst auf der Stelle drehen
RUECKKEHR_HINDERNIS_MM = 300     # Hindernis vorne näher: ausweichen
RUECKKEHR_FREI_MM = 450          # beim Ausweichen so lange drehen, bis vorne so viel frei ist
RUECKKEHR_VORBEI_MM = 300        # danach so weit geradeaus am Hindernis vorbei
RUECKKEHR_DREH_MAX_S = 6.0       # dreht es so lange ohne freie Sicht, wird die andere Seite versucht
RUECKKEHR_VORAUS = 20            # nach dem Ausweichen: nächsten Wegpunkt in den folgenden 2 m suchen
RUECKKEHR_KEIN_FORTSCHRITT_S = 30.0   # so lange kein Wegpunkt erreicht: Abbruch
"""),
("Spur länger",
"""SPUR_MAX = 5000            # Punkte, älteste fallen weg
""", """SPUR_MAX = 50000           # Punkte (2 cm), älteste fallen weg. 1 km, Grundlage der Rückkehr
"""),
("Einstellungen Rückkehr",
"""    "rampe": (RAMPE, 0.5, 5.0, 0.1, "Anfahrrampe", "pro s", "Fahren"),
""", """    "rampe": (RAMPE, 0.5, 5.0, 0.1, "Anfahrrampe", "pro s", "Fahren"),
    "rueckkehr_tempo": (0.30, 0.1, 0.6, 0.05, "Tempo der Rückkehr", "%", "Fahren"),
    "rueckkehr_signalverlust": (RUECKKEHR_AKTIV, None, None, None, "Rückkehr bei Signalverlust (F02)", "", "Fahren"),
"""),
("LiDAR Sektor",
"""    @property
    def abstand_vorne(self):
        return self.vorne_mm if self.verfuegbar else None
""", """    @property
    def abstand_vorne(self):
        return self.vorne_mm if self.verfuegbar else None

    def sektor_mm(self, von, bis):
        \"\"\"Zweitkleinster Abstand im Winkelbereich von bis bis (Grad, 0 = vorne, im Uhrzeigersinn).\"\"\"
        with self.lock:
            werte = sorted(d for w, d, _ in self.scan
                           if (von <= w <= bis if von <= bis else (w >= von or w <= bis)))
        return werte[min(1, len(werte) - 1)] if werte else None
"""),
("Freigabe behält den Weg",
"""            self.fahrtenbuch.clear()
            self.fahrtenbuch_voll = False
            self.meldung = "Fahren freigegeben. Ausgangsort gesetzt."
""", """            self.meldung = "Fahren freigegeben."
"""),
("Startpunkt setzen und Rückkehr-Knopf",
"""    def ausgangsort_setzen(self, client):
        with self.lock:
            if self._anderes_geraet(client):
                return
            self.fahrtenbuch.clear()
            self.fahrtenbuch_voll = False
            self.meldung = "Ausgangsort gesetzt."
            self.protokoll.schreiben("Ausgangsort gesetzt", self, client)
""", """    def ausgangsort_setzen(self, client):
        \"\"\"Startpunkt: Ab hier zeichnet die Fahrspur den Weg für die Rückkehr auf.\"\"\"
        with self.lock:
            if self._anderes_geraet(client):
                return
            if self.rueckkehr:
                self.meldung = "Während der Rückkehr lässt sich der Startpunkt nicht setzen."
                return
            self.fahrtenbuch.clear()
            self.fahrtenbuch_voll = False
            self._letzter_eintrag = None
            self.spur_loeschen()
            self.meldung = "Startpunkt gesetzt. Der Weg ab hier wird für die Rückkehr gespeichert."
            self.protokoll.schreiben("Startpunkt gesetzt", self, client)

    def rueckkehr_aktion(self, aktion, client):
        \"\"\"Knopf «Zurück zum Startpunkt»: start oder stopp. Nur das Steuergerät, nur mit Freigabe.\"\"\"
        with self.lock:
            if aktion == "stopp":
                if self.rueckkehr and client == self.aktiver_client:
                    self._rueckkehr_beenden("Rückkehr gestoppt.", client)
                return
            if aktion != "start":
                raise ValueError("Unbekannte Aktion")
            if not self.freigegeben or client != self.aktiver_client:
                self.meldung = "Rückkehr nur mit Freigabe vom Steuergerät."
                return
            if self.rueckkehr or self.testfahrt_bis:
                return
            if len(self.spur) < 2:
                self.meldung = "Kein Weg gespeichert. Zuerst Startpunkt setzen und fahren."
                return
            if not self.lidar.daten_frisch:
                self.meldung = "Rückkehr nicht möglich: Ohne LiDAR erkennt das Fahrzeug keine Hindernisse."
                return
            self._rueckkehr_starten("Knopf", client)
"""),
("Rückkehr bei Signalverlust",
"""            if (RUECKKEHR_AKTIV and self.freigegeben and self.signalverlust
                    and not self.rueckkehr and self.fahrtenbuch
                    and jetzt - self.signalverlust_seit > RUECKKEHR_WARTEZEIT):
                self.rueckkehr = True
                self.meldung = "Rückkehr zum Ausgangsort läuft."
                self.protokoll.schreiben("Rückkehr gestartet", self)
""", """            if (konfig["rueckkehr_signalverlust"] and self.freigegeben and self.signalverlust
                    and not self.rueckkehr and len(self.spur) > 1 and self.lidar.daten_frisch
                    and jetzt - self.signalverlust_seit > RUECKKEHR_WARTEZEIT):
                self._rueckkehr_starten("Signalverlust")
"""),
("Rückkehr im Takt",
"""            if self.rueckkehr:
                self._rueckkehr_takt(dt)
                if self.kollision_sperre and self.links.soll + self.rechts.soll > 0:
                    self._rueckkehr_beenden("Kollision: Rückkehr abgebrochen")
            else:
""", """            if self.rueckkehr:
                self._rueckkehr_takt(dt, jetzt)
            else:
"""),
("Rückkehr über Wegpunkte",
"""    def _rueckkehr_takt(self, dt):
        if not self.fahrtenbuch:
            self._rueckkehr_beenden("Ausgangsort erreicht (Koppelnavigation)")
            return
        abschnitt = self.fahrtenbuch[-1]
        self.links.soll = -abschnitt[0]
        self.rechts.soll = -abschnitt[1]
        abschnitt[2] -= dt
        if abschnitt[2] <= 0:
            self.fahrtenbuch.pop()
""", """    def _rueckkehr_starten(self, grund, client=""):
        \"\"\"Wegpunkte: die Fahrspur rückwärts, alle 10 cm ein Punkt, zuletzt der Startpunkt.\"\"\"
        punkte = self.spur[::-1]
        ziele = [list(punkte[i]) for i in range(0, len(punkte), RUECKKEHR_PUNKT_SCHRITT)] + [[0.0, 0.0]]
        # Nach einem Abbruch steht das Fahrzeug schon auf dem Rückweg: beim nächstgelegenen Wegpunkt
        # weiterfahren (bei gleichem Abstand der näher am Startpunkt), nicht beim Ende des Wegs.
        x, y, _ = self.spur_pose
        start_i = min(range(len(ziele)), key=lambda k: (round(math.hypot(ziele[k][0] - x, ziele[k][1] - y) / 50), -k))
        self._alles_neutral()
        jetzt = time.monotonic()
        self.rueckkehr = True
        self.rk = {"ziele": ziele, "i": start_i, "phase": "fahren", "richtung": 1, "phase_seit": jetzt,
                   "fortschritt": jetzt, "letztes_ausweichen": 0.0, "vorbei_ab": (0.0, 0.0)}
        weg = (len(self.spur) - 1) * SPUR_ABSTAND_MM / 1000
        self.meldung = "Rückkehr zum Startpunkt läuft. Joystick, Not-Stopp oder der Knopf brechen ab."
        self.protokoll.schreiben(f"Rückkehr gestartet ({grund}), Weg etwa {weg:.1f} m", self, client)

    def _rk_setzen(self, links, rechts):
        self.links.soll = max(-1.0, min(1.0, links))
        self.rechts.soll = max(-1.0, min(1.0, rechts))

    def _rueckkehr_takt(self, dt, jetzt):
        \"\"\"Fährt die Wegpunkte an. Steht vorne ein Hindernis, dreht es zur freieren Seite, fährt
        vorbei und sucht dann den nächsten Wegpunkt. Position und Richtung kommen aus der Fahrspur
        (aus den Reglersignalen geschätzt, ohne Radsensor), wie bei der Aufzeichnung des Wegs.\"\"\"
        rk = self.rk
        if not self.lidar.daten_frisch:
            self._rueckkehr_beenden("Rückkehr abgebrochen: LiDAR fehlt, ohne Hindernis-Erkennung fährt es nicht selbst.")
            return
        if jetzt - rk["fortschritt"] > RUECKKEHR_KEIN_FORTSCHRITT_S:
            self._rueckkehr_beenden(f"Rückkehr abgebrochen: Weg blockiert, seit {RUECKKEHR_KEIN_FORTSCHRITT_S:.0f} s kein Fortschritt.")
            return
        x, y, th = self.spur_pose
        ziele = rk["ziele"]
        while rk["i"] < len(ziele) - 1 and math.hypot(ziele[rk["i"]][0] - x, ziele[rk["i"]][1] - y) < RUECKKEHR_ZIEL_MM:
            rk["i"] += 1
            rk["fortschritt"] = jetzt
        zx, zy = ziele[rk["i"]]
        dist = math.hypot(zx - x, zy - y)
        if rk["i"] == len(ziele) - 1 and dist < RUECKKEHR_ENDE_MM:
            self._rueckkehr_beenden("Startpunkt erreicht.")
            self.spur_loeschen()               # Fahrzeug steht am Startpunkt, der Weg beginnt neu
            self.fahrtenbuch.clear()
            return
        fehler = (math.atan2(zx - x, zy - y) - th + math.pi) % (2 * math.pi) - math.pi   # positiv: Ziel liegt rechts
        grenze = math.radians(RUECKKEHR_DREHEN_GRAD)
        vorne = self.lidar.vorne_mm
        v = konfig["rueckkehr_tempo"]
        d = max(v, konfig["dreh_tempo_min"])

        if rk["phase"] == "fahren":
            if vorne is not None and vorne < RUECKKEHR_HINDERNIS_MM and abs(fehler) < grenze:
                if jetzt - rk["letztes_ausweichen"] > 8.0:        # neues Hindernis: freiere Seite wählen
                    links_frei = self.lidar.sektor_mm(270, 345) or 0
                    rechts_frei = self.lidar.sektor_mm(15, 90) or 0
                    rk["richtung"] = 1 if rechts_frei >= links_frei else -1
                rk["phase"], rk["phase_seit"] = "drehen", jetzt
                self.protokoll.schreiben(f"Rückkehr: Hindernis {vorne / 10:.0f} cm, weiche "
                                         f"{'rechts' if rk['richtung'] > 0 else 'links'} aus", self)
            elif abs(fehler) > grenze:
                richtung = 1 if fehler > 0 else -1
                self._rk_setzen(d * richtung, -d * richtung)
                return
            else:
                s = v * 0.8 * max(-1.0, min(1.0, fehler / grenze))
                self._rk_setzen(v + s, v - s)
                return

        if rk["phase"] == "drehen":
            if vorne is None or vorne > RUECKKEHR_FREI_MM:
                rk["phase"], rk["vorbei_ab"] = "vorbei", (x, y)
            else:
                if jetzt - rk["phase_seit"] > RUECKKEHR_DREH_MAX_S:     # keine Lücke: andere Seite
                    rk["richtung"] *= -1
                    rk["phase_seit"] = jetzt
                self._rk_setzen(d * rk["richtung"], -d * rk["richtung"])
                return

        if rk["phase"] == "vorbei":
            if vorne is not None and vorne < RUECKKEHR_HINDERNIS_MM:
                rk["phase"], rk["phase_seit"] = "drehen", jetzt
                self._rk_setzen(d * rk["richtung"], -d * rk["richtung"])
                return
            if math.hypot(x - rk["vorbei_ab"][0], y - rk["vorbei_ab"][1]) < RUECKKEHR_VORBEI_MM:
                self._rk_setzen(v, v)
                return
            # vorbei: nächsten Wegpunkt in den folgenden 2 m suchen und wieder anpeilen
            bereich = range(rk["i"], min(len(ziele), rk["i"] + RUECKKEHR_VORAUS))
            rk["i"] = min(bereich, key=lambda k: math.hypot(ziele[k][0] - x, ziele[k][1] - y))
            rk["phase"], rk["letztes_ausweichen"] = "fahren", jetzt
            self._rk_setzen(0.0, 0.0)
"""),
("Status Rückkehr",
"""                "rueckkehr_aktiv": RUECKKEHR_AKTIV,
                "fahrtenbuch_s": round(sum(a[2] for a in self.fahrtenbuch), 1)
                if RUECKKEHR_AKTIV else 0,
""", """                "rueckkehr_aktiv": konfig["rueckkehr_signalverlust"],
                "rueckkehr": self.rueckkehr,
                "rueckweg_m": round((len(self.spur) - 1) * SPUR_ABSTAND_MM / 1000, 1),
                "fahrtenbuch_s": round(sum(a[2] for a in self.fahrtenbuch), 1),
"""),
("Spur ohne Rückweg",
"""        if math.hypot(p[0] - letzt[0], p[1] - letzt[1]) >= SPUR_ABSTAND_MM:
""", """        if not self.rueckkehr and math.hypot(p[0] - letzt[0], p[1] - letzt[1]) >= SPUR_ABSTAND_MM:
"""),
("API Rückkehr",
"""                elif pfad == "/api/ausgangsort":
                    steuerung.ausgangsort_setzen(client)
""", """                elif pfad == "/api/ausgangsort":
                    steuerung.ausgangsort_setzen(client)
                elif pfad == "/api/rueckkehr":
                    steuerung.rueckkehr_aktion(str(daten.get("aktion", "")), client)
"""),
]

teile = []
if "regler_voll" in text:
    print("Regler-Kennlinie und Lenkdämpfung: schon drin.")
else:
    teile += TEIL_FAHREN
if "Steuergerät getrennt" in text:
    print("Freigabe nach Signalverlust: schon drin.")
else:
    teile += TEIL_FREIGABE
if "class LgpioRegler" in text:
    print("Regler über lgpio: schon drin.")
else:
    teile += TEIL_PWM
if "dreh_tempo_min" in text:
    print("Drehtempo mindestens: schon drin.")
else:
    teile += TEIL_DREH
if "def rueckkehr_aktion" in text:
    print("Rückkehr zum Startpunkt: schon drin.")
else:
    teile += TEIL_RUECKKEHR
if not teile:
    sys.exit(f"{datei} enthält alle Änderungen schon. Nichts gemacht.")

fehler = [f"«{name}» ({text.count(alt)}x gefunden)" for name, alt, _ in teile if text.count(alt) != 1]
if fehler:
    sys.exit("Diese Stellen passen nicht: " + ", ".join(fehler) + ". Nichts geändert, Datei ist unverändert.")
for _, alt, neu in teile:
    text = text.replace(alt, neu)
compile(text, str(datei), "exec")          # Syntax prüfen, bevor etwas geschrieben wird

if nur_pruefen:
    print(f"Probelauf OK: Alle {len(teile)} Stellen passen in {datei}. Nichts geändert.")
    sys.exit(0)
sicherung = datei.with_name(f"fahrzeug_sicherung_{time.strftime('%Y-%m-%d_%H%M')}_vor_fahren.py")
shutil.copy2(datei, sicherung)
datei.write_text(text, encoding="utf-8")
print(f"Fertig: {len(teile)} Stellen in {datei} geändert.\nSicherung: {sicherung}")
print("Jetzt fahrzeug.py neu starten, danach beide Regler aus- und wieder einschalten.")
print("Zurück zum alten Stand: cp " + str(sicherung) + " " + str(datei))
