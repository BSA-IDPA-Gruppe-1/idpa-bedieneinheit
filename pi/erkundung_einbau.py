#!/usr/bin/env python3
"""«Raum selbst erfassen», Version 2, in fahrzeug.py einhängen (IDPA Gruppe 1, 23.12.2026).

Aufruf im Ordner /home/niklas:
    python3 erkundung_einbau.py fahrzeug.py             einbauen
    python3 erkundung_einbau.py --test fahrzeug.py      prüfen, ob beides zusammenpasst (startet nichts)
    python3 erkundung_einbau.py --zurueck fahrzeug.py   wieder ausbauen

Die neue Erkundung steht in einer eigenen Datei erkundung.py neben fahrzeug.py. In fahrzeug.py
kommen nur wenige Zeilen in main() dazu. Alles andere (Fahren, Akku, Kameramitte, Automation)
bleibt, wie es ist. Mehrmals aufrufen schadet nicht. Beim Ausbauen verschwinden nur diese Zeilen,
spätere Änderungen an fahrzeug.py bleiben erhalten.

Rückgabe: 0 eingebaut, 2 war schon eingebaut, 1 passt nicht (nichts geändert).
"""
import re
import sys

EINBAU = '''    # ---------- Raum selbst erfassen, Version 2 (erkundung.py) ----------
    try:
        import erkundung
        erkundung.anschliessen(globals())
    except Exception as f:              # lieber gar nicht selbst fahren als mit der alten Version
        print("FEHLER: erkundung.py nicht geladen:", f)
        grund = f"Raum selbst erfassen geht nicht: erkundung.py lässt sich nicht laden ({f})."

        def erkunden_gesperrt(self, aktion, client):
            self.meldung = grund
        Steuerung.erkunden_aktion = erkunden_gesperrt
'''


BRAUCHT_STEUERUNG = ("_alles_neutral", "spur_loeschen", "erkunden_aktion", "_erkunden_beenden", "_erkunden_stand",
                     "_erkunden_takt", "_erkunden_pose")
BRAUCHT_LIDAR = ("daten_frisch", "mittel_starten", "mittel_abbrechen")
BRAUCHT_PROGRAMM = ("KARTE_FORMATE", "_schrift", "ablage_ordner", "handler_erstellen", "Regler", "Gesamtkarte", "konfig")
BRAUCHT_TEXT = ("self.fahrtenbuch", "self.testfahrt_bis", "self.rueckkehr", "self.signalverlust", "self.spur_pose",
                "self.letzte_umdrehung", "self.karte_info", "self.scan_nr", "SPUR_VMAX_MM_S", "SPURBREITE_MM")


def testen(pfad):
    """Lädt beide Dateien zusammen, ohne etwas zu starten oder einen Pin anzufassen."""
    import importlib.util
    import os
    ordner = os.path.dirname(os.path.abspath(pfad))
    sys.path.insert(0, ordner)
    with open(pfad, encoding="utf-8") as f:
        text = f.read()
    spec = importlib.util.spec_from_file_location("fahrzeug_test", pfad)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    import erkundung
    if erkundung.np is None:
        print("FEHLER: Paket numpy fehlt. Installieren: sudo apt install -y python3-numpy")
        return 1
    fehlt = [n for n in BRAUCHT_STEUERUNG if not hasattr(m.Steuerung, n)]
    fehlt += [n for n in BRAUCHT_LIDAR if not hasattr(m.Lidar, n)]
    fehlt += [n for n in BRAUCHT_PROGRAMM if not hasattr(m, n)]
    fehlt += [n for n in BRAUCHT_TEXT if n not in text]
    if fehlt:
        print("FEHLER: In dieser fahrzeug.py fehlt:", ", ".join(fehlt))
        return 1
    erkundung.anschliessen(vars(m))
    print("Prüfung in Ordnung: fahrzeug.py und erkundung.py passen zusammen.")
    return 0


def main():
    art = sys.argv[1] if len(sys.argv) == 3 else ""
    if len(sys.argv) not in (2, 3) or art not in ("", "--test", "--zurueck"):
        print(__doc__)
        return 1
    pfad = sys.argv[-1]
    if art == "--test":
        return testen(pfad)
    with open(pfad, encoding="utf-8") as f:
        text = f.read()
    if art == "--zurueck":
        if text.count(EINBAU + "\n") != 1:
            print("Nicht eingebaut oder von Hand geändert, fahrzeug.py bleibt unverändert.")
            return 2
        neu = text.replace(EINBAU + "\n", "")
        fertig = "fahrzeug.py: Version 2 ausgebaut. «Raum selbst erfassen» ist jetzt wieder die alte Version vom 21.12.2026."
    else:
        if "erkundung.anschliessen(globals())" in text:
            print("Schon eingebaut, fahrzeug.py bleibt unverändert.")
            return 2
        if "def erkunden_aktion(" not in text or '"/api/erkunden"' not in text:
            print("FEHLER: In dieser fahrzeug.py fehlt «Raum selbst erfassen» vom 21.12.2026. "
                  "Zuerst fahren_einspielen.py und die App-Dateien einspielen. Nichts geändert.")
            return 1
        stellen = list(re.finditer(r"^    steuerung = Steuerung\(sim=args\.sim\)", text, re.M))
        if len(stellen) != 1:
            print(f"FEHLER: Einbaustelle {len(stellen)} Mal gefunden statt einmal. Nichts geändert.")
            return 1
        k = stellen[0].start()
        neu = text[:k] + EINBAU + "\n" + text[k:]
        fertig = "fahrzeug.py: Raum selbst erfassen, Version 2, eingehängt."
    compile(neu, pfad, "exec")
    with open(pfad, "w", encoding="utf-8") as f:
        f.write(neu)
    print(fertig)
    return 0


if __name__ == "__main__":
    sys.exit(main())
