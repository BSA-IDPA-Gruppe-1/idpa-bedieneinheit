#!/usr/bin/env python3
"""Akku-Schätzung (Restlaufzeit) in fahrzeug.py und die App einbauen.

IDPA Gruppe 1, 21.12.2026. Aufruf im Ordner /home/niklas:
    python3 akku.py fahrzeug.py static/app.js static/index.html

Es gibt keinen Messeingang für die Akkuspannung. Das Programm rechnet darum den
Verbrauch hoch: Grundlast (Pi, Kamera, LiDAR, IR LEDs, Servos) immer, dazu die
Motorleistung je nach tatsächlichem Gas der beiden Regler. «Akku geladen» setzt auf
100 % zurück. Der Stand liegt in ~/erkundung/akku.json und übersteht Neustarts.

Ändert eine Datei nur, wenn jede Stelle genau einmal gefunden wird.
"""
import re
import sys

# ---------------------------------------------------------------------------
# fahrzeug.py
# ---------------------------------------------------------------------------

PY_KONST = '''
# ---------- Akku-Schätzung (kein Messeingang, nur gerechnet) ----------
# Annahmen, in der App unter System > Akku anpassbar:
#   Akku Hacker TF ECO-X 2400-3S: 2400 mAh, 11,1 V, also 26,6 Wh. Nutzbar 80 %,
#   damit die LiPo-Zellen nicht tiefentladen werden (Regler schalten erst bei 9,75 V ab).
#   Grundlast ab Akku rund 10 W: Pi 5 mit WLAN und Livebild 5,5 W, Kamera 0,5 W,
#   2 IR LEDs 2 W (im Dunkeln an), LiDAR D500 1,5 W, Servos in Ruhe 0,1 W,
#   2 Regler 0,4 W, geteilt durch rund 85 % Wirkungsgrad des UBEC.
#   Motoren bei Vollgas rund 40 W: 6 x JGA25-370 mit je etwa 0,6 A bei 11,1 V auf dem Boden.
#   Dazwischen wächst die Motorleistung mit dem Gas (halbes Gas, halbe Leistung).
#   Drehen auf der Stelle braucht mehr (Räder rutschen seitlich): Zuschlag 50 %.
AKKU_KAPAZITAET_MAH = 2400
AKKU_SPANNUNG_V = 11.1
AKKU_NUTZBAR = 80              # % der Nennkapazität
AKKU_GRUNDLAST_W = 10.0
AKKU_MOTOREN_W = 40.0          # alle 6 Motoren bei Vollgas
AKKU_DREHZUSCHLAG = 1.5
AKKU_MITTEL_S = 120.0          # s: über so lange wird die Leistung für die Restzeit gemittelt
AKKU_SPEICHERN_S = 10.0        # s: so oft wird der Stand auf die microSD geschrieben
AKKU_DATEI = DATENORDNER.parent / "akku.json"
'''

PY_SCHEMA = (
    '    "akku_kapazitaet_mah": (AKKU_KAPAZITAET_MAH, 500, 10000, 100, "Kapazität", "mAh", "Akku"),\n'
    '    "akku_spannung_v": (AKKU_SPANNUNG_V, 3.7, 25.0, 0.1, "Nennspannung", "V", "Akku"),\n'
    '    "akku_nutzbar": (AKKU_NUTZBAR, 50, 100, 5, "Nutzbar", "%", "Akku"),\n'
    '    "akku_grundlast_w": (AKKU_GRUNDLAST_W, 2.0, 30.0, 0.5, "Grundlast (Pi, Kamera, LiDAR, LEDs)", "W", "Akku"),\n'
    '    "akku_motoren_w": (AKKU_MOTOREN_W, 5.0, 150.0, 1.0, "Motoren bei Vollgas", "W", "Akku"),\n'
)

