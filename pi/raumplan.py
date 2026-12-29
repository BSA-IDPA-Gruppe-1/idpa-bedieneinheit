# -*- coding: utf-8 -*-
"""Grundriss aus den LiDAR-Punkten: Wände als Linien, Raummasse, Fläche und ein massstäblicher
Plan als PDF (F07, F08). IDPA Gruppe 1, mit KI-Unterstützung.

Punkte sind (x, y, Standort) in mm, Ursprung ist der Ausgangsort, Fahrtrichtung dort zeigt nach +y.
Braucht numpy. Fehlt es, liefert grundriss() None und die Exporte zeigen nur die Punkte.
"""
import math
import zlib

import logo

try:
    import numpy as np
except ImportError:
    np = None

ABWEICHUNG_MM = 40       # so weit darf ein Punkt neben der Wandlinie liegen
WAND_MIN_MM = 250        # kürzere Linien sind keine Wand
WAND_MIN_PUNKTE = 5
LUECKE_MM = 350          # Unterbruch, über den eine Wand weitergeht (mehr als eine schmale Lücke, weniger als eine Tür)
GLEICH_GRAD = 5.0        # Linien verschiedener Standorte mit kleinerem Winkel können dieselbe Wand sein
GLEICH_MM = 60
RAND_ANTEIL = 0.4        # eine Raumseite muss mindestens so viel der längsten Wand dieser Richtung zeigen
KOERPER_MM = 100         # nähere Punkte gehören zum Fahrzeug
ZELLE_MM = 50            # Raster für die Fläche


# ---------- Wände ----------

def _gerade(p):
    """Ausgleichsgerade: (Schwerpunkt, Richtung als Einheitsvektor, grösste Abweichung mm)."""
    mitte = p.mean(axis=0)
    _, _, v = np.linalg.svd(p - mitte, full_matrices=False)
    r = v[0]
    quer = np.abs((p[:, 0] - mitte[0]) * r[1] - (p[:, 1] - mitte[1]) * r[0])
    return mitte, r, float(quer.max())


def _abschnitte(p):
    """Zerlegt eine Folge benachbarter Punkte in gerade Abschnitte [(von, bis)], jeweils einschliesslich."""
    offen, fertig = [(0, len(p) - 1)], []
    while offen:
        i, j = offen.pop()
        if j - i < 2:
            fertig.append((i, j))
            continue
        a, b = p[i], p[j]
        laenge = math.hypot(*(b - a))
        q = p[i + 1:j]
        if laenge < 1:
            d = np.hypot(q[:, 0] - a[0], q[:, 1] - a[1])
        else:
            d = np.abs((q[:, 0] - a[0]) * (b[1] - a[1]) - (q[:, 1] - a[1]) * (b[0] - a[0])) / laenge
        k = int(np.argmax(d))
        if d[k] <= ABWEICHUNG_MM:
            fertig.append((i, j))
        else:
            offen += [(i + 1 + k, j), (i, i + 1 + k)]
    fertig.sort()
    # Nachbarn wieder verbinden, wenn sie zusammen gerade sind (die Teilung hängt an einzelnen Punkten)
    neu = [fertig[0]]
    for i, j in fertig[1:]:
        a = neu[-1][0]
        if j - a >= 3 and _gerade(p[a:j + 1])[2] <= ABWEICHUNG_MM * 0.75:
            neu[-1] = (a, j)
        else:
            neu.append((i, j))
    return neu


def _wand(punkte):
    """Punkte einer Wand -> {"a", "b", "mitte", "richtung", "laenge", "punkte"}. Einzelne Ausreisser zählen nicht."""
    mitte, r, _ = _gerade(punkte)
    quer = (punkte[:, 0] - mitte[0]) * r[1] - (punkte[:, 1] - mitte[1]) * r[0]
    gut = np.abs(quer - np.median(quer)) <= ABWEICHUNG_MM
    if gut.sum() >= WAND_MIN_PUNKTE and not gut.all():
        punkte = punkte[gut]
        mitte, r, _ = _gerade(punkte)
    entlang = (punkte - mitte) @ r
    a, b = mitte + r * entlang.min(), mitte + r * entlang.max()
    return {"a": a, "b": b, "mitte": mitte, "richtung": r, "laenge": float(entlang.max() - entlang.min()), "punkte": punkte}


