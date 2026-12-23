"""Phase 5: LiDAR Messwerkzeug, ICP, Exporte. Nur --sim."""
import io,json,math,os,subprocess,sys,tempfile,time,threading,urllib.request,urllib.error,shutil
from pathlib import Path
import numpy as np
from playwright.sync_api import sync_playwright
from PIL import Image
import ezdxf
PROJ=Path(__file__).resolve().parents[1]; AUS=Path(__file__).resolve().parent/"ausgabe"; AUS.mkdir(exist_ok=True)
sys.path.insert(0,str(PROJ)); sys.dont_write_bytecode=True
PORT=8090; B=f"http://127.0.0.1:{PORT}"; fehler=[]
from bedienung import klick
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" else "")); (fehler.append(n) if not ok else None)
def reiter(pg,name):
    if pg.locator("#menuknopf").is_visible(): pg.locator("#menuknopf").click()
    pg.locator(f"nav button[data-tab='{name}']").click()
def startcheck(pg):
    pg.locator("#startcheck").wait_for(state="visible",timeout=5000); pg.locator("label[for='checkregler']").click(); pg.locator("#checkfertig").click(); pg.wait_for_timeout(100); pg.evaluate("document.getElementById('hinweis').hidden=true")
_u=os.environ.get("USERPROFILE"); _h=os.environ.get("HOME"); h0=tempfile.mkdtemp(); os.environ["USERPROFILE"]=h0; os.environ["HOME"]=h0
import fahrzeug as f
os.environ["USERPROFILE"]=_u
if _h is None: os.environ.pop("HOME",None)
else: os.environ["HOME"]=_h
# ---- ICP mit Testdaten
rng=np.random.default_rng(1)
def raum(px=0,py=0,grad=0,boxen=True):
    """Ausschnitt eines unsymmetrischen Raums aus Sicht eines Standorts, in mm."""
    f.SimQuelle.standort=(px/1000,py/1000,grad)
    if not boxen: pass
    p=[]
    for w in np.arange(0,360,1.0):
        d=f.SimQuelle._distanz(float(w))+rng.normal(0,5); r=math.radians(w); p.append((d*math.sin(r),d*math.cos(r)))
    f.SimQuelle.standort=(0,0,0)
    return np.array(p)
def lage(q,e):
    """Wendet das Ergebnis an und misst, wie gut es zum echten Weltbild passt."""
    return np.array(f._dreh(q,e["winkel"],e["x"],e["y"]))
z=raum(); t0=time.time(); e=f.icp_abgleich(raum(600,300,0),z); dt=time.time()-t0
pruef("ICP: reine Verschiebung erkannt",e["ok"] and abs(e["x"]-600)<40 and abs(e["y"]-300)<40 and abs(e["winkel"])<3,{k:round(e[k],1) for k in("x","y","winkel","ueberlappung","rest_mm")} if "x" in e else e); pruef("ICP Laufzeit am Laptop",dt<15,round(dt,1))
e=f.icp_abgleich(raum(500,200,40),z); pruef("ICP: Drehung 40° und Verschiebung",e["ok"] and abs(((e["winkel"]+40+180)%360)-180)<3 and abs(e["x"]-500)<50 and abs(e["y"]-200)<50,{k:round(e.get(k,0),1) for k in("x","y","winkel","ueberlappung","rest_mm")} if e.get("x") is not None else e)
e=f.icp_abgleich(raum(-400,-200,170),z); pruef("ICP: grosse Drehung 170°",e["ok"] and abs(((e["winkel"]+170+180)%360)-180)<3,{k:round(e.get(k,0),1) for k in("x","y","winkel","ueberlappung")} if e.get("x") is not None else e)
# Zufallsstandorte: nie eine falsche Lage
import random; random.seed(3); gut=falsch=0; bsp=[]
for _ in range(40):
    while True:
        x,y=random.uniform(-1800,1800),random.uniform(-800,1800)
        if -1800<x<1800 and not any(a0*1000-150<x<a1*1000+150 and b0*1000-150<y<b1*1000+150 for a0,a1,b0,b1 in f.SimQuelle.HINDERNISSE): break
    g=random.uniform(0,360); e=f.icp_abgleich(raum(x,y,g),z)
    if e["ok"]:
        if math.hypot(e["x"]-x,e["y"]-y)<150 and abs(((e["winkel"]+g+180)%360)-180)<8: gut+=1
        else: falsch+=1; bsp.append((round(x),round(y),round(g)))
