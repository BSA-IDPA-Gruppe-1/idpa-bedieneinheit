"""Phase 2: sichtbare Sicherheit. Nur --sim.
Abstände zählen ab der geschätzten Kameraspitze, darum steht das Hindernis je 230 mm weiter weg."""
import json,os,subprocess,sys,tempfile,time,threading,urllib.request,urllib.error,shutil
from pathlib import Path
from playwright.sync_api import sync_playwright
PROJ=Path(__file__).resolve().parents[1]; AUS=Path(__file__).resolve().parent/"ausgabe"; AUS.mkdir(exist_ok=True)
PORT=8094; B=f"http://127.0.0.1:{PORT}"; fehler=[]
from bedienung import klick
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" else "")); (fehler.append(n) if not ok else None)
def startcheck(pg):
    pg.locator("#startcheck").wait_for(state="visible",timeout=5000); pg.locator("label[for='checkregler']").click(); pg.locator("#checkfertig").click(); pg.wait_for_timeout(100); pg.evaluate("document.getElementById('hinweis').hidden=true")
def schieben(pg,sel,bis=1.0):
    g=pg.locator(sel+" .griff"); g.scroll_into_view_if_needed(); b=g.bounding_box(); s=pg.locator(sel).bounding_box()
    y=b["y"]+b["height"]/2; pg.mouse.move(b["x"]+b["width"]/2,y); pg.mouse.down(); pg.mouse.move(s["x"]+(s["width"]-10)*bis,y,steps=6); pg.mouse.up()
def reiter(pg,name):
    if pg.locator("#menuknopf").is_visible(): pg.locator("#menuknopf").click()
    pg.locator(f"nav button[data-tab='{name}']").click()
