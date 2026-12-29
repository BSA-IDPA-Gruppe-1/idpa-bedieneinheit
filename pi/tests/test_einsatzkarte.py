"""Karten im Einsatzbericht: Grundriss mit Massen im Browser und in LaTeX, in der App messen und in den Bericht übernehmen.
Räume mit bekannten Massen, alte und beschädigte Dateien, Handy und Laptop. Nur --sim.
Aufruf: python3 tests/test_einsatzkarte.py"""
import io,json,math,os,random,re,shutil,subprocess,sys,tempfile,time,urllib.error,urllib.request,zipfile
from pathlib import Path
from playwright.sync_api import sync_playwright
PROJ=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(PROJ)); sys.dont_write_bytecode=True
heim=Path(tempfile.mkdtemp()); os.environ["HOME"]=os.environ["USERPROFILE"]=str(heim)
import einsatzkarte as ek, raumplan
import fahrzeug as f
PORT=8109; B=f"http://127.0.0.1:{PORT}"; fehler=[]
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" and not ok else ""),flush=True); fehler.append(n) if not ok else None
def get(p): return urllib.request.urlopen(B+p,timeout=30).read()
def js(p): return json.loads(get(p))
def post(p,d):
    r=urllib.request.Request(B+p,json.dumps(dict(d,client="t")).encode(),{"Content-Type":"application/json"})
    try: return 200,json.load(urllib.request.urlopen(r,timeout=20))
    except urllib.error.HTTPError as e: return e.code,json.load(e)
def karte(waende,orte,winkel=0.0):
    """Punkte wie nach «Raum selbst erfassen»: alle 5 cm einer auf jeder Wand, 4 mm Streuung, dazu ein paar Streupunkte."""
    z=random.Random(7); p=[]; c,s=math.cos(winkel),math.sin(winkel); dreh=lambda x,y:(x*c-y*s,x*s+y*c)
    for (x0,y0),(x1,y1) in waende:
        l=math.hypot(x1-x0,y1-y0)
        for i in range(int(l/50)+1): t=i*50/l; p.append(dreh(x0+(x1-x0)*t+z.gauss(0,4),y0+(y1-y0)*t+z.gauss(0,4)))
    o=[dreh(*q) for q in orte]; naechster=lambda q:min(range(len(o)),key=lambda i:math.dist(o[i],q))
    return [(x,y,naechster((x,y))) for x,y in p],[{"x":x,"y":y,"winkel":0.0,"ueberlappung":97.0,"rest_mm":12.0,"dicht":True} for x,y in o]
def zug(*p): return list(zip(p,p[1:]))
# Zimmer 5,20 x 3,60 m mit Tisch, und ein 24 m langer Gang mit Nische, hinten offen
ZIMMER=karte(zug((-2000,-1500),(3200,-1500),(3200,2100),(-2000,2100),(-2000,-1500))+zug((800,600),(1600,600),(1600,1200),(800,1200),(800,600)),[(0,0),(2300,100)],0.35)
GANG=karte(zug((-900,20000),(-900,-4000),(1100,-4000),(1100,6000),(1300,6000),(1300,7500),(1100,7500),(1100,20000)),[(0,0),(100,5000),(0,10000),(0,16000)],-0.2)

# ---- Wände und Masse ----
g=raumplan.grundriss(*ZIMMER); pruef("Zimmer: Länge und Breite auf 1 cm",abs(g["laenge_mm"]-5200)<10 and abs(g["breite_mm"]-3600)<10,(g["laenge_mm"],g["breite_mm"]))
pruef("Zimmer: 4 Wände und 4 Tischkanten, Ecken geschlossen",len(g["waende"])==8 and sum(min(math.dist(w[k],v[j]) for v in g["waende"] if v is not w for j in "ab")<8 for w in g["waende"] for k in "ab")==16,[w["laenge_mm"] for w in g["waende"]])
pruef("Zimmer: einsehbare Fläche ohne Tisch und Schatten",17.0<g["flaeche_m2"]<18.8,g["flaeche_m2"]); innen=sorted(m["mm"] for m in g["masse"]); pruef("Zimmer: Masse von Wand zu Wand",any(abs(m-3600)<10 for m in innen) and all(any(abs(m-k)<12 for k in (5200,3600,2800,2100)) for m in innen),innen)
g=raumplan.grundriss(*GANG); pruef("Gang: offenes Ende, keine erfundene Raumlänge",g["laenge_mm"] is None and abs(max(g["ausdehnung"])-24000)<30,g["ausdehnung"]); pruef("Gang: Breite aus den Innenmassen",any(abs(m["mm"]-2000)<12 for m in g["masse"]),[m["mm"] for m in g["masse"]])
schraeg=[w for w in g["waende"] if min(abs(math.degrees(math.atan2(w["b"][1]-w["a"][1],w["b"][0]-w["a"][0]))-g["winkel"]-k) for k in (-270,-180,-90,0,90,180,270))>4]; pruef("Gang: keine Linie quer über die Nische",not schraeg,schraeg[:2])
pruef("Zu wenig Punkte: kein Absturz",raumplan.grundriss([(0,0,0)]*5,[{"x":0,"y":0}]) is None and len(raumplan.plan_pdf([(0,0,0),(100,0,0)],[]))>500)

