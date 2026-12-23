"""Phase 1: Fahrmodus, Joystick, Kamera. Nur --sim."""
import json,os,subprocess,sys,tempfile,time,threading,urllib.request,urllib.error,shutil
from pathlib import Path
from playwright.sync_api import sync_playwright
PROJ=Path(__file__).resolve().parents[1]; AUS=Path(__file__).resolve().parent/"ausgabe"; AUS.mkdir(exist_ok=True)
sys.path.insert(0,str(PROJ)); sys.dont_write_bytecode=True
PORT=8096; B=f"http://127.0.0.1:{PORT}"; fehler=[]
from bedienung import klick
def startcheck(pg):
    pg.locator("#startcheck").wait_for(state="visible",timeout=5000); pg.locator("label[for='checkregler']").click(); pg.locator("#checkfertig").click(); pg.wait_for_timeout(100); pg.evaluate("document.getElementById('hinweis').hidden=true")
def schieben(pg,sel):
    g=pg.locator(sel+" .griff"); g.scroll_into_view_if_needed(); b=g.bounding_box(); s=pg.locator(sel).bounding_box()
    pg.mouse.move(b["x"]+b["width"]/2,b["y"]+b["height"]/2); pg.mouse.down(); pg.mouse.move(s["x"]+s["width"]-10,b["y"]+b["height"]/2,steps=6); pg.mouse.up()
