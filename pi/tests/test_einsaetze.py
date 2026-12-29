"""Phase 4: Einsätze. Nur --sim und temporäre Ordner."""
import csv,io,json,os,subprocess,sys,tempfile,time,threading,urllib.request,urllib.error,shutil,zipfile
from pathlib import Path
from playwright.sync_api import sync_playwright
from PIL import Image,ImageChops
PROJ=Path(__file__).resolve().parents[1]; AUS=Path(__file__).resolve().parent/"ausgabe"; AUS.mkdir(exist_ok=True)
sys.path.insert(0,str(PROJ)); sys.dont_write_bytecode=True
PORT=8092; B=f"http://127.0.0.1:{PORT}"; fehler=[]
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" else "")); (fehler.append(n) if not ok else None)
def schieben(pg,sel):
    g=pg.locator(sel+" .griff"); b=g.bounding_box(); s=pg.locator(sel).bounding_box(); y=b["y"]+b["height"]/2
    pg.mouse.move(b["x"]+b["width"]/2,y); pg.mouse.down(); pg.mouse.move(s["x"]+s["width"]-10,y,steps=6); pg.mouse.up()
def reiter(pg,name):
    if pg.locator("#menuknopf").is_visible(): pg.locator("#menuknopf").click()
    pg.locator(f"nav button[data-tab='{name}']").click()
def startcheck(pg):
    pg.locator("#startcheck").wait_for(state="visible",timeout=5000); pg.locator("label[for='checkregler']").click(); pg.locator("#checkfertig").click(); pg.wait_for_timeout(100); pg.evaluate("document.getElementById('hinweis').hidden=true")
# ---- Papierkorb ohne Server: Alter testen
_u=os.environ.get("USERPROFILE"); _h=os.environ.get("HOME"); h0=tempfile.mkdtemp(); os.environ["USERPROFILE"]=h0; os.environ["HOME"]=h0
import fahrzeug as f
os.environ["USERPROFILE"]=_u
if _h is None: os.environ.pop("HOME",None)
else: os.environ["HOME"]=_h
E=f.Einsaetze(); e=E.starten("Alt",""," ".join([]) and {} or {},0); E.beenden(0); E.in_papierkorb(e["id"],"Alt")
pk=f.PAPIERKORB_ORDNER/e["id"]; pruef("Papierkorb enthält den Einsatz",pk.is_dir() and not (f.EINSATZ_ORDNER/e["id"]).exists())
E.aufraeumen(); pruef("Frisch gelöscht bleibt erhalten",pk.is_dir())
(pk/".geloescht").write_text(str(time.time()-6.9*86400),encoding="utf-8"); E.aufraeumen(); pruef("6,9 Tage bleibt erhalten",pk.is_dir()); pruef("Rest 1 Tag",E.papierkorb()[0]["rest_tage"]==1,E.papierkorb()[0]["rest_tage"])
(pk/".geloescht").write_text("kaputt",encoding="utf-8"); E.aufraeumen(); pruef("Unklares Datum: bleibt erhalten",pk.is_dir())
(pk/".geloescht").write_text(str(time.time()-7.1*86400),encoding="utf-8"); E.aufraeumen(); pruef("Über 7 Tage: gelöscht",not pk.exists())
for b in ("../../x","a/b","..","",None,"x"*200):
    try: E._ordner_von(b); pruef(f"Pfadausbruch {b!r}",False)
    except ValueError: pruef(f"Pfadausbruch {str(b)[:12]!r} abgewiesen",True)
