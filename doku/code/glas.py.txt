# -*- coding: utf-8 -*-
"""Glasscheiben (30.12.2026, IDPA Gruppe 1, mit KI-Unterstützung).

Der LiDAR schaut durch Glas hindurch und sieht es erst aus 30 bis 60 cm, und auch dann nur, wenn er fast senkrecht darauf schaut.
Bei der Testfahrt vom 30.12. hielt das Fahrzeug darum sechsmal vor der gleichen Scheibe an: Es setzte zurück, sah dahinter wieder
freien Raum und versuchte es nochmals. Hier merkt sich das Programm Scheiben als Wände:

  «Glas» in der App:      Die Scheibe steht vor dem Fahrzeug, der Bediener wählt den Abstand
  in der Karte:           Der Bediener tippt den Anfang und das Ende der Scheibe an
  von selbst:             Der LiDAR sieht aus der Nähe nur den Fleck, auf den er senkrecht schaut, und gleich daneben hindurch. Oder das
                          Fahrzeug hält zum zweiten Mal vor etwas an, durch das der LiDAR sonst hindurchsieht

Danach fahren Erkundung, Rückkehr und Automation nicht mehr dagegen, und was der LiDAR dahinter sieht, zählt nicht zum Raum. In allen
Karten ist die Scheibe hellblau eingezeichnet. Beim Fahren von Hand ändert sich nichts.

Gespeichert sind die Scheiben in der Fahrspur (Startpunkt = Ursprung). Beginnt die Fahrspur neu, rechnet neuer_ursprung() sie um.
Hat jemand das Fahrzeug weggetragen oder das Programm neu gestartet, sind sie vergessen.
"""
import math

import erkundung as ek
import navigation as nav

np = ek.np

DAVOR_MM = 40                # sieht der LiDAR das Glas nicht: so weit vor der Kameraspitze steht es
EBENE_MM = 90                # so weit neben der Ebene der Scheibe gehört ein Punkt noch zu ihrem Rahmen oder ihrer Wand
FANG_MM = 60                 # so weit überlappt sie den Rahmen, damit keine Lücke bleibt
HALB_MAX_MM = 1500           # so weit reicht sie auf jeder Seite, wenn kein Rahmen kommt
HALB_MIN_MM = 150
SUCHE_MM = 3000              # so weit sucht es nach dem Rahmen
SCHATTEN_MM = 700            # so breit darf ein Bein vor der Scheibe sie verdecken
FARBE = "#3aa5dd"            # hellblau, in allen Karten gleich
HOECHSTENS = 20
ABSTAND_MAX_MM = 4000
FRAGE_S = 25.0               # so lange fragt die App nach, ob hier Glas ist
ECHO_MAX_MM = 680            # aus grösserer Distanz sieht der LiDAR kein Glas


def spiegelt(weit, schraeg):
    """Sieht der LiDAR aus dieser Distanz (mm) und so schräg (rad neben senkrecht) die Scheibe selbst? Aus der Fahrt vom 30.12."""
    return weit < 760 - 9 * np.degrees(schraeg)


def wandrichtung(p):
    """Richtung (rad, 0 bis 90 Grad) der meisten Wände rundum und wie einheitlich sie ist (0 bis 1). In Gebäuden stehen fast alle
    Wände senkrecht oder parallel zueinander, eine Scheibe auch."""
    p = p[np.hypot(p[:, 0], p[:, 1]) < 6000]
    if len(p) < 20:
        return 0.0, 0.0
    n = ek.normalen(p[np.argsort(np.arctan2(p[:, 0], p[:, 1]))])
    n = n[(n != 0).any(axis=1)]
    if len(n) < 15:
        return 0.0, 0.0
    z = np.exp(4j * np.arctan2(n[:, 0], n[:, 1])).mean()
    return float(np.angle(z)) / 4, float(abs(z))


def _echo(q, w):
    """Wie viele der Punkte q liegen auf einer Ebene, die w (rad) schräg zum Fahrzeug steht, und wo ist sie? Die nächste zählt."""
    t = np.sort(q @ (math.sin(w), math.cos(w)))
    if not len(t):
        return 0, 0.0
    zahl = np.searchsorted(t, t + 50, "right") - np.arange(len(t))
    i = int(np.argmax(zahl >= max(3, 0.6 * zahl.max())))         # die vorderste Ebene mit genug Punkten
    return int(zahl[i]), float(np.median(t[i:i + zahl[i]]))


