"""Baut die Fernmodus-Seite (index.html für GitHub Pages) mit dem aktuellen Stand der App neu.

    python3 fernseite_bauen.py <bisherige Seite> <Ordner mit app.js, app.css, index.html> <neue Seite>

Anmeldung, Verschlüsselung und MQTT der Seite bleiben unverändert. Ersetzt werden nur die eingebetteten App-Dateien.
Passt eine Stelle nicht genau, wird nichts geschrieben.
"""
import json
import re
import sys
from datetime import datetime
from pathlib import Path

FERN_CSS = """#st-fern{cursor:pointer}
.fernblatt{grid-column:1/-1;display:grid;grid-template-columns:1fr 1fr;gap:8px}
"""
FERN_JS = '''// Anzeige im Statusbalken der App: Bildqualität und Bildrate übers Internet.
// Die Knöpfe dazu liegen im Blatt «Fahrzeugstatus», das sich beim Antippen öffnet.
let bilder = 0;
const STUFEN = ["aus", "niedrig", "mittel", "hoch"], STUFENTEXT = {aus: "aus", niedrig: "tief", mittel: "mittel", hoch: "hoch"};
function bildWechseln() {
  bildStufe = STUFEN[(STUFEN.indexOf(bildStufe) + 1) % 4];
  try { localStorage.setItem(SPEICHER + "-bild", bildStufe); } catch (x) {}
  aboSenden(); chipText();
}
function fernTrennen() {
  try { sessionStorage.removeItem(SITZUNG); } catch (e) {}
  if (mqtt) mqtt.schliessen();
  location.reload();
}
function fernKnopf(text, beiTipp) {
  const b = document.createElement("button"); b.className = "pille"; b.textContent = text; b.onclick = beiTipp; return b;
}
const DIREKT = "http://riisehirn.local:8080/";
function fernChip() {
  const leiste = $("statusleiste"); if (!leiste || $("st-fern")) return;
  const c = document.createElement("span"); c.className = "st"; c.id = "st-fern"; c.title = "Fernzugriff: Bildqualität übers Internet";
  c.append(document.createElement("i"), document.createElement("b"));
  leiste.insertBefore(c, $("st-mehr"));
  const w = document.createElement("a"); w.id = "wlandirekt"; w.href = DIREKT; w.title = "Schneller, geht nur im selben WLAN wie das Fahrzeug"; w.setAttribute("aria-label", "Direkt im WLAN öffnen");
  w.innerHTML = '<span class="lang">Direkt im WLAN</span><span class="kurz">WLAN</span>';
  w.onclick = async e => {
    if (typeof status !== "object" || !status || !status.freigegeben) return;
    e.preventDefault();   // status und bestaetigen gehören der App
    if (await bestaetigen("Direkt im WLAN öffnen?", "Das Fahrzeug ist noch freigegeben. Beim Wechsel bricht diese Verbindung ab. Halte es am besten zuerst an.", "Trotzdem wechseln")) location.href = DIREKT;
  };
  leiste.before(w);
  const blatt = $("statusknoepfe");
  if (blatt) {
    const f = document.createElement("div"); f.className = "fernblatt";
    const bild = fernKnopf("", bildWechseln); bild.id = "fernbild";
    f.append(bild, fernKnopf("Fernzugriff trennen", fernTrennen)); blatt.append(f);
  }
  chipText();
}
let fps = 0;
setInterval(() => { fps = bilder; bilder = 0; chipText(); }, 1000);
function chipText() {
  const c = $("st-fern"); if (!c) return;
  const ok = brokerOk && Date.now() - letzteBake < 3000, an = bildStufe !== "aus" && videoBilder.size;
  c.firstChild.textContent = !ok ? "Fernzugriff " : "Fern · Bild " + STUFENTEXT[bildStufe] + (an ? " " : "");
  c.lastChild.textContent = !ok ? "getrennt" : an ? fps + " fps" : "";
  c.classList.toggle("fehl", !ok);
  if ($("fernbild")) $("fernbild").textContent = "Bildqualität " + STUFENTEXT[bildStufe];
}
'''


def zwischen(s, anfang, ende, neu, name):
    """Ersetzt den Text zwischen zwei Marken, die je genau einmal ab dem Anfang vorkommen."""
    if s.count(anfang) != 1:
        sys.exit(f"FEHLER: {name} nicht eindeutig gefunden, nichts geschrieben.")
    a = s.index(anfang) + len(anfang)
    b = s.index(ende, a)
    return s[:a] + neu + s[b:]


def bauen(alt, ordner, jetzt):
    js, css, html = ((ordner / n).read_text(encoding="utf-8") for n in ("app.js", "app.css", "index.html"))
    if js.count('import("/static/lidar3d.js")') != 1:
        sys.exit("FEHLER: app.js lädt lidar3d.js nicht wie erwartet, nichts geschrieben.")
    if "</script" in js or "</template" in html:
        sys.exit("FEHLER: app.js oder index.html lässt sich nicht einbetten, nichts geschrieben.")
    koerper = re.search(r"<body>(.*)</body>", html, re.S).group(1)
    koerper = re.sub(r'<script src="/static/app\.js"[^>]*></script>\s*', "", koerper)
    # Erster Stil ist app.css, der zweite gehört zur Anmeldung
    a = alt.index("<style>") + len("<style>")
    s = alt[:a] + "\n" + css.rstrip() + "\n" + alt[alt.index("</style>", a):]
    s = zwischen(s, '<template id="appvorlage">', "</template>", "\n" + koerper.strip() + "\n", "Vorlage")
    s = zwischen(s, "\nconst APP_JS = ", "\n", json.dumps(js, ensure_ascii=False).replace("\u2028", "\\u2028").replace("\u2029", "\\u2029") + ";", "app.js")
    s = zwischen(s, "Gebaut: ", "\n", jetzt, "Datum")
    # Grosse Dateien brauchen übers Internet länger als die üblichen 8 s, die App gibt dafür opt.warten mit
    s = s.replace("return http(opt.method, url, opt.body, opt.signal);", "return http(opt.method, url, opt.body, opt.signal, opt.warten);")
    if s.count("opt.signal, opt.warten);") != 1:
        sys.exit("FEHLER: Anfragen der App nicht eindeutig gefunden, nichts geschrieben.")
    if ".fernblatt{" not in s:
        s = s.replace("#st-fern{cursor:pointer}\n", FERN_CSS, 1)
    if "function fernKnopf(" in s:                   # hat die Knöpfe schon, vielleicht inzwischen erweitert («Direkt im WLAN»)
        return s
    marken = "// Anzeige im Statusbalken der App: Bildqualität ", "// ---------------- Anmeldung und Start"
    if any(s.count(m) != 1 for m in marken):
        sys.exit("FEHLER: Anzeige im Statusbalken nicht eindeutig gefunden, nichts geschrieben.")
    a, b = map(s.index, marken)
    return s[:a] + FERN_JS + "\n" + s[b:]


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    neu = bauen(Path(sys.argv[1]).read_text(encoding="utf-8"), Path(sys.argv[2]), datetime.now().strftime("%d.%m.%Y %H:%M"))
    Path(sys.argv[3]).write_text(neu, encoding="utf-8", newline="\n")
    print("OK", sys.argv[3], len(neu), "Zeichen")