heim=tempfile.mkdtemp(); env=dict(os.environ,USERPROFILE=heim,HOME=heim,PYTHONUTF8="1")
proc=subprocess.Popen([sys.executable,str(PROJ/"fahrzeug.py"),"--sim","--ohne-pin","--port",str(PORT)],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8")
aus=[]; threading.Thread(target=lambda:[aus.append(l) for l in proc.stdout],daemon=True).start()
def get(p): return urllib.request.urlopen(B+p,timeout=5).read()
def st(q=""): return json.loads(get("/api/status"+q))
def post(p,d):
    if p=="/api/sim": d=dict(d,client="testhilfe")
    q=urllib.request.Request(B+p,json.dumps(d).encode(),{"Content-Type":"application/json"})
    try:
        r=urllib.request.urlopen(q,timeout=5); return r.status,json.loads(r.read())
    except urllib.error.HTTPError as e: return e.code,e.read()
n=[0]
def halten(c,x,y,sek):
    """Hält die Eingabe wie die App: alle 100 ms ein Befehl."""
    r=None; e=time.time()+sek
    while time.time()<e:
        n[0]+=1; r=post("/api/fahren",{"client":c,"x":x,"y":y,"seq":n[0],"neu":True})[1]; time.sleep(.1)
    return r
def warte_zustand(z,sek=2):
    e=time.time()+sek
    while time.time()<e:
        if st()["kollision"]["zustand"]==z: return True
        time.sleep(.05)
    return False
for _ in range(60):
    try: get("/api/status"); break
    except Exception: time.sleep(.25)
time.sleep(1.2)
try:
    # ---- Kollisionsschutz im Server
    post("/api/freigabe",{"client":"a"}); pruef("Freigabe mit LiDAR ohne Rückfrage",st()["freigegeben"])
    r=halten("a",0,1,.5); pruef("frei: fährt vorwärts",(r["links_us"],r["rechts_us"])==(1650,1350),r["kollision"]["zustand"])
    post("/api/sim",{"hindernis_mm":480}); pruef("unter 30 cm: Warnung",warte_zustand("warnung")); r=halten("a",0,1,.3); pruef("Warnung fährt noch",r["links_us"]==1650,r["links_us"])
    post("/api/sim",{"hindernis_mm":350}); pruef("unter 15 cm: gesperrt",warte_zustand("gesperrt")); r=halten("a",0,1,.2); pruef("vorwärts gesperrt, Neutral",(r["links_us"],r["rechts_us"])==(1500,1500),(r["links_us"],r["rechts_us"]))
    ev=json.loads(get("/api/ereignisse"))[0:3]; k=[e for e in ev if e["art"]=="Schutz gesperrt"]; pruef("Kollisionsschutz im Protokoll",k and k[0]["stufe"]=="warnung",ev[0]["text"])
    r=halten("a",0,-1,.5); pruef("rückwärts möglich",r["links_us"]<1500 and r["rechts_us"]>1500,(r["links_us"],r["rechts_us"]))
    r=halten("a",1,0,.4); pruef("drehen möglich",r["links_us"]>1500 and r["rechts_us"]>1500,(r["links_us"],r["rechts_us"],r["zustand"]))
    r=halten("a",0.7,0.7,.4); l,rr=r["links_prozent"],r["rechts_prozent"]; pruef("Bogen: nur Vorwärtsanteil fällt weg",l==-rr and l>0,(l,rr))
    post("/api/sim",{"hindernis_mm":390}); time.sleep(.3); pruef("Hysterese: 16 cm bleibt gesperrt",st()["kollision"]["zustand"]=="gesperrt")
    post("/api/sim",{"hindernis_mm":430}); pruef("Sperre löst ab 17 cm",warte_zustand("warnung"))
    # Sperre greift ohne neuen Befehl: Hindernis kommt während der Fahrt
    post("/api/sim",{"hindernis_mm":None}); pruef("frei",warte_zustand("frei")); halten("a",0,1,.4); post("/api/sim",{"hindernis_mm":330}); r=halten("a",0,1,.4); pruef("Hindernis kommt näher: stoppt auch bei gleichem Befehl",r["links_us"]==1500,r["links_us"])
    # Hindernismodus
    post("/api/hindernismodus",{"client":"b","an":True}); pruef("Hindernismodus nur für das aktive Gerät",st()["kollision"]["zustand"]=="gesperrt")
    post("/api/hindernismodus",{"client":"a","an":True}); r=halten("a",0,1,.4); s=st(); pruef("Hindernismodus hebt Sperre auf, Countdown",r["links_us"]==1650 and 25<=s["kollision"]["rest_s"]<=30,(r["links_us"],s["kollision"]["rest_s"]))
    post("/api/hindernismodus",{"client":"a","an":False}); r=halten("a",0,1,.2); pruef("Hindernismodus aus: wieder gesperrt",r["links_us"]==1500)
    post("/api/hindernismodus",{"client":"a","an":True}); post("/api/notstopp",{}); pruef("Not-Stopp beendet Hindernismodus",warte_zustand("gesperrt"))
    # Countdown läuft ab
    code=open(PROJ/"fahrzeug.py",encoding="utf-8").read()
    pruef("Hindernismodus 30 s","HINDERNISMODUS_SEKUNDEN = 30" in code)
    post("/api/sim",{"hindernis_mm":None}); warte_zustand("frei")
    # LiDAR fehlt
    post("/api/sim",{"lidar_aus":True}); pruef("LiDAR ohne Daten: Schutz nach 0,5 s inaktiv",warte_zustand("inaktiv",1.5))
    post("/api/freigabe",{"client":"a"}); s=st(); pruef("Freigabe verlangt Bestätigung",not s["freigegeben"] and "bestätigen" in s["meldung"],s["meldung"])
    post("/api/freigabe",{"client":"a","ohne_schutz":True}); s=st(); pruef("mit Bestätigung frei, Fahren nicht gesperrt",s["freigegeben"]); r=halten("a",0,1,.4); pruef("fährt ohne Schutz",r["links_us"]==1650,r["links_us"])
    ev=[e["text"] for e in json.loads(get("/api/ereignisse"))]; pruef("Bestätigung im Protokoll",any("ohne Kollisionsschutz" in e for e in ev),ev[:3])
    post("/api/notstopp",{}); post("/api/sim",{"lidar_aus":False}); warte_zustand("frei")
    pruef("WLAN und Akku im Status",st()["wlan_dbm"]==-54 and st()["akku_volt"] is None)
    pruef("Zeitstempel kommt zurück",st("?t=123")["t"]=="123")
    # ---- Browser
    with sync_playwright() as pw:
        br=pw.chromium.launch(channel="chrome")
        for name,w,h in (("handy",390,844),("ipad_hoch",820,1180),("ipad_quer",1180,820),("laptop",1440,900),("handy_quer",844,390)):
            ctx=br.new_context(viewport={"width":w,"height":h},has_touch=name!="laptop"); pg=ctx.new_page()
            k=[]; pg.on("pageerror",lambda e:k.append(str(e)))
            pg.goto(B); startcheck(pg); pg.wait_for_function("document.getElementById('verbindung').textContent==='verbunden'",timeout=5000); pg.wait_for_timeout(600)
            if pg.evaluate("tab")!="fahren": reiter(pg,"fahren")
            pg.wait_for_timeout(1400)
            leiste=pg.locator("#statusleiste"); pruef(f"{name}: Statusleiste nicht abgeschnitten",leiste.evaluate("e=>e.scrollWidth<=e.clientWidth+1") and leiste.bounding_box()["height"]<=40,leiste.bounding_box()["height"])
            txt=" ".join(leiste.inner_text().split())
            if w<800 or h<=520:   # Handy: Zustand, Latenz, WLAN-Balken und Akku im Kopf, alles andere im Blatt
                pruef(f"{name}: wichtigste Werte sichtbar","ms" in txt and ("%" in txt) and pg.locator("#chipzustand").is_visible() and pg.locator("#st-wlan svg").is_visible(),txt.replace("\n"," "))
            else:
                pruef(f"{name}: wichtigste Werte sichtbar","ms" in txt and "%" in txt and ("CPU" in txt or w<1100) and pg.locator("#chipzustand").is_visible(),txt.replace("\n"," "))
            # Alle Geräte: der Rest steht im Fahrzeugstatus
            pruef(f"{name}: Details zuerst verborgen",not pg.locator("#st-sp").is_visible()); leiste.click(); pg.wait_for_timeout(400); t2=pg.locator("#statusblatt").inner_text(); pruef(f"{name}: Antippen zeigt alle Werte",pg.locator("#statusblatt").is_visible() and all(x in t2 for x in ("verbunden","Latenz","WLAN","Akku","CPU","Speicher","Aufnahme")),t2.replace("\n"," ")[:160]); pg.screenshot(path=str(AUS/f"p2_{name}_statusdetail.png")); pg.locator("#statuszu").click(); pg.wait_for_timeout(300)
            pruef(f"{name}: Latenz gemessen","Latenz –" not in pg.locator("#st-lat").inner_text(),pg.locator("#st-lat").inner_text())
            pg.screenshot(path=str(AUS/f"p2_{name}_bereit.png"))
            ov=pg.evaluate("""(()=>{const ids=['joy','miniradar','fabstand','faktionen','flinks','foben','kopfzeile'];const r=[];const R=ids.map(i=>[i,document.getElementById(i).getBoundingClientRect()]);for(let a=0;a<R.length;a++)for(let b=a+1;b<R.length;b++){const A=R[a][1],B=R[b][1];if(A.left<B.right&&B.left<A.right&&A.top<B.bottom&&B.top<A.bottom)r.push(R[a][0]+'/'+R[b][0])}return r})()"""); pruef(f"{name}: keine Überlappung",not ov,ov)
            klein=pg.evaluate("[...document.querySelectorAll('#v-fahren button, #kopfzeile button, #v-fahren .schieber')].filter(e=>e.offsetParent&&(e.offsetWidth<56||e.offsetHeight<56)).map(e=>(e.id||e.textContent)+':'+e.offsetWidth+'x'+e.offsetHeight)"); pruef(f"{name}: Touch Flächen",not klein,klein)
            pg.locator("#ffreigabe").click(); pg.wait_for_timeout(200); pruef(f"{name}: Tippen gibt nicht frei",not st()["freigegeben"])
            schieben(pg,"#ffreigabe",.5); pg.wait_for_timeout(200); pruef(f"{name}: halb Schieben gibt nicht frei",not st()["freigegeben"])
            schieben(pg,"#ffreigabe"); pg.wait_for_timeout(300); pruef(f"{name}: ganz Schieben gibt frei",st()["freigegeben"])
            pruef(f"{name}: Etikett freigegeben und Sperren",pg.locator("#v-fahren .freietikett").is_visible() and pg.locator("#v-fahren .sperren").is_visible() and not pg.locator("#ffreigabe").is_visible())
            pg.locator("#v-fahren .sperren").click(); pg.wait_for_timeout(250); s=st(); pruef(f"{name}: Sperren hebt Freigabe ohne Alarm auf",not s["freigegeben"] and json.loads(get("/api/ereignisse"))[0]["stufe"]=="",json.loads(get("/api/ereignisse"))[0]["text"]); schieben(pg,"#ffreigabe"); pg.wait_for_timeout(300)
            j=pg.locator("#joy").bounding_box(); cx,cy=j["x"]+j["width"]/2,j["y"]+j["height"]/2
            post("/api/sim",{"hindernis_mm":350}); warte_zustand("gesperrt"); pg.wait_for_timeout(300)
            pruef(f"{name}: roter Bildrand und Banner","gefahr" in (pg.locator("#fbildbereich").get_attribute("class") or "") and "gesperrt" in pg.locator("#fbanner").inner_text())
            pg.evaluate("hinweis('Lage')"); hb=pg.locator("#hinweis").bounding_box(); ba=pg.locator("#fbanner").bounding_box(); pruef(f"{name}: Hinweis verdeckt das Banner nicht",hb["y"]>=ba["y"]+ba["height"],(hb["y"],ba["y"]+ba["height"])); pg.evaluate("document.getElementById('hinweis').hidden=true")
            pg.screenshot(path=str(AUS/f"p2_{name}_kollision.png"))
            klick(pg,"#fhindernis"); pg.wait_for_timeout(300); pruef(f"{name}: Hindernismodus Anzeige mit Countdown",pg.locator("#fhindernis").get_attribute("aria-pressed")=="true" and "noch" in pg.locator("#fbanner").inner_text() and not pg.locator("#hinweis").is_visible(),pg.locator("#fbanner").inner_text())
            pg.screenshot(path=str(AUS/f"p2_{name}_hindernis.png")); klick(pg,"#fhindernis"); pg.wait_for_timeout(200)
            post("/api/sim",{"hindernis_mm":None}); warte_zustand("frei"); pg.wait_for_timeout(250); pruef(f"{name}: Rand wieder weg","gefahr" not in (pg.locator("#fbildbereich").get_attribute("class") or ""))
            # Verbindungsverlust beim Halten
            pg.mouse.move(cx,cy); pg.mouse.down(); pg.mouse.move(cx,cy-j["height"]); pg.wait_for_timeout(300); pruef(f"{name}: fährt",st()["links_us"]>1500)
            ctx.set_offline(True); pg.wait_for_timeout(1500)
            pruef(f"{name}: Verbindung verloren, ganzer Bildschirm",pg.locator("#verlust").is_visible() and "Fahrzeug steht" in pg.locator("#verlust").inner_text()); s=st(); pruef(f"{name}: Fahrzeug steht wirklich",(s["links_us"],s["rechts_us"])==(1500,1500) and s["signalverlust"],s["meldung"])
            pruef(f"{name}: keine alte Latenz bei Verlust","–" in pg.locator("#st-lat").text_content())
            pg.screenshot(path=str(AUS/f"p2_{name}_verlust.png"))
            ns=pg.evaluate("(()=>{const r=document.getElementById('notstopp').getBoundingClientRect();return document.elementFromPoint(r.left+r.width/2,r.top+r.height/2).id})()"); pruef(f"{name}: Not-Stopp bleibt erreichbar",ns=="notstopp",ns)
            ctx.set_offline(False); pg.wait_for_timeout(1200); pruef(f"{name}: automatisch wieder verbunden",not pg.locator("#verlust").is_visible())
            s=st(); pruef(f"{name}: nach Wiederverbindung fährt es nicht von selbst",s["links_us"]==1500,s["links_us"]); pg.mouse.up(); pg.wait_for_timeout(200)
            pg.locator("#notstopp").click(); pg.wait_for_timeout(300)
            # LiDAR fehlt: Banner und Bestätigung
            post("/api/sim",{"lidar_aus":True}); warte_zustand("inaktiv",1.5); pg.wait_for_timeout(400)
            pruef(f"{name}: gelbes Banner inaktiv","Kollisionsschutz inaktiv" in pg.locator("#fbanner").inner_text() and pg.locator("#fbanner").is_visible())
            schieben(pg,"#ffreigabe"); pg.wait_for_timeout(250); pruef(f"{name}: Bestätigung erscheint",pg.locator("#bestaetigung").is_visible()); pg.screenshot(path=str(AUS/f"p2_{name}_bestaetigung.png"))
            pg.locator("#bestnein").click(); pg.wait_for_timeout(200); pruef(f"{name}: Abbrechen gibt nicht frei",not st()["freigegeben"])
            schieben(pg,"#ffreigabe"); pg.wait_for_timeout(250); pg.locator("#bestja").click(); pg.wait_for_timeout(300); pruef(f"{name}: Bestätigen gibt frei, Banner bleibt",st()["freigegeben"] and pg.locator("#fbanner").is_visible())
            pg.locator("#notstopp").click(); pg.wait_for_timeout(200); post("/api/sim",{"lidar_aus":False}); warte_zustand("frei")
            # Video in Statusleiste
            pg.locator("#fvideo").click(); pg.wait_for_timeout(600); pruef(f"{name}: laufende Aufnahme rot in der Leiste","rot" in pg.locator("#st-auf").get_attribute("class")); pg.locator("#fvideo").click(); pg.wait_for_timeout(300)
            pruef(f"{name}: keine Konsolenfehler",not k,k[:3]); ctx.close()
        # Handy hoch, Schieber im Dock
        ctx=br.new_context(viewport={"width":390,"height":844},has_touch=True); pg=ctx.new_page(); pg.goto(B); startcheck(pg); pg.wait_for_timeout(1500); schieben(pg,"#ffreigabe"); pg.wait_for_timeout(300); pruef("Steuerung: Schieben gibt frei",st()["freigegeben"]); pg.screenshot(path=str(AUS/"p2_handy_steuerung.png")); post("/api/notstopp",{}); pg.wait_for_timeout(200)
        pg.locator("#ffreigabe").focus(); [pg.keyboard.press("ArrowRight") for _ in range(4)]; pg.wait_for_timeout(300); pruef("Tastatur schiebt und gibt frei",st()["freigegeben"]); post("/api/notstopp",{}); ctx.close(); br.close()
finally:
    proc.terminate(); proc.wait(8); shutil.rmtree(heim,ignore_errors=True)
print("Programmfehler:",[l.strip() for l in aus if "Traceback" in l or "Error" in l][:5])
print("\nFEHLER:",fehler if fehler else "keine"); os._exit(0)
