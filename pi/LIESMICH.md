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

# Flüssiger fahren (21.12.2026, noch nicht am Fahrzeug getestet)

1. **Signalverlust im Fernmodus:** Die App schickte den nächsten Fahrbefehl erst nach der Antwort auf den
   letzten (oder nach 800 ms). Dauerte das länger als 0,5 s, hielt der Watchdog an. Neu sendet sie im festen
   Takt. Im Browser mit nachgebildetem langsamem Internet, 25 s Fahrt: vorher 12 Signalverluste, neu 0.
   Ein echter Unterbruch über 0,5 s hält das Fahrzeug weiterhin an.
2. **Doppeltipp aus:** Beide Regler sind auf F/R gesteckt (Foto IMG_5919). Der Bremsimpuls entfällt, beide
   Seiten fahren gleichzeitig an. Einschaltbar unter Einstellungen → Fahren.
3. **Bremsrampe:** Beim Loslassen läuft das Gas in rund 0,2 s aus. Not-Stopp, Stopp-Taste, Signalverlust,
   Kollisionsschutz, Testfahrt, Rückkehr und Erkundung halten weiterhin sofort an.
4. **LiDAR:** rund 10 statt 5 Bilder pro Sekunde.

Einspielen (Fahrzeug aufgebockt, beide Regler ausgeschaltet):

    cd ~
    curl -fsSLO https://raw.githubusercontent.com/BSA-IDPA-Gruppe-1/idpa-bedieneinheit/fluessig/pi/fluessig.sh
    bash fluessig.sh

Das Skript baut fehlende frühere Teile aus `fahren_einspielen.py` mit ein, legt eine Sicherung an und startet
`fahrzeug.py` neu. Fernmodus: https://bsa-idpa-gruppe-1.github.io/idpa-bedieneinheit/

# Automation (21./22.12.2026), nur in der Simulation getestet

Bereich «Automation» in der App: eigene Abläufe aus Schritten zusammenstellen, speichern und starten.
Schritte: Fahren, Fahren bis Hindernis, Der Wand entlang, Strecke abfahren, Drehen, Warten, Kamera ausrichten, Foto,
Video, LiDAR-Karte, Markierung, Wache halten, am Schluss Rückkehr oder Raum selbst erfassen.

- **Der Wand entlang:** hält 20 bis 100 cm Abstand (ab Fahrzeugseite), fährt um Innen- und Aussenecken.
- **Punkt anfahren:** LiDAR > Hinfahren, Punkt antippen. Geht in der Live-Ansicht und in der Gesamtkarte.
- **Strecken:** Aufnahme starten, von Hand fahren, speichern. Zum Abspielen an den Anfang stellen, gleiche Richtung
  (höchstens 50 cm und 35 Grad daneben), sonst fährt es nicht los. Höchstens 50 m und 15 min.
- **Von selbst zurückkommen:** bei tiefem Akku oder schwachem WLAN, ab Werk ausgeschaltet. Warnt 10 s vorher.
  Läuft auch ohne Verbindung weiter, dann wirkt der Not-Stopp in der App nicht! Der Akkustand ist geschätzt.

**Sicherheit:** nur mit Freigabe und LiDAR. Joystick, Stopp und Not-Stopp brechen sofort ab. Ohne Verbindung fährt es seit dem
30.12. fertig, dann wirkt der Not-Stopp in der App nicht (siehe «Flüssig selbst fahren»). Der LiDAR sieht nur eine Ebene:
Treppen, Kabel und Gegenstände darüber oder darunter erkennt er nicht.

**Genauigkeit:** kein Radsensor. Das Programm vergleicht den LiDAR-Scan mit der Karte und bessert nach. In langen,
glatten Gängen ohne Ecken erkennt der LiDAR die Strecke schlecht, dort ist sie nur geschätzt.

## Reihenfolge am Fahrzeug
1. `fluessig.sh` einspielen und testen.
2. Fahrzeug aufgebockt, beide Regler ausgeschaltet, auf dem Pi:

       cd ~
       curl -fsSLO https://raw.githubusercontent.com/BSA-IDPA-Gruppe-1/idpa-bedieneinheit/automation/pi/automation.sh
       bash automation.sh