def hauptrichtung(n):
    """Wie wandrichtung(), aber aus den Wandrichtungen n einer ganzen Karte. None: Die Wände stehen kreuz und quer."""
    n = n[(n != 0).any(axis=1)]
    if len(n) < 30:
        return None
    z = np.exp(4j * np.arctan2(n[:, 0], n[:, 1])).mean()
    return float(np.angle(z)) / 4 if abs(z) > 0.3 else None


def echo(p, w):
    """Was steht in Richtung w (rad, vom Fahrzeug aus) nah vor dem LiDAR? Gibt (Abstand, sieht aus wie Glas, Wölbung) zurück oder None.
    Von einer Scheibe sieht er aus der Nähe nur den Fleck, auf den er fast senkrecht schaut, und gleich daneben hindurch. Eine Wand
    gäbe auch schräg ein Echo. Die Wölbung (1/mm) eines Beins ist etwa 0,007, die einer Scheibe 0."""
    tief, quer = p @ (math.sin(w), math.cos(w)), p @ (math.cos(w), -math.sin(w))
    vorne = tief > 60
    tief, quer = tief[vorne], quer[vorne]
    grad = np.degrees(np.arctan2(quer, tief))
    kern = tief[np.abs(grad) < 8]
    if len(kern) < 5:
        return None
    d = float(np.median(kern))
    if d > ECHO_MAX_MM or (np.abs(kern - d) < 30).mean() < 0.75:
        return None
    enden, strahlen = [], len(kern) / 2              # so viele Strahlen gehören in 8 Grad
    for seite in (-1, 1):                            # ab welchem Winkel sieht er hindurch? Kein Echo zählt auch: draussen ist nichts
        g = grad * seite
        for ab in range(8, 48 if d > 250 else 63, 3):
            if (tief[(g >= ab) & (g < ab + 8)] < d + 150).sum() < 0.25 * strahlen:
                enden.append(ab)
                break
        else:
            return d, False, 0.0
    fleck = (np.abs(tief - d) < 45) & (np.abs(grad) < min(enden) + 2)
    if abs(enden[0] - enden[1]) > 12 or fleck.sum() < 8:                             # nicht in der Mitte: ein schmaler Gegenstand
        return d, False, 0.0
    x, y = quer[fleck] / 100, tief[fleck]
    k = np.polyfit(x, y, 2)
    return d, bool(np.sqrt(np.mean((y - np.polyval(k, x)) ** 2)) < 15), float(k[0]) / 1e4


def aus_ebene(p, w, d, weg=()):
    """Enden der Scheibe, die in Richtung w (rad) senkrecht im Abstand d vor dem LiDAR steht. Punkte und Weg im Fahrzeug."""
    p = p[np.hypot(p[:, 0], p[:, 1]) > ek.EIGEN_MM]
    n, u = np.array((math.sin(w), math.cos(w))), np.array((math.cos(w), -math.sin(w)))
    return _enden(p, n, u, d, n * d, weg)


