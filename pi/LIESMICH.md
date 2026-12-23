# Kamera-Joystick auf den Pi bringen (12.12.2026)

Auf dem Pi (Remote Shell) tippen:

    cd ~
    curl -fsSLO https://raw.githubusercontent.com/BSA-IDPA-Gruppe-1/idpa-bedieneinheit/main/pi/einspielen.sh
    bash einspielen.sh

Das Skript legt eine Sicherung `~/sicherung_<Datum>_kamjoy` an, prüft zuerst, ob der Patch passt,
und fragt vor jedem Schritt (Dateien ersetzen, Hardware-PWM in config.txt, Neustart).

# Feiner fahren (21.12.2026)

## Ursache: gpiozero gab ein grobes Reglersignal aus

Mit `pi/pulsmessung.c` (liest die Pins nur, über /dev/gpiomem0) am Pi gemessen:

| Ansteuerung | Soll 1500 us | Soll 1600 us | Streuung |
|---|---|---|---|
| fahrzeug.py über gpiozero (GPIO27/24) | rund 1400 us | – | 11 bis 17 us |
| lgpio.tx_pwm direkt (GPIO17, Test) | 1498,6 us | – | 1,7 us |
| lgpio.tx_servo direkt (GPIO17, Test) | 1500,1 us | 1599,2 us | 7 bis 9 us |

gpiozero rundete die Pulslänge auf ganze Prozent der 20-ms-Periode, also auf 200-us-Stufen.
Jeder Regler kannte dadurch nur drei Werte: rund 1400 us (das lernte er beim Einschalten als
Neutral), 1600 us (voll vorwärts) und 1200 us (voll rückwärts). Daher kamen alle Fehler:
nur geradeaus, 45° oder 90°; 25 % und 60 % gleich schnell; nur ein Ruck (Doppeltipp 1350 us
wurde zu 1200 us); später «erst ab 25 % und dann nicht schneller».

## Was `fahren_einspielen.py` einbaut (Diff: `fahren.patch`)

1. **Regler über lgpio:** Die Regler bekommen ihr Signal direkt von `lgpio.tx_pwm`, auf
   Bruchteile von us genau. Fällt lgpio aus, nimmt das Programm gpiozero als Ersatz.
2. **Regler-Kennlinie:** «Anlaufwert der Regler» und «Regler voll bei» (App, Einstellungen →
   Fahren). Standard 0 % und 100 %, also keine Umrechnung. Nur einstellen, wenn der Regler
   bei kleinen Werten nicht anläuft oder oben nicht mehr schneller wird.
3. **Lenkdämpfung** (80 %): je weiter nach vorne, desto sanfter die Kurve; ganz seitlich dreht
   er weiterhin voll.
4. **Freigabe nach Signalverlust:** Steuergerät länger als 10 s weg → Freigabe aufgehoben, ein
   anderes Gerät kann neu freigeben.
5. Neutralschwelle 4 % → 1 %, Prozentanzeige «Antrieb» zeigt den Anteil des nutzbaren Bereichs.
6. **Drehtempo mindestens** (35 %, App → Einstellungen → Fahren): Der Drehanteil bekommt
   mindestens dieses Tempo, geradeaus gilt weiter das eingestellte Tempo. Am Fahrzeug
   (21.12.) drehte er unter 25 % kaum, weil beim Drehen auf der Stelle alle Räder seitlich
   rutschen. Simulation: Tempo 10 % → geradeaus 10 %, drehen 35 %.

7. **Rückkehr zum Startpunkt (F02):** zwei neue Knöpfe im Fahrbildschirm.
   - **Fahne «Startpunkt setzen»:** Ab hier zeichnet die Fahrspur den Weg auf. Die Freigabe
     löscht den Weg nicht mehr (sonst wäre er nach einem Signalverlust weg).
   - **Pfeil «Zurück zum Startpunkt»:** fährt die Wegpunkte (alle 10 cm) rückwärts an, mit
     Bestätigung. Steht vorne ein Hindernis (unter 30 cm), dreht es zur freieren Seite (LiDAR
     links/rechts), fährt 30 cm vorbei und peilt den nächsten Wegpunkt an. Joystick, Not-Stopp,
     Sperren oder der Knopf brechen ab. Ohne LiDAR startet die Rückkehr nicht, fällt er aus,
     bricht sie ab. 30 s ohne Fortschritt: Abbruch. Nach einem Abbruch geht es beim
     nächstgelegenen Wegpunkt weiter.
   - Einstellungen → Fahren: «Tempo der Rückkehr» (30 %) und «Rückkehr bei Signalverlust (F02)»
     (Standard aus, erst nach Test aufgebockt und Entscheid im Team einschalten).
   - Grenze: Die Position ist aus den Reglersignalen geschätzt (kein Radsensor). Weil Hin- und
     Rückweg mit derselben Schätzung rechnen, heben sich Fehler grösstenteils auf, der Endpunkt
     stimmt aber nur ungefähr, besonders nach Ausweichmanövern und auf rutschigem Boden.
   - Simulation: Kurvenfahrt 0,7 m und zurück, Abbruch und Neustart, Hindernis 20 cm auf dem
     Rückweg (ausgewichen, Startpunkt erreicht), Abbruch per Joystick, Knopf und Not-Stopp.