3. Abstand LiDAR-Mitte bis Kameraspitze und bis Heck messen, in der App unter System > Kollisionsschutz eintragen.
   Danach zählen Sperre und Warnung ab der Front. Die Sperre dann bei 15 cm und die Warnung bei 30 cm lassen.
4. Aufgebockt starten und jeden Abbruch prüfen (Joystick, Stopp, Not-Stopp).
5. Am Boden zuerst einen Ablauf mit «Drehen 90» und «Fahren 50 cm» fahren. Daraus lernt das Fahrzeug, wie stark es
   rutscht. Ohne das verfehlt die Rückkehr den Startpunkt deutlich.
6. Danach Wand, Punkt, Strecke. Die Rückkehr von selbst erst einschalten, wenn «Zurück zum Startpunkt» gut läuft.

Fernmodus: https://bsa-idpa-gruppe-1.github.io/idpa-bedieneinheit/

# Abnahme und neuster Stand (30.12.2026)

`abnahme.sh` bringt den ganzen neusten Stand auf den Pi. Fehlen «Flüssiger fahren» oder «Automation» noch, kommen
sie gleich mit, `fluessig.sh`, `automation.sh` und `erkundung.sh` braucht es dann nicht mehr. Das Skript baut alles zuerst in einer
Kopie ein, lässt sie ohne Motoren kurz laufen und ersetzt erst danach die Dateien. Passt etwas nicht, ändert es nichts.

**Neu:**
- **Glasscheiben** (30.12., `glas.py`, `glas_einbau.py`): Das Fahrzeug erkennt sie beim Vorbeifahren selbst, oder man zeigt sie ihm mit dem Knopf
  «Glas» oder in der Karte. Danach gelten sie als Wand. Eigener Abschnitt unten.
- **Flüssig selbst fahren, auch ohne Verbindung** (30.12., `fahrer.py`): Raum erfassen, Rückkehr und Automation fahren gleichmässig in
  einem Zug und machen fertig, wenn die Verbindung abreisst. Eigener Abschnitt unten.
- **Karten mit Massen im Einsatzbericht** (30.12., `einsatzkarte.py`, `einsatz_einbau.py`): Jede Karte eines Einsatzes steht als Grundriss im
  Massstab im Einsatzbericht, mit Tabelle: Länge, Breite, Abstände von Wand zu Wand, Fläche. Gilt für den Bericht im Browser, für LaTeX und als
  PDF im Export. In der App einen Einsatz antippen, bei der Karte «Messen», zwei Punkte antippen, «In den Bericht»: Das Mass steht danach als
  M1, M2 ... im Plan und in der Tabelle. Geht auch mit Karten von früher. Geprüft mit `tests/test_einsatzkarte.py`.
- **Knopf «Über Internet»** oben links in der App (Handy: «Internet»): wechselt zur Webseite auf github.io, dort führt «Direkt im WLAN»
  zurück. Er fragt nach, solange das Fahrzeug freigegeben ist oder selbst fährt. Auf der Webseite selbst erscheint er nicht.
  Bisher nur in der Simulation getestet, noch nicht am Fahrzeug.
- **Abnahme** (System > Abnahme): führt durch die 19 Tests aus dem Pflichtenheft, misst mit, schreibt das Testprotokoll
  (Drucken, CSV, LaTeX, ZIP mit Fotos).
- **Grundriss (F07):** Wände und Raummasse aus dem LiDAR, Plan als PDF im Massstab.
- **Weg und Tempo aus dem LiDAR** (`fahrspur.py`): misst 10 Mal pro Sekunde, wo das Fahrzeug steht und wie schnell es fährt, auch von
  Hand. Rückkehr und Automation regeln damit das Tempo. Grundlage sind die Motorwerte aus der Aufzeichnung vom 23.12.
  Simulation mit diesen Werten: Rückkehr 2 bis 8 cm neben dem Start, Automation auf rund 1 cm und 1° genau.
- **Rückkehr (F02):** wendet und fährt den Weg mit dem LiDAR vorwärts zurück, ohne die Umwege. Rückwärts nur, wo es zum Wenden zu eng oder
  das Stück kurz ist. Kommt die Verbindung wieder, fährt es weiter, bis jemand übernimmt.
- **Raum selbst erfassen, Version 3** (`erkundung.py`): misst die LiDAR-Ausrichtung selbst ein, zählt Abstände ab der Kameraspitze. Wird der Akku
  tief, endet die Erfassung und das Fahrzeug fährt heim.