def _winkel_diff(r1, r2):
    """Winkel zwischen zwei Geraden in Grad, 0 bis 90."""
    return math.degrees(math.acos(min(1.0, abs(float(r1 @ r2)))))


def _gleiche_wand(gross, klein):
    # Bei kurzen Stücken ist die Richtung unsicher
    if _winkel_diff(gross["richtung"], klein["richtung"]) > GLEICH_GRAD * (2 if klein["laenge"] < 600 else 1):
        return False
    m, r = gross["mitte"], gross["richtung"]
    for q in (klein["a"], klein["b"]):
        if abs((q[0] - m[0]) * r[1] - (q[1] - m[1]) * r[0]) > GLEICH_MM:
            return False
    g = sorted(((gross["a"] - m) @ r, (gross["b"] - m) @ r))
    k = sorted(((klein["a"] - m) @ r, (klein["b"] - m) @ r))
    return max(k[0] - g[1], g[0] - k[1]) <= LUECKE_MM


def waende_suchen(punkte, standorte):
    """Wandlinien aus allen Standorten, längste zuerst."""
    p = np.asarray([q[:2] for q in punkte], float).reshape(-1, 2)
    nr = np.asarray([q[2] if len(q) > 2 else 0 for q in punkte], int)
    stuecke = []
    for n in np.unique(nr):
        ort = standorte[n] if n < len(standorte) else {"x": 0.0, "y": 0.0}
        q = p[nr == n]
        dx, dy = q[:, 0] - ort["x"], q[:, 1] - ort["y"]
        weit = np.hypot(dx, dy)
        q, dx, dy, weit = (a[weit > KOERPER_MM] for a in (q, dx, dy, weit))
        if len(q) < WAND_MIN_PUNKTE:
            continue
        q = q[np.argsort(np.arctan2(dx, dy), kind="stable")]
        # Rundum: beim grössten Sprung beginnen, damit keine Wand am Anfang geteilt wird
        sprung = np.hypot(*(q - np.roll(q, 1, axis=0)).T)
        q = np.roll(q, -int(np.argmax(sprung)), axis=0)
        for i, j in _abschnitte(q):
            teil = q[i:j + 1]
            if len(teil) < WAND_MIN_PUNKTE:
                continue
            w = _wand(teil)
            if w["laenge"] >= WAND_MIN_MM:
                stuecke.append(w)
    stuecke.sort(key=lambda w: -w["laenge"])
    waende = []
    for w in stuecke:
        while True:             # nach dem Verbinden kann die Wand an eine weitere anschliessen
            passt = next((v for v in waende if _gleiche_wand(v if v["laenge"] >= w["laenge"] else w,
                                                             w if v["laenge"] >= w["laenge"] else v)), None)
            if passt is None:
                break
            waende = [v for v in waende if v is not passt]
            w = _wand(np.vstack((passt["punkte"], w["punkte"])))
        waende.append(w)
    return sorted(waende, key=lambda w: -w["laenge"])


# ---------- Raum ----------

def _hauptrichtung(waende):
    """Winkel (rad) der Wände modulo 90 Grad, nach Länge gewichtet, zwischen -45 und 45 Grad."""
    s = c = 0.0
    for w in waende:
        t = 4 * math.atan2(w["richtung"][1], w["richtung"][0])
        s += w["laenge"] * math.sin(t)
        c += w["laenge"] * math.cos(t)
    return math.atan2(s, c) / 4


def _seite(kandidaten, vorzeichen, grenze):
    """Äusserste Wand auf einer Seite. Kurze Stücke dahinter (Blick durch eine offene Tür) zählen nicht."""
    k = [(lage, laenge) for lage, laenge in kandidaten if lage * vorzeichen > grenze * vorzeichen]
    if not k:
        return None
    laengste = max(l for _, l in k)
    aussen = [lage for lage, l in k if l >= RAND_ANTEIL * laengste]
    return max(aussen, key=lambda lage: lage * vorzeichen)


