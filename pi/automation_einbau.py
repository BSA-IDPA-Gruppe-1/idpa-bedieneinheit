#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Baut den Bereich «Automation» in fahrzeug.py ein (21.12.2026, IDPA Gruppe 1, mit KI-Unterstützung).

Der Ablauf selbst steht in automation.py und navigation.py (liegen neben fahrzeug.py). Hier nur die Anschlüsse:
Takt, Abbruch, Status, API, dazu die Einstellungen «Abstand LiDAR bis Front» und «bis Heck».
Mit gemessener Front zählen Kollisionsschutz, Rückkehr, Erkundung und «Abstand vorne» ab der Front.

Aufruf:  python3 automation_einbau.py fahrzeug.py [--pruefen]
Braucht vorher fluessig.py. Ende: 0 geändert, 1 passt nicht (nichts geändert), 2 schon drin.
"""
import sys
from pathlib import Path

PY = [
("Schema", '''    "schwenken_min": (SCHWENKEN_GRENZEN[0],''', '''    "lidar_front_mm": (0, 0, 500, 5, "Abstand LiDAR-Mitte bis Front (0 = nicht gemessen)", "mm", "Kollisionsschutz"),
    "lidar_heck_mm": (0, 0, 500, 5, "Abstand LiDAR-Mitte bis Heck (0 = nicht gemessen)", "mm", "Kollisionsschutz"),
    "heim_akku": (False, None, None, None, "Zurückkommen bei tiefem Akku", "", "Rückkehr von selbst"),
    "heim_akku_prozent": (20, 5, 50, 5, "Akku tief unter", "%", "Rückkehr von selbst"),
    "heim_wlan": (False, None, None, None, "Zurückkommen bei schwachem WLAN", "", "Rückkehr von selbst"),
    "heim_wlan_dbm": (-75, -90, -50, 1, "WLAN schwach unter", "dBm", "Rückkehr von selbst"),
    "schwenken_min": (SCHWENKEN_GRENZEN[0],'''),
("Abstand vorne", '''            self.vorne_mm = vorne[min(1, len(vorne) - 1)] if vorne else None
''', '''            self.vorne_mm = max(0, vorne[min(1, len(vorne) - 1)] - konfig["lidar_front_mm"]) if vorne else None
'''),
("Erkundung Weg wählen", '''            weg = min(ERKUNDEN_SCHRITT_MM, frei - ERKUNDEN_ABSTAND_MM)
''', '''            weg = min(ERKUNDEN_SCHRITT_MM, frei - ERKUNDEN_ABSTAND_MM - konfig["lidar_front_mm"])
'''),
("Erkundung Rückweg", '''                weg = min(ek["weg"], frei - ERKUNDEN_HINDERNIS_MM)
''', '''                weg = min(ek["weg"], frei - ERKUNDEN_HINDERNIS_MM - konfig["lidar_front_mm"])
'''),
("Erkundung prüfen", '''                weg = min(ek["weg"], frei - ERKUNDEN_ABSTAND_MM)
''', '''                weg = min(ek["weg"], frei - ERKUNDEN_ABSTAND_MM - konfig["lidar_front_mm"])
'''),
("Erkundung fahren", '''or frei < ERKUNDEN_HINDERNIS_MM or''', '''or frei < ERKUNDEN_HINDERNIS_MM + konfig["lidar_front_mm"] or'''),
("Zustand", '''        self.ek = None                     # Erkundung: Zustand, None wenn keine läuft
''', '''        self.ek = None                     # Erkundung: Zustand, None wenn keine läuft
        self.automation = automation.Automation(self, globals(), DATENORDNER.parent / "automationen.json")
'''),
("Fahrspur", '''        p[2] += (vl - vr) / SPURBREITE_MM * dt
        v = (vl + vr) / 2
''', '''        # Faktoren: wirklich gefahren / geschätzt, gelernt in den Automationen aus dem LiDAR
        p[2] += (vl - vr) / SPURBREITE_MM * dt * self.automation.faktor_dreh
        v = (vl + vr) / 2 * self.automation.faktor_weg
'''),
("Fahrspur neu", '''        self.spur_pose = [0.0, 0.0, 0.0]   # x mm, y mm, Winkel rad im Uhrzeigersinn ab +y
''', '''        if hasattr(self, "automation"):
            self.automation.spur_neu()     # merkt sich, wo das in der Gesamtkarte ist
        self.spur_pose = [0.0, 0.0, 0.0]   # x mm, y mm, Winkel rad im Uhrzeigersinn ab +y
'''),
("Karte neu", '''                self.spur_loeschen()          # Fahrspur beginnt am Ausgangsort, wie die Karte
''', '''                self.spur_loeschen()          # Fahrspur beginnt am Ausgangsort, wie die Karte
                self.automation.karte_ursprung = (0.0, 0.0, 0.0)
'''),
("Erkundung Ausgangsort", '''            self.spur_loeschen()                # Startpunkt und Ausgangsort der Gesamtkarte sind hier
''', '''            self.spur_loeschen()                # Startpunkt und Ausgangsort der Gesamtkarte sind hier
            self.automation.karte_ursprung = (0.0, 0.0, 0.0)
'''),
("Erkundung Lage", '''        self.ek = None
        self._alles_neutral()
''', '''        if self.ek and self.ek["anker"]:
            self.automation.lage_uebernehmen(self._erkunden_pose())
        self.ek = None
        self._alles_neutral()
'''),
("Rückkehr ohne Signal", '''                if self.rueckkehr:
                    self._rueckkehr_beenden("Rückkehr abgebrochen, Verbindung wieder da", client)
''', '''                if self.rueckkehr and self.rk.get("heim"):
                    self._signal_ereignis("Signal wieder da", client)
                elif self.rueckkehr:
                    self._rueckkehr_beenden("Rückkehr abgebrochen, Verbindung wieder da", client)
'''),
("Bediener übernimmt", '''        if self.ek:             # Bediener übernimmt wieder
''', '''        if self.automation.lauf:
            self.automation.beenden("Automation abgebrochen, manuelle Steuerung", client)
        if self.ek:             # Bediener übernimmt wieder
'''),
("Kollision", '''        if self.kollision_sperre != vorher and not self.rueckkehr and not self.ek:
''', '''        if self.kollision_sperre != vorher and not self.rueckkehr and not self.ek and not self.automation.lauf:
'''),
("Kollision Stand", '''"stopp_mm": konfig["kollision_stopp_mm"]}
''', '''"stopp_mm": konfig["kollision_stopp_mm"],
                "front_mm": konfig["lidar_front_mm"]}
'''),
("Startpunkt", '''            if self.rueckkehr or self.ek:
                self.meldung = "Während der Rückkehr oder Erkundung lässt sich der Startpunkt nicht setzen."
''', '''            if self.rueckkehr or self.ek or self.automation.lauf:
                self.meldung = "Während das Fahrzeug selbst fährt, lässt sich der Startpunkt nicht setzen."
'''),
("Rückkehr Start", '''            if self.rueckkehr or self.testfahrt_bis:
                return
''', '''            if self.rueckkehr or self.testfahrt_bis or self.automation.lauf:
                return
'''),
("Erkundung Start", '''            if self.ek or self.rueckkehr or self.testfahrt_bis:
                return
''', '''            if self.ek or self.rueckkehr or self.testfahrt_bis or self.automation.lauf:
                return
'''),
("Testfahrt", '''                if self.testfahrt_bis or self.richtung != "stopp":
                    return
''', '''                if self.testfahrt_bis or self.richtung != "stopp" or self.automation.lauf:
                    return
'''),
("Signalverlust", '''                    if self.ek:
                        self._erkunden_beenden("Signalverlust: Erkundung abgebrochen, Fahrzeug steht.")
''', '''                    if self.automation.lauf:
                        self.automation.beenden("Signalverlust: Automation abgebrochen, Fahrzeug steht.")
                    if self.ek:
                        self._erkunden_beenden("Signalverlust: Erkundung abgebrochen, Fahrzeug steht.")
'''),
("Takt", '''                self._erkunden_takt(dt, jetzt)
            else:
''', '''                self._erkunden_takt(dt, jetzt)
            elif self.automation.lauf:
                self.automation.takt(jetzt)
            else:
'''),
("Nebenbei", '''            self._kollision_takt(jetzt)

            if self.rueckkehr:
''', '''            self._kollision_takt(jetzt)
            self.automation.nebenbei(jetzt)

            if self.rueckkehr:
'''),
("Hart", '''or self.ek or self.testfahrt_bis)
''', '''or self.ek or self.testfahrt_bis or self.automation.lauf)
'''),
("Status", '''                "erkundung": self._erkunden_stand(),
''', '''                "erkundung": self._erkunden_stand(),
                "automation": self.automation.stand(),
                "automation_neben": self.automation.stand_neben(),
'''),
("API", '''                elif pfad == "/api/foto":
                    antwort["foto"] = steuerung.foto(client)
''', '''                elif pfad == "/api/automation":
                    antwort["automation_id"] = steuerung.automation.aktion(daten, client)
                elif pfad == "/api/foto":
                    antwort["foto"] = steuerung.foto(client)
'''),
]
ZUSTAND = '"Erkundung" if self.ek else ZUSTAND_TEXT'
ZUSTAND_NEU = '"Erkundung" if self.ek else "Automation" if self.automation.lauf else ZUSTAND_TEXT'


def einbauen(t):
    """Gibt (neuer Text, Liste der Stellen, die nicht passen) zurück."""
    fehlt = []
    for name, alt, neu in PY:
        if t.count(alt) != 1:
            fehlt.append(f"{name} ({t.count(alt)} Mal gefunden)")
        else:
            t = t.replace(alt, neu)
    if t.count(ZUSTAND) != 2:
        fehlt.append("Zustand im Status")
    t = t.replace(ZUSTAND, ZUSTAND_NEU)
    for name, alt, neu in EINMAL:
        if alt not in t:
            fehlt.append(name)
        t = t.replace(alt, neu, 1)
    return t, fehlt


EINMAL = [
("Import", "\nimport json\n", "\nimport automation\nimport json\n"),
("GET", '''            elif url.path == "/api/konfig":
''', '''            elif url.path == "/api/automation":
                self._json(steuerung.automation.daten())
            elif url.path == "/api/konfig":
'''),
]


def main():
    argumente = [a for a in sys.argv[1:] if not a.startswith("--")]
    datei = Path(argumente[0] if argumente else "fahrzeug.py")
    t = datei.read_text(encoding="utf-8")
    if "automation.Automation(" in t:
        print("Automation ist schon eingebaut.")
        return 2
    if '"bremsrampe"' not in t:
        print("FEHLER: Zuerst «Flüssiger fahren» einspielen (fluessig.sh). Nichts geändert.")
        return 1
    neu, fehlt = einbauen(t)
    if fehlt:
        print("FEHLER, nichts geändert. Diese Stellen passen nicht:\n  " + "\n  ".join(fehlt))
        return 1
    compile(neu, str(datei), "exec")
    if "--pruefen" not in sys.argv:
        datei.write_text(neu, encoding="utf-8")
    print("Automation " + ("passt." if "--pruefen" in sys.argv else "eingebaut."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