- **Verdrehter LiDAR** (24.12.): Rückkehr und Automation korrigieren die Einstellung «LiDAR Ausrichtung» jetzt selbst, auch beim
  Fahren von Hand. Die erste Automation nach dem Programmstart fährt dafür zuerst 20 cm vor und zurück. In der Simulation mit
  21° bis 44° Verdrehung: Rückkehr 3 bis 6 cm neben dem Start, vorher 87 cm und Abbruch.
- **Absicherung** (24.12.): Eine neue Freigabe direkt nach dem Not-Stopp beendet, was von selbst fuhr. Nach einem Fehler in der
  Regelschleife bleibt kein alter Fahrbefehl übrig. Fällt der LiDAR vor einem Hindernis aus, bleibt vorwärts bis zum Loslassen
  gesperrt. Die Stopp-Taste gilt auch in der Testfahrt. Steckt das Fahrzeug bei einer Automation fest, bricht sie ab.
- **Messbericht als PDF** (28.12., `bericht.py`): entsteht von selbst nach jeder Automation und nach «Raum selbst erfassen», auch nach
  einem Abbruch. Aufgebaut wie das Pflichtenheft: Zusammenfassung, Inhaltsverzeichnis, Ablauf, Messeinrichtung, Ergebnisse,
  Messunsicherheit und Anhang, mit nummerierten Abbildungen und Tabellen. Enthält Karte mit gefahrenem Weg, Soll und Ist jeder Bewegung,
  Raummasse, LiDAR-Karten, zwölf Messgrössen im Verlauf mit Kennwerten, Fotos, Einstellungen, Ereignisse und Dateien. Alle Messwerte
  dazu als CSV (20 Spalten, im Anhang erklärt). Beides liegt im laufenden Einsatz, sonst unter «Ohne Einsatz».
  `berichtschrift.py` enthält die Schrift Latin Modern (GUST Font License) zum Einbetten.
  Gerechnet wird in einem eigenen Prozess mit tiefer Priorität. Ein Fehler im Bericht hält die Fahrt nicht an.
- **Alles exportieren** (29.12., `export_einbau.py`): Ein Einsatz antippen, «Alles exportieren» lädt eine ZIP-Datei mit Messbericht, Messwerten,
  Fotos, Videos, Karten, Einsatzbericht, Fahrprotokoll und LaTeX-Projekt. `INHALT.txt` darin erklärt jede Datei. Bei einem laufenden Einsatz
  ist der Messbericht ein Zwischenstand. Die einzelnen Dateien lassen sich darunter weiterhin allein laden.
- **Messbericht auch von Hand** (29.12., `bericht.py`): Jeder Einsatz bekommt am Ende einen Messbericht mit CSV über die ganze Zeit, egal ob
  von Hand oder selbständig gefahren, mit Temperatur, Weg, Abständen, Akku und Signalen. Ohne Einsatz bekommt jede Fahrt von Hand einen,
  sobald das Fahrzeug eine Minute steht. Die Messwerte eines Einsatzes liegen alle 5 s auf der Karte, auch wenn der Strom ausfällt.
  Einsätze von früher haben keinen Messbericht, ihre Temperatur steht nur im `fahrprotokoll.csv`. Geprüft mit `tests/test_export.py`.
- **In der Karte messen** (29.12.): «Messen» neben jedem Bericht, «In der Karte messen» nach einer Fahrt und «Messen» bei den PDF-Dateien
  im Bereich Einsätze öffnen die Karte aus der PDF. Zwei Punkte antippen, der Abstand steht darunter. Punkte rasten an Wänden und Ecken
  ein, der zweite rechtwinklig, und lassen sich verschieben. Zwei Finger oder das Mausrad zoomen. «PDF vom Gerät» öffnet eine Datei, die auf dem
  Handy oder Laptop liegt. Die App liest Linien und Massstab aus der PDF selbst: Es geht darum auch mit älteren Berichten und mit dem Grundriss,
  auf dem Pi braucht es kein neues Programm. Hat ein anderes Programm die PDF neu geschrieben (zum Beispiel «Als PDF sichern»), fehlt der
  Massstab meist, dann die Originaldatei nehmen. Genau sind die gezeichneten Wände, einzelne Messpunkte im Bericht nur auf 0,15 mm auf dem Blatt
  (bei 1:300 also etwa 5 cm). Geprüft mit `tests/test_messen.py`.
