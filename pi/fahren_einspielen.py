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
