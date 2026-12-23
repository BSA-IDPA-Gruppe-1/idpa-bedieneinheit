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
   selbst. Nochmals drücken (gelb), Joystick oder Not-Stopp: sofort Stopp.
   - Ablauf je Standort: stillstehen, Karte messen (50 Umdrehungen), Standort in die Gesamtkarte
     einpassen, nächste Richtung wählen: 24 Richtungen (alle 15°), ein 50 cm breiter Streifen muss
     frei sein (40 cm Abstand bleibt) und das Ziel mindestens 50 cm von allen bisherigen Standorten
     liegen. Bevorzugt: weit weg vom Bisherigen, viel Platz, wenig drehen.
   - Ortung: Nach jedem Drehen misst das Fahrzeug mit einem Scan an der Gesamtkarte nach, wo es
     wirklich steht, und dreht bei mehr als 8° Abweichung nach. Dabei lernt es, wie stark es im
     Vergleich zur Fahrspur wirklich dreht («Drehfaktor» im Fahrprotokoll).
   - Fahren bis 80 cm, Hindernis vorne unter 35 cm: anhalten und dort messen.
   - Schluss: keine neue freie Richtung, 10 Standorte oder 15 min. Dann Rückweg über die besuchten
     Standorte, vor jeder Etappe geortet (abschaltbar). Ist der Rückweg 8 s blockiert, nimmt es den
     nächsten Standort.
   - Abbruch auch bei Signalverlust (App offen lassen) und ohne LiDAR.
   - Einstellungen → Fahren: «Tempo der Erkundung» (25 %), «Erkundung höchstens» (10 Standorte),
     «Nach der Erkundung zum Startpunkt» (an).
   - Simulation (`erkundung_simtest.py`, läuft auch auf dem Pi neben dem echten Programm):
     ohne Fahrfehler 10 von 10 Standorten eingepasst, 4 cm vom Startpunkt. Mit Fahrfehlern (dreht
     nur 70 %, fährt nur 85 % der Schätzung): 9 von 10 eingepasst, Drehfaktor 0,71 gelernt,
     12 cm vom Startpunkt.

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
`fahrzeug.py` neu. Fernmodus zum Testen: https://bsa-idpa-gruppe-1.github.io/idpa-bedieneinheit/neu/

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

**Sicherheit:** nur mit Freigabe und LiDAR. Joystick, Stopp, Not-Stopp und Signalverlust brechen sofort ab
(Ausnahme: Rückkehr). App offen und im Vordergrund lassen. Der LiDAR sieht nur eine Ebene: Treppen, Kabel und
Gegenstände darüber oder darunter erkennt er nicht.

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

Fernmodus: https://bsa-idpa-gruppe-1.github.io/idpa-bedieneinheit/auto/

# Abnahme und neuster Stand (23.12.2026)

`abnahme.sh` bringt den ganzen neusten Stand auf den Pi. Fehlen «Flüssiger fahren» oder «Automation» noch, kommen
sie gleich mit, `fluessig.sh`, `automation.sh` und `erkundung.sh` braucht es dann nicht mehr. Das Skript baut alles zuerst in einer
Kopie ein, lässt sie ohne Motoren kurz laufen und ersetzt erst danach die Dateien. Passt etwas nicht, ändert es nichts.

**Neu:**
- **Abnahme** (System > Abnahme): führt durch die 19 Tests aus dem Pflichtenheft, misst mit, schreibt das Testprotokoll
  (Drucken, CSV, LaTeX, ZIP mit Fotos).
- **Grundriss (F07):** Wände und Raummasse aus dem LiDAR, Plan als PDF im Massstab.
- **Rückkehr (F02):** fährt mit dem LiDAR denselben Weg rückwärts zurück, ohne zu wenden. Kommt die Verbindung wieder,
  fährt es weiter, bis jemand übernimmt.
- **Raum selbst erfassen, Version 2** (`erkundung.py`, unverändert aus dem Zweig `erkundung-2`): misst die LiDAR-Ausrichtung
  selbst ein, zählt Abstände ab der Kameraspitze. Neu im Zusammenspiel: Reisst die Verbindung ab und ist F02 eingeschaltet,
  oder wird der Akku tief, endet die Erfassung und das Fahrzeug fährt heim.
- **Warnung bei verdrehtem LiDAR** ab 15°, auch beim Fahren von Hand.
- **Neue Bedienoberfläche**, vor allem auf dem Handy (nächster Abschnitt).
- **Zuverlässigkeit (NF05):** Neustart nach Absturz, Taktwächter für die Regler, Betriebsbuch, «Fahrzeug ausschalten».
- **Videos (F08)** zusätzlich als MP4. **Kamera (F06)** belichtet im Dunkeln länger. **LiDAR (NF09)** mit Korrektur aus dem Massbandvergleich.

**Nur in der Simulation geprüft.** Der erste Test am Fahrzeug ist immer aufgebockt.

Fahrzeug aufgebockt, beide Regler ausgeschaltet, auf dem Pi:

    cd ~
    curl -fsSLO https://raw.githubusercontent.com/BSA-IDPA-Gruppe-1/idpa-bedieneinheit/abnahme/pi/abnahme.sh
    bash abnahme.sh

Das Skript fragt einmal, ob es den Knopf «Fahrzeug ausschalten» einrichten soll. Dafür braucht es das Passwort des Pi
einmal. Danach darf der Benutzer ohne Passwort nur herunterfahren und neu starten.

**Danach:**
1. Aufgebockt: vorwärts, rückwärts, drehen, Not-Stopp.
2. Abstand LiDAR-Mitte bis Kameraspitze und bis Heck messen, unter System > Kollisionsschutz eintragen.
3. LiDAR-Ausrichtung einmessen: «Raum selbst erfassen» starten, es fährt zuerst 20 cm vor und zurück. Nur in Räumen ohne Treppe.
4. Am Boden den Knopf «Zurück zum Startpunkt» üben. Erst danach «Rückkehr bei Signalverlust» einschalten:
   Ohne Verbindung wirkt der Not-Stopp in der App nicht.
5. System > Abnahme.

`abnahme_einbau.py` enthält nur die Anschlüsse in `fahrzeug.py`. Pins, Drehrichtung und Kamera-Mitte des Pi bleiben.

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
Testseite: https://bsa-idpa-gruppe-1.github.io/idpa-bedieneinheit/handy/

Für neue Karten und Dialoge in `app.js`: `klappbar(karte)` macht eine Karte im Bereich System zuklappbar,
`dialogAnmelden(schleier)` meldet einen später eingesetzten Dialog an. Leisten gehören als `.leiste` in `#stapel`.
