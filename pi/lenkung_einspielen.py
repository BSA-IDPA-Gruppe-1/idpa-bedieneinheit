#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Lenkdämpfung und Anlaufwert in fahrzeug.py einbauen (IDPA Gruppe 1, 21.12.2026).

Legt zuerst eine Sicherung an. Passt eine Stelle nicht genau, wird nichts geändert."""
import shutil, subprocess, sys, time
from pathlib import Path

kandidaten = [Path(a) for a in sys.argv[1:]] or [Path.home() / "fahrzeug.py", Path("/home/niklas/fahrzeug.py"), Path.home() / "erkundung" / "fahrzeug.py"]
datei = next((k for k in kandidaten if k.is_file()), None)
if datei is None:
    gefunden = [Path(p) for p in subprocess.run(["find", str(Path.home()), "-name", "fahrzeug.py", "-not", "-path", "*sicherung*"],
                                                 capture_output=True, text=True).stdout.split()]
    if len(gefunden) != 1:
        sys.exit("fahrzeug.py nicht eindeutig gefunden: " + (", ".join(map(str, gefunden)) or "keine") +
                 "\nPfad angeben: python3 lenkung_einspielen.py /pfad/zu/fahrzeug.py")
    datei = gefunden[0]
text = datei.read_text(encoding="utf-8")
if "lenk_daempfung" in text:
    sys.exit(f"{datei} enthält die Änderung schon. Nichts gemacht.")

AENDERUNGEN = [
("""JOYSTICK_TOTZONE = 0.08    # Ausschlag darunter gilt als Mitte
""", """JOYSTICK_TOTZONE = 0.08    # Ausschlag darunter gilt als Mitte
LENK_DAEMPFUNG = 0.80      # Lenkanteil beim Fahren dämpfen: 0 = wie bisher, 0.8 = bei vollem
                           # Vorwärtsausschlag wirkt nur noch 20 % der Lenkung. Drehen auf der Stelle bleibt voll.
ANLAUF = 0.08              # Kleinster Reglerwert, sobald eine Seite fahren soll (8 % = 1540 us).
                           # Verhindert, dass die langsamere Seite in Kurven stehen bleibt.
"""),
("""    "rampe": (RAMPE, 0.5, 5.0, 0.1, "Anfahrrampe", "pro s", "Fahren"),
""", """    "rampe": (RAMPE, 0.5, 5.0, 0.1, "Anfahrrampe", "pro s", "Fahren"),
    "lenk_daempfung": (LENK_DAEMPFUNG, 0.0, 1.0, 0.05, "Lenkdämpfung beim Fahren", "%", "Fahren"),
    "anlauf": (ANLAUF, 0.0, 0.2, 0.01, "Anlaufwert der Motoren", "%", "Fahren"),
"""),
("""    danach Panzerlenkung l = y + x, r = y - x. Das Tempo begrenzt erst die Steuerung.\"\"\"""",
"""    danach Panzerlenkung l = y + x, r = y - x. Das Tempo begrenzt erst die Steuerung.
    Lenkdämpfung: Je weiter der Joystick nach vorne oder hinten zeigt, desto schwächer
    wirkt der Lenkanteil. So entstehen sanfte Kurven statt Drehen um eine Seite.
    Ganz seitlich (y = 0) bleibt das Drehen auf der Stelle voll erhalten.\"\"\""""),
("""    x, y = kennlinie(x), kennlinie(y)
    return max(-1.0, min(1.0, y + x)), max(-1.0, min(1.0, y - x))""",
"""    vorwaerts = min(1.0, abs(float(y)))      # Ausschlag vor der Kennlinie
    x, y = kennlinie(x), kennlinie(y)
    x *= 1.0 - konfig["lenk_daempfung"] * vorwaerts
    return max(-1.0, min(1.0, y + x)), max(-1.0, min(1.0, y - x))"""),
("""        signal = self.ist * self.trimm * (-1.0 if self.invertiert else 1.0)
""", """        signal = self.ist * self.trimm * (-1.0 if self.invertiert else 1.0)
        # Anlaufwert: Kleine Werte heben, damit Regler und Motor sicher ansprechen.
        # Werte unter TOTBEREICH bleiben Neutral, grössere Werte bleiben unverändert.
        if abs(signal) >= TOTBEREICH:
            signal = math.copysign(max(abs(signal), konfig["anlauf"]), signal)
"""),
]
for nr, (alt, neu) in enumerate(AENDERUNGEN, 1):
    if text.count(alt) != 1:
        sys.exit(f"Stelle {nr} passt nicht ({text.count(alt)}x gefunden). Nichts geändert, Datei ist unverändert.")
    text = text.replace(alt, neu)

compile(text, str(datei), "exec")          # Syntax prüfen, bevor etwas geschrieben wird
sicherung = datei.with_name(f"fahrzeug_sicherung_{time.strftime('%Y-%m-%d_%H%M')}_vor_lenkung.py")
shutil.copy2(datei, sicherung)
datei.write_text(text, encoding="utf-8")
print(f"Fertig: {datei}\nSicherung: {sicherung}")
print("Jetzt fahrzeug.py neu starten (Ctrl+C im Terminal, dann wieder python3 fahrzeug.py).")
print("Zurück zum alten Stand: cp " + str(sicherung) + " " + str(datei))