def _flaeche(punkte, standorte):
    """Von den Standorten aus frei einsehbare Bodenfläche in m2 (Raster 5 cm)."""
    p = np.asarray([q[:2] for q in punkte], float)
    nr = np.asarray([q[2] if len(q) > 2 else 0 for q in punkte], int)
    ecke = p.min(axis=0)
    n = np.minimum(np.ceil((p.max(axis=0) - ecke) / ZELLE_MM).astype(int) + 1, 1200)
    gx = ecke[0] + (np.arange(n[0]) + 0.5) * ZELLE_MM
    gy = ecke[1] + (np.arange(n[1]) + 0.5) * ZELLE_MM
    frei = np.zeros((n[0], n[1]), bool)
    for k in np.unique(nr):
        ort = standorte[k] if k < len(standorte) else {"x": 0.0, "y": 0.0}
        q = p[nr == k] - (ort["x"], ort["y"])
        sektor = np.full(360, 0.0)
        w = (np.degrees(np.arctan2(q[:, 0], q[:, 1])) % 360).astype(int) % 360
        np.maximum.at(sektor, w, np.hypot(q[:, 0], q[:, 1]))
        leer = sektor == 0                          # einzelne leere Sektoren vom Nachbarn übernehmen
        sektor = np.where(leer, np.minimum(np.roll(sektor, 1), np.roll(sektor, -1)), sektor)
        dx, dy = gx[:, None] - ort["x"], gy[None, :] - ort["y"]
        s = (np.degrees(np.arctan2(dx, dy)) % 360).astype(int) % 360
        frei |= np.hypot(dx, dy) < sektor[s]
    return float(frei.sum()) * (ZELLE_MM / 1000) ** 2


def grundriss(punkte, standorte):
    """Wände und Masse des Raums oder None, wenn zu wenig zu sehen ist.

    laenge_mm und breite_mm gelten zwischen den äussersten gegenüberliegenden Wänden, None: eine Seite
    ist offen oder nicht gemessen. ecken: Rechteck des Raums in der Karte, wenn alle vier Seiten bekannt sind."""
    if np is None or len(punkte) < 30:
        return None
    waende = waende_suchen(punkte, standorte)
    if not waende:
        return None
    phi = _hauptrichtung(waende)
    ex, ey = np.array([math.cos(phi), math.sin(phi)]), np.array([-math.sin(phi), math.cos(phi)])
    orte = np.asarray([(o["x"], o["y"]) for o in standorte] or [(0.0, 0.0)], float)
    laengs, quer = [], []                           # Wände mit fester ey-Lage, Wände mit fester ex-Lage
    for w in waende:
        if _winkel_diff(w["richtung"], ex) < 10:
            laengs.append((float(w["mitte"] @ ey), w["laenge"]))
        elif _winkel_diff(w["richtung"], ey) < 10:
            quer.append((float(w["mitte"] @ ex), w["laenge"]))
    ox, oy = orte @ ex, orte @ ey
    links, rechts = _seite(quer, -1, ox.min()), _seite(quer, 1, ox.max())
    unten, oben = _seite(laengs, -1, oy.min()), _seite(laengs, 1, oy.max())
    mass_x = rechts - links if links is not None and rechts is not None else None
    mass_y = oben - unten if unten is not None and oben is not None else None
    ecken = None
    if mass_x and mass_y:
        ecken = [tuple(float(k) for k in ex * u + ey * v) for u, v in ((links, unten), (rechts, unten), (rechts, oben), (links, oben))]
    bekannt = [m for m in (mass_x, mass_y) if m]
    return {
        "waende": [{"a": tuple(float(k) for k in w["a"]), "b": tuple(float(k) for k in w["b"]), "laenge_mm": round(w["laenge"])}
                   for w in waende],
        "laenge_mm": round(max(bekannt)) if len(bekannt) == 2 else None,
        "breite_mm": round(min(bekannt)) if len(bekannt) == 2 else None,
        "mass_x_mm": round(mass_x) if mass_x else None,     # entlang der Hauptrichtung
        "mass_y_mm": round(mass_y) if mass_y else None,
        "winkel": round(math.degrees(phi), 1),
        "ecken": ecken,
        "flaeche_m2": round(_flaeche(punkte, standorte), 1),
    }


def meter(mm, stellen=2):
    return f"{mm / 1000:.{stellen}f}".replace(".", ",")