# ---- Programm mit einem Einsatz ----
env=dict(os.environ,PYTHONUTF8="1"); proc=subprocess.Popen([sys.executable,"-u",str(PROJ/"fahrzeug.py"),"--sim","--ohne-pin","--port",str(PORT)],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
try:
    for _ in range(80):
        try: js("/api/status"); break
        except OSError: time.sleep(.2)
    post("/api/einsatz",{"aktion":"start","name":"Schulhaus","objekt":"Keller"}); eid=js("/api/einsaetze")[0]["id"]; O=heim/"erkundung"/"einsaetze"/eid
    def ablegen(name,k,alt=False):
        text=f.karte_csv(*k); pruef(f"{name}: Standorte in der Tabelle",text.count("# Standort ")==len(k[1])) if not alt else None
        if alt: text="\n".join(z for z in text.splitlines() if not z.startswith("# Standort "))+"\n"           # Dateien vor dem 30.12.2026
        (O/(name+".csv")).write_text(text,encoding="utf-8-sig"); (O/(name+".dxf")).write_text(f.karte_dxf(*k)); (O/(name+".png")).write_bytes(f.karte_png(*k))
    ablegen("raumkarte_20261229_100000",ZIMMER,True); ablegen("raumkarte_20261229_110000",GANG)
    (O/"lidar_gesamtkarte.csv").write_text(f.karte_csv(*GANG),encoding="utf-8-sig"); (O/"lidar_gesamtkarte.json").write_text(json.dumps({"standorte":GANG[1]})); (O/"lidar_gesamtkarte.svg").write_text(f.karte_svg(*GANG))
    (O/"raumkarte_20261229_120000.csv").write_text("kaputt;;\n1;2\n",encoding="utf-8")
    d=js("/api/einsatz?id="+eid); k=d["kartenliste"]; pruef("Karten im Einsatz, neueste zuoberst, Gesamtkarte nicht doppelt",[x["id"][-6:] for x in k]==["120000","110000","100000"],[x["id"] for x in k])
    pruef("Alte Datei: Standorte aus der CAD-Datei",k[2]["text"].startswith("Raum 5,20 x 3,60 m"),k[2]["text"]); pruef("Beschädigte Karte stört nicht",not k[0]["messbar"],k[0]); (O/"raumkarte_20261229_120000.csv").unlink()
    pruef("Übersicht zählt die Karten",js("/api/einsaetze")[0]["karten"]==2,js("/api/einsaetze")[0]["karten"])
    pdf=get(f"/einsatz/{eid}/plan/raumkarte_20261229_100000.pdf"); pruef("Grundriss zum Messen",pdf.startswith(b"%PDF"))
    for falsch in ("x.pdf","../einsatz.json","raumkarte_20261229_999999.pdf"):
        try: get(f"/einsatz/{eid}/plan/{falsch}"); pruef("Unbekannte Karte abgewiesen",False,falsch)
        except urllib.error.HTTPError as e: pruef("Unbekannte Karte abgewiesen",e.code==404)
    M={"aktion":"mass","id":eid,"karte":"raumkarte_20261229_100000"}
    pruef("Mass speichern",post("/api/einsatz",dict(M,x1=0,y1=0,x2=3000,y2=4000))[0]==200); m=json.loads((O/"einsatz.json").read_text(encoding="utf-8"))["masse"]; pruef("  gerechnet auf dem Fahrzeug",len(m)==1 and m[0]["mm"]==5000 and m[0]["nr"]==1,m)
    for n,w in {"gleiche Punkte":dict(x1=1,y1=1,x2=2,y2=2),"keine Zahl":dict(x1="a",y1=0,x2=0,y2=9),"unendlich":dict(x1=float("inf"),y1=0,x2=0,y2=9),"fehlt":dict(x1=1),"fremde Karte":dict(x1=0,y1=0,x2=0,y2=900,karte="../../x")}.items():
        c,a=post("/api/einsatz",dict(M,**w)); pruef(f"Abgewiesen: {n}",c==400 and a.get("fehler"),(c,a.get("fehler")))
    post("/api/einsatz",{"aktion":"ende"}); pruef("Auch nach dem Ende des Einsatzes",post("/api/einsatz",dict(M,karte="raumkarte_20261229_110000",x1=-900,y1=0,x2=1100,y2=0))[0]==200)
    # Berichte
    b=get(f"/einsatz/{eid}/bericht.html").decode(); pruef("Bericht: beide Karten mit Massstab und Tabelle",b.count("<svg")>=2 and "Massstab 1:" in b and "Raum, Länge" in b and "5,20 m" in b and "3,60 m" in b and "M1, von Hand gemessen" in b and "5,00 m" in b)
    pruef("Bericht: offener Gang ehrlich angeschrieben","Länge, so weit gemessen" in b and "24,0" in b); pruef("Bericht: Ereignisse erklärt, keine leeren Kapitel","Bedeutung" in b and "LiDAR Scans" not in b and "Keine Abstände" not in b and "Keine Markierungen" not in b)
    svg=re.findall(r'<svg[^>]*width="([\d.]+)mm" height="([\d.]+)mm" viewBox="0 0 ([\d.]+) ([\d.]+)"',b); pruef("Bericht: Zeichnung in Millimetern, passt auf die Seite",len(svg)==2 and all(a==c and h==i and float(a)<=158 and float(h)<=203 for a,h,c,i in svg),svg)
    z=zipfile.ZipFile(io.BytesIO(get(f"/einsatz/{eid}.zip"))); n=z.namelist(); pruef("ZIP mit Einsatzbericht und Grundrissen","bericht.html" in n and sum(x.startswith("grundriss_") for x in n)==2 and z.testzip() is None,n)
    z=zipfile.ZipFile(io.BytesIO(get(f"/einsatz/{eid}/latex.zip"))); n=z.namelist(); t=z.read("bericht.tex").decode(); pruef("LaTeX: Zeichnungen in Originalgrösse","karte01.pdf" in n and "karte02.pdf" in n and r"\includegraphics{karte01.pdf}" in t and "5,20 m" in t and "Keine Markierungen" not in t,n)
    if shutil.which("pdflatex"):
        o=Path(tempfile.mkdtemp()); z.extractall(o); r=subprocess.run(["pdflatex","-interaction=nonstopmode","bericht.tex"],cwd=o,capture_output=True,text=True,errors="replace"); f_=[x for x in r.stdout.splitlines() if x.startswith("!") and "babel" not in x]
        pruef("LaTeX lässt sich übersetzen",(o/"bericht.pdf").is_file() and not f_,f_[:3])
    # ---- App ----
    with sync_playwright() as pw:
        br=pw.chromium.launch(channel="chrome")
        for name,w,h in (("handy",390,844),("handy_quer",844,390),("laptop",1440,900)):
            ctx=br.new_context(viewport={"width":w,"height":h},has_touch=w<1440); pg=ctx.new_page(); pg.k=[]; pg.on("pageerror",lambda e:pg.k.append(str(e)))
            pg.goto(B); pg.locator("#startcheck").wait_for(state="visible"); pg.locator("label[for='checkregler']").click(); pg.locator("#checkfertig").click(); pg.wait_for_function("document.getElementById('verbindung').textContent==='verbunden'")
            pg.evaluate("tabWechseln('daten')"); pg.locator(".einsatzkarte").first.click(); pg.locator("#edkarten .datei").first.wait_for(state="visible")
            pruef(f"{name}: zwei Karten mit Massen",pg.locator("#edkarten .datei").count()==2 and "5,20 × 3,60 m" in pg.locator("#edkarten").inner_text().replace(" x "," × "),pg.locator("#edkarten").inner_text())
            pruef(f"{name}: Dateien zusammengefasst",pg.locator("#eddateien .gruppe[data-name='raumkarte_20261229_100000']").count()==1 and pg.locator("#eddateien .datei[data-name$='.dxf']").count()==0)
            pg.locator("#edkarten .datei[data-id='raumkarte_20261229_100000'] button").click(); pg.wait_for_function("!!plan.karten.length"); pg.wait_for_timeout(300); vorher=pg.locator("#planmasse button").count()
            pruef(f"{name}: Speichern erst mit zwei Punkten",pg.locator("#planmerken").is_visible() and pg.locator("#planmerken").is_disabled()); pg.evaluate("planZoom(1.3,200,150); planPlanen()"); sk=pg.evaluate("plan.skala")
            e=pg.evaluate("(()=>{const w=plan.karten[0].waende.flat(),x=w.map(p=>p[0]),y=w.map(p=>p[1]);return [Math.min(...x),Math.min(...y),Math.max(...x),Math.max(...y)]})()"); pg.evaluate("e=>{plan.punkte=[{p:[e[0],e[1]],art:'Ecke'},{p:[e[2],e[1]],art:'Ecke'}]; planStand()}",e)
            wert=pg.locator("#planwert").text_content(); pruef(f"{name}: Breite des Zimmers gemessen",wert in ("5,20 m","3,60 m","5,19 m","5,21 m","3,59 m","3,61 m"),wert); pg.locator("#planmerken").click(); pg.wait_for_function(f"document.querySelectorAll('#planmasse button').length==={vorher+1}",timeout=9000)
            pruef(f"{name}: gespeichert, Zoom bleibt, Punkte sind weg",abs(pg.evaluate("plan.skala")-sk)<1e-9 and pg.evaluate("plan.punkte.length")==0 and "Einsatzbericht" in pg.locator("#planhilfe").text_content(),pg.locator("#planhilfe").text_content())
            m=json.loads((O/"einsatz.json").read_text(encoding="utf-8"))["masse"][-1]; pruef(f"{name}: gleiche Länge auf dem Fahrzeug",abs(m["mm"]/1000-float(wert[:-2].replace(",",".")))<.006,(m["mm"],wert))
            g=raumplan.grundriss(*ZIMMER)["ecken"]; pruef(f"{name}: Punkte liegen in den Raumecken der Karte",all(min(math.dist((m[a],m[b_]),q) for q in g)<25 for a,b_ in (("x1","y1"),("x2","y2"))),m)
            pruef(f"{name}: neues Mass ist eingezeichnet",pg.evaluate("nr=>plan.karten[0].texte.some(t=>t.text.startsWith('M'+nr+' '))",m["nr"])); pg.screenshot(path=f"{heim}/{name}.png")
            sicht="(s=>{const e=document.querySelector(s).getBoundingClientRect(),t=document.elementFromPoint(e.left+e.width/2,e.top+e.height/2);return e.width>0&&e.left>=0&&e.right<=innerWidth&&e.bottom<=innerHeight+1&&!!t&&!!t.closest(s)})"
            pruef(f"{name}: alles sichtbar",all(pg.evaluate(sicht,s) for s in ("#plankarte","#planmerken","#planneu","#planganz","#planpdf","#planzu","#planwert")),[s for s in ("#plankarte","#planmerken","#planneu","#planganz","#planpdf","#planzu","#planwert") if not pg.evaluate(sicht,s)])
            letzt=pg.locator("#planmasse button").last; letzt.click(); pruef(f"{name}: Löschen fragt nach","löschen?" in letzt.text_content()); letzt.click(); pg.wait_for_function(f"document.querySelectorAll('#planmasse button').length==={vorher}",timeout=9000); pruef(f"{name}: gelöscht",all(x["nr"]!=m["nr"] for x in json.loads((O/"einsatz.json").read_text(encoding="utf-8"))["masse"]))
            pg.locator("#planzu").click(); pg.wait_for_timeout(200)
            pg.locator("#edkarten .datei[data-id='raumkarte_20261229_110000'] button").first.click(); pg.wait_for_function("plan.karten.length&&plan.karten[0].texte.some(t=>/^M\\d/.test(t.text))"); pg.wait_for_timeout(300)
            da=pg.evaluate("(()=>{const a=[],q=CanvasRenderingContext2D.prototype,f=q.fillText;q.fillText=function(t,...r){a.push(t);return f.call(this,t,...r)};try{planMalen()}finally{q.fillText=f}return [plan.karten[0].texte.filter(t=>t.fett&&!/^M\\d/.test(t.text)&&/ m/.test(t.text)).map(t=>t.text),a]})()")
            pruef(f"{name}: Länge, Breite und eigenes Mass des Gangs sind lesbar angeschrieben",len(da[0])==2 and all(x in da[1] for x in da[0]) and any(x[0]=="M" for x in da[1]),da); pg.screenshot(path=f"{heim}/{name}_gang.png"); pg.locator("#planzu").click(); pg.wait_for_timeout(200)
            with ctx.expect_page() as neu: pg.locator("#edbericht").click()
            be=neu.value; be.wait_for_function("document.documentElement.dataset.fertig==='1'",timeout=12000); pruef(f"{name}: Einsatzbericht, nichts abgeschnitten",be.locator("figure.plan svg").count()==2 and be.evaluate("[...document.querySelectorAll('.flaeche')].every(f=>f.scrollHeight<=f.clientHeight+1&&f.scrollWidth<=f.clientWidth+1)"),be.evaluate("[...document.querySelectorAll('.flaeche')].map(f=>[f.scrollHeight-f.clientHeight,f.scrollWidth-f.clientWidth])"))
            pruef(f"{name}: keine Tabelle nur mit Kopf",be.evaluate("[...document.querySelectorAll('table.bt')].every(t=>t.querySelectorAll('tbody tr').length>0)")); be.close(); pruef(f"{name}: ohne Programmfehler",not pg.k,pg.k); ctx.close()
        br.close()
finally: proc.terminate(); proc.wait()
print("FEHLER:",fehler or "keine",flush=True); os._exit(1 if fehler else 0)
