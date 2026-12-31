# -*- coding: utf-8 -*-
"""Grundriss aus den LiDAR-Punkten: Wände als Linien, Raummasse, Fläche und ein massstäblicher
Plan als PDF oder SVG (F07, F08). IDPA Gruppe 1, mit KI-Unterstützung.

Punkte sind (x, y, Standort) in mm, Ursprung ist der Ausgangsort, Fahrtrichtung dort zeigt nach +y.
Braucht numpy. Fehlt es, liefert grundriss() None und die Exporte zeigen nur die Punkte.
"""
import html
import math
import zlib

import glas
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
SEITE_ANTEIL = 0.2       # und so viel der Breite des Raums, sonst ist es nur ein Türrahmen im offenen Gang (ab 1 m gilt sie immer)
KOERPER_MM = 100         # nähere Punkte gehören zum Fahrzeug
ZELLE_MM = 50            # Raster für die Fläche
NACHBAR_MM = 230         # Karte von «Raum selbst erfassen»: Nachbarn für die Richtung der Wand in einem Punkt
QUER_MM = 32             # und so weit darf dort ein Punkt neben der Wand liegen, er ist aus vielen Messungen gemittelt
ECKE_MM = 200            # so weit wird eine Wand bis zur nächsten verlängert, damit die Ecke geschlossen ist
SICHT_MM = 9000          # weiter weg zählt der Boden nicht als einsehbar
MASSE_MAX = 14           # so viele Masse von Wand zu Wand stehen im Plan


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


def _oertlich(p):
    """Zu jedem Punkt die Gerade durch seine Nachbarn: (Anzahl, Schwerpunkt, Richtung, Dicke, Länge)."""
    n, q = len(p), p.astype(np.float32)
    zahl, mitte, r, dick, lang = np.zeros(n), np.zeros((n, 2)), np.zeros((n, 2)), np.zeros(n), np.zeros(n)
    for i in range(0, n, 400):
        w = (((q[i:i + 400, None, :] - q[None]) ** 2).sum(axis=2) < NACHBAR_MM ** 2).astype(float)
        k = w.sum(axis=1)
        x, y = w @ p[:, 0] / k, w @ p[:, 1] / k
        xx, yy, xy = w @ (p[:, 0] ** 2) / k - x * x, w @ (p[:, 1] ** 2) / k - y * y, w @ (p[:, 0] * p[:, 1]) / k - x * y
        t, u = 0.5 * np.arctan2(2 * xy, xx - yy), np.hypot((xx - yy) / 2, xy)
        j = slice(i, i + len(k))
        zahl[j], mitte[j], r[j] = k, np.column_stack((x, y)), np.column_stack((np.cos(t), np.sin(t)))
        dick[j], lang[j] = np.sqrt(np.maximum(0, (xx + yy) / 2 - u)), np.sqrt(np.maximum(0, (xx + yy) / 2 + u))
    return zahl, mitte, r, dick, lang


