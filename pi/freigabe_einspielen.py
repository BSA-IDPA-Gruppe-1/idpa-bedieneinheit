#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Freigabe nach Signalverlust aufheben (IDPA Gruppe 1, 21.12.2026).

Problem: Verlor das Steuergerät die Verbindung (Signalverlust), gehörte die Freigabe weiter
diesem Gerät. Ein anderes Gerät sah «Sperren», seine Befehle wurden aber verworfen.
Neu: Ist das Steuergerät nach einem Signalverlust länger als STEUERGERAET_HALTEN (10 s) weg,
hebt fahrzeug.py die Freigabe auf. Danach kann jedes Gerät mit PIN neu freigeben.
Kommt das Steuergerät innerhalb der 10 s zurück, fährt es wie bisher weiter.

Legt zuerst eine Sicherung an. Passt eine Stelle nicht genau, wird nichts geändert."""
import shutil, subprocess, sys, time
from pathlib import Path

kandidaten = [Path(a) for a in sys.argv[1:]] or [Path.home() / "fahrzeug.py", Path("/home/niklas/fahrzeug.py"), Path.home() / "erkundung" / "fahrzeug.py"]
datei = next((k for k in kandidaten if k.is_file()), None)
if datei is None:
    gefunden = [Path(p) for p in subprocess.run(["find", str(Path.home()), "-name", "fahrzeug.py", "-not", "-path", "*sicherung*"],
                                                 capture_output=True, text=True).stdout.split()]
    if len(gefunden) != 1:
        sys.exit("fahrzeug.py nicht eindeutig gefunden: " + (", ".join(map(str, gefunden)) or "keine") +
                 "\nPfad angeben: python3 freigabe_einspielen.py /pfad/zu/fahrzeug.py")
    datei = gefunden[0]
text = datei.read_text(encoding="utf-8")
if "Steuergerät getrennt" in text:
    sys.exit(f"{datei} enthält die Änderung schon. Nichts gemacht.")

ALT = """                self.rueckkehr = True
                self.meldung = "Rückkehr zum Ausgangsort läuft."
                self.protokoll.schreiben("Rückkehr gestartet", self)
"""
NEU = ALT + """
            # Steuergerät nach Signalverlust endgültig weg: Freigabe aufheben, damit ein anderes
            # Gerät neu freigeben kann. Kommt es innerhalb STEUERGERAET_HALTEN zurück, fährt es weiter.
            if (self.freigegeben and self.signalverlust and not self.rueckkehr
                    and jetzt - self.letzter_kontakt.get(self.aktiver_client, 0.0) > STEUERGERAET_HALTEN):
                self._alles_neutral()
                self.freigegeben = False
                self.signalverlust = False
                self.hindernis_bis = 0.0
                self.meldung = "Steuergerät getrennt, Freigabe aufgehoben. Zum Weiterfahren neu freigeben."
                self.protokoll.schreiben("Freigabe aufgehoben nach Signalverlust (Steuergerät getrennt)", self)
"""
if text.count(ALT) != 1:
    sys.exit(f"Stelle passt nicht ({text.count(ALT)}x gefunden). Nichts geändert, Datei ist unverändert.")
text = text.replace(ALT, NEU)

compile(text, str(datei), "exec")          # Syntax prüfen, bevor etwas geschrieben wird
sicherung = datei.with_name(f"fahrzeug_sicherung_{time.strftime('%Y-%m-%d_%H%M')}_vor_freigabe.py")
shutil.copy2(datei, sicherung)
datei.write_text(text, encoding="utf-8")
print(f"Fertig: {datei}\nSicherung: {sicherung}")
print("Jetzt fahrzeug.py neu starten (Ctrl+C im Terminal, dann wieder python3 fahrzeug.py).")
print("Zurück zum alten Stand: cp " + str(sicherung) + " " + str(datei))