PY_KLASSE = '''

class Akku:
    """Schätzt den Akkustand aus dem Verbrauch seit dem letzten Laden.

    Leistung = Grundlast + Motoren bei Vollgas x mittleres Gas der beiden Regler
    (beim Drehen auf der Stelle mal AKKU_DREHZUSCHLAG). Verbrauch = Leistung x Zeit.
    """

    def __init__(self, datei=None):
        self.datei = datei or AKKU_DATEI
        self.lock = threading.Lock()
        self.verbraucht_wh = 0.0
        self.geladen_am = None
        self.leistung_w = None         # gleitendes Mittel für die Restzeit
        self.fehler = None
        self._geaendert = False
        self._laden()
        threading.Thread(target=self._speicher_schleife, daemon=True).start()

    def _laden(self):
        try:
            daten = json.loads(self.datei.read_text(encoding="utf-8"))
            wh = float(daten.get("verbraucht_wh", 0.0))
            if math.isfinite(wh) and wh >= 0:
                self.verbraucht_wh = wh
            if isinstance(daten.get("geladen_am"), str):
                self.geladen_am = daten["geladen_am"]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, AttributeError) as e:
            self.fehler = "Akkustand nicht lesbar, beginnt bei 100 %: " + str(e)

    def speichern(self):
        with self.lock:
            inhalt = {"verbraucht_wh": round(self.verbraucht_wh, 4), "geladen_am": self.geladen_am}
            self._geaendert = False
        try:
            self.datei.parent.mkdir(parents=True, exist_ok=True)
            neu = self.datei.with_suffix(".neu")
            with open(neu, "w", encoding="utf-8") as f:
                json.dump(inhalt, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(neu, self.datei)
            self.fehler = None
        except OSError as e:
            self.fehler = "Akkustand nicht gespeichert: " + str(e)

    def _speicher_schleife(self):
        while True:
            time.sleep(AKKU_SPEICHERN_S)
            if self._geaendert:
                self.speichern()

    @staticmethod
    def leistung(links, rechts):
        """Leistung in W aus dem Gas beider Seiten (-1 ... 1, positiv vorwärts)."""
        gas = (abs(links) + abs(rechts)) / 2
        motoren = konfig["akku_motoren_w"] * gas
        if links * rechts < 0:
            motoren *= AKKU_DREHZUSCHLAG
        return konfig["akku_grundlast_w"] + motoren

    def takt(self, dt, links, rechts):
        p = self.leistung(links, rechts)
        with self.lock:
            self.verbraucht_wh += p * dt / 3600.0
            if self.leistung_w is None:
                self.leistung_w = p
            else:
                self.leistung_w += min(1.0, dt / AKKU_MITTEL_S) * (p - self.leistung_w)
            self._geaendert = True

    def geladen(self):
        with self.lock:
            self.verbraucht_wh = 0.0
            self.geladen_am = datetime.now().isoformat(timespec="seconds")
            self._geaendert = True
        self.speichern()

    @staticmethod
    def nutzbar_wh():
        return (konfig["akku_kapazitaet_mah"] / 1000.0 * konfig["akku_spannung_v"]
                * konfig["akku_nutzbar"] / 100.0)

    def stand(self, tempo=None):
        grund = konfig["akku_grundlast_w"]
        nutzbar = self.nutzbar_wh()
        with self.lock:
            verbraucht = self.verbraucht_wh
            mittel = max(grund, self.leistung_w or grund)
        rest = max(0.0, nutzbar - verbraucht)
        fahrt = grund + konfig["akku_motoren_w"] * (tempo if tempo is not None else konfig["tempo_max"])
        return {
            "prozent": int(round(100.0 * rest / nutzbar)) if nutzbar > 0 else 0,
            "rest_min": int(rest / mittel * 60),           # bei der Fahrweise der letzten Minuten
            "rest_stand_min": int(rest / grund * 60),       # nur stehen, Kamera und LiDAR an
            "rest_fahrt_min": int(rest / fahrt * 60),       # Dauerfahrt geradeaus mit dem aktuellen Tempo
            "leistung_w": round(mittel, 1),
            "verbraucht_wh": round(verbraucht, 2),
            "nutzbar_wh": round(nutzbar, 1),
            "geladen_am": self.geladen_am,
            "fehler": self.fehler,
        }
'''

PY_API = (
    '                elif pfad == "/api/akku":\n'
    '                    if daten.get("aktion") != "geladen":\n'
    '                        raise ValueError("Unbekannte Aktion")\n'
    '                    steuerung.akku.geladen()\n'
    '                    steuerung.protokoll.schreiben("Akku geladen, Schätzung auf 100 %", steuerung)\n'
)

