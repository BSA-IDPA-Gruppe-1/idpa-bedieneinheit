#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Feiner fahren: Regler-Kennlinie, Lenkdämpfung, Freigabe nach Signalverlust, Rückkehr, Erkundung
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
7. Raum selbst erfassen: Knopf bei der Gesamtkarte. Das Fahrzeug misst eine Karte, fügt den Standort
   in die Gesamtkarte ein, wählt eine freie Richtung zu einer noch nicht besuchten Stelle, fährt
   bis 80 cm und misst wieder. Am Schluss fährt es zum Startpunkt zurück (einstellbar).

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

TEIL_ERKUNDEN = [
("Konstanten Erkundung",
'''RUECKKEHR_KEIN_FORTSCHRITT_S = 30.0   # so lange kein Wegpunkt erreicht: Abbruch
''', '''RUECKKEHR_KEIN_FORTSCHRITT_S = 30.0   # so lange kein Wegpunkt erreicht: Abbruch
# Raum selbst erfassen: Karte messen, Standort in die Gesamtkarte, neue freie Richtung wählen, fahren
ERKUNDEN_SCHRITT_MM = 800        # so weit fährt es höchstens bis zum nächsten Standort
ERKUNDEN_MIN_SCHRITT_MM = 300    # kürzere Fahrten lohnen sich nicht
ERKUNDEN_ABSTAND_MM = 400        # so viel Platz bleibt vor dem nächsten Hindernis
ERKUNDEN_HALBBREITE_MM = 250     # halbe Fahrzeugbreite mit Rand: so breit muss der Weg frei sein
ERKUNDEN_KOERPER_MM = 100        # nähere Punkte gehören zum Fahrzeug selbst
ERKUNDEN_NEU_MM = 500            # neuer Standort mindestens so weit von allen bisherigen
ERKUNDEN_RICHTUNGEN = 24         # geprüfte Richtungen, alle 15 Grad
ERKUNDEN_RADIUS_MM = 8000        # nicht weiter als so weit vom Ausgangsort
ERKUNDEN_HINDERNIS_MM = 350      # Hindernis vorne näher: anhalten und hier messen
ERKUNDEN_RUHE_S = 1.0            # stillstehen vor dem Messen
ERKUNDEN_MAX_S = 900             # nach 15 min ist Schluss
ERKUNDEN_ZIEL_MM = 150           # Rückweg: Wegpunkt gilt als erreicht
ERKUNDEN_HEIM_MAX_S = 300        # Rückweg dauert höchstens 5 min
'''),
("Einstellungen Erkundung",
'''    "rueckkehr_signalverlust": (RUECKKEHR_AKTIV, None, None, None, "Rückkehr bei Signalverlust (F02)", "", "Fahren"),
''', '''    "rueckkehr_signalverlust": (RUECKKEHR_AKTIV, None, None, None, "Rückkehr bei Signalverlust (F02)", "", "Fahren"),
    "erkunden_tempo": (0.25, 0.1, 0.5, 0.05, "Tempo der Erkundung", "%", "Fahren"),
    "erkunden_standorte": (10, 2, 30, 1, "Erkundung höchstens", "Standorte", "Fahren"),
    "erkunden_zurueck": (True, None, None, None, "Nach der Erkundung zum Startpunkt", "", "Fahren"),
'''),
("Hilfsfunktionen Erkundung",
'''def polar_zu_xy(winkel, distanz):
    """0 Grad = vorne, im Uhrzeigersinn. x nach rechts, y nach vorne (mm)."""
    import math
    r = math.radians(winkel)
    return distanz * math.sin(r), distanz * math.cos(r)
''', '''def polar_zu_xy(winkel, distanz):
    """0 Grad = vorne, im Uhrzeigersinn. x nach rechts, y nach vorne (mm)."""
    import math
    r = math.radians(winkel)
    return distanz * math.sin(r), distanz * math.cos(r)


def freie_strecke(punkte, richtung, halbbreite=ERKUNDEN_HALBBREITE_MM, weit=3000.0):
    """Wie weit ist ein Streifen der Breite 2 x halbbreite frei (mm)? punkte: [(x, y)] im Fahrzeug,
    x rechts, y vorne. richtung in Grad, 0 = vorne, im Uhrzeigersinn. Ein einzelner Ausreisser zählt nicht."""
    import math
    r = math.radians(richtung)
    ux, uy = math.sin(r), math.cos(r)
    nah = sorted(x * ux + y * uy for x, y in punkte
                 if math.hypot(x, y) > ERKUNDEN_KOERPER_MM and x * ux + y * uy > 0
                 and abs(x * uy - y * ux) < halbbreite)
    return min(weit, nah[min(1, len(nah) - 1)]) if nah else weit


def pose_plus(pose, dx, dy, dwinkel=0.0):
    """Pose (x, y, Winkel rad im Uhrzeigersinn ab +y), um dx nach rechts und dy nach vorne weiter."""
    import math
    x, y, a = pose
    return (x + dx * math.cos(a) + dy * math.sin(a), y - dx * math.sin(a) + dy * math.cos(a), a + dwinkel)


def lage_bestimmen(scan, karte, schaetzung):
    """Lage des Fahrzeugs in der Gesamtkarte aus einem einzelnen Scan, ausgehend von der Schätzung
    (x, y mm, Winkel rad im Uhrzeigersinn). Gibt (x, y, Winkel) zurück oder None, wenn es nicht
    sicher passt (zu wenig Überlappung, zu grosser Restfehler oder zu weit weg von der Schätzung)."""
    import math
    import numpy as np
    quelle, ziel = np.asarray(scan, float), np.asarray(karte, float)
    if len(quelle) < ICP_MIN_PUNKTE or len(ziel) < ICP_MIN_PUNKTE:
        return None
    quelle = quelle[::max(1, len(quelle) // 300)]
    ziel = ziel[::max(1, len(ziel) // 2000)]
    sx, sy, sa = schaetzung
    beste = None
    for dw in (-20, 0, 20):
        lauf = _icp_lauf(np, quelle, ziel, -math.degrees(sa) + dw, (500, 350, 250, 180, 150, 120, 100, 100), (sx, sy))
        if lauf and (beste is None or (round(lauf["ueberlappung"]), -lauf["rest_mm"])
                     > (round(beste["ueberlappung"]), -beste["rest_mm"])):
            beste = lauf
    if not beste or beste["ueberlappung"] < 50 or beste["rest_mm"] > 50:
        return None
    dreh = (-math.radians(beste["winkel"]) - sa + math.pi) % (2 * math.pi) - math.pi
    if math.hypot(beste["x"] - sx, beste["y"] - sy) > 1000 or abs(dreh) > math.radians(60):
        return None
    return (beste["x"], beste["y"], sa + dreh)


def pose_differenz(alt, neu):
    """Bewegung von alt nach neu, vom Fahrzeug bei alt aus gesehen: (dx rechts, dy vorne, dwinkel)."""
    import math
    ddx, ddy, a = neu[0] - alt[0], neu[1] - alt[1], alt[2]
    return (ddx * math.cos(a) - ddy * math.sin(a), ddx * math.sin(a) + ddy * math.cos(a), neu[2] - a)
'''),
("Abgleich mit Schätzung",
'''def icp_abgleich(quelle, ziel, scans=None):
''', '''def icp_abgleich(quelle, ziel, scans=None, schaetzung=None):
'''),
("Abgleich startet auch bei der Schätzung",
'''def _icp_lauf(np, quelle, ziel, winkel, grenzen):
    w = math.radians(winkel)
    rot = np.array([[math.cos(w), -math.sin(w)], [math.sin(w), math.cos(w)]])
    verschiebung = ziel.mean(axis=0) - (quelle @ rot.T).mean(axis=0)
''', '''def _icp_lauf(np, quelle, ziel, winkel, grenzen, start=None):
    w = math.radians(winkel)
    rot = np.array([[math.cos(w), -math.sin(w)], [math.sin(w), math.cos(w)]])
    verschiebung = (np.array(start, float) if start is not None
                    else ziel.mean(axis=0) - (quelle @ rot.T).mean(axis=0))
'''),
("Abgleich mit Startwerten der Schätzung",
'''        lauf = _icp_lauf(np, quelle, ziel, winkel, (1000, 700, 500, 350, 250, 180, 150, 120, 100, 100))
        if lauf:
            laeufe.append(lauf)
''', '''        lauf = _icp_lauf(np, quelle, ziel, winkel, (1000, 700, 500, 350, 250, 180, 150, 120, 100, 100))
        if lauf:
            laeufe.append(lauf)
    if schaetzung is not None:      # Erkundung: zusätzlich ab der Lage aus der Fahrspur, nicht nur ab dem Schwerpunkt
        for dw in (-30, -15, 0, 15, 30):
            lauf = _icp_lauf(np, quelle, ziel, schaetzung[2] + dw, (500, 350, 250, 180, 150, 120, 100, 100),
                             schaetzung[:2])
            if lauf:
                laeufe.append(lauf)
'''),
("Abgleich wählt nahe an der Schätzung",
'''    laeufe = frei
    beste = laeufe[0]
''', '''    laeufe = frei
    if schaetzung is not None:
        # Erkundung: Die Fahrspur sagt ungefähr, wo das Fahrzeug steht. Unter den fast gleich guten
        # Lagen gilt die nächste zur Schätzung, weit entfernte zählen nicht als Verwechslung.
        sx, sy, sw = schaetzung
        def naehe(l):
            return abs((l["winkel"] - sw + 180) % 360 - 180) / 45 + math.hypot(l["x"] - sx, l["y"] - sy) / 1000
        spitze = [l for l in laeufe if l["ueberlappung"] >= laeufe[0]["ueberlappung"] - 5]
        gewaehlt = min(spitze, key=naehe)
        laeufe = [gewaehlt] + [l for l in laeufe if l is not gewaehlt and naehe(l) < 1.5]
    beste = laeufe[0]
'''),
("Gesamtkarte mit Schätzung",
'''    def hinzufuegen(self, karte, quelle_name):
''', '''    def hinzufuegen(self, karte, quelle_name, schaetzung=None):
'''),
("Gesamtkarte Faden mit Schätzung",
'''        threading.Thread(target=self._abgleichen, args=(punkte, ziel, scans), daemon=True).start()
''', '''        threading.Thread(target=self._abgleichen, args=(punkte, ziel, scans, schaetzung), daemon=True).start()
'''),
("Gesamtkarte Abgleich mit Schätzung",
'''    def _abgleichen(self, punkte, ziel, scans):
        try:
            ergebnis = icp_abgleich(punkte, ziel, scans)
''', '''    def _abgleichen(self, punkte, ziel, scans, schaetzung=None):
        try:
            ergebnis = icp_abgleich(punkte, ziel, scans, schaetzung)
'''),
("LiDAR Punkte",
'''    def sektor_mm(self, von, bis):
''', '''    def scan_punkte(self):
        """Letzte Umdrehung als [(x, y)] in mm, x rechts, y vorne."""
        with self.lock:
            scan = self.scan
        return [polar_zu_xy(w, d) for w, d, _ in scan]

    def sektor_mm(self, von, bis):
'''),
("Erkundung Anfangswert",
'''        self.fahrtenbuch_voll = False
        self.rueckkehr = False
''', '''        self.fahrtenbuch_voll = False
        self.rueckkehr = False
        self.ek = None                     # Erkundung: Zustand, None wenn keine läuft
'''),
("Erkundung bei Signalverlust",
'''                    self._signal_ereignis("Signalverlust, Neutral")
''', '''                    self._signal_ereignis("Signalverlust, Neutral")
                    if self.ek:
                        self._erkunden_beenden("Signalverlust: Erkundung abgebrochen, Fahrzeug steht.")
'''),
("Erkundung im Takt",
'''            if self.rueckkehr:
                self._rueckkehr_takt(dt, jetzt)
            else:
''', '''            if self.rueckkehr:
                self._rueckkehr_takt(dt, jetzt)
            elif self.ek:
                self._erkunden_takt(dt, jetzt)
            else:
'''),
("Kollision lässt Erkundung fahren",
'''        if self.kollision_sperre != vorher and not self.rueckkehr:
''', '''        if self.kollision_sperre != vorher and not self.rueckkehr and not self.ek:
'''),
("Joystick bricht Erkundung ab",
'''        if self.rueckkehr:      # Bediener übernimmt wieder
''', '''        if self.ek:             # Bediener übernimmt wieder
            self._erkunden_beenden("Erkundung abgebrochen, manuelle Steuerung", client)
        if self.rueckkehr:      # Bediener übernimmt wieder
'''),
("Startpunkt nicht während Erkundung",
'''            if self.rueckkehr:
                self.meldung = "Während der Rückkehr lässt sich der Startpunkt nicht setzen."
''', '''            if self.rueckkehr or self.ek:
                self.meldung = "Während der Rückkehr oder Erkundung lässt sich der Startpunkt nicht setzen."
'''),
("Zurück beendet Erkundung",
'''            if self.rueckkehr or self.testfahrt_bis:
                return
''', '''            if self.rueckkehr or self.testfahrt_bis:
                return
            if self.ek:
                self._erkunden_beenden("Erkundung beendet.", client)
'''),
("Gesamtkarte nicht während Erkundung",
'''        aktion = daten.get("aktion")
        g = self.gesamtkarte
''', '''        aktion = daten.get("aktion")
        g = self.gesamtkarte
        if self.ek:
            raise ValueError("Während der Erkundung setzt das Fahrzeug die Gesamtkarte selbst zusammen")
'''),
("Zustand Erkundung",
'''"zustand": "Rückkehr" if self.rueckkehr else ZUSTAND_TEXT[self.richtung],''',
'''"zustand": "Rückkehr" if self.rueckkehr else "Erkundung" if self.ek else ZUSTAND_TEXT[self.richtung],''', 2),
("Status Erkundung",
'''                "gesamtkarte": self.gesamtkarte.stand(),
''', '''                "gesamtkarte": self.gesamtkarte.stand(),
                "erkundung": self._erkunden_stand(),
'''),
("API Erkundung",
'''                elif pfad == "/api/rueckkehr":
                    steuerung.rueckkehr_aktion(str(daten.get("aktion", "")), client)
''', '''                elif pfad == "/api/rueckkehr":
                    steuerung.rueckkehr_aktion(str(daten.get("aktion", "")), client)
                elif pfad == "/api/erkunden":
                    steuerung.erkunden_aktion(str(daten.get("aktion", "")), client)
'''),
("Erkundung",
'''    def _rk_setzen(self, links, rechts):
''', '''    def erkunden_aktion(self, aktion, client):
        """Knopf «Raum selbst erfassen»: start oder stopp. Nur das Steuergerät, nur mit Freigabe."""
        with self.lock:
            if aktion == "stopp":
                if self.ek and client == self.aktiver_client:
                    self._erkunden_beenden("Erkundung gestoppt.", client)
                return
            if aktion != "start":
                raise ValueError("Unbekannte Aktion")
            if not self.freigegeben or client != self.aktiver_client:
                self.meldung = "Erkundung nur mit Freigabe vom Steuergerät."
                return
            if self.ek or self.rueckkehr or self.testfahrt_bis:
                return
            if not self.lidar.daten_frisch:
                self.meldung = "Erkundung nicht möglich: Ohne LiDAR sieht das Fahrzeug nichts."
                return
            try:
                import numpy    # noqa: F401, für den Abgleich der Standorte
            except ImportError:
                self.meldung = "Erkundung nicht möglich: Paket python3-numpy fehlt."
                return
            if self.lidar.mittel is not None or self.gesamtkarte.laeuft:
                self.meldung = "Zuerst die laufende Kartenmessung oder den Abgleich abwarten."
                return
            self._alles_neutral()
            self.gesamtkarte.neu()
            self.fahrtenbuch.clear()
            self.fahrtenbuch_voll = False
            self._letzter_eintrag = None
            self.spur_loeschen()                # Startpunkt und Ausgangsort der Gesamtkarte sind hier
            jetzt = time.monotonic()
            self.ek = {"modus": "erkunden", "phase": "ruhe", "seit": jetzt, "start": jetzt, "nr": 0,
                       "eingefuegt": 0, "max": int(konfig["erkunden_standorte"]), "besucht": [],
                       "gesperrt": [], "anker": None, "versuche": 0, "umwege": 0, "drehversuche": 0,
                       "faktor": 1.0, "ortung": None, "ortung_fehl": 0, "text": "misst den Ausgangsort"}
            self.meldung = ("Erkundung läuft: misst, fährt weiter und setzt die Gesamtkarte selbst zusammen. "
                            "Joystick, Not-Stopp oder der Knopf brechen ab.")
            self.protokoll.schreiben(f"Erkundung gestartet, höchstens {self.ek['max']} Standorte", self, client)

    def _erkunden_beenden(self, text, client=""):
        self.ek = None
        self._alles_neutral()
        if self.lidar.mittel is not None:
            self.lidar.mittel_abbrechen("Erkundung beendet")
        self.meldung = text
        self.protokoll.schreiben(text, self, client)

    def _erkunden_fertig(self, grund, jetzt):
        """Ende der Erkundung. Rückweg über die besuchten Standorte, mit Ortung an der Gesamtkarte."""
        ek = self.ek
        text = f"Erkundung fertig ({grund}): {len(self.gesamtkarte.standorte)} Standorte in der Gesamtkarte."
        self.protokoll.schreiben(text + f" Drehfaktor {ek['faktor']:.2f}", self)
        if not konfig["erkunden_zurueck"] or len(ek["besucht"]) < 2:
            self._erkunden_beenden(text)
            return
        ek.update(modus="heimweg", ziele=[tuple(p) for p in reversed(ek["besucht"])], zi=0, heim_start=jetzt,
                  drehversuche=0, umwege=0, text="fährt zum Startpunkt zurück")
        self._rk_setzen(0.0, 0.0)
        ek.update(phase="orten", seit=jetzt, ortung=None)
        self.meldung = text + " Fährt über die Standorte zum Startpunkt zurück."
        self.protokoll.schreiben(f"Erkundung: Rückweg über {len(ek['ziele']) - 1} Standorte", self)

    def _erkunden_stand(self):
        ek = self.ek
        if not ek:
            return None
        return {"text": ek["text"], "nr": ek["nr"], "max": ek["max"], "eingefuegt": ek["eingefuegt"],
                "dauer_s": int(time.monotonic() - ek["start"]), "modus": ek["modus"]}

    def _erkunden_pose(self):
        """Lage in der Gesamtkarte: letzte gemessene Lage plus Fahrspur seither."""
        anker = self.ek["anker"]
        if anker is None:
            return tuple(self.spur_pose)
        karte, spur = anker
        return pose_plus(karte, *pose_differenz(spur, self.spur_pose))

    def _orten_starten(self):
        """Lage aus dem aktuellen Scan und der Gesamtkarte, in einem eigenen Faden (dauert bis 1 s)."""
        ek = self.ek
        with self.gesamtkarte.lock:
            karte = [(x, y) for x, y, _ in self.gesamtkarte.punkte]
        scan = self.lidar.scan_punkte()
        auftrag = {"fertig": False, "ergebnis": None, "odo": tuple(self.spur_pose),
                   "schaetzung": self._erkunden_pose(), "start": time.monotonic()}
        ek["ortung"] = auftrag

        def rechnen():
            try:
                auftrag["ergebnis"] = lage_bestimmen(scan, karte, auftrag["schaetzung"])
            except Exception as e:
                auftrag["fehler"] = str(e)
            auftrag["fertig"] = True
        threading.Thread(target=rechnen, daemon=True).start()

    def _orten_auswerten(self, auftrag):
        ek = self.ek
        dv = ek.pop("dreh_vorher", None)
        if not auftrag["ergebnis"]:
            ek["ortung_fehl"] += 1
            self.protokoll.schreiben("Erkundung: Ortung unsicher, rechnet mit der Fahrspur weiter"
                                     + (" (" + auftrag["fehler"] + ")" if auftrag.get("fehler") else ""), self)
            return
        pose = auftrag["ergebnis"]
        s = auftrag["schaetzung"]
        ek["anker"] = (pose, auftrag["odo"])
        if dv:          # wie stark dreht das Fahrzeug wirklich im Vergleich zur Fahrspur?
            spur_d = (auftrag["odo"][2] - dv[1] + math.pi) % (2 * math.pi) - math.pi
            echt_d = (pose[2] - dv[0] + math.pi) % (2 * math.pi) - math.pi
            if abs(spur_d) > math.radians(20):
                verhaeltnis = max(0.4, min(1.6, echt_d / spur_d))
                ek["faktor"] = 0.5 * ek["faktor"] + 0.5 * verhaeltnis
        versatz = math.hypot(pose[0] - s[0], pose[1] - s[1])
        dreh = math.degrees((pose[2] - s[2] + math.pi) % (2 * math.pi) - math.pi)
        if versatz > 100 or abs(dreh) > 5:
            self.protokoll.schreiben(f"Erkundung: Lage korrigiert um {versatz / 10:.0f} cm und {dreh:+.0f} Grad", self)

    def _erkunden_weiter(self, jetzt):
        """Nach der Ortung: zum Ziel drehen, solange die Richtung um mehr als 8 Grad abweicht
        (höchstens 3 Mal), sonst den Weg prüfen und fahren."""
        ek = self.ek
        x, y, a = self._erkunden_pose()
        if ek.pop("nach_ortung", None) == "entscheiden":         # Standort nicht eingefügt
            ek["besucht"][-1] = (x, y)
            self._erkunden_entscheiden([polar_zu_xy(w, d) for w, d in self.lidar.karte], jetzt)
            return
        if ek["modus"] == "heimweg":
            ziele = ek["ziele"]
            while ek["zi"] < len(ziele) - 1 and math.hypot(ziele[ek["zi"]][0] - x, ziele[ek["zi"]][1] - y) < ERKUNDEN_ZIEL_MM:
                ek["zi"] += 1
                ek["drehversuche"] = 0
            zx, zy = ziele[ek["zi"]]
            if ek["zi"] == len(ziele) - 1 and math.hypot(zx - x, zy - y) < ERKUNDEN_ZIEL_MM:
                n = len(self.gesamtkarte.standorte)
                self._erkunden_beenden(f"Startpunkt erreicht. Erkundung fertig, {n} Standorte in der Gesamtkarte.")
                self.spur_loeschen()
                return
            ek["text"] = f"fährt zurück, Wegpunkt {ek['zi'] + 1} von {len(ziele)}"
        else:
            zx, zy = ek["ziel"]
        dist = math.hypot(zx - x, zy - y)
        fehler = (math.atan2(zx - x, zy - y) - a + math.pi) % (2 * math.pi) - math.pi
        if abs(fehler) > math.radians(8) and ek["drehversuche"] < 3 and dist > ERKUNDEN_ZIEL_MM:
            ek["drehversuche"] += 1
            ek["dreh_vorher"] = (a, self.spur_pose[2])
            ek.update(phase="drehen", seit=jetzt, ziel_winkel=self.spur_pose[2] + fehler / ek["faktor"])
            return
        ek["drehversuche"] = 0
        ek.update(phase="pruefen", seit=jetzt, weg=min(dist, 1500.0))

    def _erkunden_entscheiden(self, punkte, jetzt, ausser=None):
        """Nächste Fahrt: Richtung mit genug freiem Weg, deren Ziel weit weg von allen bisherigen
        Standorten liegt. Bevorzugt viel Platz und wenig Drehen. punkte: [(x, y)] im Fahrzeug."""
        ek = self.ek
        pose = self._erkunden_pose()
        bisher = ek["besucht"] + ek["gesperrt"]
        beste = None
        for k in range(ERKUNDEN_RICHTUNGEN):
            phi = (k * 360 / ERKUNDEN_RICHTUNGEN + 180) % 360 - 180     # -180 bis 180, plus ist rechts
            if ausser is not None and abs((phi - ausser + 180) % 360 - 180) < 25:
                continue
            frei = freie_strecke(punkte, phi)
            weg = min(ERKUNDEN_SCHRITT_MM, frei - ERKUNDEN_ABSTAND_MM)
            if weg < ERKUNDEN_MIN_SCHRITT_MM:
                continue
            r = math.radians(phi)
            zx, zy, _ = pose_plus(pose, weg * math.sin(r), weg * math.cos(r))
            if math.hypot(zx, zy) > ERKUNDEN_RADIUS_MM:
                continue
            neu = min((math.hypot(zx - bx, zy - by) for bx, by in bisher), default=2 * ERKUNDEN_SCHRITT_MM)
            if neu < ERKUNDEN_NEU_MM:
                continue
            wert = min(neu, 1500) + 0.5 * frei - 3 * abs(phi)
            if beste is None or wert > beste[0]:
                beste = (wert, phi, weg, (zx, zy))
        if beste is None:
            self._erkunden_fertig("keine neue freie Richtung mehr", jetzt)
            return
        _, phi, weg, ziel = beste
        ek.update(ziel=ziel, drehversuche=0, text=f"fährt zu Standort {ek['nr'] + 1}")
        self.protokoll.schreiben(f"Erkundung: Richtung {phi:+.0f} Grad, bis {weg / 10:.0f} cm", self)
        self._erkunden_weiter(jetzt)

    def _erkunden_takt(self, dt, jetzt):
        """Ablauf je Standort: ruhe, messen (50 Umdrehungen), abgleich (Gesamtkarte), Richtung wählen,
        drehen, orten (Lage aus Scan und Gesamtkarte, bei Bedarf nachdrehen), pruefen (Weg frei?),
        fahren, wieder ruhe. Rückweg (heimweg): orten, drehen, pruefen, fahren bis zum Startpunkt."""
        ek = self.ek
        g = self.gesamtkarte
        if not self.freigegeben:
            self._erkunden_beenden("Erkundung abgebrochen: Freigabe aufgehoben.")
            return
        if not self.lidar.daten_frisch:
            self._erkunden_beenden("Erkundung abgebrochen: LiDAR fehlt, ohne Hindernis-Erkennung fährt es nicht selbst.")
            return
        heim = ek["modus"] == "heimweg"
        if heim and jetzt - ek["heim_start"] > ERKUNDEN_HEIM_MAX_S:
            self._erkunden_beenden("Rückweg abgebrochen: dauert zu lange. Fahrzeug steht.")
            return
        if (not heim and jetzt - ek["start"] > ERKUNDEN_MAX_S
                and ek["phase"] in ("ruhe", "drehen", "orten", "pruefen", "fahren") and not ek["ortung"]):
            self._rk_setzen(0.0, 0.0)
            self._erkunden_fertig(f"Zeit abgelaufen, {ERKUNDEN_MAX_S // 60} min", jetzt)
            return
        phase = ek["phase"]

        if phase == "ruhe":
            self._rk_setzen(0.0, 0.0)
            if jetzt - ek["seit"] < ERKUNDEN_RUHE_S or self.links.signal or self.rechts.signal:
                return
            info = self.lidar.karte_info
            if self.lidar.mittel_starten():
                ek.update(phase="messen", seit=jetzt, messname=info["name"] if info else None,
                          text=f"Standort {ek['nr'] + 1}: misst")
            elif jetzt - ek["seit"] > 10:
                self._erkunden_beenden("Erkundung abgebrochen: Die Kartenmessung startet nicht.")
            return

        if phase == "messen":
            self._rk_setzen(0.0, 0.0)
            if self.lidar.mittel is not None:
                if jetzt - ek["seit"] > 30:
                    self.lidar.mittel_abbrechen("dauert zu lange")
                return
            info = self.lidar.karte_info
            if not info or info["name"] == ek["messname"]:
                # Die Karte wird erst kurz nach dem Ende der Messung gespeichert. Erst wenn danach
                # nichts kommt, war die Messung abgebrochen.
                ek.setdefault("leer_seit", jetzt)
                if jetzt - ek["leer_seit"] < 3.0:
                    return
                ek.pop("leer_seit")
                ek["versuche"] += 1
                if ek["versuche"] > 2:
                    self._erkunden_beenden("Erkundung abgebrochen: Die Kartenmessung misslingt.")
                else:
                    ek.update(phase="ruhe", seit=jetzt)
                return
            ek["versuche"] = 0
            ek.pop("leer_seit", None)
            schaetzung = None
            if ek["nr"] > 0:
                x, y, a = self._erkunden_pose()
                schaetzung = (x, y, -math.degrees(a))       # Gesamtkarte: Winkel im Gegenuhrzeigersinn
            try:
                g.hinzufuegen(self.lidar.karte, info["name"], schaetzung)
            except ValueError as e:
                self._erkunden_beenden("Erkundung abgebrochen: " + str(e))
                return
            ek.update(phase="abgleich", seit=jetzt, text=f"Standort {ek['nr'] + 1}: gleicht ab")
            return

        if phase == "abgleich":
            self._rk_setzen(0.0, 0.0)
            if g.laeuft:
                return
            nr = ek["nr"] + 1
            ek["nr"] = nr
            ek["umwege"] = 0
            if nr == 1:
                karte_pose = (0.0, 0.0, 0.0)
                ek["eingefuegt"] = 1
                self.protokoll.schreiben("Erkundung: Ausgangsort gemessen", self)
            elif g.vorschlag:
                v = g.vorschlag
                g.uebernehmen()
                karte_pose = (v["x"], v["y"], -math.radians(v["winkel"]))
                ek["eingefuegt"] += 1
                self.protokoll.schreiben(f"Erkundung: Standort {nr} eingefügt, Überlappung "
                                         f"{v['ueberlappung']:.0f} %, Restfehler {v['rest_mm']:.0f} mm", self)
            else:
                grund = g.fehler.get("grund") if g.fehler else "unbekannt"
                g.verwerfen()
                karte_pose = None
                self.protokoll.schreiben(f"Erkundung: Standort {nr} nicht eingefügt: {grund}", self)
            if karte_pose:
                ek["anker"] = (karte_pose, tuple(self.spur_pose))
            x, y, _ = self._erkunden_pose()
            ek["besucht"].append((x, y))
            if nr >= ek["max"]:
                self._erkunden_fertig(f"{nr} Standorte gemessen", jetzt)
                return
            if karte_pose is None:          # Lage mit einem einzelnen Scan bestimmen, dann entscheiden
                ek.update(phase="orten", seit=jetzt, ortung=None, nach_ortung="entscheiden")
                return
            self._erkunden_entscheiden([polar_zu_xy(w, d) for w, d in self.lidar.karte], jetzt)
            return

        if phase == "orten":
            self._rk_setzen(0.0, 0.0)
            auftrag = ek["ortung"]
            if auftrag is None:
                if jetzt - ek["seit"] >= 0.5 and not self.links.signal and not self.rechts.signal:
                    self._orten_starten()
                return
            if not auftrag["fertig"]:
                if jetzt - auftrag["start"] < 20:
                    return
                auftrag["ergebnis"] = None
                auftrag["fehler"] = "dauert zu lange"
            ek["ortung"] = None
            self._orten_auswerten(auftrag)
            self._erkunden_weiter(jetzt)
            return

        v = konfig["erkunden_tempo"]
        if phase == "drehen":
            fehler = (ek["ziel_winkel"] - self.spur_pose[2] + math.pi) % (2 * math.pi) - math.pi
            if abs(fehler) < math.radians(4) or jetzt - ek["seit"] > 8:
                self._rk_setzen(0.0, 0.0)
                ek.update(phase="orten", seit=jetzt, ortung=None)
                return
            d = max(v, konfig["dreh_tempo_min"]) * (1 if fehler > 0 else -1)
            self._rk_setzen(d, -d)
            return

        if phase == "pruefen":                 # ist der Weg im aktuellen Scan frei?
            self._rk_setzen(0.0, 0.0)
            if jetzt - ek["seit"] < 0.4 or self.links.signal or self.rechts.signal:
                return
            punkte = self.lidar.scan_punkte()
            frei = freie_strecke(punkte, 0)
            if heim:
                weg = min(ek["weg"], frei - ERKUNDEN_HINDERNIS_MM)
                if weg < 100:
                    ek.setdefault("blockiert_seit", jetzt)
                    if jetzt - ek["blockiert_seit"] < 8:       # vielleicht geht jemand vorbei
                        ek["seit"] = jetzt
                        return
                    ek.pop("blockiert_seit")
                    if ek["zi"] < len(ek["ziele"]) - 1:
                        self.protokoll.schreiben("Erkundung: Rückweg blockiert, nimmt den nächsten Wegpunkt", self)
                        ek["zi"] += 1
                        ek.update(phase="orten", seit=jetzt, ortung=None, drehversuche=0)
                    else:
                        self._erkunden_beenden("Rückweg blockiert: Das Fahrzeug steht vor dem Startpunkt.")
                    return
                ek.pop("blockiert_seit", None)
            else:
                weg = min(ek["weg"], frei - ERKUNDEN_ABSTAND_MM)
                if weg < ERKUNDEN_MIN_SCHRITT_MM:
                    ek["gesperrt"].append(ek["ziel"])
                    ek["umwege"] += 1
                    if ek["umwege"] > 6:
                        self._erkunden_fertig("kein freier Weg", jetzt)
                        return
                    self.protokoll.schreiben("Erkundung: Weg doch nicht frei, wählt neu", self)
                    self._erkunden_entscheiden(punkte, jetzt, ausser=0)
                    return
            ek.update(phase="fahren", seit=jetzt, ab=tuple(self.spur_pose), weg=weg, halten=self.spur_pose[2])
            return

        if phase == "fahren":
            x0, y0, _ = ek["ab"]
            x, y, th = self.spur_pose
            gefahren = math.hypot(x - x0, y - y0)
            frei = freie_strecke(self.lidar.scan_punkte(), 0, ERKUNDEN_HALBBREITE_MM - 50)
            zeit_max = ek["weg"] / max(1.0, v * SPUR_VMAX_MM_S) * 2 + 3
            if gefahren >= ek["weg"] or frei < ERKUNDEN_HINDERNIS_MM or jetzt - ek["seit"] > zeit_max:
                self._rk_setzen(0.0, 0.0)
                if heim:
                    ek.update(phase="orten", seit=jetzt, ortung=None)
                elif gefahren < ERKUNDEN_MIN_SCHRITT_MM:      # gleich blockiert: in pruefen neu wählen
                    ek.update(phase="pruefen", seit=jetzt, weg=0)
                else:
                    if gefahren < ek["weg"] - 50:
                        self.protokoll.schreiben(f"Erkundung: Hindernis {frei / 10:.0f} cm, misst hier", self)
                    ek.update(phase="ruhe", seit=jetzt, text=f"Standort {ek['nr'] + 1}: steht still")
                return
            fehler = (ek["halten"] - th + math.pi) % (2 * math.pi) - math.pi
            s = v * 0.8 * max(-1.0, min(1.0, fehler / math.radians(20)))
            self._rk_setzen(v + s, v - s)

    def _rk_setzen(self, links, rechts):
'''),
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
if "def erkunden_aktion" in text:
    print("Raum selbst erfassen: schon drin.")
else:
    teile += TEIL_ERKUNDEN
if not teile:
    sys.exit(f"{datei} enthält alle Änderungen schon. Nichts gemacht.")

# Der Reihe nach: Spätere Teile dürfen an Stellen ansetzen, die frühere Teile eingefügt haben.
fehler = []
for name, alt, neu, *anzahl in teile:
    soll = anzahl[0] if anzahl else 1
    if text.count(alt) != soll:
        fehler.append(f"«{name}» ({text.count(alt)}x gefunden)")
        continue
    text = text.replace(alt, neu)
if fehler:
    sys.exit("Diese Stellen passen nicht: " + ", ".join(fehler) + ". Nichts geändert, Datei ist unverändert.")
compile(text, str(datei), "exec")          # Syntax prüfen, bevor etwas geschrieben wird

if nur_pruefen:
    print(f"Probelauf OK: Alle {len(teile)} Stellen passen in {datei}. Nichts geändert.")
    sys.exit(0)
sicherung = datei.with_name(f"fahrzeug_sicherung_{time.strftime('%Y-%m-%d_%H%M')}_vor_fahren.py")
shutil.copy2(datei, sicherung)
datei.write_text(text, encoding="utf-8")
print(f"Fertig: {len(teile)} Stellen in {datei} geändert.\nSicherung: {sicherung}")
if any(t[0] == TEIL_PWM[0][0] for t in teile):
    print("Jetzt fahrzeug.py neu starten, danach beide Regler aus- und wieder einschalten.")
else:
    print("Jetzt fahrzeug.py neu starten. Die Regler müssen nicht neu eingeschaltet werden.")
print("Zurück zum alten Stand: cp " + str(sicherung) + " " + str(datei))