8. **Raum selbst erfassen (Erkundung):** runder Knopf (Radar-Symbol) im Fahrbildschirm, derselbe
   Knopf auch in der LiDAR-Ansicht bei «Gesamtkarte». Einmal drücken, bestätigen, das Fahrzeug fährt
   selbst. Nochmals drücken (gelb), Joystick oder Not-Stopp: sofort Stopp. Die erste Version vom
   21.12. ist ersetzt, siehe «Raum selbst erfassen, Version 2» unten.

## Einspielen

**Wichtig:** Die Regler lernen Neutral beim Einschalten. Mit dem alten Signal haben sie
rund 1400 us als Neutral gelernt. Nach der Umstellung ist Neutral wirklich 1500 us, das wäre
für einen noch eingeschalteten Regler schon «Gas». Darum:

    cd ~
    curl -fsSLO https://raw.githubusercontent.com/BSA-IDPA-Gruppe-1/idpa-bedieneinheit/main/pi/fahren_einspielen.py
    python3 fahren_einspielen.py --pruefen     # nur prüfen
    python3 fahren_einspielen.py               # einbauen, mit Sicherung
    # App-Dateien (Knöpfe): index.html, app.js, app.css aus pi/ nach ~/static/ kopieren

1. **Beide Regler ausschalten.**
2. `fahrzeug.py` neu starten.
3. Kontrolle: `gcc -O2 -o /tmp/pw pulsmessung.c -lm && /tmp/pw 27 && /tmp/pw 24` zeigt im
   Neutral rund 1500 us bei wenigen us Streuung.
4. **Regler wieder einschalten** (3 kurze Piepser für 3S LiPo, dann ein langer), aufgebockt testen.

Am Fahrzeug (21.12.): mit lgpio im Stillstand 1506/1507 us; Geschwindigkeitsstufen geradeaus funktionieren.

# Raum selbst erfassen, Version 2 (23.12.2026)

Beim Test am 21.12. blieb das Fahrzeug stehen, bevor der ganze Raum gemessen war, und fuhr nach dem
zweiten Start in die Wand. Version 2 ist neu geschrieben und steht in einer eigenen Datei `erkundung.py`.

## Einspielen

Auf dem Pi:

    cd ~ && curl -fsSLO https://raw.githubusercontent.com/BSA-IDPA-Gruppe-1/idpa-bedieneinheit/erkundung-2/pi/erkundung.sh && bash erkundung.sh

Das Skript baut zuerst an einer Kopie ein und prüft sie. Erst dann ändert es `fahrzeug.py` (ein Block in
`main()`), legt eine Sicherung an und startet das Programm neu. Einstellungen, PIN, Akku und Karten bleiben.
Es passt zu den Ständen `main`, `fluessig` und `automation`. App und Fernzugriff bleiben unverändert.
Wieder ausbauen: `bash erkundung.sh zurueck`.

## Was am 21.12. falsch lief

| Fehler | Folge | Neu |
|---|---|---|
| Der LiDAR zeigte nicht genau nach vorne. Zwei Bildschirmfotos (Kamera und Radar) ergeben rund 21° und 44° Unterschied zwischen Kamera und LiDAR. | Der Schutz schaute in die falsche Richtung | Misst sich bei jedem Start ein (20 cm vor und zurück), korrigiert die Einstellung «LiDAR Ausrichtung» und prüft sie beim Fahren weiter |
| Abstände zählten ab der LiDAR-Mitte. Die Kameraspitze steht rund 21 cm weiter vorne. | Die Sperre bei 15 cm lag im Fahrzeug selbst | Alle Abstände zählen ab der Kameraspitze |
| Fahrweg und Drehung waren nur aus den Reglersignalen geschätzt | Lage nach dem Drehen verloren, zu früh fertig | Vergleicht 10 Mal pro Sekunde den LiDAR mit der Karte |

## So läuft es ab

1. Einmessen, dann Startplatz messen (50 Umdrehungen).
2. Ein Raster merkt sich, was frei, belegt oder unbekannt ist. Ziel ist der nächste Platz, von dem aus man am
   meisten vom Unbekannten sieht. Der Weg führt nur durch freie Zellen.