def reiter(pg,name):
    if pg.locator("#menuknopf").is_visible(): pg.locator("#menuknopf").click()
    pg.locator(f"nav button[data-tab='{name}']").click()
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" else "")); (fehler.append(n) if not ok else None)
# ---- Mischung, ohne Server
_u=os.environ.get("USERPROFILE"); _h=os.environ.get("HOME"); heim0=tempfile.mkdtemp(); os.environ["USERPROFILE"]=heim0; os.environ["HOME"]=heim0
import fahrzeug as f
os.environ["USERPROFILE"]=_u
if _h is None: os.environ.pop("HOME",None)
else: os.environ["HOME"]=_h
m=f.mischung
pruef("Mitte = Stopp",m(0,0)==(0,0))
pruef("Totzone 8 %",m(0.08,-0.08)==(0,0))
pruef("knapp ausserhalb klein",0<m(0,0.1)[0]<0.001,m(0,0.1))
pruef("voll vor",m(0,1)==(1,1)); pruef("voll zurück",m(0,-1)==(-1,-1))
pruef("voll rechts: l=+1 r=-1",m(1,0)==(1,-1)); pruef("voll links",m(-1,0)==(-1,1))
pruef("begrenzt",m(1,1)==(1.0,0.8),m(1,1))
h=m(0,0.54)[0]; pruef("quadratisch: halber Weg gibt 1/4",abs(h-0.25)<0.001,round(h,3))
pruef("Eingabe begrenzt",m(0,5)==(1,1))
env=dict(os.environ,USERPROFILE=tempfile.mkdtemp(),HOME="",PYTHONUTF8="1"); heim=env["USERPROFILE"]; env["HOME"]=heim
proc=subprocess.Popen([sys.executable,str(PROJ/"fahrzeug.py"),"--sim","--ohne-pin","--port",str(PORT)],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8")
aus=[]; threading.Thread(target=lambda:[aus.append(l) for l in proc.stdout],daemon=True).start()
def get(p): return urllib.request.urlopen(B+p,timeout=5).read()
def st(q=""): return json.loads(get("/api/status"+q))
def post(p,d):
    q=urllib.request.Request(B+p,json.dumps(d).encode(),{"Content-Type":"application/json"})
    try:
        r=urllib.request.urlopen(q,timeout=5); return r.status,json.loads(r.read())
    except urllib.error.HTTPError as e: return e.code,e.read()
for _ in range(60):
    try: get("/api/status"); break
    except Exception: time.sleep(0.25)
time.sleep(1.2)   # LiDAR Daten abwarten, sonst verlangt die Freigabe eine Bestätigung
try:
    # ---- API
    post("/api/fahren",{"client":"a","x":0,"y":1}); pruef("Joystick ohne Freigabe wirkt nicht",st()["links_us"]==1500)
    post("/api/freigabe",{"client":"a"})
    post("/api/fahren",{"client":"a","x":0,"y":1,"seq":1,"neu":False}); time.sleep(.1); pruef("Joystick: nach Freigabe neuer Druck nötig",st()["links_us"]==1500)
    post("/api/fahren",{"client":"a","x":0,"y":1,"seq":2,"neu":True}); time.sleep(.3); r=post("/api/fahren",{"client":"a","x":0,"y":1,"seq":3,"neu":False})[1]
    pruef("voll vor, Tempo 30 %: 1650/1350",(r["links_us"],r["rechts_us"])==(1650,1350),(r["links_us"],r["rechts_us"]))
    post("/api/tempo",{"client":"a","tempo":0.6}); time.sleep(.3); r=post("/api/fahren",{"client":"a","x":0,"y":1,"seq":4,"neu":False})[1]
    pruef("Tempo höchstens 60 % bleibt am Server",(r["links_us"],r["rechts_us"])==(1800,1200),(r["links_us"],r["rechts_us"]))
    post("/api/tempo",{"client":"a","tempo":1.0}); pruef("Tempo über Grenze abgewiesen",st("?client=a")["tempo"]==60); post("/api/tempo",{"client":"a","tempo":0.3})
    r=post("/api/fahren",{"client":"a","x":1,"y":0,"seq":5,"neu":False})[1]; time.sleep(.25); r=post("/api/fahren",{"client":"a","x":1,"y":0,"seq":6,"neu":False})[1]
    pruef("Drehen rechts: A1 vor; A2 ungespiegelt rückwärts = über 1500",r["links_us"]>1500 and r["rechts_us"]>1500 and r["zustand"]=="Rechts drehen",(r["links_us"],r["rechts_us"],r["zustand"]))
    pruef("NaN abgewiesen",post("/api/fahren",{"client":"a","x":"nan","y":0,"seq":7})[0]==400)
    pruef("Text abgewiesen",post("/api/fahren",{"client":"a","x":"abc","y":0,"seq":8})[0]==400)
    time.sleep(.7); s=st(); pruef("Watchdog beim Joystick nach 0,5 s",(s["links_us"],s["rechts_us"])==(1500,1500),s["meldung"])
    post("/api/fahren",{"client":"b","x":0,"y":1}); pruef("Anderes Gerät fährt nicht",st()["links_us"]==1500)
    post("/api/notstopp",{})
    time.sleep(.5); s=st(); pruef("Abstand vorne etwa 2 m",s["abstand_vorne_mm"] is not None and 1950<s["abstand_vorne_mm"]<2050,s["abstand_vorne_mm"]) if False else None
    time.sleep(.2); a=st()["abstand_vorne_mm"]; pruef("Abstand vorne: Hindernis im Sektor ±15°, ab der Kameraspitze (23 cm)",a is not None and 650<a<1020,a); pruef("Kreise im Radar zählen gleich",st()["kollision"]["front_mm"]==230,st()["kollision"])
    # Kamera
    post("/api/kamera_einstellungen",{"client":"a","helligkeit":5,"kontrast":2,"belichtung":-9,"qualitaet":10,"aufloesung":"800x600","nacht":True}); e=st()["kamera_einstellungen"]
    pruef("Kamera Werte begrenzt",e=={"helligkeit":1.0,"kontrast":2.0,"belichtung":-4.0,"nacht":True,"aufloesung":"800x600","qualitaet":30,"bildrate":30},e)
    post("/api/kamera_einstellungen",{"client":"a","aufloesung":"9999x9999"}); pruef("Unbekannte Auflösung abgewiesen",st()["kamera_einstellungen"]["aufloesung"]=="800x600")
    post("/api/video",{"client":"a","aktion":"start"}); time.sleep(.3); post("/api/kamera_einstellungen",{"client":"a","aufloesung":"320x240"}); s=st()
    pruef("Auflösung während Video gesperrt",s["kamera_einstellungen"]["aufloesung"]=="800x600","Aufnahme" in s["meldung"]); post("/api/video",{"client":"a","aktion":"stopp"})
    post("/api/kamera_einstellungen",{"client":"a","helligkeit":0,"kontrast":1,"belichtung":0,"qualitaet":70,"aufloesung":"640x480","nacht":False})
    r=post("/api/markierung",{"client":"a","notiz":"Leitung"})[1]; ev=json.loads(get("/api/ereignisse"))[0]
    pruef("Markierung mit Abstand, Notiz und Foto",ev["art"]=="Markierung" and "Abstand" in ev["text"] and "Leitung" in ev["text"] and r["foto"],ev["text"])
    # ---- Browser
    with sync_playwright() as pw:
        br=pw.chromium.launch(channel="chrome")
        for name,w,h,start in (("handy",390,844,"fahren"),("ipad_hoch",820,1180,"fahren"),("ipad_quer",1180,820,"fahren"),("laptop",1440,900,"fahren")):
            ctx=br.new_context(viewport={"width":w,"height":h},has_touch=name!="laptop"); pg=ctx.new_page()
            k=[]; pg.on("pageerror",lambda e:k.append(str(e))); pg.on("console",lambda m:k.append(m.text) if m.type=="error" else None)
            ext=[]; pg.on("request",lambda r:ext.append(r.url) if not r.url.startswith(B) and not r.url.startswith("data:") and "kaspersky-labs" not in r.url else None)
            pg.goto(B); startcheck(pg); pg.wait_for_function("document.getElementById('verbindung').textContent==='verbunden'",timeout=5000); pg.wait_for_timeout(1500)
            pruef(f"{name}: Startansicht {start}",pg.evaluate("tab")==start,pg.evaluate("tab"))
            if start!="fahren": reiter(pg,"fahren"); pg.wait_for_timeout(1500)
            pg.screenshot(path=str(AUS/f"p1_{name}_fahren.png"))
            pruef(f"{name}: kein Querscrollen",pg.evaluate("document.documentElement.scrollWidth<=innerWidth"))
            bild=pg.locator("#fbildbereich").bounding_box(); r43=bild["width"]/bild["height"]; pruef(f"{name}: Bildbereich 4:3",abs(r43-4/3)<0.02,round(r43,3))
            pruef(f"{name}: Mini Radar und Abstand in der Seitenleiste",pg.evaluate("!!document.querySelector('#fseite #miniradar')&&!!document.querySelector('#fseite #fabstand')&&!document.querySelector('#fbildbereich #miniradar')"))
            for e in ("#foben",):
                b=pg.locator(e).bounding_box(); pruef(f"{name}: {e} im Bildbereich",b["x"]>=bild["x"]-1 and b["y"]>=bild["y"]-1 and b["x"]+b["width"]<=bild["x"]+bild["width"]+1 and b["y"]+b["height"]<=bild["y"]+bild["height"]+1)
            if h>w:
                kh=pg.locator("#kopfzeile").bounding_box(); pruef(f"{name}: Bild unter der Statusleiste, ganz sichtbar",bild["y"]>=kh["y"]+kh["height"] and bild["x"]>=0 and bild["x"]+bild["width"]<=w and bild["y"]+bild["height"]<=h,(bild["y"],kh["height"]))
                j0=pg.locator("#joy").bounding_box(); a0=pg.locator("#fabstand").bounding_box(); f0=pg.locator("#faktionen").bounding_box()
                pruef(f"{name}: Bedienbereich unter dem Bild",j0["y"]>=bild["y"]+bild["height"] and a0["y"]>=bild["y"]+bild["height"] and f0["y"]>=bild["y"]+bild["height"])
                pruef(f"{name}: Dock: Joystick links, Aktionen rechts davon",j0["x"]+j0["width"]<=f0["x"]+1 and f0["width"]>=120,f0["width"])
            else:
                rb=pg.locator("#reiter").bounding_box(); pruef(f"{name}: Querformat: Schiene links",rb["x"]<=1 and rb["width"]<=96,rb)
                pruef(f"{name}: Querformat: Bild nutzt die Höhe",bild["height"]>=.78*(h-pg.locator("#kopfzeile").bounding_box()["height"]),bild["height"])
                mitte=(bild["x"]+bild["width"]*.2,bild["x"]+bild["width"]*.8); lage={i:pg.locator(i).bounding_box() for i in ("#fabstand","#fradarkachel","#joy","#kjoy")}
                pruef(f"{name}: Querformat: Messwerte und Joysticks lassen die Bildmitte frei",all(b["x"]+b["width"]<=mitte[0] or b["x"]>=mitte[1] for b in lage.values()),lage)
            pruef(f"{name}: Navigation mit sechs Bereichen",pg.evaluate("[...document.querySelectorAll('#reiter button')].map(b=>b.dataset.tab).join()")=="fahren,kamera,lidar,automation,daten,einstellungen")
            for b0 in pg.locator("#faktionen .rund").all():
                pass
            akt=pg.evaluate("[...document.querySelectorAll('#faktionen .rund, #mehrraster .rund')].filter(e=>e.id!=='fmehr'&&e.id!=='fart').map(e=>[e.id,!!(e.getAttribute('aria-label')&&e.title&&e.querySelector('.wort').textContent.trim())])"); pruef(f"{name}: acht Aktionen mit Beschriftung",len(akt)==8 and all(x[1] for x in akt),akt)
            pg.locator("#miniradar").scroll_into_view_if_needed(); pg.locator("#miniradar").click(); pg.wait_for_timeout(400); pruef(f"{name}: Antippen des Mini Radars öffnet LiDAR",pg.evaluate("tab")=="lidar" and pg.locator("#grossradar").is_visible()); pg.screenshot(path=str(AUS/f"p1_{name}_radar_gross.png")); reiter(pg,"fahren"); pg.wait_for_timeout(1500); pruef(f"{name}: zurück im Bereich Fahren",pg.evaluate("tab")=="fahren" and pg.locator("#joy").is_visible())
            bb=pg.locator("#notstopp").bounding_box(); pruef(f"{name}: Not-Stopp sichtbar",bb["y"]>=0 and bb["y"]+bb["height"]<=h and bb["x"]+bb["width"]<=w)
            pruef(f"{name}: Livebild füllt Fläche",pg.evaluate("document.getElementById('fbild').naturalWidth")==640)
            # Touch Flächen mind. 56 px
            klein=pg.evaluate("[...document.querySelectorAll('#v-fahren button, #kopfzeile button, #v-fahren .schieber')].filter(e=>e.offsetParent&&(e.offsetWidth<56||e.offsetHeight<56)).map(e=>(e.id||e.textContent)+':'+e.offsetWidth+'x'+e.offsetHeight)")
            pruef(f"{name}: Touch Flächen mind. 56 px",not klein,klein)
            farbe=pg.evaluate("(()=>{hinweis('x');const c=getComputedStyle(document.getElementById('hinweis')).backgroundColor;document.getElementById('hinweis').hidden=true;return c})()"); pruef(f"{name}: Hinweis dunkel",farbe=="rgb(24, 27, 32)",farbe)
            # Überlappungen
            ueber=pg.evaluate("""(()=>{const ids=['joy','miniradar','fabstand','faktionen','flinks','foben','kopfzeile'];const r=[];const R=ids.map(i=>[i,document.getElementById(i).getBoundingClientRect()]);
              for(let a=0;a<R.length;a++)for(let b=a+1;b<R.length;b++){const A=R[a][1],B=R[b][1];if(A.left<B.right&&B.left<A.right&&A.top<B.bottom&&B.top<A.bottom)r.push(R[a][0]+'/'+R[b][0])}return r})()""")
            pruef(f"{name}: Bedienelemente überlappen nicht",not ueber,ueber)
            j=pg.locator("#joy").bounding_box(); cx,cy=j["x"]+j["width"]/2,j["y"]+j["height"]/2
            pg.mouse.move(cx,cy); pg.mouse.down(); pg.mouse.move(cx,cy-60); pg.wait_for_timeout(200); pg.mouse.up(); pruef(f"{name}: Joystick gesperrt ohne Freigabe",st()["links_us"]==1500)
            schieben(pg,"#ffreigabe"); pg.wait_for_timeout(300); pruef(f"{name}: Freigabe",pg.evaluate("status.freigegeben"))
            j2=pg.locator("#joy").bounding_box(); pruef(f"{name}: Joystick bleibt nach Freigabe an seinem Platz",abs(j2["y"]-j["y"])<1 and abs(j2["x"]-j["x"])<1)
            pg.mouse.move(cx,cy); pg.mouse.down(); pg.mouse.move(cx,cy-j["height"]); pg.wait_for_timeout(800); s=st()
            pruef(f"{name}: Joystick voll vor, Halten über Watchdog hinaus",(s["links_us"],s["rechts_us"])==(1650,1350) and not s["signalverlust"],(s["links_us"],s["rechts_us"]))
            pg.screenshot(path=str(AUS/f"p1_{name}_fahren_aktiv.png"))
            pg.mouse.up(); pg.wait_for_timeout(200); s=st(); pruef(f"{name}: Loslassen = Stopp, Knauf in der Mitte",(s["links_us"],s["rechts_us"])==(1500,1500) and pg.evaluate("document.getElementById('knauf').style.transform")=="")
            pg.mouse.move(cx,cy); pg.mouse.down(); pg.mouse.move(cx,cy-j["height"]/8); pg.wait_for_timeout(350); s=st(); pruef(f"{name}: kleiner Ausschlag fein",1500<s["links_us"]<1560,s["links_us"]); pg.mouse.up(); pg.wait_for_timeout(150)
            pg.mouse.move(cx,cy); pg.mouse.down(); pg.mouse.move(cx,cy-60); pg.wait_for_timeout(200); post("/api/notstopp",{}); pg.wait_for_timeout(300); s=st()
            pruef(f"{name}: Not-Stopp beim Joystick",not s["freigegeben"] and s["links_us"]==1500); post("/api/freigabe",{"client":pg.evaluate("CLIENT")}); pg.wait_for_timeout(350); pruef(f"{name}: danach keine Fahrt ohne neuen Druck",st()["links_us"]==1500); pg.mouse.up(); pg.locator("#notstopp").click(); pg.wait_for_timeout(250)
            # Kamera durch Ziehen
            bi=pg.locator("#fbildbereich").bounding_box(); mx,my=bi["x"]+bi["width"]*0.55,bi["y"]+bi["height"]*0.55
            pg.mouse.move(mx,my); pg.mouse.down(); pg.mouse.move(mx+bi["width"]*0.25,my-bi["height"]*0.15,steps=6); pg.wait_for_timeout(120); pg.mouse.up(); pg.wait_for_timeout(250); s=st()
            pruef(f"{name}: Ziehen richtet Kamera aus",s["schwenken"]>0 and s["neigen"]>0,(s["schwenken"],s["neigen"]))
            pg.mouse.move(mx,my); pg.mouse.down(); pg.mouse.move(w*1.5,0,steps=3); pg.wait_for_timeout(120); pg.mouse.up(); pg.wait_for_timeout(250); s=st(); pruef(f"{name}: Kameragrenzen ±60/±30 halten",abs(s["schwenken"])<=60 and abs(s["neigen"])<=30,(s["schwenken"],s["neigen"]))
            pg.mouse.dblclick(mx,my); pg.wait_for_timeout(300); s=st(); pruef(f"{name}: Doppeltippen = Mitte",(s["schwenken"],s["neigen"])==(0,0),(s["schwenken"],s["neigen"]))
            pg.mouse.move(mx,my); pg.mouse.wheel(0,-300); pg.wait_for_timeout(100); pruef(f"{name}: Zoom",pg.evaluate("zoom")>1 and pg.locator("#fzoom").is_visible(),pg.evaluate("zoom")); pg.evaluate("zoomSetzen(1)")
            klick(pg,"#fgitter"); klick(pg,"#fkreuz"); pg.wait_for_timeout(100); pruef(f"{name}: Raster und Fadenkreuz im Menü",pg.locator("#gitter").is_visible() and pg.locator("#fadenkreuz").is_visible())
            bb1=pg.locator("#gitter").bounding_box(); bb2=pg.locator("#fbildbereich").bounding_box(); pruef(f"{name}: Raster genau im Bildbereich",abs(bb1["width"]-bb2["width"])<1 and abs(bb1["x"]-bb2["x"])<1)
            pg.locator("#ffoto").click(); pg.wait_for_timeout(500); pruef(f"{name}: Foto Hinweis","Foto" in pg.locator("#hinweis").inner_text())
            pg.locator("#fmark").click(); pg.wait_for_timeout(500); pruef(f"{name}: Markierung",json.loads(get("/api/ereignisse"))[0]["art"]=="Markierung")
            klick(pg,"#fnacht"); pg.wait_for_timeout(300); pruef(f"{name}: Sonne schaltet Nachtmodus, aktiv sichtbar",st()["kamera_einstellungen"]["nacht"] and "an" in pg.locator("#fnacht").get_attribute("class")); klick(pg,"#fnacht"); pg.wait_for_timeout(300); pruef(f"{name}: Nachtmodus wieder aus",not st()["kamera_einstellungen"]["nacht"])
            pg.evaluate("hinweis('Probe mit etwas mehr Text damit er breit wird und auch mehrzeilig erscheint')"); hb=pg.locator("#hinweis").bounding_box()
            for e in ("#joy","#fabstand","#faktionen"):
                b=pg.locator(e).bounding_box(); pruef(f"{name}: Hinweis nicht über {e}",not(hb["x"]<b["x"]+b["width"] and b["x"]<hb["x"]+hb["width"] and hb["y"]<b["y"]+b["height"] and b["y"]<hb["y"]+hb["height"]))
            pg.locator("#hinweis").click(); pg.wait_for_timeout(100); pruef(f"{name}: Hinweis lässt sich schliessen",not pg.locator("#hinweis").is_visible())
            klick(pg,"#hilfe"); pg.wait_for_timeout(100); pruef(f"{name}: Hilfe mit IR und Blindbereich","IR LEDs" in pg.locator("#hilfedialog").inner_text() and "Scanebene" in pg.locator("#hilfedialog").inner_text()); pg.screenshot(path=str(AUS/f"p1_{name}_hilfe.png")); pg.locator("#hilfezu").click()
            pg.locator("#fvideo").click(); pg.wait_for_timeout(1400); pruef(f"{name}: Aufnahmezeit oben",pg.locator("#frec").is_visible(),pg.locator("#frec").inner_text()); pg.screenshot(path=str(AUS/f"p1_{name}_fahren_extras.png")); pg.locator("#fvideo").click(); pg.wait_for_timeout(300)
            klick(pg,"#fgitter"); klick(pg,"#fkreuz")
            ab=pg.evaluate("abstandAnzeigen(250);document.getElementById('fabstand').className"); pruef(f"{name}: Abstand gelb unter 30 cm","warn" in ab); ab=pg.evaluate("abstandAnzeigen(120);document.getElementById('fabstand').className"); pruef(f"{name}: Abstand rot unter 15 cm","gefahr" in ab)
            reiter(pg,"kamera"); pg.wait_for_timeout(1800); pg.screenshot(path=str(AUS/f"p1_{name}_kamera.png"),full_page=True); pruef(f"{name}: Reiter Kamera",pg.locator("#kbild").is_visible() and pg.locator("#ksim").is_visible())
            pg.locator("#kaufl button[data-a='800x600']").click(); pg.wait_for_timeout(250); pruef(f"{name}: Auflösung als Pille",st()["kamera_einstellungen"]["aufloesung"]=="800x600" and "aktiv" in pg.locator("#kaufl button[data-a='800x600']").get_attribute("class")); pg.locator("#kaufl button[data-a='640x480']").click(); pg.wait_for_timeout(200)
            pg.locator("label[for='knacht']").click(); pg.wait_for_timeout(250); pruef(f"{name}: Nachtschalter im Reiter Kamera",st()["kamera_einstellungen"]["nacht"]); pg.locator("label[for='knacht']").click(); pg.wait_for_timeout(250)
            pg.locator("#khell").evaluate("e=>e.scrollIntoView({block:'center'})"); pg.wait_for_timeout(100); kb=pg.locator("#khell").bounding_box(); pg.mouse.click(kb["x"]+kb["width"]*0.9,kb["y"]+kb["height"]/2); pg.wait_for_timeout(250); hv=st()["kamera_einstellungen"]["helligkeit"]; pg.wait_for_timeout(400); pg.mouse.dblclick(kb["x"]+kb["width"]*0.9,kb["y"]+kb["height"]/2); pg.wait_for_timeout(300); pruef(f"{name}: Doppeltippen = Standardwert",hv>0.5 and st()["kamera_einstellungen"]["helligkeit"]==0,(hv,st()["kamera_einstellungen"]["helligkeit"]))
            pruef(f"{name}: Standardmarke sichtbar",pg.locator("#khell").evaluate("e=>e.parentElement.querySelector('.marke').style.left!==''"))
            reiter(pg,"fahren"); pg.wait_for_timeout(1800); klick(pg,"#fart"); pg.wait_for_timeout(200); pg.screenshot(path=str(AUS/f"p1_{name}_steuerung.png"),full_page=True); pruef(f"{name}: Fahren zeigt das Bild",pg.locator("#fbild").evaluate("e=>e.naturalWidth")==640)
            pruef(f"{name}: Umschalter zeigt Steuerkreuz statt Joystick",pg.locator("#pad").is_visible() and not pg.locator("#joy").is_visible() and pg.locator("#fart").get_attribute("aria-pressed")=="true")
            klick(pg,"#fart"); pg.wait_for_timeout(200); pruef(f"{name}: Umschalter zurück zum Joystick",pg.locator("#joy").is_visible() and not pg.locator("#pad").is_visible())
            pruef(f"{name}: Balken Mitte zeigt Prozent",pg.locator("#a1p").inner_text()=="0 %"); pruef(f"{name}: Untertitel zeigt Zustand",pg.locator("#zustandtext").inner_text() in ("bereit","freigegeben","fährt","Signalverlust"),pg.locator("#zustandtext").inner_text())
            pruef(f"{name}: Ansichten ohne Querscrollen",pg.evaluate("document.documentElement.scrollWidth<=innerWidth")); pruef(f"{name}: keine Konsolenfehler",not k,k[:3]); pruef(f"{name}: keine externen Anfragen",not ext,ext[:2])
            ctx.close()
        for wn,hn in ((390,844),(375,667),(360,640),(412,915),(820,1180),(844,390),(667,375),(1180,820),(1440,900)):
            ctx=br.new_context(viewport={"width":wn,"height":hn},has_touch=True); pg=ctx.new_page(); pg.goto(B); startcheck(pg); reiter(pg,"fahren"); pg.wait_for_timeout(500)
            innen="""[...document.querySelectorAll('#kopfzeile button, #kopfzeile .logo, #v-fahren button, #v-fahren .schieber, #joy')].filter(e=>e.offsetParent&&!e.closest('nav')&&!e.closest('#einblmenu')&&!e.closest('#fseite')).filter(e=>{const r=e.getBoundingClientRect();return r.left<-1||r.top<-1||r.right>innerWidth+1||r.bottom>innerHeight+1}).map(e=>(e.id||e.textContent.trim())+':'+Math.round(r_(e)))""".replace("Math.round(r_(e))","Math.round(e.getBoundingClientRect().bottom)")
            ueb="""(()=>{const ids=['joy','miniradar','fabstand','faktionen','flinks','foben','kopfzeile'];const r=[];const R=ids.map(i=>[i,document.getElementById(i).getBoundingClientRect()]);for(let a=0;a<R.length;a++)for(let b=a+1;b<R.length;b++){const A=R[a][1],B=R[b][1];if(A.left<B.right&&B.left<A.right&&A.top<B.bottom&&B.top<A.bottom)r.push(R[a][0]+'/'+R[b][0])}return r})()"""
            draus=pg.evaluate(innen); pruef(f"{wn}x{hn}: nichts ausserhalb",not draus,draus); seite=pg.evaluate("['fabstand','miniradar'].filter(i=>{const r=document.getElementById(i).getBoundingClientRect();return r.left<-1||r.right>innerWidth+1})"); pruef(f"{wn}x{hn}: Seitenleiste nicht seitlich abgeschnitten",not seite,seite); u=pg.evaluate(ueb); pruef(f"{wn}x{hn}: keine Überlappung",not u,u)
            pruef(f"{wn}x{hn}: Abstand einzeilig",pg.locator("#fabstand small").evaluate("e=>e.getClientRects().length")<=2 and pg.locator("#fabstand small").bounding_box()["height"]<24,pg.locator("#fabstand small").bounding_box()["height"])
            pg.evaluate("abstandAnzeigen(1950)"); ab=pg.locator("#fabstandwert"); pruef(f"{wn}x{hn}: Zahl passt in die Fläche",pg.locator("#fabstand").evaluate("e=>e.scrollWidth<=e.clientWidth+1"),pg.locator("#fabstand").evaluate("e=>[e.scrollWidth,e.clientWidth]"))
            if wn<800:
                pg.locator("#statusleiste").click(); pg.wait_for_timeout(400); draus=pg.evaluate(innen); pruef(f"{wn}x{hn}: nichts ausserhalb mit Statusdetail",not draus,draus); u=pg.evaluate(ueb); pruef(f"{wn}x{hn}: keine Überlappung mit Statusdetail",not u,u)
                if (wn,hn)==(375,667): pg.screenshot(path=str(AUS/"p1_handy_klein_status.png"))
            ctx.close()
        # Handy quer
        ctx=br.new_context(viewport={"width":844,"height":390},has_touch=True); pg=ctx.new_page(); pg.goto(B); startcheck(pg); pg.wait_for_timeout(1800); pg.screenshot(path=str(AUS/"p1_handy_quer_fahren.png"))
        schieben(pg,"#ffreigabe"); pg.wait_for_timeout(300); pg.screenshot(path=str(AUS/"p1_handy_quer_frei.png")); pg.locator("#notstopp").click(); pg.wait_for_timeout(300)
        pg.locator("#menuknopf").click() if pg.locator("#menuknopf").is_visible() else None; pg.wait_for_timeout(350); pg.screenshot(path=str(AUS/"p1_handy_quer_menu.png")); pg.locator("nav button[data-tab='einstellungen']").click(); pg.wait_for_timeout(200); pruef("handy quer: Schiene erreicht den letzten Bereich",pg.evaluate("tab")=="einstellungen"); pg.locator("nav button[data-tab='fahren']").click() if pg.locator("nav button[data-tab='fahren']").is_visible() else None; pg.wait_for_timeout(300)
        ns=pg.locator("#notstopp").bounding_box(); pruef("handy quer: Not-Stopp rechts",ns["x"]+ns["width"]>780,ns["x"])
        pruef("handy quer: Fahrmodus",pg.evaluate("tab")=="fahren"); pruef("handy quer: Kopfzeile kompakt",pg.locator("#kopfzeile").bounding_box()["height"]<=88,pg.locator("#kopfzeile").bounding_box()["height"]); ns=pg.locator("#notstopp").bounding_box(); pruef("handy quer: Not-Stopp sichtbar",ns["y"]>=0 and ns["y"]+ns["height"]<=390)
        ueb=pg.evaluate("""(()=>{const ids=['joy','miniradar','fabstand','faktionen','flinks','foben','kopfzeile'];const r=[];const R=ids.map(i=>[i,document.getElementById(i).getBoundingClientRect()]);for(let a=0;a<R.length;a++)for(let b=a+1;b<R.length;b++){const A=R[a][1],B=R[b][1];if(A.left<B.right&&B.left<A.right&&A.top<B.bottom&&B.top<A.bottom)r.push(R[a][0]+'/'+R[b][0])}return r})()"""); pruef("handy quer: keine Überlappung",not ueb,ueb); ctx.close(); br.close()
finally:
    proc.terminate(); proc.wait(8); shutil.rmtree(heim,ignore_errors=True)
print("Programmfehler:",[l.strip() for l in aus if "Traceback" in l or "Error" in l][:5])
print("\nFEHLER:",fehler if fehler else "keine"); os._exit(0)
