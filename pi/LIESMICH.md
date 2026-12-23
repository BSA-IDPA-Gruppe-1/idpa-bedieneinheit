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
   21.12. ist ersetzt, siehe «Raum selbst erfassen, Version 2.1» unten.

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

# Raum selbst erfassen, Version 2.1 (23.12.2026)

Version 2 ist neu geschrieben und steht in einer eigenen Datei `erkundung.py`. Version 2.1 kam nach dem Test im
langen Gang am 23.12. dazu.

## Einspielen

Auf dem Pi, beide Regler ausgeschaltet:

    cd ~ && curl -fsSLO https://raw.githubusercontent.com/BSA-IDPA-Gruppe-1/idpa-bedieneinheit/erkundung-2/pi/erkundung.sh && bash erkundung.sh

Das Skript baut zuerst an einer Kopie ein und prüft sie. Erst dann ändert es `fahrzeug.py` (ein Block in
`main()`), legt eine Sicherung an und startet das Programm neu. Einstellungen, PIN, Akku und Karten bleiben.
Es passt zu den Ständen `main`, `fluessig` und `automation`. App und Fernzugriff bleiben unverändert.
Wieder ausbauen: `bash erkundung.sh zurueck`.

## Was am 23.12. im langen Gang falsch lief (Version 2)

Der Gang war rund 31 m lang. Das Fahrzeug brauchte 6 min 45 s für ein kurzes Stück, mit 62 Drehhalten und im Mittel
15 cm/s. Ausgewertet aus `erkundung_20261223_165611.csv`:

| Ursache | Folge | Version 2.1 |
|---|---|---|
| Doppeltipp für F/B/R war aktiv, beide Regler sind aber auf F/R gesteckt | Vor jedem Anfahren bekam eine Seite 0,1 s lang 30 % Gas. Beim Rückwärtsfahren drehte sich das Fahrzeug dadurch jedes Mal 3 bis 13° nach rechts | Doppeltipp aus |
| Vorwärts zieht es bei gleichem Gas rund 5°/s nach rechts | Die Lenkung war dauernd am Anschlag, links lief fast ohne Gas, 7 Mal hielt es das für ein Hindernis | Geradeaus-Korrektur: misst den Zug beim Einmessen, regelt ihn beim Fahren aus und speichert ihn. Gilt auch von Hand |
| Tempo nur nach Reglerwert | 15 statt 26 cm/s | Regelt das Tempo mit dem LiDAR, höchstens 45 cm/s |
| Nicht weiter als 8 m vom Start, Karte 20 x 20 m | Nur die Mitte des Gangs | 20 m, einstellbar 3 bis 30 m, Karte 70 x 70 m |
| Fuhr immer zur nächsten Lücke | Hin und her | Plant einen Rundweg über alle offenen Stellen. Schmale Stellen mit grossem Umweg lässt es weg |
| Schmale Streifen vor Wänden und Messfehler dahinter galten als Lücke | Fuhr weiter, obwohl die Karte gut war | Zählt nur Lücken ab 35 cm, die mit der freien Fläche zusammenhängen |
| 50 Umdrehungen je Standort | 5 s je Halt | 12 Umdrehungen, 1,2 s. Wände, die es unterwegs sieht, kommen auch in die Karte |
| Nur Einzelkarten als Datei | Gesamtkarte schwer zu finden | Eine Gesamtkarte pro Fahrt |

## Was am 21.12. falsch lief (Version 1)

| Fehler | Folge | Seit Version 2 |
|---|---|---|
| Der LiDAR zeigte nicht genau nach vorne. Zwei Bildschirmfotos (Kamera und Radar) ergeben rund 21° und 44° Unterschied zwischen Kamera und LiDAR. | Der Schutz schaute in die falsche Richtung | Misst sich bei jedem Start ein (20 cm vor und zurück), korrigiert die Einstellung «LiDAR Ausrichtung» und prüft sie beim Fahren weiter |
| Abstände zählten ab der LiDAR-Mitte. Die Kameraspitze steht rund 21 cm weiter vorne. | Die Sperre bei 15 cm lag im Fahrzeug selbst | Alle Abstände zählen ab der Kameraspitze |
| Fahrweg und Drehung waren nur aus den Reglersignalen geschätzt | Lage nach dem Drehen verloren, zu früh fertig | Vergleicht 10 Mal pro Sekunde den LiDAR mit der Karte |

## So läuft es ab

1. Einmessen: Fahrtrichtung, nötiges Gas und Zug zur Seite. Dann Startplatz messen.
2. Ein Raster merkt sich, was frei, belegt oder unbekannt ist. Aus allen offenen Stellen entsteht der kürzeste
   Rundweg zurück zum Start.
3. Fährt bis 45 cm/s (Einstellung «Tempo der Erkundung» 25 %) und hält 11 cm vor einem Hindernis. Kleine Knicke fährt
   es ohne Halt, in engen Lücken rangiert es.
4. **Fertig**, wenn keine offene Stelle mehr da ist, die sich lohnt: ab 35 cm Breite und höchstens 6 m Umweg (bei
   breiteren Stellen mehr, ab 1,2 m immer). Sonst spätestens nach 25 Standorten oder 15 min. Dann zurück zum Start.
5. Kurzer Verbindungsunterbruch: Es bleibt stehen und fährt danach weiter. Länger als 10 s: Ende.

## Gesamtkarte einer Fahrt

Am Schluss, auch nach einem Abbruch ab zwei Standorten, steht im Datenordner und damit in der App unter «Einsätze», «Ohne Einsatz», zuoberst:

