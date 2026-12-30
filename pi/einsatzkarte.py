# -*- coding: utf-8 -*-
"""Karten im Einsatzbericht (30.12.2026, IDPA Gruppe 1, mit KI-Unterstützung).

Bisher stand im Einsatzbericht nur ein kleines Bild der letzten Gesamtkarte, ohne ein einziges Mass. Jetzt kommt jede Karte, die
während des Einsatzes entstand, als Grundriss im Massstab in den Bericht: mit Massen von Wand zu Wand, Wandlängen und einer Tabelle.
In der App lässt sich in jeder dieser Karten messen, und gespeicherte Masse stehen danach auch im Bericht.

karten(ordner)      alle Karten eines Einsatzes, aus den gespeicherten CSV-Dateien, auch aus älteren
blatt(...)          Grundriss als PDF, darin misst die App
html_bloecke(...), latex_bloecke(...)  Zeichnungen und Tabellen für den Bericht im Browser und für LaTeX
"""
import copy
import html
import json
import math
import re
import threading
from datetime import datetime
from pathlib import Path

import glas
import raumplan

KARTEN_MAX = 12              # so viele Karten kommen höchstens in den Bericht
BLATT_MM = (158.0, 196.0)    # Platz für die Zeichnung im Bericht, die Breite ist der Satzspiegel
MASSE_MAX = 40               # von Hand gemessene Strecken je Einsatz
RAND_MM, LUFT_MM = 14.0, 5.0 # Platz für die Masslinien und auf den anderen Seiten
SCHMAL_MM = 80.0             # bis zu dieser Breite hat die Tabelle neben der Zeichnung Platz
STUFEN = (5, 10, 20, 25, 50, 75, 100, 150, 200, 300, 500, 1000)

_plaene, _schloss = {}, threading.Lock()      # Grundriss je Datei, damit er nicht bei jedem Öffnen neu gerechnet wird


# ---------- Karten lesen ----------

def _punkte_lesen(csv_datei):
    """(Punkte [(x, y, Standort)] in mm, Standorte) aus der CSV einer Gesamtkarte. Glasscheiben stehen beim ersten Standort."""
    punkte, standorte, scheiben = [], [], []
    with open(csv_datei, encoding="utf-8-sig") as f:
        for zeile in f:
            if zeile[:1].isdigit() or zeile[:1] == "-":
                x, y, n = zeile.strip().split(";")[:3]
                punkte.append((float(x) * 1000, float(y) * 1000, int(n) - 1))
            else:
                ort = re.match(r"# Standort \d+;(-?[\d.]+);(-?[\d.]+)", zeile)
                if ort:
                    standorte.append({"x": float(ort[1]) * 1000, "y": float(ort[2]) * 1000, "winkel": 0.0})
                if zeile.startswith("# Glas "):
                    scheiben.append([float(w) * 1000 for w in zeile.strip().split(";")[1:5]])
    if standorte and scheiben:
        standorte[0]["glas"] = scheiben
    return punkte, standorte


def _standorte_dxf(datei):
    """Standorte aus der CAD-Datei der gleichen Karte: In älteren CSV stehen sie nicht."""
    try:
        z = datei.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    orte, i = [], 0
    while i + 1 < len(z):
        if z[i].strip() == "0" and z[i + 1].strip() == "CIRCLE":
            w, i = {}, i + 2
            while i + 1 < len(z) and z[i].strip() != "0":
                w[z[i].strip()] = z[i + 1].strip()
                i += 2
            if w.get("8") == "STANDORTE":
                orte.append({"x": float(w["10"]) * 1000, "y": float(w["20"]) * 1000, "winkel": 0.0})
        else:
            i += 2
    return orte


def _zeit(name, datei):
    teil = re.search(r"(\d{8}_\d{6})", name)
    try:
        return datetime.strptime(teil[1], "%Y%m%d_%H%M%S") if teil else datetime.fromtimestamp(datei.stat().st_mtime)
    except (ValueError, OSError):
        return None


