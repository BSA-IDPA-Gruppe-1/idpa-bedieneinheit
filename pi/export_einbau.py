#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Erweitert das ZIP eines Einsatzes in fahrzeug.py zu «Alles exportieren»: Messbericht, LaTeX-Projekt und Inhaltsangabe kommen dazu
(29.12.2026, IDPA Gruppe 1, mit KI-Unterstützung). Was dazukommt, stellt bericht.py zusammen.

Aufruf:  python3 export_einbau.py fahrzeug.py
Ende: 0 geändert, 1 passt nicht (nichts geändert), 2 schon drin.
"""
import sys
from pathlib import Path

STELLEN = (
    ("Einsatz als ZIP", '''                    self._zip(ordner, pfad[:-4], einsatz_bericht(ordner, "fonts"))
''', '''                    dazu = steuerung.automation.schreiber.fuer_export(ordner, einsatz_latex)
                    self._zip(ordner, pfad[:-4], einsatz_bericht(ordner, "fonts"), dazu)
'''),
    ("Kopf von _zip", '''        def _zip(self, ordner=None, titel=None, bericht=None):
''', '''        def _zip(self, ordner=None, titel=None, bericht=None, dazu=()):
'''),
    ("Dateien im ZIP", '''                    for d in self._dateien(ordner):
                        z.write(d, d.name)
''', '''                    for name in dazu:
                        z.writestr(name, dazu[name])
                    for d in self._dateien(ordner):
                        if d.name not in dazu:
                            z.write(d, d.name)
'''),
)


def main():
    pfad = Path(sys.argv[1])
    text = pfad.read_text(encoding="utf-8")
    if "schreiber.fuer_export(" in text:
        print("Alles exportieren: schon eingebaut.")
        return 2
    fehlt = [name for name, alt, _ in STELLEN if text.count(alt) != 1]
    if fehlt:
        print("Alles exportieren: nichts geändert, diese Stellen passen nicht:", ", ".join(fehlt))
        return 1
    for _, alt, neu in STELLEN:
        text = text.replace(alt, neu)
    pfad.write_text(text, encoding="utf-8")
    print("Alles exportieren: eingebaut.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