3. Fährt höchstens 26 cm/s und hält 11 cm vor einem Hindernis. In engen Lücken rangiert es.
4. Fertig, wenn nichts Unbekanntes mehr erreichbar ist und keine gesehene Wand in der Gesamtkarte fehlt. Dann
   zurück zum Startpunkt.
5. Kurzer Verbindungsunterbruch: Es bleibt stehen und fährt danach weiter. Länger als 10 s: Ende.

Die Karte steht in der LiDAR-Ansicht unter Ansicht «Gesamtkarte». Zum Nachschauen schreibt jeder Lauf
`erkundung_<Datum>.csv` in den Datenordner (Lage, Abstände, Reglerwerte alle 0,2 s).

## Neue Einstellungen

- Kollisionsschutz: «Abstand LiDAR-Mitte bis Front» und «bis Heck». 0 heisst Schätzung aus Fotos (23 und 15 cm).
  **Bitte einmal nachmessen und eintragen.**
- Fahren: «Erkundung höchstens» (25 Standorte).
- «Abstand vorne» und die Kollisionssperre zählen jetzt auch beim Fahren von Hand ab der Kameraspitze. Die
  angezeigten Werte sind darum rund 23 cm kleiner als vorher.

## Grenzen

- Der LiDAR misst nur in einer Ebene, rund 23 cm über dem Boden. Glas und alles, was niedriger ist (Schuhe, Kabel,
  Schwellen), bemerkt das Fahrzeug erst beim Anstossen. Es setzt dann zurück und merkt sich die Stelle.
- **Treppen und Absätze erkennt es nicht.** Nur in Räumen ohne Treppe laufen lassen, jemand bleibt dabei.
- Zum Start braucht es rundum rund 30 cm Platz.
- Die App muss offen bleiben.

## Tests

Bisher nur in der Simulation, der Test am Fahrzeug steht noch aus.

    python3 pi/simulation/testfahrt.py ~/fahrzeug.py zimmer          # eine Fahrt mit Kartenbild
    python3 pi/simulation/testfahrt.py ~/fahrzeug.py --faelle        # schwierige Fälle
    python3 pi/simulation/testfahrt.py ~/fahrzeug.py --zufall 36     # Zufallsfahrten

Zufallsfahrten (6 Räume, Motoren 0,26 bis 2,6 m/s, LiDAR beliebig verdreht): 36 von 36 ohne Kontakt,
vollständig und wieder am Start. Schwierige Fälle:

| Fall | Standorte | Wände erfasst | Kontakte | vom Start | Dauer |
|---|---|---|---|---|---|
| Verbindung alle 6 s für 0,8 s weg | 2 | 95 % | 0 | 4 cm | 88 s |
| Verbindung alle 25 s für 4 s weg | 4 | 90 % | 0 | 2 cm | 75 s |
| Verbindung länger als 10 s weg | 3 | 92 % | 0 | 137 cm | 51 s |
| LiDAR alle 9 s für 1,5 s weg | 3 | 93 % | 0 | 4 cm | 142 s |
| LiDAR fällt ganz aus | 0 | 0 % | 0 | 2 cm | 19 s |
| LiDAR rutscht nach 40 s um 25 Grad | 5 | 99 % | 0 | 3 cm | 86 s |
| Person läuft durch das Zimmer | 5 | 100 % | 0 | 3 cm | 76 s |
| Schwarze Möbel, schlechter LiDAR | 9 | 99 % | 0 | 4 cm | 136 s |
| Vollgestellt | 12 | 95 % | 0 | 3 cm | 213 s |
| Start quer in einer 45-cm-Lücke | 10 | 98 % | 0 | 11 cm | 183 s |
| Teppich, braucht viel Kraft | 5 | 97 % | 0 | 5 cm | 131 s |
| Motoren sehr langsam | 4 | 89 % | 0 | 3 cm | 168 s |
| Motoren sehr schnell | 4 | 98 % | 0 | 4 cm | 56 s |
| Eine Seite 25 % schwächer | 4 | 99 % | 0 | 9 cm | 100 s |
| Glastür | 5 | 93 % | 2 | 4 cm | 106 s |
| Dinge unter der LiDAR-Ebene | 4 | 100 % | 2 | 3 cm | 91 s |
| Rechenverzug 0,25 s | 4 | 98 % | 0 | 4 cm | 68 s |

Bei «Verbindung länger als 10 s weg» und «LiDAR fällt ganz aus» soll es abbrechen, das tut es. Die Kontakte bei Glas
und tiefen Dingen sind die beschriebenen Grenzen.