def karten(ordner, hoechstens=KARTEN_MAX):
    """Karten in diesem Ordner, älteste zuerst: [{"id", "titel", "zeit", "datei", "bild"}]. Gelesen wird die Karte erst mit laden()."""
    ordner = Path(ordner)
    aus = [{"id": d.stem, "titel": "Raum selbst erfasst", "zeit": _zeit(d.stem, d), "datei": d,
            "bild": d.stem + ".png" if d.with_suffix(".png").is_file() else None} for d in sorted(ordner.glob("raumkarte_*.csv"))]
    gesamt = ordner / "lidar_gesamtkarte.csv"
    if gesamt.is_file():
        # Nach «Raum selbst erfassen» ist die Gesamtkarte die gleiche wie die letzte Raumkarte, dann nur einmal
        anzahl = _zeilen(gesamt)
        gleich = next((k for k in reversed(aus) if abs(_zeilen(k["datei"]) - anzahl) <= 1), None)
        if gleich:
            gleich["gesamt"] = True
        else:
            aus.append({"id": "lidar_gesamtkarte", "titel": "Gesamtkarte", "zeit": _zeit("", gesamt), "datei": gesamt, "bild": None})
    return aus[-hoechstens:] if hoechstens else aus


def _zeilen(datei):
    """Anzahl Messpunkte."""
    try:
        with open(datei, encoding="utf-8-sig") as f:
            return sum(1 for z in f if z[:1].isdigit() or z[:1] == "-")
    except OSError:
        return -9


def finden(ordner, kennung, hoechstens=KARTEN_MAX):
    for k in karten(ordner, hoechstens):
        if k["id"] == kennung:
            return k
    raise ValueError("Diese Karte gibt es nicht")


def laden(k):
    """Grundriss zu einem Eintrag aus karten(), None wenn zu wenig Punkte da sind."""
    datei = k["datei"]
    stand = (str(datei), datei.stat().st_mtime_ns)
    with _schloss:
        if stand in _plaene:
            return _plaene[stand]
    punkte, standorte = _punkte_lesen(datei)
    if k.get("gesamt") or k["id"] == "lidar_gesamtkarte":        # dort steht auch, wie gut die Standorte zusammenpassen
        try:
            standorte = json.loads((datei.parent / "lidar_gesamtkarte.json").read_text(encoding="utf-8"))["standorte"]
        except (OSError, ValueError, KeyError):
            pass
    if k["id"] != "lidar_gesamtkarte":               # aus der ganzen Fahrt zusammengesetzt
        standorte = [dict(o, dicht=True) for o in standorte or _standorte_dxf(datei.with_suffix(".dxf")) or [{"x": 0.0, "y": 0.0, "winkel": 0.0}]]
    plan = raumplan.Plan(punkte, standorte) if len(punkte) >= 5 else None
    with _schloss:
        while len(_plaene) > 30:
            _plaene.pop(next(iter(_plaene)))
        _plaene[stand] = plan
    return plan


def zeit_text(k):
    return k["zeit"].strftime("%d.%m.%Y, %H:%M") if k["zeit"] else ""


# ---------- Von Hand gemessene Strecken ----------

def masse_von(daten, kennung):
    """Gespeicherte Masse einer Karte: [{"nr", "karte", "x1", "y1", "x2", "y2", "mm", "zeit"}]."""
    return [m for m in daten.get("masse", []) if m.get("karte") == kennung]


def mass_neu(daten, kennung, werte):
    """Neues Mass in die Daten des Einsatzes eintragen. werte: zwei Punkte in der Karte, in mm."""
    liste = daten.setdefault("masse", [])
    if len(liste) >= MASSE_MAX:
        raise ValueError(f"Höchstens {MASSE_MAX} Masse je Einsatz")
    p = [float(werte[n]) for n in ("x1", "y1", "x2", "y2")]
    if not all(math.isfinite(w) and abs(w) < 200000 for w in p):
        raise ValueError("Ungültige Punkte")
    mm = math.dist(p[:2], p[2:])
    if mm < 10:
        raise ValueError("Die beiden Punkte liegen aufeinander")
    liste.append(dict(zip(("x1", "y1", "x2", "y2"), (round(w, 1) for w in p)), karte=kennung, mm=round(mm, 1),
                      nr=max((m.get("nr", 0) for m in liste), default=0) + 1, zeit=datetime.now().isoformat(timespec="seconds")))
    return liste[-1]["nr"]


def mass_loeschen(daten, nummer):
    vorher = len(daten.get("masse", []))
    daten["masse"] = [m for m in daten.get("masse", []) if m.get("nr") != int(nummer)]
    if len(daten["masse"]) == vorher:
        raise ValueError("Dieses Mass gibt es nicht mehr")


# ---------- Zeichnen ----------

def blatt(k, masse=(), name=""):
    """Grundriss auf A4 als PDF. Die App liest daraus Wände, Punkte und Massstab und misst darin."""
    plan = laden(k)
    if plan is None:
        raise ValueError("Diese Karte hat zu wenig Messpunkte")
    return raumplan.plan_pdf((), (), zeit_text(k), name or k["titel"], masse, copy.copy(plan))