PY_AENDERUNGEN = [
    ("Konstanten", r'(?m)^(KONFIG_DATEI = DATENORDNER\.parent / "einstellungen\.json"\n)',
     lambda m: m.group(1) + PY_KONST, 1),
    ("Einstellungen", r'(?m)^(    "lidar_uhrzeigersinn": \(.*\n)', lambda m: m.group(1) + PY_SCHEMA, 1),
    ("Klasse Akku", r"(?m)^(konfig = Konfig\(\)\n)", lambda m: m.group(1) + PY_KLASSE, 1),
    ("Steuerung Start", r"(?m)^(        self\.fahrzeit = 0\.0\n)",
     lambda m: m.group(1) + "        self.akku = Akku()\n", 1),
    ("Regelschleife", r"(?m)^(            if self\.links\.signal or self\.rechts\.signal:\n"
     r"                self\.fahrzeit \+= dt\n)",
     lambda m: m.group(1) + "            # Gas im nutzbaren Bereich der Regler (0 ... 1), auch mit Regler-Kennlinie\n"
               "            self.akku.takt(dt, self.links.ist * self.links.trimm, self.rechts.ist * self.rechts.trimm)\n", 1),
    ("Status", r'(?m)^(                "akku_volt": None,.*\n)',
     lambda m: m.group(1) + '                "akku": self.akku.stand(self.tempo),\n', 1),
    ("Beenden", r'(?m)^(            self\.protokoll\.schreiben\("Ende", self\)\n)',
     lambda m: m.group(1) + "            self.akku.speichern()\n", 1),
    ("API", r'(?m)^(                elif pfad == "/api/konfig":\n)', lambda m: PY_API + m.group(1), 1),
]

# ---------------------------------------------------------------------------
# static/app.js
# ---------------------------------------------------------------------------

JS_STATUS = '''  akkuZeigen(s.akku);
'''

JS_FUNKTIONEN = r'''
// ---------- Akku-Schätzung ----------
// Kein Messwert: Der Pi rechnet den Verbrauch aus Grundlast und Gas hoch (System > Akku).
const dauer = min => min >= 60 ? Math.floor(min / 60) + " h " + String(min % 60).padStart(2, "0") + " min" : min + " min";
let akkuStufe = null;
function akkuZeigen(a) {
  if (!a) { stufe("st-akku", "Akku nicht verfügbar", "leise"); return; }
  const klasse = a.prozent <= 10 ? "fehl" : a.prozent <= 20 ? "warn" : "";
  stufe("st-akku", "Akku ~" + a.prozent + " % · " + dauer(a.rest_min), klasse);
  $("st-akku").title = "Geschätzt aus dem Verbrauch seit «Akku geladen», kein Messwert";
  if ($("akku")) $("akku").textContent = "~" + a.prozent + " % · " + dauer(a.rest_min);
  if ($("akkuinfo")) akkuInfo(a);
  const neu = a.prozent <= 10 ? 10 : a.prozent <= 20 ? 20 : 100;
  if (akkuStufe !== null && neu < akkuStufe)
    hinweis(neu === 10 ? "Akku fast leer (geschätzt ~" + a.prozent + " %). Jetzt zurückfahren und laden."
                       : "Akku geschätzt ~" + a.prozent + " %. Bald zurückfahren.");
  akkuStufe = neu;
}
function akkuInfo(a) {
  const geladen = a.geladen_am ? new Date(a.geladen_am).toLocaleString("de-CH", {dateStyle: "short", timeStyle: "short"}) : "noch nie gedrückt";
  $("akkuinfo").textContent = "Geschätzt ~" + a.prozent + " % (" + komma(a.verbraucht_wh) + " von " + komma(a.nutzbar_wh) + " Wh verbraucht). "
    + "Restzeit bei der Fahrweise der letzten Minuten " + dauer(a.rest_min) + " (" + komma(a.leistung_w) + " W), "
    + "nur stehen " + dauer(a.rest_stand_min) + ", Dauerfahrt mit dem aktuellen Tempo " + dauer(a.rest_fahrt_min) + ". "
    + "Zuletzt geladen: " + geladen + "." + (a.fehler ? " " + a.fehler : "");
}
function akkuKarte(karte) {
  const p = document.createElement("p"); p.className = "klein"; p.id = "akkuinfo";
  p.textContent = "Kein Messwert: Geschätzt aus Grundlast und Gas der Regler seit «Akku geladen».";
  const pillen = document.createElement("div"); pillen.className = "pillen";
  const b = document.createElement("button"); b.className = "pille"; b.id = "akkugeladen"; b.textContent = "Akku geladen (100 %)";
  b.onclick = async () => {
    if (!await bestaetigen("Akku geladen?", "Nur drücken, wenn der Akku eben voll geladen wurde. Die Schätzung beginnt wieder bei 100 %.", "Auf 100 % setzen")) return;
    const j = await senden("/api/akku", {aktion: "geladen"});
    if (j && j.akku) { akkuStufe = null; akkuZeigen(j.akku); hinweis("Akku auf 100 % gesetzt."); }
  };
  pillen.append(b);
  karte.append(p, pillen);
  if (status && status.akku) akkuInfo(status.akku);
}
'''