- **Als App installieren** (29.12.): Anleitung unter System für iPhone und iPad, Android und Windows, offen ist die passende.
  Android legt am Fahrzeug nur eine Verknüpfung an, weil die Verbindung nicht verschlüsselt ist. In der installierten App und auf der
  Fernmodus-Seite (dort steht sie auf der Anmeldung) ist die Karte ausgeblendet.
- **Automation einfacher** (28.12.): Aufgabe antippen, einstellen, freigeben, losfahren, ohne vorher zu speichern. Das Blatt zeigt
  zuerst, was der Reihe nach passiert, während der Fahrt ist der aktuelle Schritt markiert, danach liegt der Bericht bereit.
- **Kollisionsschutz rundum** (28.12., `rundum.py`): sperrt beim Fahren von Hand auch rückwärts und das Drehen, wenn dort eine Ecke
  anstossen würde. Die übrigen Richtungen bleiben frei. Joystick, Bildrand und Abstandskachel zeigen, was gesperrt ist.
  Ausschalten: System > Kollisionsschutz > «Auch hinten und beim Drehen sperren». Der LiDAR misst nur auf seiner Höhe, zuoberst am
  Fahrzeug: Niedrigere Hindernisse sieht er nicht. Automation, Rückkehr und Raum erfassen prüfen ihren Weg wie bisher selbst.
- **Neue Bedienoberfläche**, vor allem auf dem Handy (nächster Abschnitt).
- **Zuverlässigkeit (NF05):** Neustart nach Absturz, Taktwächter für die Regler, Betriebsbuch, «Fahrzeug ausschalten».
- **Videos (F08)** zusätzlich als MP4. **Kamera (F06)** belichtet im Dunkeln länger. **LiDAR (NF09)** mit Korrektur aus dem Massbandvergleich.

**Nur in der Simulation geprüft.** Der erste Test am Fahrzeug ist immer aufgebockt.

Alle Räder frei in der Luft, Hauptschalter in Griffnähe, auf dem Pi (die Regler dürfen auf ON bleiben):

    cd ~
    curl -fsSLO https://raw.githubusercontent.com/BSA-IDPA-Gruppe-1/idpa-bedieneinheit/abnahme/pi/abnahme.sh
    bash abnahme.sh

Läuft auf dem Pi schon ein früherer Stand von `abnahme.sh`, geht das Aktualisieren mit denselben Befehlen.

**Zurück zum Stand vor dem letzten Einspielen**, ohne Internet, Regler wieder ausgeschaltet. Nochmals aufrufen geht einen Schritt weiter zurück:

    cd ~
    bash zurueck.sh

Das holt Programm, App, Einstellungen und Autostart von vor dem Einspielen zurück. Der neue Stand bleibt in der Sicherung im
Ordner `neu` liegen. Geprüft mit `pi/tests/test_einspielen.sh` an einem nachgebauten Pi.

Das Skript fragt einmal, ob es den Knopf «Fahrzeug ausschalten» einrichten soll. Dafür braucht es das Passwort des Pi
einmal. Danach darf der Benutzer ohne Passwort nur herunterfahren und neu starten.

**Danach:**
1. Aufgebockt: vorwärts, rückwärts, drehen, Not-Stopp.
2. Abstand LiDAR-Mitte bis Kameraspitze und bis Heck messen, unter System > Kollisionsschutz eintragen.
3. Am Boden rund 1 m geradeaus fahren und anhalten. Ist der LiDAR verdreht, korrigiert das Programm die Ausrichtung und meldet es.
   Unter System > LiDAR Ausrichtung mit einem Karton vor dem Fahrzeug nachprüfen.
4. Am Boden den Knopf «Zurück zum Startpunkt» üben. Erst danach «Rückkehr bei Signalverlust» einschalten:
   Ohne Verbindung wirkt der Not-Stopp in der App nicht.
5. System > Abnahme.

`abnahme_einbau.py` enthält nur die Anschlüsse in `fahrzeug.py`. Pins, Drehrichtung und Kamera-Mitte des Pi bleiben.

# Glasscheiben (30.12.2026)