- `raumkarte_<Datum_Uhrzeit>.png`: Bild mit Boden, Wänden, gefahrenem Weg, Standorten und Massstab
- `.svg` und `.dxf`: Vektorgrafik und CAD (Meter), `.csv`: alle Wandpunkte

Während und nach der Fahrt gibt es das gleiche Bild auch im Reiter LiDAR unter Export «PNG». In der LiDAR-Ansicht zeigt
«Gesamtkarte» sie live. Die Einzelkarten `lidar_karte_*` entstehen beim selbständigen Fahren nicht mehr.
Zum Nachschauen schreibt jeder Lauf `erkundung_<Datum>.csv` (Lage, Abstände, Reglerwerte alle 0,2 s).

## Neue Einstellungen

- Kollisionsschutz: «Abstand LiDAR-Mitte bis Front» und «bis Heck». 0 heisst Schätzung aus Fotos (23 und 15 cm).
  **Bitte einmal nachmessen und eintragen.**
- Fahren: «Erkundung höchstens» (25 Standorte), «Erkundung vom Startpunkt höchstens» (20 m).
- Fahren: «Geradeaus-Korrektur vorwärts» und «rückwärts». Setzt die Erkundung selbst, minus heisst links weniger Gas.
- «Abstand vorne» und die Kollisionssperre zählen auch beim Fahren von Hand ab der Kameraspitze. Die angezeigten
  Werte sind darum rund 23 cm kleiner als vor Version 2.

## Grenzen

- Der LiDAR misst nur in einer Ebene, rund 23 cm über dem Boden. Glas und alles, was niedriger ist (Schuhe, Kabel,
  Schwellen), bemerkt das Fahrzeug erst beim Anstossen. Es setzt dann zurück und merkt sich die Stelle.
- **Treppen und Absätze erkennt es nicht.** Mit 20 m Reichweite kommt es weiter als früher: Treppen und offene Türen mit
  etwas mindestens 25 cm Hohem versperren (Karton, Tasche, Stuhl quer) oder die Reichweite kleiner stellen. Jemand bleibt dabei.
- Zum Start braucht es rundum rund 30 cm Platz.
- Die App muss offen bleiben.

## Tests

Version 2.1 ist bisher nur in der Simulation und auf dem Pi ohne Motoren geprüft. Die Simulation verwendet die Motorwerte aus
der Aufzeichnung vom 23.12.

    python3 pi/simulation/testfahrt.py ~/fahrzeug.py langgang        # eine Fahrt mit Kartenbild
    python3 pi/simulation/testfahrt.py ~/fahrzeug.py --faelle        # schwierige Fälle
    python3 pi/simulation/testfahrt.py ~/fahrzeug.py --zufall 24     # Zufallsfahrten

Zufallsfahrten (8 Räume, verschiedene Motoren, Zug bis 16 % nach links oder rechts, LiDAR beliebig verdreht): 48 von 48 ohne
Kontakt, vollständig und wieder am Start, davon 24 mit einem 15 mm grösseren Fahrzeug. Schwierige Fälle:

| Fall | Standorte | Wände erfasst | Kontakte | vom Start | Dauer |
|---|---|---|---|---|---|
| Langer Gang, 31 m, mit zwei Seitengängen | 6 | 100 % | 0 | 4 cm | 160 s |
| Langer Gang, zieht stark nach links | 7 | 99 % | 0 | 4 cm | 159 s |
| Langer Gang, LiDAR rutscht nach 40 s um 17 Grad | 6 | 100 % | 0 | 5 cm | 169 s |
| Verbindung alle 6 s für 0,8 s weg | 3 | 98 % | 0 | 4 cm | 37 s |
| Verbindung alle 25 s für 4 s weg | 3 | 91 % | 0 | 4 cm | 38 s |
| Verbindung länger als 10 s weg | 1 | 83 % | 0 | 78 cm | 31 s |
| LiDAR alle 9 s für 1,5 s weg | 2 | 98 % | 0 | 3 cm | 36 s |
| LiDAR fällt ganz aus | 0 | 0 % | 0 | 0 cm | 19 s |
| LiDAR rutscht nach 15 s um 25 Grad | 3 | 97 % | 0 | 5 cm | 36 s |
| Person läuft durch das Zimmer | 3 | 98 % | 0 | 4 cm | 32 s |
| Schwarze Möbel, schlechter LiDAR | 5 | 98 % | 0 | 5 cm | 74 s |
| Vollgestellt | 9 | 99 % | 0 | 5 cm | 95 s |
| Start quer in einer 45-cm-Lücke | 11 | 99 % | 0 | 13 cm | 112 s |
| Teppich, braucht viel Kraft | 3 | 98 % | 0 | 3 cm | 41 s |
| Motoren sehr langsam | 3 | 91 % | 0 | 5 cm | 69 s |
| Motoren sehr schnell | 3 | 98 % | 0 | 2 cm | 31 s |
| Eine Seite 25 % schwächer | 3 | 98 % | 0 | 5 cm | 38 s |
| Glastür | 4 | 99 % | 2 | 3 cm | 65 s |
| Dinge unter der LiDAR-Ebene | 3 | 98 % | 2 | 5 cm | 57 s |
| Rechenverzug 0,25 s | 3 | 97 % | 0 | 3 cm | 29 s |

Bei «Verbindung länger als 10 s weg» und «LiDAR fällt ganz aus» soll es abbrechen, das tut es. Die Kontakte bei Glas
und tiefen Dingen sind die beschriebenen Grenzen.
