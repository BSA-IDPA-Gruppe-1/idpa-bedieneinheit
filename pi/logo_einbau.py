#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Setzt das Logo (logo.py) in fahrzeug.py ein: App-Symbol, Einsatzbericht und LaTeX-Export (29.12.2026, IDPA Gruppe 1, mit KI-Unterstützung).

Aufruf:  python3 logo_einbau.py fahrzeug.py
Ende: 0 geändert, 1 passt nicht (nichts geändert), 2 schon drin.
"""
import re
import sys
from pathlib import Path

STELLEN = (
    ("Import", "import raumplan\n", "import logo\nimport raumplan\n"),
    ("App-Symbol", "                inhalt = app_symbol(512 if \"512\" in url.path else 180)\n",
     "                inhalt = logo.symbol(512 if \"512\" in url.path else 180)\n"),
    ("Einsatzbericht", """         '<div id="inhalt">',
         '<div class="kopfblock caps">Berufsschule Aarau""", """         '<div id="inhalt">',
         '<div class="kopfblock caps">' + logo.svg("16mm", "float:right") + 'Berufsschule Aarau"""),
    ("LaTeX-Export", '''r"{\\textsc{\\large Berufsschule Aarau}}\\\\[0.6ex]",''',
     '''r"{\\textsc{\\large Berufsschule Aarau}}\\hfill" + logo.tex() + r"\\\\[0.6ex]",'''),
)


def main():
    pfad = Path(sys.argv[1])
    text = pfad.read_text(encoding="utf-8")
    # ein früherer Stand hat das Logo schon, aber nicht überall, und zwischen den Importen steht inzwischen vielleicht ein anderer
    offen = [s for s in STELLEN if s[2] not in text and not (s[0] == "Import" and "\nimport logo\n" in text)]
    if not offen:
        print("Logo: schon eingebaut.")
        return 2
    fehlt = [name for name, alt, _ in offen if text.count(alt) != 1]
    if fehlt:
        print("Logo: nichts geändert, diese Stellen passen nicht:", ", ".join(fehlt))
        return 1
    for _, alt, neu in offen:
        text = text.replace(alt, neu)
    # die alte Zeichnung des App-Symbols braucht es nicht mehr
    ohne = re.sub(r"\n    app_symbol\((?:180|512)\)[^\n]*", "", text)
    a, b = ohne.find("_SYMBOLE = {}\n"), ohne.find("def ungesendet(")
    if 0 < a < b and ohne[a:b].count("\ndef ") == 1:
        ohne = ohne[:a] + ohne[b:]
        if "app_symbol" not in ohne and "_SYMBOLE" not in ohne:
            text = ohne
    pfad.write_text(text, encoding="utf-8")
    print("Logo: eingebaut.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
