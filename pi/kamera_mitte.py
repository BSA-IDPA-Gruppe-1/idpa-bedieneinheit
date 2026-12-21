#!/usr/bin/env python3
"""Kamera-Mitte (Trimm) für Schwenken und Neigen in fahrzeug.py einbauen.

IDPA Gruppe 1, 21.12.2026. Aufruf:  python3 kamera_mitte.py fahrzeug.py
Ändert die Datei nur, wenn jede Stelle genau einmal gefunden wird.
Danach in der App: Einstellungen > Kamera > «Mitte Schwenken» / «Mitte Neigen».
Die Grenzen links/rechts und unten/oben zählen ab dieser Mitte.
"""
import re
import sys

ZEILEN_KONST = (
    "# Kamera-Mitte (Trimm): um so viele Grad steht die Kamera in der Mitte-Stellung\n"
    "# gedreht, damit sie trotz schräg montiertem Servohorn gerade nach vorne schaut.\n"
    "# In der App unter Einstellungen > Kamera einstellbar.\n"
    "SCHWENKEN_MITTE = 23   # am Fahrzeug eingestellt 21.12.2026\n"
    "NEIGEN_MITTE = 15      # am Fahrzeug eingestellt 21.12.2026\n"
)
ZEILEN_SCHEMA = (
    '    "schwenken_mitte": (SCHWENKEN_MITTE, -45, 45, 1, "Mitte Schwenken (Trimm)", "°", "Kamera"),\n'
    '    "neigen_mitte": (NEIGEN_MITTE, -30, 30, 1, "Mitte Neigen (Trimm)", "°", "Kamera"),\n'
)
METHODEN = (
    "    def _physisch(self, lage):\n"
    "        \"\"\"Winkel, den der Servo wirklich anfährt: Lage plus Mitte (Trimm).\"\"\"\n"
    "        winkel = max(-90.0, min(90.0, lage + self.mitte))\n"
    "        return -winkel if self.invertiert else winkel\n"
    "\n"
    "    def mitte_setzen(self, mitte):\n"
    "        \"\"\"Neue Mitte sofort anfahren, ohne die angezeigte Lage zu ändern.\"\"\"\n"
    "        mitte = float(mitte)\n"
    "        if mitte == self.mitte:\n"
    "            return\n"
    "        self.mitte = mitte\n"
    "        self.servo.angle = self._physisch(self.lage)\n"
    "        self.zuletzt = time.monotonic()\n"
    "        self.aktiv = True\n"
    "\n"
)

# (Beschreibung, Muster als Regex, Ersatz, erwartete Anzahl)
AENDERUNGEN = [
    ("Konstanten", r"(?m)^(NEIGEN_INVERTIERT = .*\n)", lambda m: m.group(1) + ZEILEN_KONST, 1),
    ("Einstellung", r'(?m)^(    "neigen_max": \(NEIGEN_GRENZEN\[1\].*\n)', lambda m: m.group(1) + ZEILEN_SCHEMA, 1),
    ("KameraServo Kopf", r"def __init__\(self, pin, grenzen, invertiert, servo_klasse\):\n"
     r"(        self\.grenzen = grenzen\n        self\.invertiert = invertiert\n)",
     lambda m: "def __init__(self, pin, grenzen, invertiert, servo_klasse, mitte=0.0):\n"
               + m.group(1) + "        self.mitte = float(mitte)\n", 1),
    ("KameraServo Start", r"pin, servo_klasse, initial_angle=0, min_angle=-90, max_angle=90,\n(\s+)min_pulse_width=0\.0005",
     lambda m: "pin, servo_klasse, initial_angle=self._physisch(0.0), min_angle=-90, max_angle=90,\n"
               + m.group(1) + "min_pulse_width=0.0005", 1),
    ("KameraServo Ausgabe", r"self\.servo\.angle = -self\.lage if self\.invertiert else self\.lage",
     lambda m: "self.servo.angle = self._physisch(self.lage)", 1),
    ("KameraServo Methoden", r"(    def schliessen\(self\):\n        self\.servo\.close\(\))",
     lambda m: METHODEN + m.group(1), 1),
    ("Servo schwenken anlegen", r"(SCHWENKEN_INVERTIERT, (?:winkel_klasse|SimPWM))\)",
     lambda m: m.group(1) + ', konfig["schwenken_mitte"])', 2),
    ("Servo neigen anlegen", r"(NEIGEN_INVERTIERT, (?:winkel_klasse|SimPWM))\)",
     lambda m: m.group(1) + ', konfig["neigen_mitte"])', 2),
    ("Einstellungen anwenden", r'(        self\.neigen\.grenzen = \(konfig\["neigen_min"\], konfig\["neigen_max"\]\)\n)',
     lambda m: m.group(1) + '        self.schwenken.mitte_setzen(konfig["schwenken_mitte"])\n'
               '        self.neigen.mitte_setzen(konfig["neigen_mitte"])\n', 1),
]


def main():
    datei = sys.argv[1] if len(sys.argv) > 1 else "fahrzeug.py"
    with open(datei, encoding="utf-8") as f:
        text = f.read()
    if '"schwenken_mitte"' in text:
        print("Kamera-Mitte ist schon eingebaut. Nichts geändert.")
        return 2
    for name, muster, ersatz, anzahl in AENDERUNGEN:
        gefunden = len(re.findall(muster, text))
        if gefunden != anzahl:
            print(f"FEHLER: Stelle «{name}» {gefunden}x statt {anzahl}x gefunden. Nichts geändert.")
            return 1
        text = re.sub(muster, ersatz, text)
    with open(datei, "w", encoding="utf-8") as f:
        f.write(text)
    print("Kamera-Mitte eingebaut.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