def masse_text(g):
    """«4,00 x 3,00 m, einsehbar 11,2 m2» oder None."""
    if not g or not g["laenge_mm"]:
        return None
    return f"{meter(g['laenge_mm'])} x {meter(g['breite_mm'])} m, einsehbar {str(g['flaeche_m2']).replace('.', ',')} m²"


def masslinien(g, abstand=280):
    """Zwei Masslinien ausserhalb des Raums: [((x1, y1), (x2, y2), Text)]."""
    if not g or not g["ecken"]:
        return []
    e = [np.array(p) for p in g["ecken"]]
    phi = math.radians(g["winkel"])
    ex, ey = np.array([math.cos(phi), math.sin(phi)]), np.array([-math.sin(phi), math.cos(phi)])
    return [(tuple(e[0] - ey * abstand), tuple(e[1] - ey * abstand), meter(g["mass_x_mm"]) + " m"),
            (tuple(e[0] - ex * abstand), tuple(e[3] - ex * abstand), meter(g["mass_y_mm"]) + " m")]


# ---------- Plan als PDF, nur mit der Standardbibliothek ----------

# Breiten von Helvetica in 1/1000 der Schriftgrösse, für zentrierten Text. Der Rest gilt als 556.
_BREITEN = {" ": 278, ",": 278, ".": 278, ":": 278, "-": 333, "(": 333, ")": 333, "m": 833, "i": 222, "l": 222,
            "t": 278, "f": 278, "r": 333, "s": 500, "c": 500, "k": 500, "z": 500, "x": 500, "v": 500, "j": 222,
            "I": 278, "M": 833, "W": 944, "w": 722, "²": 333}
MM = 72 / 25.4           # PDF Punkte pro Millimeter


class Pdf:
    """Eine Seite mit Linien, Flächen und Text. Koordinaten in mm ab unten links."""

    def __init__(self, breite, hoehe):
        self.breite, self.hoehe, self.t = breite, hoehe, []

    def linie(self, x1, y1, x2, y2, dicke=0.2, farbe=(0, 0, 0)):
        self.t.append(f"{self._farbe(farbe)} RG {dicke * MM:.2f} w {x1 * MM:.2f} {y1 * MM:.2f} m {x2 * MM:.2f} {y2 * MM:.2f} l S")

    def flaeche(self, punkte, farbe):
        if len(punkte) > 2:
            weg = " ".join(f"{x * MM:.2f} {y * MM:.2f} {'l' if i else 'm'}" for i, (x, y) in enumerate(punkte))
            self.t.append(f"{self._farbe(farbe)} rg {weg} h f")

    def punkte(self, punkte, gross, farbe=(0, 0, 0)):
        """Kleine Quadrate, spart Platz gegenüber Kreisen."""
        self.t.append(f"{self._farbe(farbe)} rg " + " ".join(
            f"{(x - gross / 2) * MM:.2f} {(y - gross / 2) * MM:.2f} {gross * MM:.2f} {gross * MM:.2f} re" for x, y in punkte) + " f")

    def kreis(self, x, y, r, dicke=0.3, farbe=(0, 0, 0)):
        k = 0.5523 * r
        c = [(x + r, y), (x + r, y + k), (x + k, y + r), (x, y + r), (x - k, y + r), (x - r, y + k), (x - r, y),
             (x - r, y - k), (x - k, y - r), (x, y - r), (x + k, y - r), (x + r, y - k), (x + r, y)]
        c = [f"{a * MM:.2f} {b * MM:.2f}" for a, b in c]
        self.t.append(f"{self._farbe(farbe)} RG {dicke * MM:.2f} w {c[0]} m " + " ".join(
            f"{c[i]} {c[i + 1]} {c[i + 2]} c" for i in (1, 4, 7, 10)) + " S")

    def text(self, x, y, text, gross=3.0, fett=False, mitte=False, winkel=0.0, farbe=(0, 0, 0)):
        """gross: Schriftgrösse in mm. winkel in Grad gegen den Uhrzeigersinn."""
        a = math.radians(winkel)
        if mitte:
            b = self.textbreite(text, gross) / 2
            x, y = x - b * math.cos(a), y - b * math.sin(a)
        roh = str(text).encode("cp1252", "replace").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)").decode("latin-1")
        self.t.append(f"{self._farbe(farbe)} rg BT /{'F2' if fett else 'F1'} {gross * MM:.2f} Tf {math.cos(a):.4f} {math.sin(a):.4f} "
                      f"{-math.sin(a):.4f} {math.cos(a):.4f} {x * MM:.2f} {y * MM:.2f} Tm ({roh}) Tj ET")

    @staticmethod
    def textbreite(text, gross):
        return sum(_BREITEN.get(z, 667 if z.isupper() else 556) for z in str(text)) / 1000 * gross

    @staticmethod
    def _farbe(f):
        return " ".join(f"{k:.3g}" for k in f)

    def ausgeben(self, titel=""):
        inhalt = zlib.compress("\n".join(self.t).encode("latin-1"), 9)
        titel = titel.encode("cp1252", "replace").decode("latin-1").replace("\\", "").replace("(", "").replace(")", "")
        schrift = "<< /Type /Font /Subtype /Type1 /BaseFont /{} /Encoding /WinAnsiEncoding >>"
        teile = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
                 f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {self.breite * MM:.2f} {self.hoehe * MM:.2f}] /Contents 4 0 R "
                 "/Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> >>",
                 None, schrift.format("Helvetica"), schrift.format("Helvetica-Bold"),
                 f"<< /Title ({titel}) /Producer (Erkundungsfahrzeug IDPA Gruppe 1) >>"]
        aus, stellen = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"), []
        for i, teil in enumerate(teile, 1):
            stellen.append(len(aus))
            if teil is None:
                aus += f"{i} 0 obj\n<< /Length {len(inhalt)} /Filter /FlateDecode >>\nstream\n".encode() + inhalt + b"\nendstream\nendobj\n"
            else:
                aus += f"{i} 0 obj\n{teil}\nendobj\n".encode("latin-1")
        anfang = len(aus)
        aus += f"xref\n0 {len(teile) + 1}\n0000000000 65535 f \n".encode()
        aus += b"".join(f"{s:010d} 00000 n \n".encode() for s in stellen)
        aus += f"trailer\n<< /Size {len(teile) + 1} /Root 1 0 R /Info {len(teile)} 0 R >>\nstartxref\n{anfang}\n%%EOF\n".encode()
        return bytes(aus)


