#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Schliesst die Glasscheiben (glas.py) an fahrzeug.py an (30.12.2026, IDPA Gruppe 1, mit KI-Unterstützung).

Knopf «Glas» in der App, Scheiben im Status und hellblau in allen Kartendateien (CSV, DXF, SVG, PNG). Das Fahren selbst steht in
erkundung.py, der Grundriss in raumplan.py.

Aufruf:  python3 glas_einbau.py fahrzeug.py
Ende: 0 geändert, 1 passt nicht (nichts geändert), 2 schon drin.
"""
import sys
from pathlib import Path

STELLEN = (
    ("Import", "import heimweg\n", "import glas\nimport heimweg\n"),
    ("Aufbau", '''        self.fahrtenbuch = []              # [links, rechts, dauer]
''', '''        self.fahrtenbuch = []              # [links, rechts, dauer]
        self.glas = glas.Scheiben(self, globals())
'''),
    ("Startpunkt", '''        self.spur_pose = [0.0, 0.0, 0.0]   # x mm, y mm, Winkel rad im Uhrzeigersinn ab +y
''', '''        self.glas.neuer_ursprung()
        self.spur_pose = [0.0, 0.0, 0.0]   # x mm, y mm, Winkel rad im Uhrzeigersinn ab +y
'''),
    ("Knopf", '''                elif pfad == "/api/karte":
                    steuerung.karte_aktion(daten, client)
''', '''                elif pfad == "/api/karte":
                    steuerung.karte_aktion(daten, client)
                elif pfad == "/api/glas":
                    antwort["glas_nr"] = steuerung.glas.aktion(daten, client)
'''),
    ("Status", '''                "gesamtkarte": self.gesamtkarte.stand(),
''', '''                "gesamtkarte": self.gesamtkarte.stand(),
                "glas": self.glas.stand(),
'''),
    ("SVG", '''            t.append(f\'<text x="{breite - rand}" y="{hoehe - 28}" font-size="28" text-anchor="end">Raum {raumplan.masse_text(g)}</text>\')
''', '''            t.append(f\'<text x="{breite - rand}" y="{hoehe - 28}" font-size="28" text-anchor="end">Raum {raumplan.masse_text(g)}</text>\')
    for a, b, c, d in glas.der_karte(standorte):
        t.append(f\'<line x1="{X(a):.1f}" y1="{Y(b):.1f}" x2="{X(c):.1f}" y2="{Y(d):.1f}" stroke="{glas.FARBE}" stroke-width="7"><title>Glas</title></line>\'
                 f\'<text x="{X((a + c) / 2) + 10:.1f}" y="{Y((b + d) / 2):.1f}" font-size="28" fill="{glas.FARBE}">Glas</text>\')
'''),
    ("CSV", '''    masse = raumplan.masse_text(karte_grundriss(punkte, standorte)) if mit_waenden else None
''', '''    for n, l in enumerate(glas.der_karte(standorte), 1):
        z.insert(-1, f"# Glas {n};" + ";".join(f"{q / 1000:.3f}" for q in l))
    masse = raumplan.masse_text(karte_grundriss(punkte, standorte)) if mit_waenden else None
'''),
    ("DXF, Ebene", '''    add((0, "SECTION"), (2, "TABLES"), (0, "TABLE"), (2, "LAYER"), (70, 5))
    for name, farbe in (("PUNKTE", 8), ("WAENDE", 7), ("MASSE", 5), ("STANDORTE", 1), ("BESCHRIFTUNG", 3)):
''', '''    add((0, "SECTION"), (2, "TABLES"), (0, "TABLE"), (2, "LAYER"), (70, 6))
    for name, farbe in (("PUNKTE", 8), ("WAENDE", 7), ("MASSE", 5), ("STANDORTE", 1), ("BESCHRIFTUNG", 3), ("GLAS", 4)):
'''),
    ("DXF, Scheiben", '''    for a, b, mass in raumplan.masslinien(g):
        linie(a[0] / 1000''', '''    for l in glas.der_karte(standorte):
        linie(*(q / 1000 for q in l), "GLAS")
        text((l[0] + l[2]) / 2000 + 0.05, (l[1] + l[3]) / 2000, "Glas", "GLAS")
    for a, b, mass in raumplan.masslinien(g):
        linie(a[0] / 1000'''),
    ("PNG", '''            masse = "Raum " + raumplan.masse_text(plan)
            g.text((breite - rand - g.textlength(masse, font=schrift), hoehe - 58), masse, fill="black", font=schrift)
''', '''            masse = "Raum " + raumplan.masse_text(plan)
            g.text((breite - rand - g.textlength(masse, font=schrift), hoehe - 58), masse, fill="black", font=schrift)
    for a, b, c, d in glas.der_karte(standorte):
        g.line((X(a), Y(b), X(c), Y(d)), fill=glas.FARBE, width=9)
        g.text((X((a + c) / 2) + 12, Y((b + d) / 2) - 10), "Glas", fill=glas.FARBE, font=schrift)
'''),
)


def main():
    pfad = Path(sys.argv[1])
    text = pfad.read_text(encoding="utf-8")
    if "\nimport glas\n" in text:
        print("Glasscheiben: schon eingebaut.")
        return 2
    fehlt = [name for name, alt, _ in STELLEN if text.count(alt) != 1]
    if fehlt:
        print("Glasscheiben: nichts geändert, diese Stellen passen nicht:", ", ".join(fehlt))
        return 1
    for _, alt, neu in STELLEN:
        text = text.replace(alt, neu)
    pfad.write_text(text, encoding="utf-8")
    print("Glasscheiben: eingebaut.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
