#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Selbständiges Fahren geht ohne Verbindung zur App weiter (29.12.2026, IDPA Gruppe 1, mit KI-Unterstützung).

Im Keller riss die Verbindung etwa alle paar Minuten ab. Bisher hielt das Fahrzeug dann an, nach 10 s war die Freigabe weg und
die Erkundung zu Ende. Jetzt fahren «Raum selbst erfassen», Automation und Rückkehr weiter und bleiben erst am Schluss stehen.
Von Hand gilt weiterhin: ohne Verbindung sofort Neutral. Einstellung: «Selbständiges Fahren ohne Verbindung fortsetzen».

Dazu: Länge des Rückwegs genau gerechnet, keine Meldungen «Kollision» im Protokoll, wenn es selbst fährt, und im Bericht heisst
das Ereignis «Schutz gesperrt», denn gemeint ist, dass der Schutz gerade noch angehalten hat.

Aufruf:  python3 selbstfahrt_einbau.py fahrzeug.py
Ende: 0 geändert, 1 passt nicht (nichts geändert), 2 schon drin.
"""
import sys
from pathlib import Path

STELLEN = (
    ("Einstellung", '''    "rueckkehr_lidar": (True, None, None, None, "Rückkehr mit LiDAR: denselben Weg zurück, ohne zu wenden", "", "Fahren"),
''', '''    "rueckkehr_lidar": (True, None, None, None, "Rückkehr mit LiDAR: wenden und denselben Weg zurück", "", "Fahren"),
    "weiter_ohne_app": (True, None, None, None, "Selbständiges Fahren ohne Verbindung fortsetzen", "", "Fahren"),
'''),
    ("Verbindung wieder da", '''                self.meldung = ("Verbindung wieder da. Fährt weiter zum Startpunkt, der Joystick übernimmt." if self.rueckkehr
                                else "Verbindung wieder hergestellt.")
''', '''                self.meldung = ("Verbindung wieder da. Fährt weiter zum Startpunkt, der Joystick übernimmt." if self.rueckkehr
                                else "Verbindung wieder da. Das Fahrzeug fährt noch selbst, der Joystick übernimmt." if self._faehrt_ohne_app()
                                else "Verbindung wieder hergestellt.")
'''),
    ("Fährt ohne App", '''    def _anderes_geraet(self, client):
''', '''    def _faehrt_selbst(self):
        return bool(self.rueckkehr or self.ek or self.automation.lauf)

    def _faehrt_ohne_app(self):
        """Selbständiges Fahren braucht die App nicht: Der LiDAR hält es von Hindernissen fern, und am Schluss bleibt es stehen."""
        return bool(self.rueckkehr or (konfig["weiter_ohne_app"] and self._faehrt_selbst()))

    def uebernehmen(self, client, pfad):
        """Fährt es ohne App weiter und das Steuergerät ist weg, gehorcht es dem nächsten Gerät, das etwas drückt."""
        with self.lock:
            if (pfad in ("/api/fahren", "/api/sperren", "/api/erkunden", "/api/rueckkehr", "/api/automation") and self.freigegeben
                    and self.signalverlust and client != self.aktiver_client and self._faehrt_ohne_app() and not self._anderes_geraet(client)):
                self.aktiver_client, self.signalverlust, self.anfrage = client, False, None
                self.protokoll.schreiben(f"Gerät {konfig.geraet_name(client)} ({client}) übernimmt, das bisherige ist weg", self, client)

    def _anderes_geraet(self, client):
'''),
    ("Nächstes Gerät übernimmt", '''            steuerung.kontakt(client)
            # Andere Geräte schauen nur zu, nur die Übernahme dürfen sie anfragen
''', '''            steuerung.kontakt(client)
            steuerung.uebernehmen(client, pfad)
            # Andere Geräte schauen nur zu, nur die Übernahme dürfen sie anfragen
'''),
    ("Status für die App", '''                "rueckkehr_aktiv": konfig["rueckkehr_signalverlust"],
''', '''                "rueckkehr_aktiv": konfig["rueckkehr_signalverlust"],
                "weiter_ohne_app": konfig["weiter_ohne_app"],
'''),
    ("Signalverlust", '''                    self.signalverlust = True
                    self.signalverlust_seit = jetzt
                    self._alles_neutral()
                    self.meldung = "Signalverlust, Fahrzeug steht."
                    self._signal_ereignis("Signalverlust, Neutral")
                    if self.automation.lauf:
                        self.automation.beenden("Signalverlust: Automation abgebrochen, Fahrzeug steht.")
                    if self.ek:
                        self._erkunden_beenden("Signalverlust: Erkundung abgebrochen, Fahrzeug steht.")
''', '''                    self.signalverlust = True
                    self.signalverlust_seit = jetzt
                    if self._faehrt_ohne_app():
                        self.meldung = "Signalverlust, das Fahrzeug fährt selbst weiter."
                        self._signal_ereignis("Signalverlust, fährt selbst weiter")
                    else:
                        self._alles_neutral()
                        self.meldung = "Signalverlust, Fahrzeug steht."
                        self._signal_ereignis("Signalverlust, Neutral")
                        if self.automation.lauf:
                            self.automation.beenden("Signalverlust: Automation abgebrochen, Fahrzeug steht.")
                        if self.ek:
                            self._erkunden_beenden("Signalverlust: Erkundung abgebrochen, Fahrzeug steht.")
'''),
    ("Rückkehr erst danach", '''        return (konfig["rueckkehr_signalverlust"] and self.freigegeben and self.signalverlust and not self.rueckkehr
''', '''        return (konfig["rueckkehr_signalverlust"] and self.freigegeben and self.signalverlust and not self._faehrt_ohne_app()
'''),
    ("Freigabe bleibt", '''            if (self.freigegeben and self.signalverlust and not self.rueckkehr
                    and not (offen and jetzt - self.signalverlust_seit < 60)
''', '''            if (self.freigegeben and self.signalverlust and not self._faehrt_ohne_app()
                    and not (offen and jetzt - self.signalverlust_seit < 60)
'''),
    ("Meldung bleibt", '''                self.meldung = "Steuergerät getrennt, Freigabe aufgehoben. Zum Weiterfahren neu freigeben."
''', '''                fertig = self.meldung.startswith(("Erkundung", "Automation", "Rückkehr", "Startpunkt erreicht"))
                self.meldung = (self.meldung + " " if fertig else "") + "Steuergerät getrennt, Freigabe aufgehoben. Zum Weiterfahren neu freigeben."
'''),
    ("Protokoll Kollision", '''        if self.kollision_sperre and not vorher:
            self.protokoll.schreiben(f"Kollision: vorwärts gesperrt, {abstand / 10:.0f} cm", self)
''', '''        if self.kollision_sperre and not vorher and not self._faehrt_selbst():
            self.protokoll.schreiben(f"Kollision: vorwärts gesperrt, {abstand / 10:.0f} cm", self)
'''),
    ("Etikett Kollision", '''    ("Kollision", "fehler", ("Kollision",)),
''', '''    ("Schutz gesperrt", "warnung", ("Kollision",)),
'''),
    ("Länge des Wegs", '''        """Länge des gespeicherten Wegs seit dem Startpunkt."""
        return (len(self.spur) - 1) * SPUR_ABSTAND_MM / 1000
''', '''        """Länge des gespeicherten Wegs seit dem Startpunkt."""
        liste, n, mm = getattr(self, "_weg_stand", (None, 1, 0.0))
        if liste is not self.spur or n > len(self.spur):
            n, mm = 1, 0.0
        while n < len(self.spur):
            mm += math.dist(self.spur[n - 1], self.spur[n])
            n += 1
        self._weg_stand = (self.spur, n, mm)
        return mm / 1000
'''),
    ("Länge im Protokoll", '''        weg = (len(self.spur) - 1) * SPUR_ABSTAND_MM / 1000
''', '''        weg = self.status_rueckweg_m()
'''),
)


def main():
    pfad = Path(sys.argv[1])
    text = pfad.read_text(encoding="utf-8")
    if "def _faehrt_ohne_app(" in text:
        print("Fahren ohne App: schon eingebaut.")
        return 2
    fehlt = [name for name, alt, _ in STELLEN if text.count(alt) != 1]
    if fehlt:
        print("Fahren ohne App: nichts geändert, diese Stellen passen nicht:", ", ".join(fehlt))
        return 1
    for _, alt, neu in STELLEN:
        text = text.replace(alt, neu)
    pfad.write_text(text, encoding="utf-8")
    print("Fahren ohne App: eingebaut.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
