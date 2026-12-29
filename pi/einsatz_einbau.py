#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Karten mit Massen im Einsatzbericht (30.12.2026, IDPA Gruppe 1, mit KI-Unterstützung).

Schliesst einsatzkarte.py an fahrzeug.py an: Jede Karte eines Einsatzes steht als Grundriss im Massstab im Einsatzbericht, mit Tabelle
der Masse, im Browser und im LaTeX-Export. Die App misst darin und speichert Masse in den Einsatz. Leere Kapitel fallen weg, und die
Ereignisse im Bericht sind erklärt. Braucht export_einbau.py («Alles exportieren»).

Aufruf:  python3 einsatz_einbau.py fahrzeug.py
Ende: 0 geändert, 1 passt nicht (nichts geändert), 2 schon drin.
"""
import sys
from pathlib import Path

STELLEN = (
    ("Import", "import raumplan\n", "import einsatzkarte\nimport raumplan\n"),
    ("CSV mit Standorten", '''    z = [f"# {KARTE_TEXT}, Massstab 1:1", f"# Standorte: {len(standorte)}", "X_m;Y_m;Standort"]
''', '''    z = [f"# {KARTE_TEXT}, Massstab 1:1", f"# Standorte: {len(standorte)}", *(f"# Standort {n};{o['x'] / 1000:.3f};{o['y'] / 1000:.3f}"
         for n, o in enumerate(standorte, 1)), "X_m;Y_m;Standort"]
'''),
    ("CSV mit Standorten, Raum", '''        z.insert(2, f"# Raum: {masse}")
''', '''        z.insert(-1, f"# Raum: {masse}")
'''),
    ("Mass speichern", '''    @staticmethod
    def _uebersicht(ordner, daten):
''', '''    def _daten_aendern(self, einsatz_id, tun):
        """tun(daten) ändert die Angaben eines Einsatzes, auch wenn er schon beendet ist."""
        ordner = self._ordner_von(einsatz_id)
        with self.lock:
            laeuft = self.aktiv and self.aktiv["id"] == einsatz_id
            daten = self.aktiv if laeuft else self._lesen(ordner)
            if daten is None:
                raise ValueError("Der Einsatz lässt sich nicht lesen")
            wert = tun(daten)
            self._schreiben(ordner, daten)
            return wert

    def mass_neu(self, einsatz_id, karte, werte):
        """In der App gemessene Strecke, sie steht danach im Einsatzbericht."""
        einsatzkarte.finden(self._ordner_von(einsatz_id), karte)
        return self._daten_aendern(einsatz_id, lambda daten: einsatzkarte.mass_neu(daten, karte, werte))

    def mass_loeschen(self, einsatz_id, nummer):
        self._daten_aendern(einsatz_id, lambda daten: einsatzkarte.mass_loeschen(daten, nummer))

    @staticmethod
    def _uebersicht(ordner, daten):
'''),
    ("Karten zählen", '''                "karten": sum(d.name.startswith("lidar_karte_") and d.suffix == ".svg" for d in dateien),
''', '''                "karten": sum(d.name.startswith("lidar_karte_") and d.suffix == ".svg" for d in dateien) + len(einsatzkarte.karten(ordner)),
'''),
    ("Karten für die App", '''        eintrag["messungen"] = daten.get("messungen", [])
''', '''        eintrag["messungen"] = daten.get("messungen", [])
        eintrag["kartenliste"] = einsatzkarte.fuer_app(ordner, daten)
'''),
    ("Bericht: Aussehen", '''figcaption { text-align:center; font-size:9.5pt;''', '''figure.plan { margin:4px 0 10px; }
figure.plan svg { display:block; margin:0 auto; }
.planpaar { display:grid; grid-template-columns:auto minmax(0, 1fr); gap:0 4mm; align-items:center; break-inside:avoid; margin:4px 0 12px; }
.planpaar .tabelle { margin:0; }
.planpaar td:first-child { width:68%; }
.planpaar .zahl { white-space:normal; }
.planpaar figcaption { grid-column:1 / -1; }
figcaption { text-align:center; font-size:9.5pt;'''),
    ("Bericht: Karten zuerst", '''    t.append('</table><hr class="linie">')

    t.append(kapitel(f"Markierungen ({len(b['markierungen'])})"))
''', '''    t.append('</table><hr class="linie">')

    plaene = einsatzkarte.html_bloecke(ordner, daten, 1, tabelle)
    if plaene:
        t += [kapitel("Karten" if len(einsatzkarte.karten(ordner)) > 1 else "Gesamtkarte")] + plaene
        zaehler["abbildung"] = len(einsatzkarte.karten(ordner))
    if b["markierungen"] or not plaene:
        t.append(kapitel(f"Markierungen ({len(b['markierungen'])})"))
'''),
    ("Bericht: keine Markierungen", '''    else:
        t.append("<p>Keine Markierungen gesetzt.</p>")
''', '''    elif not plaene:
        t.append("<p>Keine Markierungen gesetzt.</p>")
'''),
    ("Bericht: ohne leere Kapitel", '''    if b["gesamt"]:
        t.append(kapitel("Gesamtkarte"))
        t.append(raster([(b["gesamt"], "Gesamtkarte", b["gesamt_text"])]))
    t.append(kapitel(f"LiDAR Karten ({len(b['karten'])})"))
    t.append(raster([(k, "LiDAR Karte", text) for k, text in b["karten"]]) if b["karten"] else "<p>Keine gemittelte Karte aufgenommen.</p>")
    t.append(kapitel(f"LiDAR Scans ({len(b['scans'])})"))
    t.append(raster([(k, "LiDAR Scan", "Einzelne Umdrehung, nicht gemittelt.") for k in b["scans"]]) if b["scans"] else "<p>Keine Einzelscans gespeichert.</p>")
''', '''    if b["gesamt"] and not plaene:
        t.append(kapitel("Gesamtkarte"))
        t.append(raster([(b["gesamt"], "Gesamtkarte", b["gesamt_text"])]))
    if b["karten"] or not plaene:
        t.append(kapitel(f"LiDAR Karten ({len(b['karten'])})"))
        t.append(raster([(k, "LiDAR Karte", text) for k, text in b["karten"]]) if b["karten"] else "<p>Keine gemittelte Karte aufgenommen.</p>")
    if b["scans"]:
        t.append(kapitel(f"LiDAR Scans ({len(b['scans'])})"))
        t.append(raster([(k, "LiDAR Scan", "Einzelne Umdrehung, nicht gemittelt.") for k in b["scans"]]))
'''),
    ("Bericht: Abstände", '''    t.append(kapitel("Abstände"))
    if b["abstaende"]:
''', '''    if b["abstaende"] or not plaene:                 # die Masse der Karten stehen schon bei den Karten
        t.append(kapitel("Abstände"))
    if b["abstaende"]:
'''),
    ("Bericht: keine Abstände", '''    else:
        t.append("<p>Keine Abstände erfasst.</p>")
''', '''    elif not plaene:
        t.append("<p>Keine Abstände erfasst.</p>")
'''),
    ("Bericht: Ereignisse", '''    t.append(tabelle("Ereignisse im Fahrprotokoll", (("Ereignis", False), ("Anzahl", True)), b["ereignisse"]) if b["ereignisse"] else "<p>Keine Einträge.</p>")
''', '''    t.append(tabelle("Ereignisse im Fahrprotokoll", (("Ereignis", False), ("Bedeutung", False), ("Anzahl", True)),
                     [(art, EREIGNIS_TEXT.get(art, ""), n) for art, n in b["ereignisse"]]) if b["ereignisse"] else "<p>Keine Einträge.</p>")
'''),
    ("LaTeX: Karten", '''    t.append(rf"\\section{{Markierungen ({len(b['markierungen'])})}}")
''', '''    plaene = einsatzkarte.latex_bloecke(ordner, daten, dateien, tabelle, tex)
    if plaene:
        t += [r"\\section{" + ("Karten" if len(einsatzkarte.karten(ordner)) > 1 else "Gesamtkarte") + "}"] + plaene
    # Überschrift und Tabelle bleiben zusammen: zu wenig Platz auf der Seite, dann beides auf die nächste
    platz = r"\\par\\penalty-100\\ifdim\\dimexpr\\pagegoal-\\pagetotal\\relax<0.22\\textheight\\vfil\\break\\fi"
    if b["markierungen"] or not plaene:
        t += [platz, rf"\\section{{Markierungen ({len(b['markierungen'])})}}"]
'''),
    ("LaTeX: keine Markierungen", '''    else:
        t.append("Keine Markierungen gesetzt.")
''', '''    elif not plaene:
        t.append("Keine Markierungen gesetzt.")
'''),
    ("LaTeX: ohne leere Kapitel", '''    if b["gesamt"]:
        t.append(r"\\section{Gesamtkarte}")
''', '''    if b["gesamt"] and not plaene:
        t.append(r"\\section{Gesamtkarte}")
'''),
    ("LaTeX: LiDAR Karten", '''    t.append(rf"\\section{{LiDAR Karten ({len(b['karten'])})}}")
    t += raster([(lidar_bild(k), text) for k, text in b["karten"]]) if b["karten"] else ["Keine gemittelte Karte aufgenommen."]
    t.append(rf"\\section{{LiDAR Scans ({len(b['scans'])})}}")
    t += raster([(lidar_bild(k), "Einzelne Umdrehung, nicht gemittelt.") for k in b["scans"]]) if b["scans"] else ["Keine Einzelscans gespeichert."]
''', '''    if b["karten"] or not plaene:
        t.append(rf"\\section{{LiDAR Karten ({len(b['karten'])})}}")
        t += raster([(lidar_bild(k), text) for k, text in b["karten"]]) if b["karten"] else ["Keine gemittelte Karte aufgenommen."]
    if b["scans"]:
        t.append(rf"\\section{{LiDAR Scans ({len(b['scans'])})}}")
        t += raster([(lidar_bild(k), "Einzelne Umdrehung, nicht gemittelt.") for k in b["scans"]])
'''),
    ("LaTeX: Abstände", '''    t.append(r"\\section{Abstände}")
    if b["abstaende"]:
''', '''    if b["abstaende"] or not plaene:
        t += [platz, r"\\section{Abstände}"]
    if b["abstaende"]:
'''),
    ("LaTeX: keine Abstände", '''    else:
        t.append("Keine Abstände erfasst.")
''', '''    elif not plaene:
        t.append("Keine Abstände erfasst.")
'''),
    ("LaTeX: Überschrift bei ihrer Tabelle", '''    t.append(r"\\section{Fahrprotokoll, Zusammenfassung}")
''', '''    t += [platz, r"\\section{Fahrprotokoll, Zusammenfassung}"]
'''),
    ("Seiten: Tabelle nie nur mit Kopf", '''          z.remove();
          teil = leer();
''', '''          z.remove();
          if (!teil.querySelector("tbody").children.length) {      // nicht einmal eine Zeile hat Platz: mit Überschrift auf die nächste Seite
            teil.remove();
            const titel = f.lastElementChild && f.lastElementChild.tagName === "H2" ? f.lastElementChild : null;
            if (titel) titel.remove();
            f = neueSeite(); if (titel) f.append(titel); f.append(teil);
            teil.querySelector("tbody").append(z);
            continue;
          }
          teil = leer();
'''),
    ("LaTeX: Ereignisse", '''        t += tabelle("Ereignisse im Fahrprotokoll", r"L{9cm}r", ("Ereignis", "Anzahl"), b["ereignisse"])
''', '''        t += tabelle("Ereignisse im Fahrprotokoll", r"L{3.6cm}L{9.6cm}r", ("Ereignis", "Bedeutung", "Anzahl"),
                     [(art, EREIGNIS_TEXT.get(art, ""), n) for art, n in b["ereignisse"]])
'''),
    ("Ereignisse", '''    ("Watchdog", "warnung", ("Watchdog", "Signal", "Verbindung")),
''', '''    ("Verbindung", "warnung", ("Watchdog", "Signal", "Verbindung")),
'''),
    ("Ereignisse selbständig", '''    ("Fahren", "", ("Vorwärts", "Rückwärts",''', '''    ("Selbständig", "", ("Erkundung", "Automation", "Rückkehr", "Startpunkt")),
    ("Fahren", "", ("Vorwärts", "Rückwärts",'''),
    ("Ereignisse erklärt", '''def ereignis_art(text):
''', '''# Für den Einsatzbericht: Wer nicht dabei war, soll die Zahlen verstehen
EREIGNIS_TEXT = {
    "Not-Stopp": "Not-Stopp gedrückt", "Fehler": "Fehler im Programm oder an einem Gerät",
    "Schutz gesperrt": "Kollisionsschutz hat vor einem Hindernis angehalten", "Verbindung": "Verbindung zur App unterbrochen oder wieder da",
    "Warnung": "Kollisionsschutz von Hand ausgeschaltet", "LiDAR": "Karte oder Scan gespeichert, LiDAR ausgerichtet",
    "Foto": "Foto gespeichert", "Video": "Aufnahme gestartet oder beendet", "Markierung": "Stelle markiert",
    "Selbständig": "Schritte beim selbständigen Fahren", "Fahren": "Fahrbefehle von Hand, Freigabe und Tempo",
    "System": "Einsatz, Einstellungen, Akku und Meldungen des Fahrzeugs",
}


def ereignis_art(text):
'''),
    ("Aktion der App", '''        elif aktion == "loeschen":
            einsaetze.in_papierkorb(daten.get("id"), daten.get("bestaetigung", ""))
''', '''        elif aktion in ("mass", "mass_loeschen"):
            if aktion == "mass":
                einsaetze.mass_neu(daten.get("id"), str(daten.get("karte", "")), daten)
            else:
                einsaetze.mass_loeschen(daten.get("id"), daten.get("nummer", 0))
            return
        elif aktion == "loeschen":
            einsaetze.in_papierkorb(daten.get("id"), daten.get("bestaetigung", ""))
'''),
    ("Karte zum Messen", '''            if teile[1:] == ["bericht.html"]:
                self._text(einsatz_bericht(ordner), "text/html; charset=utf-8")
''', '''            if teile[1:] == ["bericht.html"]:
                self._text(einsatz_bericht(ordner), "text/html; charset=utf-8")
            elif len(teile) == 3 and teile[1] == "plan" and teile[2].endswith(".pdf"):
                try:
                    k = einsatzkarte.finden(ordner, teile[2][:-4])
                    self._text(einsatzkarte.blatt(k, einsatzkarte.masse_von(Einsaetze._lesen(ordner) or {}, k["id"])), "application/pdf")
                except ValueError as f:
                    self._text(str(f), "text/plain; charset=utf-8", 404)
'''),
    ("Karte zum Messen, ohne Einsatz", '''            elif url.path == "/daten/alle.zip":
''', '''            elif url.path.startswith("/daten/plan/") and url.path.endswith(".pdf"):
                try:
                    self._text(einsatzkarte.blatt(einsatzkarte.finden(DATENORDNER, unquote(url.path[len("/daten/plan/"):-4]), None)), "application/pdf")
                except ValueError as f:
                    self._text(str(f), "text/plain; charset=utf-8", 404)
            elif url.path == "/daten/alle.zip":
'''),
    ("Karten im ZIP", '''                    dazu = steuerung.automation.schreiber.fuer_export(ordner, einsatz_latex)
''', '''                    dazu = steuerung.automation.schreiber.fuer_export(ordner, einsatz_latex,
                                                                       einsatzkarte.alle_blaetter(ordner, Einsaetze._lesen(ordner) or {}))
'''),
)


def main():
    pfad = Path(sys.argv[1])
    text = pfad.read_text(encoding="utf-8")
    if "\nimport einsatzkarte\n" in text:
        print("Karten im Einsatzbericht: schon eingebaut.")
        return 2
    fehlt = [name for name, alt, _ in STELLEN if text.count(alt) != 1]
    if fehlt:
        print("Karten im Einsatzbericht: nichts geändert, diese Stellen passen nicht:", ", ".join(fehlt))
        return 1
    for _, alt, neu in STELLEN:
        text = text.replace(alt, neu)
    pfad.write_text(text, encoding="utf-8")
    print("Karten im Einsatzbericht: eingebaut.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
