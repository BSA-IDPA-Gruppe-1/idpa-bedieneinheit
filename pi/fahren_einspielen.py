#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Feiner fahren: Regler-Kennlinie, Lenkdämpfung, Freigabe nach Signalverlust
IDPA Gruppe 1, 21.12.2026

1. Regler-Kennlinie: Am Fahrzeug waren 25 % und 60 % Tempo gleich schnell, der Regler
   (QuicRun 1060) erreicht sein Vollgas also schon bei rund 25 % des RC-Signals.
   Neu verteilt fahrzeug.py Tempo und Joystick auf den echten Bereich des Reglers:
   von «Anlaufwert» (Motor dreht gerade) bis «Regler voll bei» (schneller wird er nicht).
   Beide Werte in der App unter Einstellungen → Fahren. Die Neutralschwelle sinkt von 4 % auf 1 %,
   damit auch kleine Joystick-Ausschläge ankommen.
2. Lenkdämpfung: Je weiter der Joystick nach vorne zeigt, desto schwächer lenkt er.
   Ganz seitlich dreht er weiterhin voll auf der Stelle.
3. Freigabe nach Signalverlust: Ist das Steuergerät länger als 10 s weg, wird die
   Freigabe aufgehoben, damit ein anderes Gerät neu freigeben kann.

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
ANLAUF = 0.05              # Regler-Kennlinie: kleinster Reglerwert, bei dem die Motoren drehen (5 % = 1525 us)
REGLER_VOLL = 0.25         # Reglerwert, ab dem die Motoren nicht mehr schneller werden (25 % = 1625 us).
                           # Gemessen 21.12.2026: 25 % und 60 % waren gleich schnell.
                           # Tempo und Joystick werden auf ANLAUF bis REGLER_VOLL verteilt.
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

teile = []
if "regler_voll" in text:
    print("Regler-Kennlinie und Lenkdämpfung: schon drin.")
else:
    teile += TEIL_FAHREN
if "Steuergerät getrennt" in text:
    print("Freigabe nach Signalverlust: schon drin.")
else:
    teile += TEIL_FREIGABE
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