def zeichnung(plan, masse, klasse):
    """Zeichnung für den Bericht, nur so gross wie nötig. (Zeichnung, Massstab)."""
    plan, (breite, hoehe) = copy.copy(plan), BLATT_MM             # der Grundriss ist gemerkt, die Zeichnung nicht
    m, quer = plan.massstab(breite - RAND_MM - LUFT_MM, hoehe - RAND_MM - LUFT_MM, STUFEN)
    b, h = (plan.x1 - plan.x0) / m, (plan.y1 - plan.y0) / m
    b, h = min(breite - RAND_MM - LUFT_MM, max(40.0, h if quer else b)), min(hoehe - RAND_MM - LUFT_MM, b if quer else h)
    breite, hoehe = b + RAND_MM + LUFT_MM, h + RAND_MM + LUFT_MM + 6.0
    z = klasse(round(breite, 1), round(hoehe, 1))
    # Links steht immer eine Masslinie, die andere unten, bei einem gedrehten Plan oben. Zuunterst der Massstab
    plan.lage((RAND_MM, 6.0 + (LUFT_MM if quer else RAND_MM), b, h), m, quer)
    plan.zeichnen(z, masse)
    lang = plan.massbalken(z, 1.0, 1.0, 2.6)
    z.text(1.0 + lang + 2.5, 1.0, f"Massstab 1:{m}", 2.6)
    return z, m


def zeilen(plan, masse):
    """Tabelle zu einer Karte: [(Bezeichnung, Wert)]."""
    g, meter = plan.g, lambda mm: raumplan.meter(mm) + " m"
    aus = [(f"M{m['nr']}, von Hand gemessen", meter(m["mm"])) for m in masse]
    if not g:
        return aus
    if g["laenge_mm"]:
        aus += [("Raum, Länge", meter(g["laenge_mm"])), ("Raum, Breite", meter(g["breite_mm"]))]
    else:
        a, b = sorted(g["ausdehnung"], reverse=True)
        aus += [("Länge, so weit gemessen", meter(a)), ("Breite, so weit gemessen", meter(b))]
    aus.append(("Einsehbare Bodenfläche", f"{g['flaeche_m2']:.1f}".replace(".", ",") + " m²"))
    raum = [k for k in (g["mass_x_mm"], g["mass_y_mm"]) if k and g["ecken"]] or g["ausdehnung"]
    innen = sorted((m for m in g["masse"] if all(abs(m["mm"] - k) > 30 for k in raum)), key=lambda m: (m["standort"], -m["mm"]))
    name = lambda n: "beim Start" if n == 0 else f"bei Standort {n + 1}"
    aus += [(f"Von Wand zu Wand {name(m['standort'])}", meter(m["mm"])) for m in innen]
    aus += [(f"Glasscheibe{f' {n}' if n > 1 else ''}, ungefähre Breite", raumplan.meter(math.dist(l[:2], l[2:]), 1) + " m") for n, l in enumerate(glas.der_karte(plan.standorte), 1)]
    genau = [o for o in plan.standorte[1:] if isinstance(o.get("ueberlappung"), (int, float)) and isinstance(o.get("rest_mm"), (int, float))]
    if genau:
        u, r = [o["ueberlappung"] for o in genau], [o["rest_mm"] / 10 for o in genau]
        spanne = lambda w, f: f(min(w)) + (f" bis {f(max(w))}" if f(min(w)) != f(max(w)) else "")
        aus.append(("Überlappung der Standorte", spanne(u, lambda w: f"{w:.0f}") + " %"))
        aus.append(("Restfehler beim Zusammensetzen", spanne(r, lambda w: f"{w:.1f}".replace(".", ",")) + " cm"))
    return aus


def bericht_teile(ordner, daten, klasse):
    """Alle Karten für den Bericht. klasse: raumplan.Svg für den Browser, raumplan.Pdf für LaTeX.
    [{"titel", "zeit", "text", "zeichnung", "breite", "zeilen"}], eine unlesbare Karte hält den Bericht nicht auf."""
    aus = []
    for k in karten(ordner):
        eigene = masse_von(daten, k["id"])
        try:
            plan = laden(k)
            if plan is None:
                continue
            z, m = zeichnung(plan, eigene, klasse)
            n = len(plan.standorte)
            text = (f"{k['titel']}, {zeit_text(k)}. Massstab 1:{m}, beim Drucken 100 % wählen. Blau: Masse von Wand zu Wand, grau: Länge der Wände"
                    + (", grün: von Hand gemessen" if eigene else "") + (", hellblau: Glas" if glas.der_karte(plan.standorte) else "")
                    + f", rot: Start{' und Standorte' if n > 1 else ''}. "
                    f"{n} {'Standort' if n == 1 else 'Standorte'}, {len(plan.punkte)} Messpunkte.")
            aus.append({"titel": k["titel"], "zeit": zeit_text(k), "text": text, "zeichnung": z.ausgeben(k["titel"]), "breite": z.breite,
                        "zeilen": zeilen(plan, eigene)})
        except Exception as e:
            print("Karte nicht im Bericht:", k["id"], e)
    return aus