def scheibe_finden(p, front, abstand=0.0, weg=()):
    """Wo ist die Scheibe vor dem Fahrzeug? p: Punkte des LiDAR (x rechts, y vorne, mm). abstand: ab Kameraspitze, 0: gleich davor.
    weg: gefahrener Weg im Fahrzeug, dort ist sicher kein Glas. Gibt (a, b) im Fahrzeug zurück: linkes und rechtes Ende."""
    p = np.asarray(p, float).reshape(-1, 2)
    p = p[np.hypot(p[:, 0], p[:, 1]) > ek.EIGEN_MM]
    soll, spiel = front + (abstand or DAVOR_MM), 60 + 0.3 * abstand
    q = p[(np.abs(p[:, 0]) < ek.HALB_MM + 10) & (p[:, 1] > soll - spiel - 20) & (p[:, 1] < (soll + spiel if abstand else front + 260))]
    # Richtung: wie die Wände rundum, sonst wie ihr eigenes Echo, sonst quer zum Fahrzeug
    grad90, klar = wandrichtung(p)
    kand = [k for k in (grad90 - math.pi / 2, grad90, grad90 + math.pi / 2) if abs(k) <= math.pi / 4 + 0.05] if klar > 0.3 else []
    beste = lambda winkel: max(((*_echo(q, k), k) for k in winkel), key=lambda e: (e[0] if e[0] >= 3 else 0, -abs(e[2])))
    zahl, tief, w = beste(kand or [0.0])
    if len(q) >= 6 and np.ptp(q[:, 0]) > 120:        # passt eine andere Richtung deutlich besser?
        anders = beste(np.radians(np.arange(-48, 49, 4.0)))
        if anders[0] >= 6 and anders[0] > 1.4 * zahl:
            zahl, tief, w = anders
    n, u = np.array((math.sin(w), math.cos(w))), np.array((math.cos(w), -math.sin(w)))
    if zahl < 3:                                     # kein eigenes Echo: auf die Ebene der Wände links und rechts davon einrasten
        tief = soll * n[1]
        quer, weite = np.abs(p @ u), 40 + 0.35 * abstand
        rand = p[(quer > 150) & (quer < 2500)] @ n
        rand = rand[(np.abs(rand - tief) < weite) & (rand > front * n[1] + 10)]
        if len(rand) >= 8:
            z, kanten = np.histogram(rand, bins=np.arange(tief - weite, tief + weite + 41, 40.0))
            k = int(z.argmax())
            if z[k] >= 8 and z[k] > 0.35 * len(rand):
                tief = float(np.median(rand[(rand >= kanten[k] - 20) & (rand <= kanten[k + 1] + 20)]))
    return _enden(p, n, u, tief, np.array((0.0, tief / n[1])), weg)


def _enden(p, n, u, tief, mitte, weg):
    """Linkes und rechtes Ende einer Scheibe in der Ebene mit Normale n und Abstand tief. mitte: Punkt darauf."""
    links, rechts = _oeffnung(p, n, u, tief, mitte)
    # Quer über den Weg, auf dem es gekommen ist, steht keine Scheibe
    w = np.asarray(weg, float).reshape(-1, 2)
    if len(w) > 1:
        t, q = (w - mitte) @ n, (w - mitte) @ u
        for i in np.flatnonzero(t[:-1] * t[1:] < 0):
            dort = float(q[i] + (q[i + 1] - q[i]) * t[i] / (t[i] - t[i + 1]))
            if dort > 0:
                rechts = min(rechts, max(HALB_MIN_MM, dort - 200))
            else:
                links = max(links, min(-HALB_MIN_MM, dort + 200))
    a, b = mitte + u * links, mitte + u * rechts
    return (float(a[0]), float(a[1])), (float(b[0]), float(b[1]))


def _oeffnung(p, n, u, tief, mitte):
    """Wie breit ist die Scheibe? So weit der LiDAR durch ihre Ebene hindurchsieht, bis zum Rahmen oder zur Wand auf beiden Seiten:
    (links, rechts) entlang u, von mitte aus."""
    # Richtungen ganz ohne Echo gehen auch hindurch: Draussen ist nichts in der Nähe
    grad = np.degrees(np.arctan2(p[:, 0], p[:, 1])) % 360
    leer = np.radians(3.0 * np.flatnonzero(np.bincount((grad / 3).astype(int) % 120, minlength=120) == 0) + 1.5)
    p = np.vstack((p, 20000.0 * np.column_stack((np.sin(leer), np.cos(leer)))))
    r = np.hypot(p[:, 0], p[:, 1])
    vor = p @ n / r
    ok = vor > 0.04
    p, r, vor = p[ok], r[ok], vor[ok]
    t = (p * (tief / (vor * r))[:, None] - mitte) @ u                # hier geht der Strahl durch die Ebene der Scheibe
    ordnung = np.argsort(t)
    ordnung = ordnung[np.abs(t[ordnung]) < SUCHE_MM]
    t, hinter, ort = t[ordnung], (p @ n - tief)[ordnung], ((p - mitte) @ u)[ordnung]
    davor = hinter < -EBENE_MM
    fest = davor | ((np.abs(hinter) <= EBENE_MM) & ~spiegelt(r[ordnung], np.arccos(np.clip(vor[ordnung], -1, 1))))
    # Mindestens drei feste Strahlen nebeneinander sind ein Rahmen oder eine Wand. Ein Bein vor der Scheibe verdeckt sie nur
    kante = np.flatnonzero(np.diff(np.concatenate(([0], fest.astype(np.int8), [0]))))
    wand = [(i, j) for i, j in zip(kante[::2], kante[1::2]) if j - i >= 3
            and not (davor[i:j].all() and i > 0 and j < len(t) and t[j - 1] - t[i] < SCHATTEN_MM)]
    grenzen = [(0, 0)] + wand + [(len(t), len(t))]
    beste = None
    for (_, i), (j, _) in zip(grenzen, grenzen[1:]):                 # Öffnungen zwischen den Wänden, die nächste gilt
        if j - i >= 2 and t[j - 1] - t[i] > 80:
            weg = max(0.0, t[i], -t[j - 1])
            if beste is None or weg < beste[0]:
                beste = weg, i, j
    if beste is None or beste[0] > 300:
        return -250.0, 250.0
    _, i, j = beste
    # Trifft der Strahl den Rahmen erst hinter der Scheibe, reicht sie bis dorthin
    links = min(t[i], max(ort[i - 1], t[i] - 300)) - FANG_MM if i else max(t[i] - FANG_MM, -HALB_MAX_MM)
    rechts = max(t[j - 1], min(ort[j], t[j - 1] + 300)) + FANG_MM if j < len(t) else min(t[j - 1] + FANG_MM, HALB_MAX_MM)
    links, rechts = float(links), float(rechts)
    fehlt = max(0.0, 2 * HALB_MIN_MM - rechts + links) / 2
    return links - fehlt, rechts + fehlt