MASSSTAEBE = (5, 10, 20, 25, 50, 100, 200, 500)
RAND, KOPF, FUSS, MASSRAUM = 12, 16, 22, 12     # mm auf dem Blatt


def _gedreht(p, winkel):
    c, s = math.cos(math.radians(winkel)), math.sin(math.radians(winkel))
    return p[0] * c - p[1] * s, p[0] * s + p[1] * c


def plan_pdf(punkte, standorte, zeit="", name="Grundriss aus LiDAR"):
    """Grundriss auf A4 im grössten passenden Massstab, Wände parallel zum Blattrand.
    Beim Drucken «100 %» wählen, dann stimmen die Masse auf dem Papier."""
    g = grundriss(punkte, standorte)
    nach_vorne = (0.0, 1.0)
    if g and abs(g["winkel"]) > 0.3:
        w = -g["winkel"]
        punkte = [_gedreht(p, w) + tuple(p[2:]) for p in punkte]
        standorte = [dict(o, **dict(zip("xy", _gedreht((o["x"], o["y"]), w)))) for o in standorte]
        nach_vorne = _gedreht(nach_vorne, w)
        g = grundriss(punkte, standorte)
    xs = [p[0] for p in punkte] + [0.0]
    ys = [p[1] for p in punkte] + [0.0]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    beste = None
    for breite, hoehe in ((297, 210), (210, 297)):
        platz_x, platz_y = breite - 2 * RAND - 2 * MASSRAUM, hoehe - KOPF - FUSS - 2 * MASSRAUM - RAND
        m = next((k for k in MASSSTAEBE if (x1 - x0) / k <= platz_x and (y1 - y0) / k <= platz_y), MASSSTAEBE[-1])
        if beste is None or m < beste[2]:
            beste = (breite, hoehe, m)
    breite, hoehe, massstab = beste
    mx, my = breite / 2, (hoehe - KOPF + FUSS) / 2
    X = lambda x: mx + (x - (x0 + x1) / 2) / massstab
    Y = lambda y: my + (y - (y0 + y1) / 2) / massstab
    pdf = Pdf(breite, hoehe)
    for nr, ort in enumerate(standorte):            # einsehbarer Boden, je Standort ein Vieleck
        sicht = sorted(((math.atan2(p[0] - ort["x"], p[1] - ort["y"]), p) for p in punkte if (p[2] if len(p) > 2 else 0) == nr),
                       key=lambda e: e[0])
        pdf.flaeche([(X(p[0]), Y(p[1])) for _, p in sicht], (0.93, 0.95, 0.97))
    pdf.punkte([(X(p[0]), Y(p[1])) for p in punkte], 0.35, (0.55, 0.55, 0.55))
    for w in g["waende"] if g else []:
        pdf.linie(X(w["a"][0]), Y(w["a"][1]), X(w["b"][0]), Y(w["b"][1]), 0.6)
    blau, rot, grau = (0.12, 0.29, 0.49), (0.75, 0.2, 0.1), (0.35, 0.35, 0.35)
    for a, b, text in masslinien(g, 7 * massstab):
        ax, ay, bx, by = X(a[0]), Y(a[1]), X(b[0]), Y(b[1])
        pdf.linie(ax, ay, bx, by, 0.2, blau)
        for px, py in ((ax, ay), (bx, by)):         # Schrägstriche an den Enden
            pdf.linie(px - 1.2, py - 1.2, px + 1.2, py + 1.2, 0.35, blau)
        if abs(bx - ax) > abs(by - ay):             # waagrecht: Text darunter, senkrecht: Text links daneben
            pdf.text((ax + bx) / 2, ay - 4.2, text, 3.2, True, True, 0, blau)
        else:
            pdf.text(ax - 1.4, (ay + by) / 2, text, 3.2, True, True, 90, blau)
    for nr, ort in enumerate(standorte):
        a, b = X(ort["x"]), Y(ort["y"])
        pdf.kreis(a, b, 1.2, 0.3, rot)
        pdf.text(a + 2, b - 1, "Ausgangsort" if nr == 0 else f"Standort {nr + 1}", 2.4, farbe=rot)
    a, b, (vx, vy) = X(0), Y(0), nach_vorne         # Pfeil: Fahrtrichtung beim Start
    pdf.linie(a + 1.2 * vx, b + 1.2 * vy, a + 7 * vx, b + 7 * vy, 0.4, rot)
    pdf.flaeche([(a + 9 * vx, b + 9 * vy), (a + 6.5 * vx - vy, b + 6.5 * vy + vx), (a + 6.5 * vx + vy, b + 6.5 * vy - vx)], rot)
    # Kopf und Fuss
    pdf.text(RAND, hoehe - 11, name, 5.5, True)
    rechts = f"Massstab 1:{massstab}"
    pdf.text(breite - RAND - 16 - pdf.textbreite(rechts, 4.2) * 1.06, hoehe - 11, rechts, 4.2, True)
    logo.pdf(pdf, breite - RAND, hoehe - 4, 9.5)    # nach dem Massstab: was davor steht, liest «Messen» als Karte
    pdf.linie(RAND, hoehe - KOPF + 1, breite - RAND, hoehe - KOPF + 1, 0.3)
    pdf.linie(RAND, FUSS - 2, breite - RAND, FUSS - 2, 0.3)
    schritt = next(k for k in (100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000) if k / massstab >= 18)
    pdf.linie(RAND, 12, RAND + schritt / massstab, 12, 0.8)
    pdf.text(RAND, 13.5, f"{schritt / 1000:g} m".replace(".", ","), 2.8)
    links = RAND + schritt / massstab + 10
    masse = masse_text(g)
    pdf.text(links, 14.5, "Raum " + masse if masse else "Raummasse nicht bestimmt: nicht alle vier Wände sichtbar.", 3.2, True)
    pdf.text(links, 10, f"{len(standorte)} {'Standort' if len(standorte) == 1 else 'Standorte'}, {len(punkte)} Messpunkte" + (f", {zeit}" if zeit else ""), 2.8)
    pdf.text(links, 6, "Gemessen auf Höhe des LiDAR. Genauigkeit laut Datenblatt: 1 cm bis 0,5 m, 2 cm bis 2 m, 3 cm darüber. Mit 100 % drucken.", 2.4,
             farbe=grau)
    return pdf.ausgeben(name)
