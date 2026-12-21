#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Flüssiger fahren (21.12.2026, IDPA Gruppe 1, mit KI-Unterstützung).

1. Fahrbefehle und Herzschläge im festen Takt, ohne auf die Antwort zu warten. Vorher kam der
   nächste Befehl erst nach der Antwort oder nach 800 ms. Dauerte das über 0,5 s, meldete der
   Watchdog «Signalverlust», vor allem im Fernmodus. Der Watchdog selbst bleibt unverändert.
2. Doppeltipp (Bremsimpuls für Regler im Modus F/B/R) in der App schaltbar. Standard: aus,
   beide Regler sind auf F/R gesteckt (Foto vom 21.12.2026).
3. Bremsrampe beim Loslassen. Not-Stopp, Stopp-Taste, Signalverlust, Kollisionsschutz,
   Testfahrt, Rückkehr und Erkundung halten weiterhin sofort an.
4. LiDAR-Bild so oft wie der Sensor misst (rund 10 statt 5 Mal pro Sekunde), Status wie bisher.

Aufruf:  python3 fluessig.py fahrzeug.py [static/app.js] [--pruefen]
Ändert nur, wenn alle Stellen genau passen. fahrzeug.py braucht vorher fahren_einspielen.py.
Ende: 0 geändert, 1 passt nicht (nichts geändert), 2 schon drin.
"""
import sys
from pathlib import Path

PY = [
("Einstellungen Text", '''DOPPELTIPP = True          # Für Regler im Modus F/B/R. Bei sicher eingestelltem F/R auf
                           # False setzen, dann fährt die Seite ohne 0,2 s Verzögerung an.
''', '''DOPPELTIPP = False         # Standard der Einstellung «Doppeltipp», nur für Regler im Modus F/B/R nötig.
                           # Beide Regler sind auf F/R (kein Jumper in der oberen Reihe, Foto
                           # IMG_5919 vom 21.12.2026). So fährt die Seite ohne 0,2 s Verzögerung an.
BREMSRAMPE = 3.0           # Gas weg pro Sekunde beim Loslassen (60 % auf 0 in 0,2 s)
'''),
("Stromtakt", '''STROM_TAKT = 0.2           # s: so oft prüft der Ereignisstrom auf Neues
''', '''STROM_TAKT = 0.2           # s: so oft prüft der Ereignisstrom Status und Ereignisse
STROM_TAKT_LIDAR = 0.03    # s: so oft prüft er auf eine neue LiDAR Umdrehung (rund 10 pro Sekunde)
'''),
("Schema", '''    "rampe": (RAMPE, 0.5, 5.0, 0.1, "Anfahrrampe", "pro s", "Fahren"),
''', '''    "rampe": (RAMPE, 0.5, 5.0, 0.1, "Anfahrrampe", "pro s", "Fahren"),
    "bremsrampe": (BREMSRAMPE, 1.0, 20.0, 0.5, "Bremsrampe beim Loslassen (20 = sofort)", "pro s", "Fahren"),
    "doppeltipp": (DOPPELTIPP, None, None, None, "Doppeltipp (nur für Jumper F/B/R nötig)", "", "Fahren"),
'''),
("Regler hart", '''        self.soll = 0.0
        self.ist = 0.0
        self.signal = 0.0
''', '''        self.soll = 0.0
        self.ist = 0.0
        self.hart = False          # True: langsamer werden sofort, ohne Bremsrampe
        self.signal = 0.0
'''),
("Bremsrampe", '''        # Rampe: schneller werden nur langsam, langsamer werden sofort
        if self.soll * self.ist < 0:
            self.ist = 0.0
        if abs(self.soll) <= abs(self.ist):
            self.ist = self.soll
        else:
''', '''        # Rampen: anfahren mit «Anfahrrampe», langsamer werden mit «Bremsrampe», bei hart sofort.
        # Beim Richtungswechsel zuerst auf null bremsen, dann in die andere Richtung anfahren.
        ziel = 0.0 if self.soll * self.ist < 0 else self.soll
        if abs(ziel) < abs(self.ist):
            bremse = konfig["bremsrampe"]
            if self.hart or bremse >= 20.0:
                self.ist = ziel
            else:
                self.ist = math.copysign(max(abs(ziel), abs(self.ist) - bremse * dt), self.ist)
        elif abs(ziel) == abs(self.ist):
            self.ist = ziel
        else:
'''),
("Doppeltipp", '''        if not DOPPELTIPP or signal >= -TOTBEREICH:
''', '''        if not konfig["doppeltipp"] or signal >= -TOTBEREICH:
'''),
("Doppeltipp Anzeige", '''"Doppeltipp": "ein" if DOPPELTIPP else "aus",''', '''"Doppeltipp": "ein" if konfig["doppeltipp"] else "aus",'''),
("Sofort halten", '''            self.links.takt(dt, jetzt)
            self.rechts.takt(dt, jetzt)
''', '''            # Kollisionsschutz und selbständiges Fahren bremsen sofort, nur von Hand weich
            hart = bool(self.kollision_sperre or self.rueckkehr or self.ek or self.testfahrt_bis)
            self.links.hart = self.rechts.hart = hart
            self.links.takt(dt, jetzt)
            self.rechts.takt(dt, jetzt)
'''),
("Stopp-Taste", '''    def fahren(self, richtung, client, seq=None, neu=True):
''', '''    def stopp_taste(self, client, seq=None):
        """Stopp im Steuerkreuz und Leertaste: ohne Bremsrampe."""
        with self.lock:
            self._befehl_ausfuehren(0.0, 0.0, client, seq, True)
            if client and client == self.aktiver_client and not self.testfahrt_bis:
                self.links.sofort_neutral()
                self.rechts.sofort_neutral()

    def fahren(self, richtung, client, seq=None, neu=True):
'''),
("Stopp-Taste Anfrage", '''                if pfad == "/api/fahren":
                    if "x" in daten or "y" in daten:
''', '''                if pfad == "/api/fahren":
                    if daten.get("sofort") is True:
                        steuerung.stopp_taste(client, daten.get("seq"))
                    elif "x" in daten or "y" in daten:
'''),
("Strom Status", '''            naechster_verlauf = 0.0
            zuletzt = time.monotonic()
''', '''            naechster_verlauf = naechster_status = 0.0
            zuletzt = time.monotonic()
'''),
("Strom Takt", '''                    text = json.dumps(steuerung.status(client))
                    if text != alt_status:
                        senden("status", text)
                        alt_status, zuletzt = text, jetzt
                    letzte = steuerung.protokoll.letzte(6)
                    text = json.dumps(letzte)
                    if text != alt_ereignis:
                        senden("ereignisse", text)
                        alt_ereignis, zuletzt = text, jetzt
''', '''                    if jetzt >= naechster_status:
                        naechster_status = jetzt + STROM_TAKT
                        text = json.dumps(steuerung.status(client))
                        if text != alt_status:
                            senden("status", text)
                            alt_status, zuletzt = text, jetzt
                        letzte = steuerung.protokoll.letzte(6)
                        text = json.dumps(letzte)
                        if text != alt_ereignis:
                            senden("ereignisse", text)
                            alt_ereignis, zuletzt = text, jetzt
'''),
("Strom Pause", '''                    time.sleep(STROM_TAKT)
''', '''                    time.sleep(STROM_TAKT_LIDAR if mit_lidar else STROM_TAKT)
'''),
]

JS = [
("Zähler", '''let unterwegs = false;
''', '''let befehleOffen = 0;         // Fahrbefehle und Herzschläge ohne Antwort
let druckNr = 0;              // zählt jeden neuen Druck
// Im WLAN höchstens 2 offene Anfragen, damit für den Not-Stopp immer eine Verbindung frei bleibt.
// Übers Internet läuft alles über einen Kanal, dort dürfen es mehr sein (Antwort dauert länger).
const MAX_OFFEN = window.FERN_LAEUFT ? 8 : 2;
'''),
("Bestätigung", '''  const wirkt = eingabe !== "joy" || Math.abs(daten.x) > 0.08 || Math.abs(daten.y) > 0.08;
  return senden("/api/fahren", daten).then(j => { if (j && wirkt && eingabe === gehalten) neuOffen = false; return j; });
''', '''  const wirkt = eingabe !== "joy" || Math.abs(daten.x) > 0.08 || Math.abs(daten.y) > 0.08, druck = druckNr;
  return senden("/api/fahren", daten).then(j => { if (j && wirkt && eingabe === gehalten && druck === druckNr) neuOffen = false; return j; });
'''),
("Takt", '''  if (unterwegs || (!gehalten && takt % 2)) return;
  unterwegs = true;
  if (gehalten) await fahrbefehl(gehalten);
  else if (pinOk && Date.now() - letzterStrom > 1500) await senden("/api/status");
  else await herzschlag();
  unterwegs = false;
}, 100);
''', '''  // Fester Takt, nicht auf die Antwort warten: Eine langsame Antwort darf den Watchdog (0,5 s) nicht auslösen.
  // Überholt ein Befehl einen anderen, verwirft der Pi den älteren (Laufnummer seq).
  if (befehleOffen >= MAX_OFFEN || (!gehalten && takt % 2)) return;
  befehleOffen++;
  try {
    if (gehalten) await fahrbefehl(gehalten);
    else if (pinOk && Date.now() - letzterStrom > 1500) await senden("/api/status");
    else await herzschlag();
  } finally { befehleOffen--; }
}, 100);
'''),
("Druck Tasten", '''  gehalten = r;
  neuOffen = true;
''', '''  gehalten = r;
  neuOffen = true; druckNr++;
'''),
("Druck Joystick", '''  gehalten = "joy"; neuOffen = true;
''', '''  gehalten = "joy"; neuOffen = true; druckNr++;
'''),
("Stopp", '''function stoppen() { allesLoesen(); fahrbefehl("stopp"); }
''', '''function stoppen() { allesLoesen(); senden("/api/fahren", {richtung: "stopp", sofort: true, seq: ++seq}); }   // ohne Bremsrampe
'''),
("LiDAR Anzeige", '''// Zeichnen höchstens alle 100 ms, auch wenn der Sensor schneller liefert
''', '''// Zeichnen höchstens alle 60 ms, auch wenn der Sensor schneller liefert (er misst rund alle 100 ms)
'''),
("LiDAR Anzeige Takt", '''  if (jetzt - lidarGezeichnet >= 100) {''', '''  if (jetzt - lidarGezeichnet >= 60) {'''),
]


def anwenden(text, teile, marke):
    """Gibt (neuer Text, Fehlerliste) zurück. Text None: schon drin."""
    if marke in text:
        return None, []
    fehler = []
    for name, alt, neu in teile:
        if text.count(alt) != 1:
            fehler.append(f"«{name}» ({text.count(alt)}x)")
            continue
        text = text.replace(alt, neu)
    return text, fehler


def main():
    dateien = [Path(a) for a in sys.argv[1:] if not a.startswith("--")]
    if len(dateien) not in (1, 2):
        sys.exit("Aufruf: python3 fluessig.py fahrzeug.py [static/app.js] [--pruefen]")
    ergebnis, schlecht = [], False
    for datei, teile, marke in zip(dateien, (PY, JS), ("BREMSRAMPE", "befehleOffen")):
        neu, fehler = anwenden(datei.read_bytes().decode("utf-8"), teile, marke)
        if fehler:
            print(f"FEHLER {datei}: diese Stellen passen nicht: " + ", ".join(fehler))
            schlecht = True
        elif neu is None:
            print(f"{datei}: schon drin.")
        else:
            ergebnis.append((datei, neu))
    if schlecht:
        print("Nichts geändert.")
        return 1
    if not ergebnis:
        return 2
    for datei, neu in ergebnis:
        if datei.suffix == ".py":
            compile(neu, str(datei), "exec")
    if "--pruefen" in sys.argv:
        print("Probelauf OK, alle Stellen passen. Nichts geändert.")
        return 0
    for datei, neu in ergebnis:
        datei.write_bytes(neu.encode("utf-8"))
        print(f"{datei}: geändert.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