def waende_karte(p):
    """Wände in einer Karte, die aus der ganzen Fahrt zusammengesetzt ist («Raum selbst erfassen»). Von wo aus ein Punkt gemessen ist,
    spielt hier keine Rolle: Jede Linie beginnt dort, wo die Punkte am besten auf einer Geraden liegen, und wächst, bis eine Lücke
    kommt. So gibt es keine schrägen Linien quer über Nischen und Türen."""
    if len(p) < WAND_MIN_PUNKTE:
        return []
    zahl, mitten, richtungen, dick, lang = _oertlich(p)
    gut = (zahl >= 4) & (lang > 45)
    frei, waende = np.ones(len(p), bool), []
    for i in np.argsort(np.where(gut, dick / np.maximum(lang, 1), 9.0)):
        if not gut[i]:
            break
        if not frei[i]:
            continue
        m, r, drin = mitten[i], richtungen[i], None
        for _ in range(12):
            quer, l = (p - m) @ (-r[1], r[0]), (p - m) @ r
            k = np.flatnonzero(frei & (np.abs(quer) < QUER_MM))
            k = k[np.argsort(l[k])]
            luecken = np.flatnonzero(np.diff(l[k]) > LUECKE_MM)
            hier = min(int(np.searchsorted(l[k], (p[i] - m) @ r)), len(k) - 1)
            davor, danach = luecken[luecken < hier], luecken[luecken >= hier]
            k = k[davor[-1] + 1 if len(davor) else 0:danach[0] + 1 if len(danach) else len(k)]
            if len(k) < 4 or (drin is not None and len(k) == len(drin) and (k == drin).all()):
                break
            drin = k
            m = p[k].mean(axis=0)
            neu = np.linalg.svd(p[k] - m, full_matrices=False)[2][0]
            r = neu if neu @ r > 0 else -neu         # Reihenfolge der Punkte behalten
        if drin is None:
            frei[i] = False
            continue
        # Am Ende gehören Punkte vielleicht schon zur nächsten Wand
        eigen = np.flatnonzero((np.abs(richtungen[drin] @ r) > math.cos(math.radians(35))) | ~gut[drin])
        l = (p[drin] - m) @ r
        if len(eigen) >= WAND_MIN_PUNKTE and l[eigen[-1]] - l[eigen[0]] >= WAND_MIN_MM:
            drin, l = drin[eigen[0]:eigen[-1] + 1], l[eigen[0]:eigen[-1] + 1]
        laenge = float(l.max() - l.min())
        if len(drin) < WAND_MIN_PUNKTE or laenge < WAND_MIN_MM or len(np.unique(l // 100)) < 0.45 * laenge / 100:
            frei[i] = False
            continue
        l = (p - m) @ r
        a, b = l[drin].min(), l[drin].max()
        frei &= ~((np.abs((p - m) @ (-r[1], r[0])) < QUER_MM + 12) & (l > a - 40) & (l < b + 40))
        waende.append({"a": m + r * a, "b": m + r * b, "mitte": m, "richtung": r, "laenge": laenge, "punkte": p[drin]})
    return sorted(_ecken_schliessen(waende), key=lambda w: -w["laenge"])


def _ecken_schliessen(waende):
    """Endet eine Wand kurz vor oder nach einer anderen, geht sie genau bis zur Ecke."""
    alt = [(w["a"], w["b"], w["richtung"], w["laenge"]) for w in waende]
    for i, w in enumerate(waende):
        for ende, nach_aussen in (("a", -1), ("b", 1)):
            e, r, beste = w[ende], w["richtung"], None
            for j, (a, _, q, laenge) in enumerate(alt):
                n = r[0] * q[1] - r[1] * q[0]
                if i == j or abs(n) < 0.7:
                    continue
                t = ((a[0] - e[0]) * q[1] - (a[1] - e[1]) * q[0]) / n           # Weg entlang der Wand bis zur anderen
                weit = t * nach_aussen
                ort = float((e + r * t - a) @ q)
                if -60 < weit < ECKE_MM and -ECKE_MM < ort < laenge + ECKE_MM and (beste is None or abs(t) < abs(beste)):
                    beste = t
            if beste is not None and w["laenge"] + beste * nach_aussen > WAND_MIN_MM:
                w[ende] = e + r * beste
        w["laenge"] = float(math.hypot(*(w["b"] - w["a"])))
    return waende


def waende_suchen(punkte, standorte):
    """Wandlinien aus allen Standorten, längste zuerst."""
    p = np.asarray([q[:2] for q in punkte], float).reshape(-1, 2)
    if any(o.get("dicht") for o in standorte):
        return waende_karte(p)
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


def _seite(kandidaten, vorzeichen, grenze, anteil):
    """Äusserste Wand auf einer Seite. Kurze Stücke dahinter (Blick durch eine offene Tür) zählen nicht."""
    k = [(lage, laenge) for lage, laenge in kandidaten if lage * vorzeichen > grenze * vorzeichen]
    if not k:
        return None
    laengste = max(l for _, l in k)
    aussen = [lage for lage, l in k if l >= anteil * laengste]
    return max(aussen, key=lambda lage: lage * vorzeichen)


def _sichtweiten(p, waende, ort):
    """Freie Sicht von einem Standort aus, für jedes Grad im Uhrzeigersinn ab +y in mm. 0: Dort ist nichts gemessen."""
    w = np.radians(np.arange(360.0))
    r = np.column_stack((np.sin(w), np.cos(w)))
    weit = np.full(360, np.inf)
    if waende:
        a = np.array([v["a"] for v in waende]) - ort
        s = np.array([v["b"] for v in waende]) - ort - a
        n = r[:, None, 0] * s[None, :, 1] - r[:, None, 1] * s[None, :, 0]
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (a[None, :, 0] * s[None, :, 1] - a[None, :, 1] * s[None, :, 0]) / n
            u = (a[None, :, 0] * r[:, None, 1] - a[None, :, 1] * r[:, None, 0]) / n
        t = np.where((np.abs(n) > 1e-6) & (t > KOERPER_MM) & (u > -0.01) & (u < 1.01), t, np.inf)
        weit = t.min(axis=1)
    q = p - ort
    d = np.hypot(q[:, 0], q[:, 1])
    q = q[(d > KOERPER_MM) & (d < SICHT_MM)]
    if len(q):
        vor, quer = r @ q.T, np.abs(np.column_stack((r[:, 1], -r[:, 0])) @ q.T)
        weit = np.minimum(weit, np.where((vor > KOERPER_MM) & (quer < 30), vor, np.inf).min(axis=1))
    weit = np.where(np.isfinite(weit), np.minimum(weit, SICHT_MM), 0.0)
    a, b = np.roll(weit, 1), np.roll(weit, -1)
    weit = np.where(weit == 0, np.minimum(a, b), weit)           # einzelne leere Richtungen vom Nachbarn übernehmen
    return np.minimum(weit, np.maximum(np.roll(weit, 1), np.roll(weit, -1)))       # einzelne Strahlen durch eine Lücke zählen nicht


def sichtfelder(punkte, standorte, waende):
    """Einsehbarer Boden, je Standort ein Vieleck [(x, y)]. Jede Richtung reicht bis zur ersten Wand, egal von wo aus sie gemessen ist."""
    p = np.asarray([q[:2] for q in punkte], float).reshape(-1, 2)
    felder = []
    for o in standorte or [{"x": 0.0, "y": 0.0}]:
        ort = np.array([o["x"], o["y"]], float)
        weit = _sichtweiten(p, waende, ort)
        w = np.radians(np.arange(360.0))
        ecken = ort + weit[:, None] * np.column_stack((np.sin(w), np.cos(w)))
        # Von mehreren leeren Richtungen genügt einmal der Standort
        behalten = (weit > 0) | (np.roll(weit, 1) > 0)
        felder.append([(float(x), float(y)) for x, y in ecken[behalten]])
    return felder


def _flaeche(p, standorte, waende):
    """Von den Standorten aus frei einsehbare Bodenfläche in m2 (Raster 5 cm)."""
    ecke = p.min(axis=0)
    n = np.minimum(np.ceil((p.max(axis=0) - ecke) / ZELLE_MM).astype(int) + 1, 2000)
    gx = ecke[0] + (np.arange(n[0]) + 0.5) * ZELLE_MM
    gy = ecke[1] + (np.arange(n[1]) + 0.5) * ZELLE_MM
    frei = np.zeros((n[0], n[1]), bool)
    for o in standorte or [{"x": 0.0, "y": 0.0}]:
        sektor = _sichtweiten(p, waende, np.array([o["x"], o["y"]], float))
        i0, i1 = np.searchsorted(gx, (o["x"] - SICHT_MM, o["x"] + SICHT_MM))
        j0, j1 = np.searchsorted(gy, (o["y"] - SICHT_MM, o["y"] + SICHT_MM))
        dx, dy = gx[i0:i1, None] - o["x"], gy[None, j0:j1] - o["y"]
        s = np.round(np.degrees(np.arctan2(dx, dy))).astype(int) % 360
        frei[i0:i1, j0:j1] |= np.hypot(dx, dy) < sektor[s]
    return float(frei.sum()) * (ZELLE_MM / 1000) ** 2


def masse_suchen(waende, standorte, ex, ey):
    """Lichte Masse von Wand zu Wand durch die Standorte, entlang und quer zur Hauptrichtung. Jedes Paar Wände kommt nur einmal vor,
    gleiche Masse in der Nähe auch. [{"a", "b", "mm", "art", "standort"}], art 0: entlang ex, 1: entlang ey."""
    achsen, aus = (ex, ey), []
    lage = [[(float(w[k] @ ex), float(w[k] @ ey)) for k in ("a", "b")] for w in waende]
    quer = [[i for i, w in enumerate(waende) if _winkel_diff(w["richtung"], achsen[1 - art]) < 10] for art in (0, 1)]
    for nr, o in enumerate(standorte):
        ort = (float(o["x"] * ex[0] + o["y"] * ex[1]), float(o["x"] * ey[0] + o["y"] * ey[1]))
        for art in (0, 1):
            treffer = {}
            for i in quer[art]:                      # Wände, die quer zur Messrichtung stehen und auf dieser Höhe vorbeigehen
                a, b = lage[i]
                if min(a[1 - art], b[1 - art]) - 60 <= ort[1 - art] <= max(a[1 - art], b[1 - art]) + 60:
                    t = (ort[1 - art] - a[1 - art]) / ((b[1 - art] - a[1 - art]) or 1.0)
                    treffer[i] = a[art] + min(1.0, max(0.0, t)) * (b[art] - a[art])
            davor = max(((v, i) for i, v in treffer.items() if v < ort[art]), default=None)
            danach = min(((v, i) for i, v in treffer.items() if v > ort[art]), default=None)
            if not davor or not danach or danach[0] - davor[0] < 300:
                continue
            mm, paar, hoehe = danach[0] - davor[0], (davor[1], danach[1]), ort[1 - art]
            if any(m["art"] == art and (m["paar"] == paar or (abs(m["mm"] - mm) < 25 and abs(m["hoehe"] - hoehe) < 4000
                                                                and abs(m["von"] - davor[0]) < 60)) for m in aus):
                continue
            enden = []
            for v in (davor[0], danach[0]):
                q = achsen[art] * v + achsen[1 - art] * hoehe
                enden.append((float(q[0]), float(q[1])))
            # So weit darf die Masslinie zur Seite rücken, ohne dass sie andere Wände trifft
            lo, hi = (f(g(lage[i][0][1 - art], lage[i][1][1 - art]) for i in paar) - hoehe for f, g in ((max, min), (min, max)))
            aus.append({"a": enden[0], "b": enden[1], "mm": round(mm), "art": art, "standort": nr, "paar": paar, "hoehe": hoehe, "von": davor[0],
                        "spielraum": (min(0.0, lo), max(0.0, hi))})
    aus.sort(key=lambda m: -m["mm"])
    return aus[:MASSE_MAX]


def grundriss(punkte, standorte):
    """Wände und Masse des Raums oder None, wenn zu wenig zu sehen ist.

    laenge_mm und breite_mm gelten zwischen den äussersten gegenüberliegenden Wänden, None: eine Seite
    ist offen oder nicht gemessen. ecken: Rechteck des Raums in der Karte, wenn alle vier Seiten bekannt sind.
    ausdehnung: so weit reichen die Wände insgesamt (entlang ex, entlang ey), auch wenn eine Seite offen ist."""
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
    enden = np.array([w[k] for w in waende for k in ("a", "b")])
    ausdehnung = [float(np.ptp(enden @ e)) for e in (ex, ey)]
    # Ein Türrahmen am offenen Ende eines Gangs ist keine Raumseite
    laengs, quer = ([(lage, l) for lage, l in k if sum(m for q, m in k if abs(q - lage) < 150) >= min(1000, SEITE_ANTEIL * breit)]
                    for k, breit in ((laengs, ausdehnung[0]), (quer, ausdehnung[1])))
    # Wer den Raum abgefahren hat, sah die Wände nicht nur durch die Tür: Dann gilt die äusserste
    anteil = 0.1 if any(o.get("dicht") for o in standorte) else RAND_ANTEIL
    links, rechts = _seite(quer, -1, ox.min(), anteil), _seite(quer, 1, ox.max(), anteil)
    unten, oben = _seite(laengs, -1, oy.min(), anteil), _seite(laengs, 1, oy.max(), anteil)
    mass_x = rechts - links if links is not None and rechts is not None else None
    mass_y = oben - unten if unten is not None and oben is not None else None
    ecken = None
    if mass_x and mass_y:
        ecken = [tuple(float(k) for k in ex * u + ey * v) for u, v in ((links, unten), (rechts, unten), (rechts, oben), (links, oben))]
    bekannt = [m for m in (mass_x, mass_y) if m]
    p = np.asarray([q[:2] for q in punkte], float)
    return {
        "waende": [{"a": tuple(float(k) for k in w["a"]), "b": tuple(float(k) for k in w["b"]), "laenge_mm": round(w["laenge"])}
                   for w in waende],
        "laenge_mm": round(max(bekannt)) if len(bekannt) == 2 else None,
        "breite_mm": round(min(bekannt)) if len(bekannt) == 2 else None,
        "mass_x_mm": round(mass_x) if mass_x else None,     # entlang der Hauptrichtung
        "mass_y_mm": round(mass_y) if mass_y else None,
        "winkel": round(math.degrees(phi), 1),
        "ecken": ecken,
        "flaeche_m2": round(_flaeche(p, standorte, waende), 1),
        "ausdehnung": [round(k) for k in ausdehnung],
        "aussen": [[float(f(enden @ e)) for f in (np.min, np.max)] for e in (ex, ey)],
        "masse": [{k: m[k] for k in ("a", "b", "mm", "art", "spielraum", "standort")} for m in masse_suchen(waende, standorte, ex, ey)],
        "sicht": sichtfelder(punkte, standorte, waende),
    }


def meter(mm, stellen=2):
    return f"{mm / 1000:.{stellen}f}".replace(".", ",")


def masse_text(g):
    """«4,00 x 3,00 m, einsehbar 11,2 m2» oder None."""
    if not g or not g["laenge_mm"]:
        return None
    return f"{meter(g['laenge_mm'])} x {meter(g['breite_mm'])} m, einsehbar {str(g['flaeche_m2']).replace('.', ',')} m²"


def masslinien(g, abstand=280):
    """Zwei Masslinien ausserhalb des Raums: [((x1, y1), (x2, y2), Text)]. Ist eine Seite offen, so weit wie gemessen."""
    if not g:
        return []
    phi = math.radians(g["winkel"])
    ex, ey = np.array([math.cos(phi), math.sin(phi)]), np.array([-math.sin(phi), math.cos(phi)])
    if g["ecken"]:
        e = [np.array(p) for p in g["ecken"]]
        texte = [meter(g["mass_x_mm"]) + " m", meter(g["mass_y_mm"]) + " m"]
    else:
        (x0, x1), (y0, y1) = g["aussen"]
        e = [ex * u + ey * v for u, v in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
        texte = [f"{meter(k)} m gemessen" for k in g["ausdehnung"]]
    return [(tuple(e[0] - ey * abstand), tuple(e[1] - ey * abstand), texte[0]),
            (tuple(e[0] - ex * abstand), tuple(e[3] - ex * abstand), texte[1])]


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


class Svg:
    """Gleiche Befehle wie Pdf, gibt eine Zeichnung für den Einsatzbericht im Browser aus. Auf dem Bildschirm und im Druck massstäblich."""

    def __init__(self, breite, hoehe):
        self.breite, self.hoehe, self.t = breite, hoehe, []

    @staticmethod
    def _farbe(f):
        return "#" + "".join(f"{round(k * 255):02x}" for k in f)

    def linie(self, x1, y1, x2, y2, dicke=0.2, farbe=(0, 0, 0)):
        self.t.append(f'<path d="M{x1:.2f} {self.hoehe - y1:.2f}L{x2:.2f} {self.hoehe - y2:.2f}" stroke="{self._farbe(farbe)}" '
                      f'stroke-width="{dicke:g}" stroke-linecap="round"/>')

    def flaeche(self, punkte, farbe):
        if len(punkte) > 2:
            self.t.append(f'<path fill="{self._farbe(farbe)}" d="M' + "L".join(f"{x:.2f} {self.hoehe - y:.2f}" for x, y in punkte) + 'Z"/>')

    def punkte(self, punkte, gross, farbe=(0, 0, 0)):
        self.t.append(f'<path stroke="{self._farbe(farbe)}" stroke-width="{gross:g}" stroke-linecap="square" d="'
                      + "".join(f"M{x:.2f} {self.hoehe - y:.2f}h0" for x, y in punkte) + '"/>')

    def kreis(self, x, y, r, dicke=0.3, farbe=(0, 0, 0)):
        self.t.append(f'<circle cx="{x:.2f}" cy="{self.hoehe - y:.2f}" r="{r:g}" stroke="{self._farbe(farbe)}" stroke-width="{dicke:g}"/>')

    def text(self, x, y, text, gross=3.0, fett=False, mitte=False, winkel=0.0, farbe=(0, 0, 0)):
        dreh = f' transform="rotate({-winkel:g} {x:.2f} {self.hoehe - y:.2f})"' if winkel else ""
        self.t.append(f'<text x="{x:.2f}" y="{self.hoehe - y:.2f}" font-size="{gross:g}" fill="{self._farbe(farbe)}"'
                      + (' font-weight="bold"' if fett else "") + (' text-anchor="middle"' if mitte else "") + f"{dreh}>{html.escape(str(text))}</text>")

    textbreite = staticmethod(Pdf.textbreite)

    def ausgeben(self, titel=""):
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.breite:g}mm" height="{self.hoehe:g}mm" viewBox="0 0 {self.breite:g} {self.hoehe:g}" '
                f'fill="none" font-family="Helvetica, Arial, sans-serif" role="img" aria-label="{html.escape(titel)}">' + "".join(self.t) + "</svg>")


MASSSTAEBE = (5, 10, 20, 25, 50, 75, 100, 150, 200, 300, 500)
RAND, KOPF, FUSS, MASSRAUM = 12, 16, 22, 12     # mm auf dem Blatt
BODEN, MESSPUNKT, BLAU, ROT, GRAU, GRUEN = (0.93, 0.95, 0.97), (0.55, 0.55, 0.55), (0.12, 0.29, 0.49), (0.75, 0.2, 0.1), (0.35, 0.35, 0.35), (0.03, 0.5, 0.27)
GLAS = tuple(int(glas.FARBE[k:k + 2], 16) / 255 for k in (1, 3, 5))


def _gedreht(p, winkel):
    c, s = math.cos(math.radians(winkel)), math.sin(math.radians(winkel))
    return p[0] * c - p[1] * s, p[0] * s + p[1] * c


class Plan:
    """Grundriss im Massstab auf ein Blatt zeichnen, Wände parallel zum Rand. z: Pdf oder Svg, kasten: (x, y, Breite, Höhe) in mm."""

    def __init__(self, punkte, standorte, g=None):
        """g: Ergebnis von grundriss(), wenn es schon berechnet ist."""
        self.g = g = g or grundriss(punkte, standorte)
        self.punkte, self.standorte = [tuple(p[:2]) for p in punkte], standorte
        self.winkel = -g["winkel"] if g and abs(g["winkel"]) > 0.3 else 0.0
        # Einzelne weit entfernte Punkte (Blick durch eine Tür, Spiegelung) sollen den Plan nicht klein machen
        xs, ys = (sorted(k) for k in zip(*(_gedreht(p, self.winkel) for p in self.punkte))) if self.punkte else ([], [])
        ab = len(xs) // 100 if g else 0
        fest = [_gedreht(p, self.winkel) for p in [(o["x"], o["y"]) for o in standorte] + [(0.0, 0.0)]
                + [w[k] for w in (g["waende"] if g else []) for k in ("a", "b")]]
        xs, ys = xs[ab:len(xs) - ab] + [p[0] for p in fest], ys[ab:len(ys) - ab] + [p[1] for p in fest]
        self.x0, self.x1, self.y0, self.y1 = min(xs), max(xs), min(ys), max(ys)

    def massstab(self, breite, hoehe, stufen=MASSSTAEBE):
        """(kleinste passende Zahl aus stufen, ob der Plan dafür um 90 Grad gedreht liegt)."""
        b, h = self.x1 - self.x0, self.y1 - self.y0
        gerade, quer = (next((k for k in stufen if u / k <= breite and v / k <= hoehe), stufen[-1]) for u, v in ((b, h), (h, b)))
        return (quer, True) if quer < gerade else (gerade, False)

    def lage(self, kasten, massstab, quer=False):
        """Legt fest, wo der Plan auf dem Blatt liegt: in der Mitte von kasten (x, y, Breite, Höhe). Danach rechnet ort() von der
        Karte (mm) auf das Blatt (mm) um."""
        kx, ky, kb, kh = kasten
        self.m, self.w = massstab, self.winkel + (-90.0 if quer else 0.0)
        mx, my = (self.x0 + self.x1) / 2, (self.y0 + self.y1) / 2
        if quer:
            mx, my = _gedreht((mx, my), -90.0)
        self.fx, self.fy = kx + kb / 2 - mx / massstab, ky + kh / 2 - my / massstab
        self.kasten = (kx - 3, ky - 3, kx + kb + 3, ky + kh + 3)             # weiter draussen liegende Punkte fallen weg

    def ort(self, p):
        x, y = _gedreht(p, self.w)
        return self.fx + x / self.m, self.fy + y / self.m

    def zeichnen(self, z, eigene=(), masse=True):
        """eigene: von Hand in der App gemessene Strecken [{"x1", "y1", "x2", "y2"}]. masse: Raummasse und Wandlängen eintragen."""
        g, ort = self.g, self.ort
        self.belegt = []                             # Rechtecke mit Schrift und Zeichen, darüber kommt nichts mehr
        for feld in g["sicht"] if g else []:
            z.flaeche([ort(p) for p in feld], BODEN)
        x0, y0, x1, y1 = self.kasten
        raster = {(round(x / 0.2), round(y / 0.2)) for x, y in map(ort, self.punkte) if x0 < x < x1 and y0 < y < y1}
        z.punkte([(a * 0.2, b * 0.2) for a, b in sorted(raster)], 0.3, MESSPUNKT)
        waende = [(ort(w["a"]), ort(w["b"]), w["laenge_mm"]) for w in g["waende"]] if g else []
        for a, b, _ in waende:
            z.linie(*a, *b, 0.55)
        vx, vy = _gedreht((0.0, 1.0), self.w)        # Fahrtrichtung beim Start
        orte = [ort((o["x"], o["y"])) for o in self.standorte]
        a, b = start = ort((0.0, 0.0))
        self.belegt += [(x - 1.5, y - 1.5, x + 1.5, y + 1.5) for x, y in orte + [start]]
        self.belegt.append((min(a, a + 8 * vx) - 1, min(b, b + 8 * vy) - 1, max(a, a + 8 * vx) + 1, max(b, b + 8 * vy) + 1))
        gemessen = []
        for nr, e in enumerate(eigene, 1):
            p, q = ort((e["x1"], e["y1"])), ort((e["x2"], e["y2"]))
            z.linie(*p, *q, 0.45, GRUEN)
            for k in (p, q):
                z.kreis(*k, 0.9, 0.4, GRUEN)
            gemessen.append((p, q, f"M{e.get('nr', nr)}  {meter(math.dist((e['x1'], e['y1']), (e['x2'], e['y2'])))}"))
        scheiben = [(ort(l[:2]), ort(l[2:])) for l in glas.der_karte(self.standorte)]
        for p, q in scheiben:
            z.linie(*p, *q, 1.1, GLAS)
        for p, q, text in gemessen:                  # die eigenen Masse sind am wichtigsten
            self._schrift(z, *(self._platz(z, p, q, text, 2.8, 0.0) or ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)), text, 2.8, GRUEN)
        for nr, (x, y) in enumerate(orte):
            z.kreis(x, y, 1.2, 0.3, ROT)
            if nr:
                self._neben(z, x, y, str(nr + 1), 2.4, ROT)
        z.linie(a + 1.2 * vx, b + 1.2 * vy, a + 6 * vx, b + 6 * vy, 0.4, ROT)
        z.flaeche([(a + 8 * vx, b + 8 * vy), (a + 5.5 * vx - vy, b + 5.5 * vy + vx), (a + 5.5 * vx + vy, b + 5.5 * vy - vx)], ROT)
        self._neben(z, a, b, "Start", 2.4, ROT)
        for p, q in scheiben:
            self._neben(z, (p[0] + q[0]) / 2, (p[1] + q[1]) / 2, "Glas", 2.4, GLAS)
        if g and masse:
            aussen = masslinien(g, 7 * self.m)
            for p, q, text in aussen:
                self._masslinie(z, ort(p), ort(q), text, 3.2)
            raum = [k for k in (g["mass_x_mm"], g["mass_y_mm"]) if k and g["ecken"]] or g["ausdehnung"]
            for m in sorted(g["masse"], key=lambda m: m["mm"]):
                if all(abs(m["mm"] - k) > 30 for k in raum):           # das steht schon aussen
                    self._innenmass(z, m, waende)
            self._wandlaengen(z, waende)

    def _frei(self, r):
        return not any(r[0] < q[2] and r[2] > q[0] and r[1] < q[3] and r[3] > q[1] for q in self.belegt)

    @staticmethod
    def _rechteck(z, x, y, text, gross, winkel):
        """Umriss einer Schrift, deren Mitte bei x, y liegt."""
        b, h, a = z.textbreite(text, gross) * 1.05 / 2 + 0.4, gross * 0.55, math.radians(winkel)
        u, v = b * abs(math.cos(a)) + h * abs(math.sin(a)), b * abs(math.sin(a)) + h * abs(math.cos(a))
        return x - u, y - v, x + u, y + v

    def _schrift(self, z, x, y, text, gross, farbe, winkel=0.0, fett=True, grund=True):
        """Schrift um die Mitte x, y, auf weissem Grund, damit sie über Linien lesbar bleibt."""
        a = math.radians(winkel)
        if grund:
            b, h = z.textbreite(text, gross) * 1.05 / 2 + 0.4, gross * 0.52
            z.flaeche([(x + u * math.cos(a) - v * math.sin(a), y + u * math.sin(a) + v * math.cos(a)) for u, v in ((-b, -h), (b, -h), (b, h), (-b, h))], (1, 1, 1))
        z.text(x + math.sin(a) * gross * 0.36, y - math.cos(a) * gross * 0.36, text, gross, fett, True, round(winkel, 1), farbe)
        self.belegt.append(self._rechteck(z, x, y, text, gross, winkel))

    def _neben(self, z, x, y, text, gross, farbe):
        """Beschriftung neben einem Zeichen, dort wo Platz ist."""
        b = z.textbreite(text, gross) * 1.05 / 2 + 2.0
        stellen = [(b, 0), (-b, 0), (b, -2.6), (-b, -2.6), (b, 2.6), (-b, 2.6), (0, -3.2), (0, 3.2)]
        dx, dy = next((s for s in stellen if self._frei(self._rechteck(z, x + s[0], y + s[1], text, gross, 0))), stellen[0])
        self._schrift(z, x + dx, y + dy, text, gross, farbe)

    def _platz(self, z, a, b, text, gross, winkel):
        """Stelle für die Schrift auf einer Linie, möglichst in der Mitte. None: Dort ist nirgends Platz."""
        for t in (0.5, 0.42, 0.58, 0.34, 0.66, 0.26, 0.74, 0.18, 0.82):
            x, y = (a[k] + (b[k] - a[k]) * t for k in (0, 1))
            if self._frei(self._rechteck(z, x, y, text, gross, winkel)):
                return x, y
        return None

    def _masslinie(self, z, a, b, text, gross):
        """Masslinie ausserhalb des Raums."""
        z.linie(*a, *b, 0.2, BLAU)
        for x, y in (a, b):                          # Schrägstriche an den Enden
            z.linie(x - 1.2, y - 1.2, x + 1.2, y + 1.2, 0.35, BLAU)
        if abs(b[0] - a[0]) > abs(b[1] - a[1]):      # waagrecht: Text aussen darunter oder darüber, senkrecht: Text links daneben
            oben = a[1] > (self.kasten[1] + self.kasten[3]) / 2
            z.text((a[0] + b[0]) / 2, a[1] + (1.6 if oben else -4.2), text, gross, True, True, 0, BLAU)
        else:
            z.text(a[0] - 1.4, (a[1] + b[1]) / 2, text, gross, True, True, 90, BLAU)

    def _innenmass(self, z, m, waende):
        """Mass von Wand zu Wand, etwas neben dem Standort. Zu kurze haben auf dem Papier keinen Platz."""
        a, b = self.ort(m["a"]), self.ort(m["b"])
        l, text = math.dist(a, b), meter(m["mm"])
        if l < z.textbreite(text, 2.6) + 3:
            return
        dx, dy = (b[0] - a[0]) / l, (b[1] - a[1]) / l

        def stoert(p, q):
            """So viele Wände, Zeichen und Beschriftungen trifft die Linie unterwegs."""
            mitten = [(p[0] + (q[0] - p[0]) * k / 60, p[1] + (q[1] - p[1]) * k / 60) for k in range(3, 58)]
            return (3 * sum(any(self._nah(x, y, c, d) < 0.6 for x, y in mitten) for c, d, _ in waende)
                    + sum(any(r[0] < x < r[2] and r[1] < y < r[3] for x, y in mitten) for r in self.belegt))
        # Entlang ex zählt der Spielraum nach links, entlang ey nach rechts, von a nach b gesehen
        lo, hi = (k / self.m for k in m["spielraum"])
        lo, hi = lo + min(1.0, -lo / 2), hi - min(1.0, hi / 2)
        nx, ny = (-dy, dx) if m["art"] == 0 else (dy, -dx)
        weg = [w for w in (2.6, -2.6, 3.8, -3.8, 5.0, -5.0, 7.0, -7.0, (lo + hi) / 2 if hi - lo < 14 else 0.0, 0.0) if lo <= w <= hi]
        winkel = 0.0 if abs(dx) > abs(dy) else 90.0
        linien = [((a[0] + nx * w, a[1] + ny * w), (b[0] + nx * w, b[1] + ny * w)) for w in weg or [0.0]]
        stelle = None
        for a, b in sorted(linien, key=lambda e: stoert(*e)):
            stelle = self._platz(z, a, b, text, 2.6, winkel)
            if stelle:
                break
        if not stelle:                               # kein Platz: Das Mass steht nur in der Tabelle
            return
        z.linie(*a, *b, 0.15, BLAU)
        for x, y in (a, b):
            z.linie(x - 0.8, y - 0.8, x + 0.8, y + 0.8, 0.3, BLAU)
        self._schrift(z, *stelle, text, 2.6, BLAU, winkel)

    def _wandlaengen(self, z, waende):
        """Länge an jede Wand schreiben, die auf dem Papier lang genug ist, auf der Seite ohne Standorte."""
        orte = [self.ort((o["x"], o["y"])) for o in self.standorte] or [self.ort((0.0, 0.0))]
        for i, (a, b, mm) in enumerate(waende):
            l, text = math.dist(a, b), meter(mm)
            if l < z.textbreite(text, 2.1) + 4:
                continue
            mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
            nx, ny = (b[1] - a[1]) / l, -(b[0] - a[0]) / l
            o = min(orte, key=lambda q: math.dist(q, (mx, my)))
            seite = -1 if (o[0] - mx) * nx + (o[1] - my) * ny > 0 else 1
            w = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
            w = w - 180 if w > 100 else w + 180 if w <= -80 else w     # senkrecht immer von unten nach oben
            for s in (seite, -seite):
                x, y = mx + s * nx * 1.8, my + s * ny * 1.8
                if self._frei(self._rechteck(z, x, y, text, 2.1, w)) and all(j == i or self._nah(x, y, c, d) > 1.3 for j, (c, d, _) in enumerate(waende)):
                    self._schrift(z, x, y, text, 2.1, GRAU, w, False, False)
                    break

    @staticmethod
    def _nah(x, y, a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        t = max(0.0, min(1.0, ((x - a[0]) * dx + (y - a[1]) * dy) / ((dx * dx + dy * dy) or 1.0)))
        return math.hypot(x - a[0] - t * dx, y - a[1] - t * dy)

    def massbalken(self, z, x, y, gross=2.8):
        """Massstab zum Nachmessen. Gibt seine Länge zurück."""
        schritt = next(k for k in (100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000) if k / self.m >= 18)
        z.linie(x, y, x + schritt / self.m, y, 0.8)
        z.text(x, y + 1.5, f"{schritt / 1000:g} m".replace(".", ","), gross)
        return schritt / self.m

    def masse_text(self):
        """Ein Satz zu den Raummassen."""
        g = self.g
        if not g:
            return "Keine Wände erkannt."
        if g["laenge_mm"]:
            return "Raum " + masse_text(g)
        a, b = sorted(g["ausdehnung"], reverse=True)
        return f"Ausdehnung {meter(a)} x {meter(b)} m, einsehbar {str(g['flaeche_m2']).replace('.', ',')} m²"


def plan_pdf(punkte, standorte, zeit="", name="Grundriss aus LiDAR", eigene=(), plan=None):
    """Grundriss auf A4 im grössten passenden Massstab, Wände parallel zum Blattrand.
    Beim Drucken «100 %» wählen, dann stimmen die Masse auf dem Papier. plan: schon berechnet, dann zählen punkte nicht."""
    plan = plan or Plan(punkte, standorte)
    beste = None
    for breite, hoehe in ((297, 210), (210, 297)):   # quer oder hochkant, je nachdem, was den grösseren Plan gibt
        platz_x, platz_y = breite - 2 * RAND - 2 * MASSRAUM, hoehe - KOPF - FUSS - 2 * MASSRAUM - RAND
        voll = max((plan.x1 - plan.x0) / platz_x, (plan.y1 - plan.y0) / platz_y)
        m = next((k for k in MASSSTAEBE if voll <= k), MASSSTAEBE[-1])
        if beste is None or (m, voll) < beste[2:]:
            beste = (breite, hoehe, m, voll)
    breite, hoehe, massstab, _ = beste
    pdf = Pdf(breite, hoehe)
    plan.lage((RAND, FUSS, breite - 2 * RAND, hoehe - KOPF - FUSS), massstab)
    # Für die App: So rechnet sie vom Blatt (PDF-Punkte) zurück in die Karte (mm)
    c, s = math.cos(math.radians(plan.w)) * massstab / MM, math.sin(math.radians(plan.w)) * massstab / MM
    pdf.t.append(f"%KARTE {c:.6f} {s:.6f} {-s:.6f} {c:.6f} {-(plan.fx * c + plan.fy * s) * MM:.3f} {(plan.fx * s - plan.fy * c) * MM:.3f} KARTE")
    plan.zeichnen(pdf, eigene)
    # Kopf und Fuss
    pdf.text(RAND, hoehe - 11, name, 5.5, True)
    rechts = f"Massstab 1:{massstab}"
    pdf.text(breite - RAND - 16 - pdf.textbreite(rechts, 4.2) * 1.06, hoehe - 11, rechts, 4.2, True)
    logo.pdf(pdf, breite - RAND, hoehe - 4, 9.5)    # nach dem Massstab: was davor steht, liest «Messen» als Karte
    pdf.linie(RAND, hoehe - KOPF + 1, breite - RAND, hoehe - KOPF + 1, 0.3)
    pdf.linie(RAND, FUSS - 2, breite - RAND, FUSS - 2, 0.3)
    links = RAND + plan.massbalken(pdf, RAND, 12) + 10
    pdf.text(links, 14.5, plan.masse_text(), 3.2, True)
    pdf.text(links, 10, f"{len(plan.standorte)} {'Standort' if len(plan.standorte) == 1 else 'Standorte'}, {len(plan.punkte)} Messpunkte" + (f", {zeit}" if zeit else ""), 2.8)
    pdf.text(links, 6, "Gemessen auf Höhe des LiDAR. Genauigkeit laut Datenblatt: 1 cm bis 0,5 m, 2 cm bis 2 m, 3 cm darüber. Mit 100 % drucken.", 2.4,
             farbe=GRAU)
    return pdf.ausgeben(name)