Am Fahrzeug am 30.12. um 13:38 im Keller gefahren: Glasscheibe selbst erkannt (1,0 m breit), einmal «Weg versperrt», danach weiter und
zurück zum Startpunkt, 69 m in 3 min 17 s. Knopf «Glas» und Einzeichnen in der Karte sind bisher nur in der Simulation getestet.

Bei der Testfahrt vom 30.12. in einem langen Gang hielt das Fahrzeug sechsmal vor der gleichen Glastür an und verlor dabei rund 80 s. In der
Aufzeichnung sieht man, warum: Der LiDAR sieht Glas nur aus der Nähe (bis etwa 65 cm) und nur dort, wo er fast senkrecht darauf schaut. Aus grösserem
Abstand schaut er hindurch, dann galt der Weg wieder als frei. Jetzt merkt sich das Programm Scheiben als Wände:

- **Von selbst:** Beim Vorbeifahren sieht der LiDAR nur einen Fleck der Scheibe und gleich daneben hindurch. Eine Wand gäbe auch schräg ein Echo, ein
  Bein ist gewölbt. Sagen vier von sechs Umdrehungen das Gleiche, gilt es als Glas. Klappt das nicht, gilt es spätestens beim zweiten Anhalten an der
  gleichen Stelle als Glas. Beim ersten Mal fragt die App: «Steht hier eine Glasscheibe?»
- **Knopf «Glas»** (während der Fahrt neben «Stoppen», davor im Blatt «Raum erfassen»): Das Fahrzeug hält an und wartet. Man wählt, wie weit die Scheibe
  von der Kameraspitze entfernt ist, danach fährt es weiter. Richtung und Breite findet es selbst: parallel zu den Wänden, bis zum Rahmen.
- **In der Karte:** LiDAR > Glasscheibe markieren, beide Enden antippen. Geht in der Live-Ansicht und in der Gesamtkarte, auch vor der Fahrt.
- **Löschen:** «Rückgängig» gleich danach, später die hellblaue Linie in der Karte antippen. Dann schaut es dort doch noch nach, auch wenn es schon auf
  dem Heimweg ist.

Was der LiDAR hinter einer Scheibe sieht, zählt nicht zum Raum, weder in der Karte noch bei der Bodenfläche. In allen Karten und Berichten ist sie hellblau
eingezeichnet (CSV: Zeile `# Glas`, DXF: Ebene GLAS). Rückkehr und Automation halten sich auch daran, beim Fahren von Hand ändert sich nichts. Trägt man
das Fahrzeug an einen anderen Ort oder startet das Programm neu, sind die Scheiben vergessen.

**Grenzen:** Von einer sehr breiten Glasfront merkt es sich zuerst höchstens 1,5 m auf jeder Seite, den Rest beim Weiterfahren. Steht bei einer
zweiflügligen Glastür ein Flügel offen und ist der Pfosten sehr schmal, kann die Scheibe über die Öffnung reichen: dann löschen und in der Karte
einzeichnen. Bei seitlicher Anfahrt sieht der LiDAR Glas manchmal gar nicht, dann berührt es die Scheibe leicht. Hilfreich ist immer ein Streifen Papier auf
15 bis 30 cm Höhe.

In der Simulation (Gang mit Glastür in der Wand): 264 s und unvollständig ohne die Neuerung, 85 s mit dem Knopf, 76 s von selbst. Geprüft mit
`tests/test_glas.py` und `tests/test_glas_app.py`. Zum Üben mit dem Knopf: `python3 pi/simulation/echtzeit.py ~/fahrzeug.py glasgang --glas-zeigen`.

# Flüssig selbst fahren (30.12.2026)

Am Fahrzeug am 30.12. zweimal im Keller gefahren (11:45 und 13:38), beim zweiten Mal 89 s ohne Verbindung.

Grundlage ist der Test vom 29.12. in einem rund 30 m langen Kellergang, ausgewertet aus den vier Fahrten `erkundung_20261229_*.csv`:

