# Kamera-Joystick auf den Pi bringen (12.12.2026)

Auf dem Pi (Remote Shell) tippen:

    cd ~
    curl -fsSLO https://raw.githubusercontent.com/BSA-IDPA-Gruppe-1/idpa-bedieneinheit/main/pi/einspielen.sh
    bash einspielen.sh

Das Skript legt eine Sicherung `~/sicherung_<Datum>_kamjoy` an, prüft zuerst, ob der Patch passt,
und fragt vor jedem Schritt (Dateien ersetzen, Hardware-PWM in config.txt, Neustart).

# Feiner fahren (21.12.2026)

Am Fahrzeug fuhr der Joystick nur geradeaus, um eine Seite (bei etwa 45°) oder auf der Stelle,
dazu holprig. Ausserdem waren 25 % und 60 % Tempo gleich schnell: Der Regler QuicRun 1060
erreicht sein Vollgas schon bei rund 25 % des RC-Signals (1625 us). Der ganze nutzbare Bereich
lag also im ersten Viertel, darum gab es praktisch nur «steht» oder «volle Kraft».

`fahren_einspielen.py` baut drei Änderungen in `fahrzeug.py` ein (Diff: `fahren.patch`):

| Änderung | Einstellung in der App (Einstellungen → Fahren) | Standard |
|---|---|---|
| Regler-Kennlinie: Tempo und Joystick werden auf den echten Bereich des Reglers verteilt | «Anlaufwert der Regler» und «Regler voll bei» | 5 % (1525 us) und 25 % (1625 us) |
| Lenkdämpfung: je weiter nach vorne, desto sanfter die Kurve; ganz seitlich dreht er voll | «Lenkdämpfung beim Fahren» | 80 % |
| Freigabe nach Signalverlust: Steuergerät länger als 10 s weg → Freigabe aufgehoben, neu freigeben | – | – |

Dazu sinkt die Neutralschwelle von 4 % auf 1 %, damit auch kleine Joystick-Ausschläge ankommen.
Die Prozentanzeige «Antrieb» in der App zeigt jetzt den Anteil des nutzbaren Bereichs.

Im Simulationsmodus, Tempo 60 %, Joystick nach vorne: 20 % → 1526 us, 50 % → 1538 us,
70 % → 1552 us, 100 % → 1585 us. Tempo 10 / 25 / 40 / 60 % bei vollem Joystick:
1535 / 1550 / 1565 / 1585 us. Nicht mehr alle Tempi gleich schnell.

Auf dem Pi (Remote Shell):

    cd ~
    curl -fsSLO https://raw.githubusercontent.com/BSA-IDPA-Gruppe-1/idpa-bedieneinheit/main/pi/fahren_einspielen.py
    python3 fahren_einspielen.py --pruefen     # nur prüfen
    python3 fahren_einspielen.py               # einbauen, mit Sicherung

Danach `fahrzeug.py` neu starten und **beide Regler aus- und wieder einschalten** (sie lernen
Neutral beim Einschalten). Zuerst aufgebockt testen.

Feineinstellen ohne Code:
- Motoren drehen bei wenig Joystick noch nicht → «Anlaufwert» höher (z. B. 7 %).
- Schon unterhalb von «Tempo höchstens» kein Unterschied mehr → «Regler voll bei» tiefer.
- Höchsttempo zu tief → «Tempo höchstens» auf 80 bis 100 % (das sind jetzt Prozent des
  nutzbaren Bereichs, nicht mehr des RC-Signals).
- Kurven zu träge → «Lenkdämpfung» tiefer (z. B. 50 %).

Getestet im Simulationsmodus, nicht am Fahrzeug.