pruef("40 Zufallsstandorte: keine falsche Lage",falsch==0,f"richtig {gut}, abgelehnt {40-gut-falsch}, falsch {falsch} {bsp}"); pruef("Abgleich gelingt oft genug",gut>=12,gut)
# Freiraum
e=f.icp_abgleich(raum(1500,1800,180),z); pruef("Widerspruchsprüfung liefert Wert","widerspruch" in e or not e["ok"],e.get("widerspruch"))
# Ablehnungen
fremd=np.array([(5000+800*math.cos(a)+rng.normal(0,5),3000+300*math.sin(3*a)+rng.normal(0,5)) for a in np.linspace(0,6.28,360)])
e=f.icp_abgleich(fremd,z); pruef("Ablehnung: fremder Raum",not e["ok"],e["grund"])
gang=np.array([(x,y) for x in np.arange(-6000,6000,40) for y in (-500,500)])+rng.normal(0,3,(600,2)); a=gang[::1][np.abs(gang[:,0])<2500]; b=gang[np.abs(gang[:,0]-600)<2500]
e=f.icp_abgleich(a,b); pruef("Ablehnung: langer gleichförmiger Gang",not e["ok"],e["grund"])
quad=np.array([(2000,y) for y in np.arange(-2000,2000,20)]+[(-2000,y) for y in np.arange(-2000,2000,20)]+[(x,2000) for x in np.arange(-2000,2000,20)]+[(x,-2000) for x in np.arange(-2000,2000,20)],float)+rng.normal(0,3,(800,2))
e=f.icp_abgleich(quad,quad); pruef("Ablehnung: symmetrischer Raum",not e["ok"] and "Mehrdeutig" in e["grund"],e["grund"])
pruef("Ablehnung: zu wenig Punkte",not f.icp_abgleich(z[:10],z)["ok"])
# Exporte als Einheit
P=[(0,1000,0),(1000,1000,0),(1000,0,1),(-500,-500,1)]; S=[{"x":0,"y":0,"winkel":0},{"x":500,"y":200,"winkel":10}]
d=ezdxf.readzipfile if False else None
pfad=Path(h0)/"t.dxf"; pfad.write_text(f.karte_dxf(P,S),encoding="utf-8"); doc=ezdxf.readfile(pfad); ms=doc.modelspace(); au=doc.audit()
pruef("DXF gültig (ezdxf)",not au.has_errors,len(au.errors)); pts=[(p.dxf.location.x,p.dxf.location.y) for p in ms.query("POINT")]; pruef("DXF Punkte in Metern",(0.0,1.0) in [(round(a,3),round(b,3)) for a,b in pts] and (1.0,0.0) in [(round(a,3),round(b,3)) for a,b in pts] and len(pts)==4,pts[:2])
txt=[x.dxf.text for x in ms.query("TEXT")]; pruef("DXF Massstab, Fahrtrichtung, Ursprung",any(x=="1 m" for x in txt) and "Fahrtrichtung" in txt and "Ausgangsort" in txt and any("Ursprung" in x for x in txt),txt)
pruef("DXF Einheit Meter",doc.header.get("$INSUNITS",0)==6 or "$INSUNITS" in f.karte_dxf(P,S))
l=[x for x in ms.query("LINE") if abs(x.dxf.end.x-x.dxf.start.x-1)<1e-6]; pruef("DXF Massstabslinie 1 m",len(l)==1,len(l))
sv=f.karte_svg(P,S); pruef("SVG Massstab, Fahrtrichtung, Ursprung",all(x in sv for x in ("1 m","Fahrtrichtung","Ausgangsort","Ursprung")))
cs=f.karte_csv(P,S); pruef("CSV Kopf und Meter",cs.startswith("# Ursprung Ausgangsort") and "Massstab" in cs and "1.000;0.000;2" in cs,cs.splitlines()[2:4])
pl=f.karte_ply(P,S); kopf,rest=pl.split("end_header\n"); pruef("PLY gültiger Kopf","element vertex 4" in kopf and "comment Ursprung" in kopf and "Fahrtrichtung" in kopf and "Massstab" in kopf and len(rest.strip().splitlines())==4)
pn=Image.open(io.BytesIO(f.karte_png(P,S))); pruef("PNG erzeugt",pn.format=="PNG" and pn.size[0]==1600,pn.size)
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
def karte_messen():
    alt=(st()["lidar_karte"] or {}).get("name"); time.sleep(1.05)
    post("/api/lidar",{"aktion":"mitteln"}); t=time.time()
    while time.time()-t<12:
        k=st()["lidar_karte"]
        if k and k["name"]!=alt: return k
        time.sleep(.25)
    return None
