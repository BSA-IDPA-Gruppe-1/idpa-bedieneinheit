# Kamera-Joystick auf den Pi bringen (12.12.2026)

Auf dem Pi (Remote Shell) tippen:

    cd ~
    curl -fsSLO https://raw.githubusercontent.com/BSA-IDPA-Gruppe-1/idpa-bedieneinheit/main/pi/einspielen.sh
    bash einspielen.sh

Das Skript legt eine Sicherung `~/sicherung_<Datum>_kamjoy` an, prüft zuerst, ob der Patch passt,
und fragt vor jedem Schritt (Dateien ersetzen, Hardware-PWM in config.txt, Neustart).

# Lenkung feiner machen (21.12.2026)

Problem: Mit dem Joystick fuhr das Fahrzeug nur geradeaus, drehte um eine Seite (bei etwa 45°)
oder auf der Stelle, und das holprig. Grund: Bei der Panzerlenkung steht die innere Seite schon
bei 45° Ausschlag still, und kleine Reglerwerte reichen nicht, damit die Motoren anlaufen.

Änderung in `fahrzeug.py` (nur `mischung()`, `Regler.takt()` und zwei neue Einstellungen):

| Einstellung (App, Einstellungen → Fahren) | Standard | Wirkung |
|---|---|---|
| Lenkdämpfung beim Fahren | 80 % | Je weiter der Joystick nach vorne zeigt, desto schwächer lenkt er. Ganz seitlich dreht er weiterhin voll auf der Stelle. |
| Anlaufwert der Motoren | 8 % | Eine Seite, die fahren soll, bekommt mindestens 8 % (1540 us), damit sie nicht stehen bleibt. |

Im Simulationsmodus bei 30 % Tempo, links / rechts:

| Joystick | vorher | nachher |
|---|---|---|
| 20° | 29 / 24 % | 27 / 26 % |
| 45° | 28 / 0 % | 20 / 8 % |
| 60° | 28 / −16 % | 19 / −8 % |
| 90° | 30 / −30 % | 30 / −30 % |

Auf dem Pi (Remote Shell) tippen:

    cd ~
    curl -fsSLO https://raw.githubusercontent.com/BSA-IDPA-Gruppe-1/idpa-bedieneinheit/main/pi/lenkung_einspielen.py
    python3 lenkung_einspielen.py

Das Skript sucht `fahrzeug.py` (zuerst `/home/niklas/fahrzeug.py`), legt eine Sicherung
`fahrzeug_sicherung_<Datum>_vor_lenkung.py` daneben an und ändert nichts, wenn eine Stelle nicht
genau passt. Danach `fahrzeug.py` neu starten. Zuerst aufgebockt testen.

Feineinstellen ohne Code: Kurven zu träge → Lenkdämpfung tiefer (z. B. 50 %).
Eine Seite läuft bei kleinem Ausschlag nicht an → Anlaufwert 10 bis 12 %.
Die Änderungen als Diff: `lenkung.patch`. Getestet nur im Simulationsmodus, nicht am Fahrzeug.

# Freigabe nach Signalverlust (21.12.2026)

Problem: Verlor das Steuergerät die Verbindung (Signalverlust), gehörte die Freigabe weiter diesem
Gerät. Ein anderes Gerät (oder dieselbe Bedieneinheit nach dem Neuladen) sah «Sperren», seine
Fahrbefehle wurden aber verworfen. Das Fahrzeug reagierte nicht, bis jemand den Not-Stopp drückte.

Neu: Ist das Steuergerät nach einem Signalverlust länger als 10 s weg (`STEUERGERAET_HALTEN`),
hebt `fahrzeug.py` die Freigabe auf. Die App zeigt «Steuergerät getrennt, Freigabe aufgehoben»
und wieder den Freigabe-Schieber. Jedes Gerät mit PIN kann neu freigeben. Kommt das Steuergerät
innerhalb der 10 s zurück, fährt es wie bisher weiter. Die Rückkehrfunktion F02 (falls später
eingeschaltet) wird dabei nicht abgebrochen.

Auf dem Pi (Remote Shell) tippen, unabhängig davon, ob die Lenkung schon eingespielt ist:

    cd ~
    curl -fsSLO https://raw.githubusercontent.com/BSA-IDPA-Gruppe-1/idpa-bedieneinheit/main/pi/freigabe_einspielen.py
    python3 freigabe_einspielen.py

Danach `fahrzeug.py` neu starten. Diff: `freigabe.patch`. Getestet im Simulationsmodus.