def schnitt(ab, p, linien):
    """Strahlen von ab (ein Punkt oder je Zeile einer) zu den Punkten p: Anteil bis zur ersten Scheibe, 1.0 ohne Scheibe dazwischen."""
    aus = np.ones(len(p))
    ab = np.asarray(ab, float)
    d = p - ab
    for x1, y1, x2, y2 in linien:
        ex, ey = x2 - x1, y2 - y1
        fx, fy = x1 - ab[..., 0], y1 - ab[..., 1]
        nenner = d[:, 0] * ey - d[:, 1] * ex
        with np.errstate(divide="ignore", invalid="ignore"):
            t, u = (fx * ey - fy * ex) / nenner, (fx * d[:, 1] - fy * d[:, 0]) / nenner
        ok = (np.abs(nenner) > 1e-6) & (t > 0) & (t < aus) & (u >= 0) & (u <= 1)
        aus[ok] = t[ok]
    return aus


def durch(p, bahn, linien, weit=8000):
    """Maske: Diese Punkte waren von irgendwo auf dem gefahrenen Weg aus durch eine Scheibe zu sehen."""
    aus = np.zeros(len(p), bool)
    if not len(p) or not len(linien) or not len(bahn):
        return aus
    b = nav.ausduennen(np.asarray(bahn, float).reshape(-1, 2), 300)
    l = np.asarray(linien, float)
    mitten = (l[:, :2] + l[:, 2:]) / 2
    b = b[(np.hypot(b[:, None, 0] - mitten[None, :, 0], b[:, None, 1] - mitten[None, :, 1]) < weit).any(axis=1)]
    for ort in b:
        i = np.flatnonzero(~aus & (np.hypot(p[:, 0] - ort[0], p[:, 1] - ort[1]) < weit))
        aus[i[schnitt(ort, p[i], linien) < 1]] = True
    return aus


def abstand_mm(p, linien):
    """Abstand jedes Punkts zur nächsten Scheibe."""
    aus = np.full(len(p), np.inf)
    for x1, y1, x2, y2 in linien:
        dx, dy = x2 - x1, y2 - y1
        t = np.clip(((p[:, 0] - x1) * dx + (p[:, 1] - y1) * dy) / max(1.0, dx * dx + dy * dy), 0, 1)
        aus = np.minimum(aus, np.hypot(p[:, 0] - x1 - t * dx, p[:, 1] - y1 - t * dy))
    return aus


def punkte(linien, alle_mm=45.0):
    """Punkte entlang der Scheiben, damit sie wie eine Wand gelten."""
    aus = [np.zeros((0, 2))]
    for x1, y1, x2, y2 in linien:
        t = np.linspace(0, 1, max(2, int(math.hypot(x2 - x1, y2 - y1) / alle_mm) + 1))[:, None]
        aus.append(np.array([[x1, y1]]) + t * np.array([[x2 - x1, y2 - y1]]))
    return np.vstack(aus)