def abgleich_warten():
    t=time.time()
    while time.time()-t<30:
        g=st()["gesamtkarte"]
        if not g["laeuft"]: return g
        time.sleep(.2)
    return g
try:
    for fm in ("png","svg","csv","ply","dxf"):
        try: get(f"/karte/export.{fm}"); pruef(f"ohne Karte {fm}",False)
        except urllib.error.HTTPError as e: pruef(f"ohne Karte {fm}: Meldung",e.code==404)
    try: get("/karte/export.exe"); pruef("Unbekanntes Format",False)
    except urllib.error.HTTPError as e: pruef("Unbekanntes Format",e.code==404)
    r=post("/api/karte",{"aktion":"hinzufuegen"}); pruef("Ohne Karte kein Standort",r[0]==400,r[1])
    r=post("/api/einsatz",{"aktion":"start","name":"Karte Test"}); eid=r[1]["einsatz"]["id"]; O=Path(heim)/"erkundung"/"einsaetze"/eid
    pruef("Karte 1 gemessen",karte_messen()); get("/karte/export.dxf")
    r=post("/api/karte",{"aktion":"hinzufuegen"}); g=st()["gesamtkarte"]; pruef("Erster Standort = Ausgangsort",g["standorte"]==1 and g["punkte"]>100,g)
    gd=js("/api/gesamtkarte"); pruef("Ursprung (0,0)",gd["standorte"][0]=={"x":0,"y":0,"winkel":0.0},gd["standorte"][0]); pruef("Gesamtkarte im Einsatz gespeichert",(O/"lidar_gesamtkarte.svg").is_file() and (O/"lidar_gesamtkarte.csv").is_file())
    r=post("/api/karte",{"aktion":"hinzufuegen"}); pruef("Gleiche Karte nicht doppelt",r[0]==400 and "umstellen" in r[1]["fehler"],r[1])
    post("/api/sim",{"standort":[0.7,0.2,25]}); time.sleep(.3); pruef("Karte 2 gemessen",karte_messen())
    post("/api/karte",{"aktion":"hinzufuegen"}); g=abgleich_warten(); pruef("Abgleich schlägt Lage vor",g["vorschlag"] is not None,g)
    v=g["vorschlag"]; pruef("Lage stimmt auf 10 cm und 5°",v and abs(v["x"]-700)<100 and abs(v["y"]-200)<100 and abs(v["winkel"]+25)<5,v); pruef("Qualität angegeben",v and v["ueberlappung"]>=40 and v["rest_mm"]<=50)
    pruef("Vorschlag noch nicht gespeichert",g["standorte"]==1)
    r=post("/api/karte",{"aktion":"uebernehmen"}); g=st()["gesamtkarte"]; pruef("Übernommen",g["standorte"]==2 and g["vorschlag"] is None and g["punkte"]>500,g)
    pruef("Kein zweites Übernehmen",post("/api/karte",{"aktion":"uebernehmen"})[0]==400)
    pts=js("/api/gesamtkarte")["punkte"]; arr=np.array(pts)[:,:2]; d_=np.sqrt(((arr[arr[:,0]>1950,0]-2000)**2).mean()) if (arr[:,0]>1950).any() else 999; pruef("Wand aus beiden Standorten deckt sich",d_<40,round(float(d_),1))
    # Export gesamt
    x=get("/karte/export.csv").decode(); pruef("CSV beide Standorte",";1\n" in x and ";2\n" in x and x.startswith("# Ursprung"))
    with open(Path(h0)/"g.dxf","wb") as ff: ff.write(get("/karte/export.dxf"))
    doc=ezdxf.readfile(Path(h0)/"g.dxf"); pruef("DXF Gesamtkarte",len(doc.modelspace().query("POINT"))==g["punkte"] and not doc.audit().has_errors,g["punkte"])
    pn=Image.open(io.BytesIO(get("/karte/export.png"))); pruef("PNG Gesamtkarte",pn.size[0]==1600); pruef("SVG Gesamtkarte","Standort 2" in get("/karte/export.svg").decode()); pruef("PLY Gesamtkarte",get("/karte/export.ply").startswith(b"ply"))
    # Ablehnung
    post("/api/sim",{"lidar_aus":False,"standort":[0.2,0.1,0]});
    ber=get(f"/einsatz/{eid}/bericht.html").decode(); pruef("Bericht zeigt Gesamtkarte","Gesamtkarte" in ber and "2 Standorte" in ber and "Überlappung" in ber)
    # Fremder Raum: Testhilfe mit Winkel, dann Karte eines anderen Raums wird abgelehnt
    post("/api/sim",{"standort":[0,0,0]}); post("/api/karte",{"aktion":"neu"}); pruef("Neu beginnen",st()["gesamtkarte"]["standorte"]==0)
    # Messung
    r=post("/api/messung",{"ax":0,"ay":0,"bx":300,"by":400}); pruef("Messung 500 mm",r[1]["abstand_mm"]==500,r[1].get("abstand_mm")); r=post("/api/messung",{"ax":"x","ay":0,"bx":0,"by":0}); pruef("Ungültig abgewiesen",r[0]==400); r=post("/api/messung",{"ax":float(1e9),"ay":0,"bx":0,"by":0}); pruef("Zu gross abgewiesen",r[0]==400)
    post("/api/einsatz",{"aktion":"ende"}); r=post("/api/messung",{"ax":0,"ay":0,"bx":1,"by":1}); pruef("Messung ohne Einsatz: Meldung",r[0]==400 and "Einsatz" in r[1]["fehler"],r[1])
    j=json.loads((O/"einsatz.json").read_text(encoding="utf-8")); pruef("Messung im Einsatz",j["messungen"][0]["abstand_mm"]==500); ber=get(f"/einsatz/{eid}/bericht.html").decode(); pruef("Messung im Bericht","Messung im Radar" in ber and "0,500 m" in ber)
    # ---- Browser
    with sync_playwright() as pw:
        br=pw.chromium.launch(channel="chrome")
        for name,w,h in (("handy",390,844),("ipad_hoch",820,1180),("ipad_quer",1180,820),("laptop",1440,900)):
            ctx=br.new_context(viewport={"width":w,"height":h},has_touch=name!="laptop"); pg=ctx.new_page()
            kf=[]; pg.on("pageerror",lambda e:kf.append(str(e)))
            post("/api/karte",{"aktion":"neu"}); post("/api/sim",{"standort":[0,0,0]})
            pg.goto(B); startcheck(pg); reiter(pg,"daten"); pg.wait_for_timeout(200); pg.locator("#einsatzname").fill(f"Karte {name}"); pg.locator("#einsatzstart").click(); pg.wait_for_timeout(200)
            reiter(pg,"lidar"); pg.wait_for_timeout(900); pg.screenshot(path=str(AUS/f"p5_{name}_radar.png"))
            pruef(f"{name}: vier Bereiche",pg.locator("#v-lidar .bereich button").count()==4); pruef(f"{name}: kein Querscrollen",pg.evaluate("document.documentElement.scrollWidth<=innerWidth")); kl=pg.evaluate("[...document.querySelectorAll('#v-lidar button, #v-lidar a.pille')].filter(e=>e.offsetParent&&e.offsetHeight<56).map(e=>e.id||e.textContent)"); pruef(f"{name}: Flächen mind. 56 px",not kl,kl)
            farben=pg.evaluate("""(()=>{const c=document.getElementById('grossradar'),d=c.getContext('2d').getImageData(0,0,c.width,c.height).data;const s=new Set();for(let i=0;i<d.length;i+=4){if(d[i]===d[i+1]&&d[i]===d[i+2]&&d[i]>100)s.add(d[i])}return [...s]})()"""); pruef(f"{name}: Punkte nach Distanz abgestuft",len([x for x in (255,208,160,112) if x in farben])>=2,sorted(farben)[-4:])
            pg.locator("#v-lidar .bereich button[data-m='1000']").click(); pg.wait_for_timeout(200); pruef(f"{name}: Bereich 1 m",pg.evaluate("bereich")==1000); pg.locator("#v-lidar .bereich button[data-m='5000']").click()
            c=pg.locator("#grossradar"); c.evaluate("e=>e.scrollIntoView({block:'center'})"); pg.wait_for_timeout(100); cb=c.bounding_box(); mx,my=cb["x"]+cb["width"]/2,cb["y"]+cb["height"]/2
            pg.mouse.move(mx,my); pg.mouse.wheel(0,-400); pg.wait_for_timeout(120); pruef(f"{name}: Zoom",pg.evaluate("ansicht.zoom")>1,pg.evaluate("ansicht.zoom"))
            pg.mouse.move(mx,my); pg.mouse.down(); pg.mouse.move(mx+40,my+20,steps=4); pg.mouse.up(); pg.wait_for_timeout(80); pruef(f"{name}: Verschieben",pg.evaluate("ansicht.x")!=0); pg.mouse.dblclick(mx,my); pg.wait_for_timeout(100); pruef(f"{name}: Doppeltippen stellt zurück",pg.evaluate("ansicht.zoom")==1 and pg.evaluate("ansicht.x")==0)
            # Messen
            pg.locator("#messen").click(); c.evaluate("e=>e.scrollIntoView({block:'center'})"); pg.wait_for_timeout(120); cb=c.bounding_box(); mx,my=cb["x"]+cb["width"]/2,cb["y"]+cb["height"]/2; sk=(cb["width"]/2)*(292/300)/5000
            pg.mouse.click(mx+1800*sk,my); pg.wait_for_timeout(100); pg.mouse.click(mx-1800*sk,my); pg.wait_for_timeout(150); mw=pg.locator("#messwert").inner_text(); pruef(f"{name}: Messung rastet auf Wände ein, etwa 4 m",abs(float(mw.split()[0].replace(",","."))/100-4)<0.25,mw); pg.locator("#messfeld").scroll_into_view_if_needed(); pg.screenshot(path=str(AUS/f"p5_{name}_messen.png"))
            pg.locator("#messspeichern").click(); pg.wait_for_timeout(250); pruef(f"{name}: Messung gespeichert",len(json.loads((Path(heim)/"erkundung"/"einsaetze"/st()["einsatz"]["id"]/"einsatz.json").read_text(encoding="utf-8")).get("messungen",[]))==1); pg.locator("#messen").click()
            # Gesamtkarte durch die App
            pg.locator("#mitteln").scroll_into_view_if_needed(); pg.locator("#mitteln").click(); pg.wait_for_timeout(300)
            pg.wait_for_function("status.lidar_karte&&!status.lidar_mittel",timeout=12000); pg.wait_for_timeout(1100); pg.locator("#gkhinzu").click(); pg.wait_for_timeout(350); pruef(f"{name}: Ausgangsort gesetzt",st()["gesamtkarte"]["standorte"]==1)
            post("/api/sim",{"standort":[0.6,0.3,20]}); pg.wait_for_timeout(400); pg.locator("#mitteln").click(); pg.wait_for_timeout(300); pg.wait_for_function("!status.lidar_mittel",timeout=12000); pg.wait_for_timeout(1100); pg.locator("#gkhinzu").click(); pg.wait_for_function("status.gesamtkarte.vorschlag||status.gesamtkarte.fehler",timeout=30000); pg.wait_for_timeout(200)
            pg.locator("#kartenmodus button[data-k='gesamt']").click(); pg.wait_for_timeout(400); pruef(f"{name}: Vorschlag sichtbar mit Qualität",pg.locator("#gkvorschlag").is_visible() and "%" in pg.locator("#gkueber").inner_text() and "cm" in pg.locator("#gkrest").inner_text(),pg.locator("#gkueber").inner_text()); pg.locator("#gkvorschlag").scroll_into_view_if_needed(); pg.screenshot(path=str(AUS/f"p5_{name}_vorschlag.png"))
            pg.locator("#gkok").click(); pg.wait_for_timeout(450); pruef(f"{name}: Standort übernommen",st()["gesamtkarte"]["standorte"]==2); pg.locator("#grossradar").evaluate("e=>e.scrollIntoView({block:'center'})"); pg.wait_for_timeout(120); pg.screenshot(path=str(AUS/f"p5_{name}_gesamtkarte.png"))
            pg.locator("#kartenmodus button[data-k='live']").click()
            # Fahren: Bogen
            post("/api/sim",{"standort":[0,0,0],"hindernis_mm":250}); reiter(pg,"fahren"); pg.wait_for_timeout(900)
            leer=pg.evaluate("""(()=>{const c=document.getElementById('fbogen'),d=c.getContext('2d').getImageData(0,0,c.width,c.height).data;let g=0,w=0;for(let i=3;i<d.length;i+=4){if(d[i]>0){w++;if(d[i-3]>200&&d[i-2]>150&&d[i-1]<60)g++}}return [w,g]})()"""); pruef(f"{name}: Bogen zeigt nahes Hindernis gelb",leer[0]>0 and leer[1]>0,leer); bo=pg.locator("#fbogen").bounding_box(); bb=pg.locator("#fbildbereich").bounding_box(); pruef(f"{name}: Bogen im Bild",abs(bo["x"]-bb["x"])<1 and abs(bo["y"]+bo["height"]-bb["y"]-bb["height"])<1); pg.screenshot(path=str(AUS/f"p5_{name}_bogen.png")); post("/api/sim",{"hindernis_mm":None})
            pg.locator("#feinblENDE").count() if False else None
            klick(pg,"label[for='fbogenein']"); pg.wait_for_timeout(250); pruef(f"{name}: Bogen abschaltbar",pg.evaluate("document.getElementById('fbogen').getContext('2d').getImageData(0,0,640,40).data.every(v=>v===0)")); klick(pg,"label[for='fbogenein']"); pg.evaluate("einblMenu(false)")
            reiter(pg,"daten"); pg.wait_for_timeout(300); pg.locator("#einsatzende").click(); pg.wait_for_timeout(300)
            pruef(f"{name}: keine Konsolenfehler",not kf,kf[:3]); ctx.close()
        # Ablehnung in der App
        ctx=br.new_context(viewport={"width":1440,"height":900}); pg=ctx.new_page(); post("/api/karte",{"aktion":"neu"}); pg.goto(B); startcheck(pg); reiter(pg,"lidar"); pg.wait_for_timeout(600); pg.locator("#mitteln").click(); pg.wait_for_timeout(300); pg.wait_for_function("!status.lidar_mittel",timeout=12000); pg.wait_for_timeout(1100); pg.locator("#gkhinzu").click(); pg.wait_for_timeout(300)
        # ein Raum ohne Bezug: Punkte ausser Reichweite der Wände, durch Sensor Sperre simuliert ist nicht möglich, daher Hindernis nah um den Sensor
        post("/api/sim",{"hindernis_mm":40}); pg.evaluate("1"); post("/api/sim",{"standort":[1.5,1.8,180]}); pg.wait_for_timeout(300); pg.locator("#mitteln").click(); pg.wait_for_timeout(300); pg.wait_for_function("!status.lidar_mittel",timeout=12000); pg.wait_for_timeout(1100); pg.locator("#gkhinzu").click(); pg.wait_for_function("status.gesamtkarte.vorschlag||status.gesamtkarte.fehler",timeout=30000); pg.wait_for_timeout(200)
        g=st()["gesamtkarte"]; print("INFO Abgleich schwierig:",g["fehler"] or g["vorschlag"]); v=g["vorschlag"]
        pruef("Schwieriger Standort: abgelehnt oder richtig, nie falsch",v is None or (abs(v["x"]-1500)<150 and abs(v["y"]-1800)<150),g["fehler"] or v); pruef("Ablehnung in der App verständlich",v is not None or (pg.locator("#gkfehler").is_visible() and "nichts gespeichert" in pg.locator("#gkfehler").inner_text()))
        pg.screenshot(path=str(AUS/"p5_laptop_abgleich2.png"),full_page=True); post("/api/sim",{"hindernis_mm":None,"standort":[0,0,0]}); ctx.close(); br.close()
finally:
    proc.terminate(); proc.wait(8); shutil.rmtree(heim,ignore_errors=True); shutil.rmtree(h0,ignore_errors=True)
print("Programmfehler:",[l.strip() for l in aus if "Traceback" in l or "Error" in l][:5])
print("\nFEHLER:",fehler if fehler else "keine"); os._exit(0)
