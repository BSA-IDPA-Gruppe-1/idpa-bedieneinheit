# -*- coding: utf-8 -*-
"""Logo in App, Berichten und App-Symbol. Aufruf:  python3 test_logo.py  (Ordner mit fahrzeug.py als SOFTWARE, sonst eins darüber)"""
import os
import struct
import sys
import zlib
from pathlib import Path

ORT = Path(os.environ.get("SOFTWARE", Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(ORT))
import logo  # noqa: E402
import raumplan  # noqa: E402

fehler = 0


def pruef(name, gut):
    global fehler
    print(("OK   " if gut else "FAIL ") + name)
    fehler += not gut


for g in (180, 512):
    b = logo.symbol(g)
    pruef(f"App-Symbol {g}", b[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", b[16:24]) == (g, g))
ecken = [p for v in logo.WAENDE + logo.TUER for p in v]
pruef("Zeichnung im Rahmen", all(-0.01 <= x <= logo.BREIT + 0.01 and -0.01 <= y <= logo.HOCH + 0.01 for x, y in ecken))
pruef("21 Strahlen an Wände, 3 durch die Tür", (len(logo.WAENDE), len(logo.TUER)) == (21, 3))
pruef("SVG", logo.svg().startswith("<svg") and logo.svg().count("<path") == 2)
text = (ORT / "fahrzeug.py").read_text(encoding="utf-8")
pruef("fahrzeug.py nutzt das Logo", "import logo\n" in text and "logo.symbol(" in text and "logo.svg(" in text)
html = (ORT / "static" / "index.html").read_text(encoding="utf-8")
pruef("Kopfzeile", 'id="i-logo" viewBox="0 0 110 92"' in html)
pruef("Berichte", all("logo." in (ORT / d).read_text(encoding="utf-8") for d in ("bericht.py", "abnahme.py")))
t = logo.tex()
pruef("LaTeX-Zeichen", t.count(r"\fill") == 25 and t.count("{") == t.count("}") and "\n\n" not in t)
pruef("Beide LaTeX-Exporte", "logo.tex()" in text and "logo.tex(11)" in (ORT / "abnahme.py").read_text(encoding="utf-8"))
if raumplan.np is not None:
    ecke = [(x * 100.0, y, 0) for y in (-1500.0, 1500.0) for x in range(-20, 21)] + [(x, y * 100.0, 0) for x in (-2000.0, 2000.0) for y in range(-15, 16)]
    roh = raumplan.plan_pdf(ecke, [{"x": 0.0, "y": 0.0, "winkel": 0.0}])
    a = roh.index(b"stream\n") + 7
    inhalt = zlib.decompress(roh[a:roh.index(b"\nendstream", a)]).decode("latin-1")
    rot = f"{logo.ROT[0]:.3g} {logo.ROT[1]:.3g} {logo.ROT[2]:.3g} rg"
    pruef("Grundriss: Logo nach dem Massstab", inhalt.count(rot) == 4 and inhalt.index(rot) > inhalt.index("(Massstab 1:"))
print("FEHLER:", fehler or "keine")
sys.exit(bool(fehler))
