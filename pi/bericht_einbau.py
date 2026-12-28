#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Lässt fahrzeug.py die PDF-Berichte der Automation als PDF ausliefern, damit iPad und Handy sie direkt öffnen
(28.12.2026, IDPA Gruppe 1, mit KI-Unterstützung). Der Bericht selbst entsteht in bericht.py.

Aufruf:  python3 bericht_einbau.py fahrzeug.py
Ende: 0 geändert, 1 passt nicht (nichts geändert), 2 schon drin.
"""
import sys
from pathlib import Path

ALT = '''                   ".svg": "image/svg+xml", ".avi": "video/x-msvideo", ".mp4": "video/mp4",
'''
NEU = ALT.rstrip("\n") + ''' ".pdf": "application/pdf",
'''


def main():
    pfad = Path(sys.argv[1])
    text = pfad.read_text(encoding="utf-8")
    if NEU in text:
        print("Bericht: schon eingebaut.")
        return 2
    if text.count(ALT) != 1:
        print("Bericht: Die Stelle mit den Dateitypen passt nicht, nichts geändert.")
        return 1
    pfad.write_text(text.replace(ALT, NEU), encoding="utf-8")
    print("Bericht: eingebaut.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