| Beobachtet | Ursache | Neu |
|---|---|---|
| Fuhr schnell und ruckelte | Das beim Einmessen geschätzte Gas war fast doppelt so hoch wie nötig, und der Regler durfte es nur wenig senken. Es fuhr im Mittel 0,9 und höchstens 1,4 statt 0,45 m/s und bremste immer wieder ab | Lernt beim Fahren laufend, wie viel Tempo wie viel Gas gibt. Fährt sanft an, bremst rechtzeitig |
| Brauchte lange, obwohl der Gang gerade ist | Hielt an jedem Messpunkt an und plante im Stand | Misst alle 0,1 s während der Fahrt, plant unterwegs weiter und hält nur, wo es wenden muss |
| Fuhr nicht gerade | Steuerte den nächsten Punkt an, bei jedem neuen Plan einen anderen | Folgt einer Linie in der Mitte des freien Wegs und schaut dabei voraus |
| Rückkehr rückwärts, sehr langsam, alle 20 cm hin und her | Fuhr die aufgezeichnete Spur Punkt für Punkt rückwärts ab | Wendet und fährt vorwärts in einem Zug, die Umwege lässt es weg |
| Verbindung weg: von vorne beginnen | Hielt an, nach 10 s war die Freigabe weg. Zwei von vier Fahrten brachen so ab | Fährt weiter, misst fertig, kehrt zum Start zurück und speichert die Karte |
| Karte am Ende des Gangs unvollständig | Höchstens 20 m vom Start | 30 m, einstellbar bis 45 m |

**Ohne Verbindung:**
- Gilt für Raum erfassen, Automation und Rückkehr. Von Hand hält das Fahrzeug weiterhin nach 0,5 s an.
- **Der Not-Stopp in der App erreicht das Fahrzeug dann nicht.** Er wirkt erst, wenn die Verbindung wieder da ist. Sofort anhalten geht nur am
  Hauptschalter. Jemand bleibt darum in der Nähe. Die App zeigt das auch so an.
- Am Schluss bleibt es stehen und hebt die Freigabe auf. Meldet sich inzwischen ein anderes Gerät, kann es mit Joystick oder Stopp übernehmen.
- Ausschalten: System > Einstellungen > Fahren > «Selbständiges Fahren ohne Verbindung fortsetzen». Dann hält es an und bricht nach 10 s ab.

Dreht das Fahrzeug 10 s lang nur die Räder, bricht es ab und meldet, dass es feststeckt.

Zum Ausprobieren ohne Fahrzeug: `python3 pi/simulation/echtzeit.py ~/fahrzeug.py keller` und http://127.0.0.1:8110 öffnen. Das ganze Programm mit App
läuft dann in einem simulierten Raum. Geprüft wird das Verhalten ohne Verbindung mit `tests/test_ohne_verbindung.py`.

# Neue Bedienoberfläche, vor allem Handy (23.12.2026), nur in der Simulation getestet

Geändert sind nur `app.js`, `app.css` und `index.html`. `fahrzeug.py` und das Fahren (Sendetakt, Watchdog) bleiben gleich.

- **Handy hoch:** Bild, Freigabe, Joystick, Tempo, Foto, Video und Marke passen ohne Scrollen auf den Bildschirm.
  Seltene Funktionen liegen im Blatt «Mehr», alle Messwerte im Blatt «Fahrzeugstatus» (Zustand oben links antippen).
  Blätter schliessen durch Herunterziehen, Tippen daneben oder das Kreuz. Der Not-Stopp bleibt immer frei.
- **Handy quer:** Bild über den ganzen Bildschirm, Joystick links, Knöpfe rechts, Bereiche über den Menüknopf.
- **System:** Karten auf dem Handy zuklappbar.
- **Drehen des Handys beim Fahren** hält das Fahrzeug an, weil der Joystick danach an anderer Stelle liegt.
- **Flüssiger:** Es wird nur neu gezeichnet, was sich ändert. Gemessen in Chrome mit 4× gebremstem Prozessor, 390×664:
  Rechenzeit beim Fahren 867 auf 378 ms pro Sekunde, Ansicht LiDAR 42 auf 60 Bilder pro Sekunde.

Kommt mit `abnahme.sh` (siehe oben) auf den Pi. Nur die Oberfläche ohne den Rest bringt `handy.sh` aus dem Zweig `handy-ui`.

Fernmodus-Seite nach einer Änderung an den drei Dateien neu bauen: `python3 pi/fernseite_bauen.py index.html pi index.html`.
Fernmodus: https://bsa-idpa-gruppe-1.github.io/idpa-bedieneinheit/ (seit 23.12.2026 mit dieser Ansicht)