def der_karte(standorte):
    """Scheiben einer Gesamtkarte: [(x1, y1, x2, y2)] in mm. Sie stehen beim Ausgangsort, so kommen sie in jede Datei."""
    return [tuple(float(q) for q in l) for l in (standorte[0].get("glas") or [])] if standorte else []


class Scheiben:
    """Alle gemerkten Scheiben: {"nr", "a": (x, y), "b": (x, y), "von": "Hand" oder "selbst"}, in mm in der Fahrspur."""

    def __init__(self, st, m):
        self.st, self.m = st, m
        self.liste, self.version, self.nummer = [], 0, 0
        self.orte = []                               # hier hielt es an, obwohl der LiDAR vorher hindurchsah: [(a, b)]
        self.frage, self.frage_bis = None, 0.0       # die letzte davon, dazu fragt die App nach

    # ---------- Koordinaten ----------

    def linien(self):
        """([(x1, y1, x2, y2)] in der Fahrspur, Version)."""
        with self.st.lock:
            return [(*s["a"], *s["b"]) for s in self.liste], self.version

    def neuer_ursprung(self):
        """Die Fahrspur beginnt gleich hier beim Fahrzeug neu."""
        lage = tuple(getattr(self.st, "spur_pose", (0.0, 0.0, 0.0)))
        for s in self.liste:
            s["a"], s["b"] = (tuple(q) for q in nav.zur_spur(lage, [s["a"], s["b"]]).tolist())
        self.orte, self.frage, self.version = [], None, self.version + 1

    def in_gesamtkarte(self):
        """[(Scheibe, a, b)] in der Gesamtkarte."""
        u = self.st.automation.karte_ursprung
        return [(s, *nav.in_karte(u, [s["a"], s["b"]]).tolist()) for s in self.liste]

    def im_fahrzeug(self):
        """[(x1, y1, x2, y2)] vom Fahrzeug aus gesehen."""
        return [tuple(q for e in nav.zur_spur(tuple(self.st.spur_pose), [s["a"], s["b"]]).tolist() for q in e) for s in self.liste]

    def stand(self):
        """Für die App: Scheiben und Fahrzeug in der Gesamtkarte."""
        st, fahrer = self.st, self._fahrer()
        aus = {"version": self.version, "scheiben": [], "wartet": bool(fahrer and fahrer["phase"] == "glas"),
               "frage": self.frage is not None and self.m["time"].monotonic() < self.frage_bis}
        if self.liste:
            lage = nav.plus(st.automation.karte_ursprung, st.spur_pose)
            aus["scheiben"] = [[s["nr"], *(round(q) for q in a + b), s["von"]] for s, a, b in self.in_gesamtkarte()]
            aus["lage"] = [round(lage[0]), round(lage[1]), round(math.degrees(lage[2]), 1)]
        return aus

    def eintragen(self):
        """In die Gesamtkarte, damit sie in allen Dateien und im Bericht stehen. Was dahinter liegt, kommt weg."""
        with self.st.lock:
            neu = [[round(q) for q in a + b] for _, a, b in self.in_gesamtkarte()]
            g, selbst = self.st.gesamtkarte, self.st.ek is not None
        with g.lock:
            if not g.standorte or neu == (g.standorte[0].get("glas") or []):
                return
            g.standorte[0]["glas"] = neu
            if neu and not selbst and g.punkte:      # während der Erkundung räumt sie selbst auf
                p = np.array([k[:2] for k in g.punkte], float)
                orte = np.array([(o["x"], o["y"]) for o in g.standorte])[[min(k[2], len(g.standorte) - 1) for k in g.punkte]]
                weg = (1 - schnitt(orte, p, neu)) * np.hypot(*(p - orte).T) > 45
                g.punkte = [k for k, w in zip(g.punkte, weg) if not w]
            g.version += 1
        g._ablegen()

    # ---------- Scheiben setzen ----------

    def _dazu(self, a, b, von, client=""):
        with self.st.lock:
            if len(self.liste) >= HOECHSTENS:
                raise ValueError(f"Höchstens {HOECHSTENS} Scheiben, zuerst eine löschen")
            self.nummer += 1
            self.liste.append({"nr": self.nummer, "a": tuple(a), "b": tuple(b), "von": von})
            self.version += 1
            self.frage = None
            breit = f"{math.dist(a, b) / 1000:.1f}".replace(".", ",")
            self.st.protokoll.schreiben(f"Glasscheibe {'selbst erkannt' if von == 'selbst' else 'gemerkt'}, {breit} m breit", self.st, client)
        return self.nummer

    def hier(self, lage=None, abstand=0.0):
        """Scheibe vor dem Fahrzeug, in der Fahrspur."""
        lage = tuple(lage or self.st.spur_pose)
        weg = nav.zur_spur(lage, self.st.spur[-600:]) if len(self.st.spur) > 1 else ()
        a, b = scheibe_finden(self.st.lidar.scan_punkte(), ek.masse(self.m)[0], abstand, weg)
        return tuple(tuple(q) for q in nav.in_karte(lage, [a, b]).tolist())

    def gesehen(self, lage, w, d, p):
        """Der LiDAR erkennt in Richtung w (rad, vom Fahrzeug aus) im Abstand d eine Scheibe, siehe echo()."""
        weg = nav.zur_spur(lage, self.st.spur[-600:]) if len(self.st.spur) > 1 else ()
        with self.st.lock:
            if len(self.liste) < HOECHSTENS:
                self._dazu(*(tuple(q) for q in nav.in_karte(lage, aus_ebene(p, w, d, weg)).tolist()), "selbst")

    def pruefen(self, lage, p):
        """Schaut der LiDAR aus der Nähe senkrecht auf eine selbst erkannte Scheibe und sieht trotzdem immer hindurch, steht dort doch
        kein Glas: Es stand nur gerade jemand da, oder die Tür ist jetzt offen."""
        for s in [s for s in self.liste if s["von"] == "selbst"]:
            (ax, ay), (bx, by) = s["a"], s["b"]
            l = math.dist(s["a"], s["b"])
            t = ((lage[0] - ax) * (bx - ax) + (lage[1] - ay) * (by - ay)) / l
            zu = (ax + (bx - ax) * t / l - lage[0], ay + (by - ay) * t / l - lage[1])        # zum nächsten Punkt der Scheibe
            d = math.hypot(*zu)
            if not 200 < t < l - 200 or not 150 < d < 350:
                continue
            w = math.atan2(*zu) - lage[2]
            tief, quer = p @ (math.sin(w), math.cos(w)), p @ (math.cos(w), -math.sin(w))
            kern = tief[(tief > 60) & (np.abs(np.degrees(np.arctan2(quer, tief))) < 6)]
            if len(kern) >= 5:
                s["leer"] = s.get("leer", 0) + 1 if (kern > d + 150).mean() > 0.9 else 0
                if s["leer"] >= 15:
                    with self.st.lock:
                        self.liste, self.version = [k for k in self.liste if k is not s], self.version + 1
                        self.orte = []
                        self.st.protokoll.schreiben("doch kein Glas, der LiDAR sieht aus der Nähe hindurch", self.st)

    def anstehen(self, lage, ort, frei):
        """Es hält bei ort vor etwas an, das der LiDAR von weitem nicht sah. frei: Er sah dort hindurch. Neben einer bekannten Scheibe
        gehört es zu ihr. Sonst gilt es beim zweiten Mal in der gleichen Ebene als Glas (True), beim ersten Mal fragt die App."""
        voll = len(self.liste) >= HOECHSTENS - 1
        if not voll and self.liste and abstand_mm(ort, [_laenger(s["a"], s["b"], 1000) for s in self.liste])[0] < 100:
            self._dazu(*self.hier(lage), "selbst")
            return True
        if not frei:
            return False
        for alt in self.orte:
            if not voll and abstand_mm(ort, [_laenger(*alt, 1000)])[0] < 150:
                neu = self.hier(lage)
                self._dazu(*neu, "selbst")
                if abstand_mm(np.array(alt), [neu[0] + neu[1]]).max() > 250:         # daneben, zum Beispiel der andere Türflügel
                    self._dazu(*alt, "selbst")
                self.orte.remove(alt)
                return True
        self.fragen(lage)
        self.orte.append(self.frage)
        return False

    def fragen(self, lage):
        """Die App fragt nach, ob hier vor dem Fahrzeug Glas ist."""
        self.frage, self.frage_bis = self.hier(lage), self.m["time"].monotonic() + FRAGE_S

    def selbst_weg(self):
        """Ein Weg fehlt: selbst erkannte Scheiben gelten nicht mehr, vielleicht stand dort nur jemand. True, wenn es welche gab."""
        bleibt = [s for s in self.liste if s["von"] != "selbst"]
        weg = len(bleibt) < len(self.liste)
        if weg:
            self.liste, self.version = bleibt, self.version + 1
            self.st.protokoll.schreiben("kein Weg, selbst erkannte Glasscheiben gelten nicht mehr", self.st)
        return weg

    def vergessen(self, grund):
        with self.st.lock:
            if self.liste:
                self.liste, self.version = [], self.version + 1
                self.st.protokoll.schreiben("Glasscheiben vergessen, " + grund, self.st)
            self.orte, self.frage = [], None

    # ---------- App ----------

    def _fahrer(self):
        """Wer gerade selbst fährt und dafür anhalten kann: Erkundung oder Rückkehr."""
        return self.st.ek or getattr(getattr(self.st, "heimweg", None), "fahrer", None) or None

    def aktion(self, daten, client):
        """Knopf «Glas» und die Karte in der App. Gibt die Nummer der neuen Scheibe zurück, sonst None."""
        st, was = self.st, daten.get("aktion")
        if np is None:
            raise ValueError("Paket python3-numpy fehlt auf dem Fahrzeug")
        if was in ("halt", "weiter", "nein"):
            with st.lock:
                fahrer = self._fahrer()
                if was == "nein":
                    self.orte, self.frage = [k for k in self.orte if k is not self.frage], None
                elif was == "halt" and fahrer:       # gleich sagt der Bediener, wo die Scheibe ist
                    fahrer.glas_halt(self.m["time"].monotonic())
                elif fahrer and fahrer["phase"] == "glas":
                    fahrer.glas_neu = True
            return None
        if was == "loeschen":
            with st.lock:
                nr = daten.get("nr")
                bleibt = [s for s in self.liste if nr is not None and s["nr"] != nr]
                if len(bleibt) == len(self.liste):
                    raise ValueError("Diese Scheibe gibt es nicht mehr")
                self.liste, self.version = bleibt, self.version + 1
                st.meldung = "Glasscheibe gelöscht." if nr is not None else "Alle Glasscheiben gelöscht."
                st.protokoll.schreiben(st.meldung[:-1], st, client)
            self.eintragen()
            return None
        if was == "ja":                              # Antwort auf die Frage, ob hier Glas ist
            with st.lock:
                if not self.frage:
                    raise ValueError("Das Fahrzeug steht nicht mehr dort. Bitte in der Karte einzeichnen")
                linie = self.frage
        elif was == "vorne":
            abstand = float(daten.get("abstand") or 0)
            if not 0 <= abstand <= ABSTAND_MAX_MM:
                raise ValueError("Abstand: höchstens 4 m")
            if not st.lidar.daten_frisch:
                raise ValueError("Der LiDAR liefert keine Daten")
            linie = self.hier(None, abstand)
        elif was == "linie":
            try:
                ab = [[float(q) for q in daten[k][:2]] for k in ("a", "b")]
            except (KeyError, TypeError, ValueError):
                raise ValueError("Zwei Punkte antippen") from None
            if not 100 <= math.dist(*ab) <= 12000 or max(abs(q) for k in ab for q in k) > 60000:
                raise ValueError("Die Scheibe muss zwischen 10 cm und 12 m breit sein")
            with st.lock:
                gesamt = daten.get("karte") == "gesamt"
                linie = (nav.zur_spur(st.automation.karte_ursprung, ab) if gesamt else nav.in_karte(tuple(st.spur_pose), ab)).tolist()
        else:
            raise ValueError("Unbekannte Aktion")
        nr = self._dazu(*linie, "Hand", client)
        self.eintragen()
        return nr


def _laenger(a, b, mm):
    """Linie a, b auf beiden Seiten um mm verlängert: (x1, y1, x2, y2)."""
    l = math.dist(a, b) or 1.0
    ux, uy = (b[0] - a[0]) / l * mm, (b[1] - a[1]) / l * mm
    return a[0] - ux, a[1] - uy, b[0] + ux, b[1] + uy