JS_AENDERUNGEN = [
    ("Statusleiste", r'(?m)^  stufe\("st-akku", s\.akku_volt === null .*\n', lambda m: JS_STATUS, 1),
    ("Einstellungen Akku", r"(    feldEinfach\(f, karte\);\n  \}\n)(\})",
     lambda m: m.group(1) + '  if (karten.Akku) akkuKarte(karten.Akku);\n' + m.group(2), 1),
    ("Anzeige Einheiten", r"(?m)^  const fmt = ANZEIGE\[f\.einheit\];\n",
     lambda m: '  const fmt = ANZEIGE[f.einheit] || (w => String(+w).replace(".", ",") + " " + f.einheit);\n', 1),
    ("Funktionen", r"(?m)^(// Diese Meldungen zeigt schon ein Banner)", lambda m: JS_FUNKTIONEN.lstrip("\n") + "\n" + m.group(1), 1),
]

# ---------------------------------------------------------------------------
# static/index.html
# ---------------------------------------------------------------------------

HTML_AENDERUNGEN = [
    ("Statusleiste", r'<span class="st st-b" id="st-akku" title="[^"]*">Akku nicht verfügbar</span>',
     lambda m: '<span class="st st-b" id="st-akku" title="Geschätzt, kein Messwert">Akku –</span>', 1),
    ("Antrieb", r'(?m)^(        <div class="kv"><span>Betriebszeit</span><b id="betrieb">–</b></div>\n)',
     lambda m: m.group(1) + '        <div class="kv"><span>Akku (geschätzt)</span><b id="akku">–</b></div>\n', 1),
]


def aendern(text, aenderungen, datei):
    for name, muster, ersatz, anzahl in aenderungen:
        gefunden = len(re.findall(muster, text))
        if gefunden != anzahl:
            print(f"FEHLER in {datei}: Stelle «{name}» {gefunden}x statt {anzahl}x gefunden. Nichts geändert.")
            return None
        text = re.sub(muster, ersatz, text)
    return text


def main():
    dateien = sys.argv[1:] or ["fahrzeug.py", "static/app.js", "static/index.html"]
    if len(dateien) != 3:
        print("Aufruf: python3 akku.py fahrzeug.py static/app.js static/index.html")
        return 1
    plan = list(zip(dateien, [PY_AENDERUNGEN, JS_AENDERUNGEN, HTML_AENDERUNGEN],
                    ['"akku_kapazitaet_mah"', "function akkuZeigen", 'id="akku"']))
    texte = []
    for datei, aenderungen, merkmal in plan:
        with open(datei, encoding="utf-8") as f:
            text = f.read()
        if merkmal in text:
            print(f"{datei}: Akku-Schätzung ist schon drin.")
            texte.append(None)
            continue
        neu = aendern(text, aenderungen, datei)
        if neu is None:
            return 1
        texte.append(neu)
    if all(t is None for t in texte):
        print("Alles schon eingebaut. Nichts geändert.")
        return 2
    # erst schreiben, wenn alle Dateien passen
    for (datei, _, _), text in zip(plan, texte):
        if text is None:
            continue
        with open(datei, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"{datei}: Akku-Schätzung eingebaut.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
