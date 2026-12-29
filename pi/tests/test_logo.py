# -*- coding: utf-8 -*-
"""Logo in App, Berichten und App-Symbol. Aufruf:  python3 test_logo.py  (Ordner mit fahrzeug.py als SOFTWARE, sonst eins darüber)"""
import os
import struct
import sys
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
print("FEHLER:", fehler or "keine")
sys.exit(bool(fehler))