sb=(PROJ/"static"/"sim.jpg").read_bytes(); ein=f.foto_einblendung(sb,["01.01.2027 12:00:00","Test, Abstand vorne 90 cm"]); im=Image.open(io.BytesIO(ein)); or_=Image.open(io.BytesIO(sb)).convert("RGB")
pruef("Einblendung: gleiche Grösse",im.size==or_.size,im.size); diff=ImageChops.difference(im.convert("RGB"),or_).convert("L").point(lambda v:255 if v>40 else 0).getbbox(); pruef("Einblendung nur unten",diff and diff[1]>=or_.size[1]*0.75,diff)
pruef("Defektes Bild: kein Absturz",f.foto_einblendung(b"kein bild",["x"]) is None)
# ---- Server
heim=tempfile.mkdtemp(); env=dict(os.environ,USERPROFILE=heim,HOME=heim,PYTHONUTF8="1")
proc=subprocess.Popen([sys.executable,str(PROJ/"fahrzeug.py"),"--sim","--ohne-pin","--port",str(PORT)],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8")
aus=[]; threading.Thread(target=lambda:[aus.append(l) for l in proc.stdout],daemon=True).start()
def get(p): return urllib.request.urlopen(B+p,timeout=8).read()
def js(p): return json.loads(get(p))
def st(): return js("/api/status")
def post(p,d):
    q=urllib.request.Request(B+p,json.dumps(dict(d,client=d.get("client","a"))).encode(),{"Content-Type":"application/json"})
    try:
        r=urllib.request.urlopen(q,timeout=8); return r.status,json.loads(r.read())
    except urllib.error.HTTPError as e: return e.code,json.loads(e.read())
for _ in range(60):
    try: get("/api/status"); break
    except Exception: time.sleep(.25)
time.sleep(1.2)
ROOT=Path(heim)/"erkundung"; DATEN=ROOT/"daten"; EIN=ROOT/"einsaetze"; PK=ROOT/"papierkorb"
try:
    # ohne Einsatz
    r=post("/api/foto",{}); f0=r[1]["foto"]; pruef("Ohne Einsatz: Foto im Datenordner",(DATEN/f0).is_file() and (DATEN/f0.replace(".jpg","_original.jpg")).is_file())
    pruef("Original unverändert",(DATEN/f0.replace(".jpg","_original.jpg")).read_bytes()==sb); pruef("Eingeblendetes Foto anders",(DATEN/f0).read_bytes()!=sb)
    r=post("/api/markierung",{}); pruef("Markierung ohne Einsatz: keine Nummer",r[1]["nummer"] is None)
    pruef("Ohne Einsatz: status leer",st()["einsatz"] is None)
    r=post("/api/einsatz",{"aktion":"start","name":"   "}); pruef("Leerer Name abgewiesen",r[0]==400 and "Namen" in r[1]["fehler"],r[1])
    r=post("/api/einsatz",{"aktion":"start","name":"Hohlboden <b>Raum</b> 12 / ÄÖÜ","notiz":"Geruch <script>alert(1)</script>","objekt":"Schulhaus Aarau","bediener":"Team <i>"}); pruef("Einsatz startet",r[0]==200 and r[1]["einsatz"]["name"].startswith("Hohlboden"),r[1]["einsatz"])
    eid=r[1]["einsatz"]["id"]; O=EIN/eid; pruef("Sichere Kennung, eigener Ordner",O.is_dir() and "/" not in eid and "<" not in eid,eid)
    j=json.loads((O/"einsatz.json").read_text(encoding="utf-8")); pruef("einsatz.json mit Einstellungen",j["name"].startswith("Hohlboden") and j["einstellungen"]["tempo_max"]==0.6 and j["ende"] is None)
    r=post("/api/einsatz",{"aktion":"start","name":"Zweiter"}); pruef("Nur ein Einsatz gleichzeitig",r[0]==400,r[1])
    r=post("/api/foto",{}); ff=r[1]["foto"]; pruef("Foto im Einsatz",(O/ff).is_file() and (O/ff.replace(".jpg","_original.jpg")).is_file())
    r=post("/api/markierung",{}); n1=r[1]["nummer"]; pruef("Markierung Nummer und Foto",n1==1 and r[1]["foto"] and r[1]["abstand_mm"] is not None,r[1]["nummer"])
    pruef("Notiz nachtragen",post("/api/markierung",{"nummer":1,"notiz":"Leitung beschädigt <i>"})[0]==200); pruef("Falsche Nummer abgewiesen",post("/api/markierung",{"nummer":9,"notiz":"x"})[0]==400)
    post("/api/markierung",{"notiz":"Direkt"})
    post("/api/video",{"aktion":"start"}); time.sleep(1.3); post("/api/video",{"aktion":"stopp"}); pruef("Video im Einsatz",list(O.glob("video_*.avi")))
    post("/api/lidar",{"aktion":"speichern"}); pruef("Scan im Einsatz",list(O.glob("lidar_scan_*.svg")) and list(O.glob("lidar_scan_*.csv")))
    post("/api/lidar",{"aktion":"start"}); time.sleep(.8); post("/api/lidar",{"aktion":"stopp"}); pruef("Aufzeichnung im Einsatz",list(O.glob("lidar_aufzeichnung_*.csv")))
    post("/api/lidar",{"aktion":"mitteln"}); t0=time.time()
    while time.time()-t0<9 and not list(O.glob("lidar_karte_*.svg")): time.sleep(.3)
    pruef("Karte im Einsatz",list(O.glob("lidar_karte_*.svg")) and list(O.glob("lidar_karte_*.csv")))
    post("/api/freigabe",{}); post("/api/fahren",{"richtung":"vor","seq":1}); time.sleep(.2); post("/api/fahren",{"richtung":"stopp","seq":2}); post("/api/notstopp",{}); time.sleep(.3)
    r=post("/api/einsatz",{"aktion":"loeschen","id":eid,"bestaetigung":js(f"/api/einsatz?id={eid}")["name"]}); pruef("Laufender Einsatz nicht löschbar",r[0]==400,r[1])
    time.sleep(1.1); post("/api/einsatz",{"aktion":"ende"}); s=st(); pruef("Einsatz beendet",s["einsatz"] is None)
    j=json.loads((O/"einsatz.json").read_text(encoding="utf-8")); pruef("Ende und Dauer gespeichert",j["ende"] and j["dauer_s"]>=4,(j["dauer_s"],j["fahrzeit_s"]))
    pruef("Zwei Markierungen",len(j["markierungen"])==2 and j["markierungen"][0]["notiz"].startswith("Leitung"))
    z=list(csv.DictReader(open(O/"fahrprotokoll.csv",encoding="utf-8-sig",newline=""),delimiter=";")); pruef("Fahrprotokoll im Einsatz",any(x["Ereignis"]=="Vorwärts" for x in z) and any("Not-Stopp"==x["Ereignis"] for x in z) and z[-1]["Ereignis"]=="Einsatz beendet",(len(z),z[-1]["Ereignis"]))
    r=post("/api/foto",{}); pruef("Nach dem Ende wieder Datenordner",(DATEN/r[1]["foto"]).is_file())
    l=js("/api/einsaetze"); pruef("Liste",len(l)==1 and l[0]["fotos"]==3 and l[0]["videos"]==1 and l[0]["markierungen"]==2 and l[0]["vorschau"],l[0])
    v=get(f"/einsatz/{eid}/vorschau/{l[0]['vorschau']}"); iv=Image.open(io.BytesIO(v)); pruef("Vorschaubild klein",iv.size[0]<=480,iv.size)
    pruef("Vorschau liegt im Ordner, nicht in der Liste",not any(d["name"].startswith(".") for d in js(f"/api/einsatz?id={eid}")["dateien"]))
    z=zipfile.ZipFile(io.BytesIO(get(f"/einsatz/{eid}.zip"))); n=z.namelist(); pruef("ZIP vollständig und lesbar",z.testzip() is None and "einsatz.json" in n and "bericht.html" in n and "fahrprotokoll.csv" in n and ff in n and ff.replace(".jpg","_original.jpg") in n,len(n)); pruef("ZIP ohne Vorschau und Papierkorb Merker",not any(x.startswith(".") for x in n))
    inh=z.read("INHALT.txt").decode("utf-8-sig"); mb=[x for x in n if x.startswith("bericht_2") and "_Einsatz-" in x]; pruef("Alles exportieren: Messbericht, Messwerte, LaTeX und Inhalt in einer Datei",sorted(x[-4:] for x in mb)==[".csv",".pdf"] and {"latex/bericht.tex","latex/preambel.tex","INHALT.txt"}<=set(n) and len(n)==len(set(n)) and "Hinweis" not in inh,(mb,inh))
    w=list(csv.DictReader(io.StringIO(z.read([x for x in mb if x.endswith(".csv")][0]).decode("utf-8-sig")),delimiter=";")); pruef("Messwerte mit Temperatur aus der Fahrt von Hand",len(w)>5 and all(x["CPU_C"] for x in w) and z.read([x for x in mb if x.endswith(".pdf")][0]).startswith(b"%PDF"),len(w))
    ber=get(f"/einsatz/{eid}/bericht.html").decode(); pruef("Bericht Inhalt",all(x in ber for x in ("Einsatzbericht","Markierungen (2)","Leitung beschädigt","LiDAR Karten (1)","mittlere Streuung","Abstände","Fahrprotokoll, Zusammenfassung","Drucken")))
    pruef("Bericht Kopfblock",all(x in ber for x in ("Berufsschule Aarau","BM2 TALS","Gruppe 1","Einsatzbericht&nbsp;&nbsp;|&nbsp;&nbsp;Erkundungsfahrzeug","Schulhaus Aarau","Objekt, Ort","Bediener")))
    pruef("Bericht Tabellen und Abbildungen nummeriert","Tabelle 1:" in ber and "Tabelle 2:" in ber and "Abbildung 1:" in ber and "Abbildung 2:" in ber)
    import re as _re
    pruef("Datum mit Punkten, nie mit Kommas",not _re.search(r"\d\d,\d\d,\d{4}",ber) and _re.search(r"\d\d\.\d\d\.\d{4}",ber),_re.findall(r"\d\d,\d\d,\d{4}",ber)[:2])
    pruef("Karten und Scans getrennt","LiDAR Karten (1)" in ber and "LiDAR Scans (1)" in ber and "1 Karte" in ber and "1 Scan" in ber)
    pruef("Protokoll nur Ereignisse über 0",">Fehler<" not in ber.split("Fahrprotokoll, Zusammenfassung")[1] and ">Fahren<" in ber.split("Fahrprotokoll, Zusammenfassung")[1])
    pruef("Zwei Fotos pro Zeile, kein Umbruch im Foto","grid-template-columns:repeat(2" in ber and "break-inside:avoid" in ber); pruef("Echte Kapitälchen, keine künstlichen","lmromancaps10-regular.otf" in ber and "small-caps" not in ber and "font-synthesis:none" in ber)
    teil=ber.split("Ereignisse im Fahrprotokoll")[1]; pruef("Jedes Ereignis nur einmal",teil.count(">System<")<=1 and teil.count(">Fahren<")<=1,teil.count(">System<"))
    pruef("Markierungen als Tabelle, dann Bilder","Nr.</th>" in ber and "Notiz</th>" in ber and "</b> Markierung 1</figcaption>" in ber); pruef("Schrift frei verfügbar",len(get("/static/fonts/lmroman10-regular.otf"))>100000 and b"GUST" in get("/static/fonts/GUST-FONT-LICENSE.txt"))
    sc=(O/sorted(x.name for x in O.glob("lidar_scan_*.svg"))[0]).read_text(encoding="utf-8"); pruef("Scanbild ohne Titeltext, mit Massstab und Fahrtrichtung","LiDAR Scan" not in sc and "1 m" in sc and "Fahrtrichtung" in sc)
    ka=(O/sorted(x.name for x in O.glob("lidar_karte_*.svg"))[0]).read_text(encoding="utf-8"); pruef("Kartenbild ebenso","Punkte" not in ka and "Fahrtrichtung" in ka)
    # LaTeX Export
    def lx(eid2):
        return zipfile.ZipFile(io.BytesIO(get(f"/einsatz/{eid2}/latex.zip")))
    zl=lx(eid); nl=zl.namelist(); tx=zl.read("bericht.tex").decode("utf-8"); pruef("LaTeX ZIP vollständig","bericht.tex" in nl and "preambel.tex" in nl and zl.testzip() is None,len(nl))
    pruef("LaTeX Struktur",tx.count(r"\begin{document}")==1 and tx.count(r"\end{document}")==1 and r"\documentclass[11pt,a4paper]{article}" in tx and r"\input{preambel}" in tx)
    import re as _r2
    for um in ("figure","minipage","longtable","tabular"): pruef(f"LaTeX {um} ausgeglichen",tx.count(r"\begin{"+um+"}")==tx.count(r"\end{"+um+"}"))
    ohne=tx.replace(r"\{","").replace(r"\}",""); pruef("LaTeX Klammern ausgeglichen",ohne.count("{")==ohne.count("}"),(ohne.count("{"),ohne.count("}")))
    bilder=_r2.findall(r"\\includegraphics\[[^\]]*\]\{([^}]+)\}",tx); pruef("LaTeX alle Bilder im ZIP",len(bilder)>=5 and all(b in nl for b in bilder),len(bilder)); pruef("LaTeX Bildformate für pdfLaTeX",all(b.endswith((".jpg",".png")) for b in bilder)); pruef("LaTeX Bilder lesbar",all(Image.open(io.BytesIO(zl.read(b))).size[0]>0 for b in bilder))
    pruef("LaTeX Preambel ist unsere",r"\usepackage{lmodern}" in zl.read("preambel.tex").decode("utf-8") and "booktabs" in zl.read("preambel.tex").decode("utf-8"))
    pruef("LaTeX Kopfzeile",r"Einsatzbericht\ \ |\ \ Erkundungsfahrzeug" in tx and r"\textsc{Gruppe 1}" in tx)
    # Sonderzeichen
    r2=post("/api/einsatz",{"aktion":"start","name":"Ä&Ö 100% _x #1 {y} ~z ^w \\q $ \"u\" 😀","notiz":"ü & % _ # € – …","objekt":"Büro <1>","bediener":"Müller"}); e2=r2[1]["einsatz"]["id"]; post("/api/markierung",{"notiz":"a_b & c % d # e"}); time.sleep(.2); post("/api/einsatz",{"aktion":"ende"})
    t2=lx(e2).read("bericht.tex").decode("utf-8"); pruef("Maskiert: & % _ # $ { } ~ ^ \\",all(x in t2 for x in (r"\&",r"\%",r"\_",r"\#",r"\$",r"\{y\}",r"\textasciitilde{}",r"\textasciicircum{}",r"\textbackslash{}")))
    nurtext="\n".join(z for z in t2.splitlines() if any(k in z for k in ("Huge","textsc{Notiz}","a\\_b")))
    pruef("Nichts unmaskiert",not _r2.search(r"(?<!\\)[&%#_$](?![^{]*\})",_r2.sub(r"\\[&%#_$]","",nurtext.split("&",1)[0] if False else nurtext.replace(" & ","  "))),nurtext[:120])
    pruef("Umlaute bleiben UTF-8","Ä" in t2 and "Büro" in t2 and "Müller" in t2); pruef("Emoji ersetzt","😀" not in t2 and "?" in t2); pruef("Fragezeichen statt Absturz, kein Steuerzeichen",all(ord(c)>=32 or c=="\n" for c in t2))
    for a_,b_ in ((r"A&B",r"A\&B"),("50%",r"50\%"),("a_b",r"a\_b"),("#1",r"\#1"),("$5",r"\$5"),("{x}",r"\{x\}"),("~",r"\textasciitilde{}"),("^",r"\textasciicircum{}"),("\\",r"\textbackslash{}"),('"',r"\textquotedbl{}"),("Ä","Ä"),("😀","?")): pruef(f"tex({a_!r})",f.tex(a_)==b_,f.tex(a_))
    post("/api/einsatz",{"aktion":"loeschen","id":e2,"bestaetigung":js(f"/api/einsatz?id={e2}")["name"]}); post("/api/papierkorb",{"aktion":"endgueltig","id":e2,"bestaetigung":js("/api/papierkorb")[0]["name"]})
    pruef("Bericht escaped",("<script>alert" not in ber) and ("<b>Raum" not in ber) and "&lt;script&gt;" in ber); pruef("Bericht ohne externe Quellen","http://" not in ber and "https://" not in ber); pruef("Bericht schwarz auf weiss","color:#000" in ber and "background:#fff" in ber)
    for p in (f"/einsatz/{eid}/..%2F..%2Feinstellungen.json","/einsatz/..%2Fdaten/x","/einsatz/%2e%2e/x",f"/einsatz/{eid}/.vorschau",f"/einsatz/gibtsnicht/bericht.html"):
        try: get(p); pruef(f"gesperrt {p[:30]}",False)
        except urllib.error.HTTPError as e: pruef(f"gesperrt {p[:30]}",e.code==404,e.code)
    # Löschen
    name=l[0]["name"]; r=post("/api/einsatz",{"aktion":"loeschen","id":eid,"bestaetigung":"falsch"}); pruef("Falscher Name löscht nicht",r[0]==400 and O.is_dir(),r[1])
    r=post("/api/einsatz",{"aktion":"loeschen","id":eid}); pruef("Ohne Name löscht nicht",r[0]==400 and O.is_dir())
    r=post("/api/einsatz",{"aktion":"loeschen","id":eid,"bestaetigung":name}); pruef("Richtiger Name: in den Papierkorb",r[0]==200 and not O.exists() and (PK/eid/"einsatz.json").is_file()); pruef("Liste leer",js("/api/einsaetze")==[]); pk=js("/api/papierkorb"); pruef("Papierkorb 7 Tage",pk[0]["rest_tage"]==7,pk[0]["rest_tage"])
    try: get(f"/einsatz/{eid}/bericht.html"); pruef("Im Papierkorb nicht abrufbar",False)
    except urllib.error.HTTPError as e: pruef("Im Papierkorb nicht abrufbar",e.code==404)
    r=post("/api/papierkorb",{"aktion":"wiederherstellen","id":eid}); pruef("Wiederherstellen",r[0]==200 and (O/"einsatz.json").is_file() and not (O/".geloescht").exists() and len(js("/api/einsaetze"))==1)
    post("/api/einsatz",{"aktion":"loeschen","id":eid,"bestaetigung":name}); r=post("/api/papierkorb",{"aktion":"endgueltig","id":eid,"bestaetigung":"nein"}); pruef("Endgültig: falscher Name nein",r[0]==400 and (PK/eid).is_dir()); r=post("/api/papierkorb",{"aktion":"endgueltig","id":eid,"bestaetigung":name}); pruef("Endgültig gelöscht",r[0]==200 and not (PK/eid).exists() and js("/api/papierkorb")==[])
    r=post("/api/papierkorb",{"aktion":"endgueltig","id":"../daten","bestaetigung":"x"}); pruef("Papierkorb Pfadausbruch",r[0]==400 and DATEN.is_dir())
    # ---- Browser
    with sync_playwright() as pw:
        br=pw.chromium.launch(channel="chrome")
        for name,w,h in (("handy",390,844),("ipad_hoch",820,1180),("ipad_quer",1180,820),("laptop",1440,900)):
            ctx=br.new_context(viewport={"width":w,"height":h},has_touch=name!="laptop"); pg=ctx.new_page()
            kf=[]; pg.on("pageerror",lambda e:kf.append(str(e)))
            pg.goto(B); startcheck(pg); reiter(pg,"daten"); pg.wait_for_timeout(400)
            pg.locator("#einsatzstart").click(); pg.wait_for_timeout(150); pruef(f"{name}: Name verlangt","Namen" in pg.locator("#hinweis").inner_text(),pg.locator("#hinweis").inner_text())
            nm=f"Hohlboden {name}"; pg.locator("#einsatzname").fill(nm); (pg.locator("#einsatzmehr").click(),pg.wait_for_timeout(350)) if pg.locator("#einsatzmehr").is_visible() else None; pg.locator("#einsatznotiz").fill("Riecht auffällig"); pg.locator("#einsatzobjekt").fill("Schulhaus"); pg.locator("#einsatzbediener").fill("Team 1"); pg.screenshot(path=str(AUS/f"p4_{name}_start.png"))
            pg.locator("#einsatzstart").click(); pg.wait_for_timeout(350); pruef(f"{name}: Einsatz läuft",pg.locator("#einsatzlauf").is_visible() and pg.locator("#einsatzlaufname").inner_text()==nm)
            # Fahren: Tasten in Eingaben dürfen nicht fahren
            reiter(pg,"fahren"); pg.wait_for_timeout(1300); pruef(f"{name}: Einsatz als Etikett",pg.locator("#feinsatz").inner_text()==nm and pg.locator("#feinsatz").is_visible())
            pg.locator("#ffoto").click(); pg.wait_for_timeout(400)
            bo=pg.locator("#feinsatzbox").bounding_box(); bb=pg.locator("#fbildbereich").bounding_box(); pruef(f"{name}: Einsatz oben links im Bild",bo["x"]>=bb["x"] and bo["x"]+bo["width"]<=bb["x"]+bb["width"]/2+40 and bo["y"]>=bb["y"]-1,(bo["x"],bo["y"]))
            pg.locator("#fmark").click(); pg.wait_for_timeout(500); pruef(f"{name}: Notizdialog",pg.locator("#markdialog").is_visible() and "Abstand" in pg.locator("#markinfo").inner_text(),pg.locator("#markinfo").inner_text()); pg.screenshot(path=str(AUS/f"p4_{name}_markierung.png"))
            schieben_vor=st()["freigegeben"]; pg.locator("#marknotiz").fill("wasd Leitung"); pg.locator("#marknotiz").focus(); pg.keyboard.type("www"); pg.wait_for_timeout(120); pruef(f"{name}: Tippen in der Notiz fährt nie",st()["links_us"]==1500)
            pg.locator("#markja").click(); pg.wait_for_timeout(300)
            pg.locator("#fmark").click(); pg.wait_for_timeout(450); pg.locator("#marknein").click(); pg.wait_for_timeout(150)
            pg.locator("#fvideo").click(); pg.wait_for_timeout(900); pg.locator("#fvideo").click(); pg.wait_for_timeout(300)
            reiter(pg,"lidar"); pg.wait_for_timeout(300); pg.locator("#scan").click(); pg.wait_for_timeout(300)
            reiter(pg,"daten"); pg.wait_for_timeout(700); pg.screenshot(path=str(AUS/f"p4_{name}_daten_lauf.png"),full_page=True)
            reiter(pg,"fahren"); pg.wait_for_timeout(500); pg.locator("#fvideo").click(); pg.wait_for_timeout(700); pruef(f"{name}: Aufnahmeuhr neben dem Einsatz",pg.locator("#frec").is_visible()); pg.screenshot(path=str(AUS/f"p4_{name}_fahren_einsatz.png")); pg.locator("#fvideo").click(); pg.wait_for_timeout(300); pruef(f"{name}: Uhr nur bei Video",not pg.locator("#frec").is_visible())
            pg.locator("#feinsatz").click(); pg.wait_for_timeout(150); pruef(f"{name}: Antippen fragt nach","beenden" in pg.locator("#besttext").inner_text()); pg.locator("#bestnein").click(); pg.wait_for_timeout(150); pruef(f"{name}: Abbrechen lässt ihn laufen",st()["einsatz"] is not None); reiter(pg,"daten"); pg.wait_for_timeout(400)
            pg.evaluate("hinweis('Lage')"); hb=pg.locator("#hinweis").bounding_box(); tb=pg.locator("#kopfzeile").bounding_box(); pruef(f"{name}: Hinweis nicht über der Statusleiste",hb["y"]>=tb["y"]+tb["height"],(hb["y"],tb["y"])); pg.evaluate("document.getElementById('hinweis').hidden=true")
            pg.locator("#einsatzende").click(); pg.wait_for_timeout(500); pruef(f"{name}: beendet",pg.locator("#einsatzneu").is_visible())
            k=pg.locator(".einsatzkarte").filter(has_text=nm); pruef(f"{name}: Karte in der Liste",k.count()==1); pg.wait_for_timeout(500); pruef(f"{name}: Vorschaubild geladen",k.locator("img").evaluate("e=>e.naturalWidth")>0); pg.screenshot(path=str(AUS/f"p4_{name}_daten.png"),full_page=True)
            pg.locator("#suche").fill("gibtsnicht"); pg.wait_for_timeout(100); pruef(f"{name}: Suche filtert",pg.locator(".einsatzkarte").count()==0 and pg.locator("#einsatzleer").is_visible()); pg.locator("#suche").fill(name[:6]); pg.wait_for_timeout(100); pruef(f"{name}: Suche findet",k.count()==1)
            pg.locator("#suche").fill(""); k.click(); pg.wait_for_timeout(500); pg.screenshot(path=str(AUS/f"p4_{name}_einsatz.png")); pruef(f"{name}: Detail mit Markierungen und Fotos",pg.locator("#edmark .markzeile").count()==2 and pg.locator("#edfotos img").count()>=3,(pg.locator("#edmark .markzeile").count(),pg.locator("#edfotos img").count())); pruef(f"{name}: Notiz sichtbar","wasd Leitung" in pg.locator("#edmark").inner_text())
            zeil=pg.locator("#eddateien .datei"); pruef(f"{name}: Original nicht als eigene Zeile",pg.locator("#eddateien .datei[data-name$='_original.jpg']").count()==0 and pg.locator("#eddateien .original").count()>=3,pg.locator("#eddateien .original").count()); nb=pg.locator("#eddateien .datei.mitbild .dateiname").first; pruef(f"{name}: Name einzeilig gekürzt mit Tooltip","…" in nb.inner_text() and nb.bounding_box()["height"]<26 and nb.get_attribute("title").endswith(".jpg"),nb.inner_text()); pruef(f"{name}: Vorschau pro Foto",pg.locator("#eddateien .mitbild img").count()>=3)
            pruef(f"{name}: Kleine Datei < 1 kB",pg.evaluate("groesseText(0)")=="< 1 kB"); pruef(f"{name}: Dialog ohne Querscrollen",pg.locator("#einsatzdialog .dialog").evaluate("e=>e.scrollWidth<=e.clientWidth+1"))
            try: pg.locator("#edmess").wait_for(state="visible",timeout=20000)
            except Exception: pass
            pruef(f"{name}: Messbericht erscheint von selbst",pg.locator("#edmess").is_visible() and pg.locator("#edwerte").is_visible() and "_Einsatz" in pg.locator("#edmess").get_attribute("href")); pruef(f"{name}: «Alles exportieren» zuoberst",pg.locator("#edzip").inner_text()=="Alles exportieren" and pg.locator("#edzip").bounding_box()["y"]<pg.locator("#edbericht").bounding_box()["y"] and "Temperatur" in pg.locator("#edzipinfo").inner_text()); pg.screenshot(path=str(AUS/f"p4_{name}_export.png"))
            with pg.expect_download(timeout=50000) as lad: pg.locator("#edzip").click()
            zz=zipfile.ZipFile(lad.value.path()); pruef(f"{name}: Export lädt eine vollständige Datei",zz.testzip() is None and "INHALT.txt" in zz.namelist() and any("_Einsatz" in x and x.endswith(".pdf") for x in zz.namelist()))
            with ctx.expect_page() as neu: pg.locator("#edbericht").click()
            be=neu.value; be.wait_for_load_state(); be.wait_for_function("document.documentElement.dataset.fertig==='1'",timeout=8000); pruef(f"{name}: Bericht mit Bild",be.evaluate("[...document.images].length>=1&&[...document.images].every(i=>i.naturalWidth>0)"),be.evaluate("document.images.length")); pruef(f"{name}: Seiten mit Kopf und Zahl",be.locator(".seite").count()>=1 and be.locator(".seite .fusszeile").first.inner_text().startswith("1 / ") and "Einsatzbericht" in be.locator(".seite .kopfzeile").first.inner_text()); pruef(f"{name}: Schrift geladen",be.evaluate("document.fonts.check('12px \"LM Roman\"')&&document.fonts.check('12px \"LM Roman Caps\"')")); pruef(f"{name}: Nichts abgeschnitten",be.evaluate("[...document.querySelectorAll('.flaeche')].every(f=>f.scrollHeight<=f.clientHeight+1)")); be.set_viewport_size({"width":900,"height":1200}); be.wait_for_timeout(200); be.screenshot(path=str(AUS/f"p4_{name}_bericht.png"),full_page=True)
            if name=="laptop": be.emulate_media(media="print"); pruef("Druckansicht ohne Knopf",not be.locator(".werkzeug").is_visible()); be.pdf(path=str(AUS/"p4_bericht.pdf"),format="A4") if False else None
            be.close()
            pruef(f"{name}: Knopf LaTeX",pg.locator("#edlatex").is_visible() and pg.locator("#edlatex").get_attribute("href").endswith("/latex.zip"))
            pg.locator("#edloeschen").click(); pg.wait_for_timeout(150); pruef(f"{name}: Löschen erst nach Name",pg.locator("#nameja").is_disabled()); pg.screenshot(path=str(AUS/f"p4_{name}_loeschen.png")); pg.locator("#nameeingabe").fill("falsch"); pruef(f"{name}: falscher Name gesperrt",pg.locator("#nameja").is_disabled()); pg.locator("#nameeingabe").fill(nm); pruef(f"{name}: richtiger Name frei",pg.locator("#nameja").is_enabled()); pg.locator("#nameja").click(); pg.wait_for_timeout(450)
            pruef(f"{name}: im Papierkorb",pg.locator(".pkzeile").filter(has_text=nm).count()==1 and pg.locator(".einsatzkarte").filter(has_text=nm).count()==0); pg.screenshot(path=str(AUS/f"p4_{name}_papierkorb.png"),full_page=True)
            pg.locator(".pkzeile").filter(has_text=nm).locator(".pkzurueck").click(); pg.wait_for_timeout(450); pruef(f"{name}: wiederhergestellt",pg.locator(".einsatzkarte").filter(has_text=nm).count()==1)
            eid2=[e for e in js("/api/einsaetze") if e["name"]==nm][0]["id"]; post("/api/einsatz",{"aktion":"loeschen","id":eid2,"bestaetigung":nm}); post("/api/papierkorb",{"aktion":"endgueltig","id":eid2,"bestaetigung":nm})
            pruef(f"{name}: kein Querscrollen",pg.evaluate("document.documentElement.scrollWidth<=innerWidth"))
            klein=pg.evaluate("[...document.querySelectorAll('#v-daten button, #v-daten input, #v-daten a.pille')].filter(e=>e.offsetParent&&e.offsetHeight<56).map(e=>e.id||e.textContent)"); pruef(f"{name}: Flächen mind. 56 px",not klein,klein)
            reiter(pg,"fahren"); pg.wait_for_timeout(300); schieben(pg,"#ffreigabe"); pg.wait_for_timeout(300); pruef(f"{name}: dezente Erinnerung ohne Einsatz",pg.locator("#feinsatz").inner_text()=="Kein Einsatz" and st()["freigegeben"]); pg.locator(".sperren:visible").first.click(); pg.wait_for_timeout(200)
            pruef(f"{name}: keine Konsolenfehler",not kf,kf[:3]); ctx.close()
        br.close()
finally:
    proc.terminate(); proc.wait(8); shutil.rmtree(heim,ignore_errors=True); shutil.rmtree(h0,ignore_errors=True)
print("Programmfehler:",[l.strip() for l in aus if "Traceback" in l or "Error" in l][:5])
print("\nFEHLER:",fehler if fehler else "keine"); os._exit(0)