Für neue Karten und Dialoge in `app.js`: `klappbar(karte)` macht eine Karte im Bereich System zuklappbar,
`dialogAnmelden(schleier)` meldet einen später eingesetzten Dialog an. Leisten gehören als `.leiste` in `#stapel`.

# Raum selbst erfassen, Version 3 (30.12.2026)

Seit Version 2 steht sie in einer eigenen Datei `erkundung.py`. Version 2.1 kam nach dem Test im langen Gang am 23.12. dazu, Version 3 nach dem
Test im Keller am 29.12. (siehe «Flüssig selbst fahren» oben).

## Einspielen

Version 3 kommt nur mit dem gemeinsamen Stand über `abnahme.sh` (oben), sie braucht die anderen neuen Dateien. Der folgende Befehl bringt die
ältere Version 2.1 einzeln auf den Pi:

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

1. Einmessen: Fahrtrichtung, nötiges Gas und Zug zur Seite. Dann Startplatz messen. Mit den Rädern in der Luft bricht es hier ab.
2. Ein Raster merkt sich, was frei, belegt oder unbekannt ist. Aus allen offenen Stellen entsteht der kürzeste
   Rundweg zurück zum Start.
3. Fährt bis 45 cm/s (Einstellung «Tempo der Erkundung» 25 %) und hält 11 cm vor einem Hindernis. Es misst während der Fahrt und plant den
   nächsten Abschnitt, bevor der letzte zu Ende ist. In engen Lücken rangiert es.
4. **Fertig**, wenn keine offene Stelle mehr da ist, die sich lohnt: ab 35 cm Breite und höchstens 6 m Umweg (bei
   breiteren Stellen mehr, ab 1,2 m immer). Sonst spätestens nach 25 Standorten oder 15 min. Dann zurück zum Start.
5. Ohne Verbindung fährt es weiter und macht fertig.

## Gesamtkarte einer Fahrt

Am Schluss, auch nach einem Abbruch ab einem halben Meter Weg, steht im Datenordner und damit in der App unter «Einsätze», «Ohne Einsatz», zuoberst:

- `raumkarte_<Datum_Uhrzeit>.png`: Bild mit Boden, Wänden, gefahrenem Weg, Standorten und Massstab
- `.pdf`: Grundriss im Massstab mit Massen, in der App mit «Messen» ausmessbar
- `.svg` und `.dxf`: Vektorgrafik und CAD (Meter), `.csv`: alle Wandpunkte

Während und nach der Fahrt gibt es das gleiche Bild auch im Reiter LiDAR unter Export «PNG». In der LiDAR-Ansicht zeigt
«Gesamtkarte» sie live. Die Einzelkarten `lidar_karte_*` entstehen beim selbständigen Fahren nicht mehr.
Zum Nachschauen schreibt jeder Lauf `erkundung_<Datum>.csv` (Lage, Abstände, Reglerwerte alle 0,2 s).

## Neue Einstellungen

- Kollisionsschutz: «Abstand LiDAR-Mitte bis Front» und «bis Heck». 0 heisst Schätzung aus Fotos (23 und 15 cm).
  **Bitte einmal nachmessen und eintragen.**
- Fahren: «Erkundung höchstens» (25 Standorte), «Erkundung vom Startpunkt höchstens» (30 m, bis am 29.12. 20 m).
- Fahren: «Geradeaus-Korrektur vorwärts» und «rückwärts». Setzt die Erkundung selbst, minus heisst links weniger Gas.
- «Abstand vorne» und die Kollisionssperre zählen auch beim Fahren von Hand ab der Kameraspitze. Die angezeigten
  Werte sind darum rund 23 cm kleiner als vor Version 2.

## Grenzen

- Der LiDAR misst nur in einer Ebene, rund 23 cm über dem Boden. Alles, was niedriger ist (Schuhe, Kabel,
  Schwellen), bemerkt das Fahrzeug erst beim Anstossen. Es setzt dann zurück und merkt sich die Stelle. Für Glas siehe «Glasscheiben».
- **Treppen und Absätze erkennt es nicht.** Mit 30 m Reichweite kommt es weit: Treppen und offene Türen mit etwas mindestens 25 cm Hohem
  versperren (Karton, Tasche, Stuhl quer) oder die Reichweite kleiner stellen. Jemand bleibt dabei, auch weil ohne Verbindung nur der
  Hauptschalter hilft.
