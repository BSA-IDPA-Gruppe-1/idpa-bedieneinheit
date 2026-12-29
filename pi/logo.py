# -*- coding: utf-8 -*-
"""Logo der Gruppe (IDPA Gruppe 1, 29.12.2026, mit KI-Unterstützung): Der LiDAR in der Mitte misst den Raum,
die drei roten Strahlen gehen durch die Tür hinaus.

svg()      Zeichen für Berichte im Browser
pdf()      Zeichen auf eine Seite der PDF-Berichte (raumplan.Pdf)
tex()      Zeichen für die LaTeX-Exporte
symbol()   App-Symbol als PNG
"""
import base64
import math

BREIT, HOCH = 110.0, 88.0          # Mass der Zeichnung, y zeigt nach unten
ROT = (232 / 255, 19 / 255, 43 / 255)
SCHWARZ = (0.0, 0.0, 0.0)
PUNKT = (44.0, 44.0, 11.0)         # Mitte x, y und Radius
WAENDE = (                         # Strahlen, die an einer Wand enden
    ((63.34, 52.51), (88.0, 66.75), (88.0, 72.06), (61.04, 56.49)),
    ((60.48, 57.22), (88.0, 84.75), (88.0, 88.0), (84.75, 88.0), (57.22, 60.48)),
    ((56.49, 61.04), (72.06, 88.0), (66.75, 88.0), (52.51, 63.34)),
    ((51.66, 63.69), (58.17, 88.0), (53.41, 88.0), (47.21, 64.88)),
    ((46.3, 65.0), (46.3, 88.0), (41.7, 88.0), (41.7, 65.0)),
    ((40.79, 64.88), (34.59, 88.0), (29.83, 88.0), (36.34, 63.69)),
    ((35.49, 63.34), (21.25, 88.0), (15.94, 88.0), (31.51, 61.04)),
    ((30.78, 60.48), (3.25, 88.0), (0.0, 88.0), (0.0, 84.75), (27.52, 57.22)),
    ((26.96, 56.49), (0.0, 72.06), (0.0, 66.75), (24.66, 52.51)),
    ((24.31, 51.66), (0.0, 58.17), (0.0, 53.41), (23.12, 47.21)),
    ((23.0, 46.3), (0.0, 46.3), (0.0, 41.7), (23.0, 41.7)),
    ((23.12, 40.79), (0.0, 34.59), (0.0, 29.83), (24.31, 36.34)),
    ((24.66, 35.49), (0.0, 21.25), (0.0, 15.94), (26.96, 31.51)),
    ((27.52, 30.78), (0.0, 3.25), (0.0, 0.0), (3.25, 0.0), (30.78, 27.52)),
    ((31.51, 26.96), (15.94, 0.0), (21.25, 0.0), (35.49, 24.66)),
    ((36.34, 24.31), (29.83, 0.0), (34.59, 0.0), (40.79, 23.12)),
    ((41.7, 23.0), (41.7, 0.0), (46.3, 0.0), (46.3, 23.0)),
    ((47.21, 23.12), (53.41, 0.0), (58.17, 0.0), (51.66, 24.31)),
    ((52.51, 24.66), (66.75, 0.0), (72.06, 0.0), (56.49, 26.96)),
    ((57.22, 27.52), (84.75, 0.0), (88.0, 0.0), (88.0, 3.25), (60.48, 30.78)),
    ((61.04, 31.51), (88.0, 15.94), (88.0, 21.25), (63.34, 35.49)),
)
TUER = (                           # Strahlen durch die Tür
    ((65.0, 41.7), (110.0, 41.7), (110.0, 46.3), (65.0, 46.3)),
    ((64.88, 47.21), (110.0, 59.3), (110.0, 64.07), (63.69, 51.66)),
    ((63.69, 36.34), (110.0, 23.93), (110.0, 28.7), (64.88, 40.79)),
)


def svg(hoehe="14mm", stil=""):
    """Zeichen in Schwarz und Rot für hellen Grund."""
    def weg(vielecke):
        return "".join("M" + "L".join(f"{x:g} {y:g}" for x, y in v) + "Z" for v in vielecke)
    x, y, r = PUNKT
    return (f'<svg viewBox="0 0 {BREIT:g} {HOCH:g}" role="img" aria-label="Logo" '
            f'style="height:{hoehe};width:auto;{stil}"><path d="{weg(WAENDE)}" fill="#000"/>'
            f'<path d="{weg(TUER)}" fill="#E8132B"/><circle cx="{x:g}" cy="{y:g}" r="{r:g}" fill="#E8132B"/></svg>')


def pdf(seite, rechts, oben, hoehe):
    """Zeichnet das Zeichen, rechte obere Ecke bei (rechts, oben) in mm. Gibt die Breite zurück."""
    m = hoehe / HOCH
    links = rechts - BREIT * m
    for vielecke, farbe in ((WAENDE, SCHWARZ), (TUER, ROT)):
        for v in vielecke:
            seite.flaeche([(links + x * m, oben - y * m) for x, y in v], farbe)
    x, y, r = links + PUNKT[0] * m, oben - PUNKT[1] * m, PUNKT[2] * m
    seite.flaeche([(x + r * math.cos(i * math.pi / 36), y + r * math.sin(i * math.pi / 36)) for i in range(72)], ROT)
    return BREIT * m


def tex(hoehe=15):
    """Zeichen für LaTeX (tikz), Höhe in mm. Hängt an der Oberkante der Zeile und braucht selbst keinen Platz."""
    m = hoehe / HOCH
    teile = [rf"\smash{{\raisebox{{\dimexpr1.6ex-\height}}{{\begin{{tikzpicture}}[x={m:.4f}mm,y=-{m:.4f}mm]",
             r"\definecolor{logorot}{RGB}{232,19,43}"]
    for vielecke, farbe in ((WAENDE, "black"), (TUER, "logorot")):
        teile += [rf"\fill[{farbe}] " + "--".join(f"({x:g},{y:g})" for x, y in v) + "--cycle;" for v in vielecke]
    x, y, r = PUNKT
    return "%\n".join(teile + [rf"\fill[logorot] ({x:g},{y:g}) circle[radius={r * m:.4f}mm];", r"\end{tikzpicture}}}"])


def symbol(groesse):
    """App-Symbol als PNG, 512 oder 180 Bildpunkte."""
    return base64.b64decode(_PNG_512 if groesse > 180 else _PNG_180)


_PNG_180 = (
    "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")
_PNG_512 = (
    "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"
    "5ErkJggg==")
