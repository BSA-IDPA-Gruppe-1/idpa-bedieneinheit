#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Schliesst den Kollisionsschutz rundum (rundum.py) an fahrzeug.py an (28.12.2026, IDPA Gruppe 1, mit KI-Unterstützung).

Aufruf:  python3 rundum_einbau.py fahrzeug.py
Ende: 0 geändert, 1 passt nicht (nichts geändert), 2 schon drin.
"""
import sys
from pathlib import Path

STELLEN = (
    ("Import", "import raumplan\n", "import raumplan\nimport rundum\n"),
    ("Einstellung", '''    "lidar_heck_mm": (0, 0, 500, 5, "Abstand LiDAR-Mitte bis Heck (0 = nicht gemessen)", "mm", "Kollisionsschutz"),
''', '''    "lidar_heck_mm": (0, 0, 500, 5, "Abstand LiDAR-Mitte bis Heck (0 = nicht gemessen)", "mm", "Kollisionsschutz"),
    "schutz_rundum": (True, None, None, None, "Auch hinten und beim Drehen sperren", "", "Kollisionsschutz"),
'''),
    ("Aufbau", '''        self.automation = automation.Automation(self, globals(),''',
     '''        self.rundum = rundum.Rundum(self, globals())
        self.automation = automation.Automation(self, globals(),'''),
    ("Takt", '''        if self.kollision_sperre != vorher and not self.rueckkehr and not self.ek and not self.automation.lauf:
''', '''        rundum_neu = self.rundum.takt(frisch)
        if (self.kollision_sperre != vorher or rundum_neu) and not self.rueckkehr and not self.ek and not self.automation.lauf:
'''),
    ("Fahrbefehl", '''        if self.kollision_sperre:
            vor, dreh = (links + rechts) / 2, (links - rechts) / 2
            if vor > 0:           # nur der Vorwärtsanteil fällt weg, drehen bleibt
                links, rechts = dreh, -dreh
''', '''        links, rechts = self.rundum.begrenzen(links, rechts)     # nur die Richtung zum Hindernis fällt weg
'''),
    ("Bremsen", "hart = bool(self.kollision_sperre or self.rueckkehr", "hart = bool(self.kollision_sperre or self.rundum.greift or self.rueckkehr"),
    ("Zustand", '''                "front_mm": konfig["lidar_front_mm"] or self.front_schaetzung_mm}
''', '''                "front_mm": konfig["lidar_front_mm"] or self.front_schaetzung_mm, "rundum": self.rundum.stand()}
'''),
)


def main():
    pfad = Path(sys.argv[1])
    text = pfad.read_text(encoding="utf-8")
    if "\nimport rundum\n" in text:
        print("Schutz rundum: schon eingebaut.")
        return 2
    fehlt = [name for name, alt, _ in STELLEN if text.count(alt) != 1]
    if fehlt:
        print("Schutz rundum: nichts geändert, diese Stellen passen nicht:", ", ".join(fehlt))
        return 1
    for _, alt, neu in STELLEN:
        text = text.replace(alt, neu)
    pfad.write_text(text, encoding="utf-8")
    print("Schutz rundum: eingebaut.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