- Zum Start braucht es rundum rund 30 cm Platz.

## Tests

Version 3 ist in der Simulation geprüft und fuhr am 30.12. zweimal am Fahrzeug. Die Simulation verwendet die Motorwerte aus der Aufzeichnung vom
29.12. im Keller: Tempo 3300 mm/s x (Gas - 0,078), Drehen am Ort 500 Grad/s x (Gas - 0,13).

    python3 pi/simulation/testfahrt.py ~/fahrzeug.py langgang        # eine Fahrt mit Kartenbild
    python3 pi/simulation/testfahrt.py ~/fahrzeug.py --faelle        # schwierige Fälle
    python3 pi/simulation/testfahrt.py ~/fahrzeug.py --zufall 28     # Zufallsfahrten
    python3 pi/simulation/echtzeit.py ~/fahrzeug.py keller           # in Echtzeit mit App im Browser

Zufallsfahrten (7 Räume, Motoren halb bis doppelt so stark wie gemessen oder ganz andere, Zug bis 16 % nach links oder rechts, LiDAR beliebig
verdreht): 140 von 140 ohne Kontakt, vollständig und wieder am Start. In einer Reihe mit Motoren bis 3,7-mal so stark wie gemessen waren es 52 von 56,
sonst stiess es an oder verlor die Orientierung und brach ab. Schwierige Fälle:

| Fall | Standorte | Wände erfasst | Kontakte | vom Start | Dauer |
|---|---|---|---|---|---|
| Langer Gang, 31 m | 9 | 100 % | 0 | 1 cm | 143 s |
| Langer Gang, zieht stark nach links | 12 | 100 % | 0 | 0 cm | 153 s |
| Langer Gang, LiDAR rutscht nach 40 s um 17 Grad | 11 | 100 % | 0 | 1 cm | 147 s |
| Verbindung alle 6 s für 0,8 s weg | 2 | 97 % | 0 | 2 cm | 30 s |
| Verbindung alle 25 s für 4 s weg | 1 | 91 % | 0 | 3 cm | 30 s |
| Verbindung länger als 10 s weg | 1 | 91 % | 0 | 3 cm | 30 s |
| LiDAR alle 9 s für 1,5 s weg | 2 | 96 % | 0 | 2 cm | 34 s |
| LiDAR fällt ganz aus | 0 | 0 % | 0 | 0 cm | 19 s |
| LiDAR rutscht nach 15 s um 25 Grad | 3 | 98 % | 0 | 1 cm | 38 s |
| Person läuft durch das Zimmer | 3 | 98 % | 0 | 1 cm | 34 s |
| Schwarze Möbel, schlechter LiDAR | 5 | 95 % | 0 | 1 cm | 74 s |
| Vollgestellt | 4 | 97 % | 0 | 2 cm | 87 s |
| Start quer in einer 45-cm-Lücke | 5 | 99 % | 0 | 8 cm | 102 s |
| Teppich, braucht viel Kraft | 2 | 97 % | 0 | 2 cm | 43 s |
| Motoren sehr langsam | 1 | 88 % | 0 | 4 cm | 80 s |
| Motoren sehr schnell | 3 | 97 % | 0 | 4 cm | 35 s |
| Eine Seite 25 % schwächer | 2 | 96 % | 0 | 0 cm | 35 s |
| Glastür | 2 | 98 % | 3 | 1 cm | 65 s |
| Dinge unter der LiDAR-Ebene | 2 | 100 % | 2 | 1 cm | 61 s |
| Rechenverzug 0,25 s | 2 | 97 % | 0 | 0 cm | 34 s |

Bei «LiDAR fällt ganz aus» soll es abbrechen, das tut es. Die Kontakte bei Glas und tiefen Dingen sind die beschriebenen Grenzen.

Rückkehr nach Fahrten von Hand (12 Fahrten bis 20 m, mit neuem Hindernis, Person und Unterbruch): 0 bis 4 cm neben dem Start, 9,5 m in 28 s,
19,5 m in 44 s. In einem Rohr, in dem es nicht wenden kann, fährt es rückwärts und streifte dabei je einmal leicht die Wand.