def html_bloecke(ordner, daten, abbildung, tabelle):
    """Karten für den Bericht im Browser: [Block]. abbildung: Nummer der ersten. tabelle(Titel, Kopf, Zeilen) gibt es in fahrzeug.py.
    Schmale Pläne (Gänge) stehen links neben ihrer Tabelle, breite darüber."""
    aus, e = [], html.escape
    for nr, p in enumerate(bericht_teile(ordner, daten, raumplan.Svg), abbildung):
        text = f"<figcaption><b>Abbildung {nr}:</b> {e(p['text'])}</figcaption>"
        masse = tabelle(f"Masse zu Abbildung {nr}", (("Mass", False), ("Wert", True)), p["zeilen"])
        if p["breite"] <= SCHMAL_MM:
            aus.append(f'<div class="planpaar"><figure class="plan">{p["zeichnung"]}</figure>{masse}{text}</div>')
        else:
            aus += [f'<figure class="plan">{p["zeichnung"]}{text}</figure>', masse]
    return aus


def latex_bloecke(ordner, daten, dateien, tabelle, tex):
    """Karten für den LaTeX-Export, in Originalgrösse, damit der Massstab stimmt. Legt die Zeichnungen in dateien ab."""
    aus = []
    for nr, p in enumerate(bericht_teile(ordner, daten, raumplan.Pdf), 1):
        name = f"karte{nr:02d}.pdf"
        dateien[name] = p["zeichnung"]
        aus.append(r"\begin{figure}[H]\centering")
        if p["breite"] <= SCHMAL_MM:
            rest = 158 - p["breite"] - 4
            aus += [rf"\begin{{minipage}}[c]{{{p['breite']:.0f}mm}}\includegraphics{{{name}}}\end{{minipage}}\hfill",
                    rf"\begin{{minipage}}[c]{{{rest:.0f}mm}}\small", rf"\begin{{tabular}}{{@{{}}L{{{rest * 0.68 - 3:.0f}mm}}R{{{rest * 0.32 - 3:.0f}mm}}@{{}}}}",
                    r"\toprule", r"\textbf{Mass} & \textbf{Wert} \\", r"\midrule"]
            aus += [f"{tex(a)} & {tex(b)} " + r"\\" for a, b in p["zeilen"]]
            aus += [r"\bottomrule", r"\end{tabular}", r"\end{minipage}"]
        else:
            aus.append(rf"\includegraphics{{{name}}}")
        aus += [rf"\caption{{{tex(p['text'])}}}", r"\end{figure}"]
        if p["breite"] > SCHMAL_MM:
            aus += tabelle(f"Masse, {p['titel']}, {p['zeit']}", r"L{9.5cm}R{5.4cm}", ("Mass", "Wert"), p["zeilen"])
    return aus


def fuer_app(ordner, daten):
    """Liste der Karten für die App: Name, Masse als Text und die gespeicherten Strecken."""
    aus = []
    for k in karten(ordner):
        try:
            plan = laden(k)
        except Exception:                            # beschädigte Datei
            plan = None
        aus.append({"id": k["id"], "titel": k["titel"], "zeit": zeit_text(k), "bild": k["bild"],
                    "text": plan.masse_text() if plan else "Zu wenig Messpunkte",
                    "messbar": plan is not None,
                    "masse": [{"nr": m["nr"], "mm": m["mm"]} for m in masse_von(daten, k["id"])]})
    return aus[::-1]                                 # neueste zuoberst



def alle_blaetter(ordner, daten):
    """Alle Karten als A4-Blätter für das ZIP: [(Dateiname, Inhalt)]."""
    aus = []
    for k in karten(ordner):
        try:
            aus.append((f"grundriss_{k['id'].replace('raumkarte_', '')}.pdf", blatt(k, masse_von(daten, k["id"]))))
        except Exception as e:                       # eine beschädigte Karte darf den Download nicht verhindern
            print("Karte nicht im ZIP:", k["id"], e)
    return aus
