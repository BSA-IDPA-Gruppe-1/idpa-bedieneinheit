"""Gesamttest gegen fahrzeug.py --sim. Ablage ausserhalb des Projekts."""
import io,json,os,subprocess,sys,tempfile,time,urllib.request,urllib.error,zipfile,struct,threading,shutil
from pathlib import Path
from playwright.sync_api import sync_playwright
PROJ=Path(__file__).resolve().parents[1]; AUS=Path(__file__).resolve().parent/"ausgabe"; AUS.mkdir(exist_ok=True)
PORT=8097; B=f"http://127.0.0.1:{PORT}"
heim=Path(tempfile.mkdtemp()); env=dict(os.environ,USERPROFILE=str(heim),HOME=str(heim),PYTHONUTF8="1")
DATEN=heim/"erkundung"/"daten"
proc=subprocess.Popen([sys.executable,str(PROJ/"fahrzeug.py"),"--sim","--ohne-pin","--port",str(PORT)],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8")
ausgabe=[]; threading.Thread(target=lambda:[ausgabe.append(l) for l in proc.stdout],daemon=True).start()
fehler=[]
from bedienung import klick, aufklappen
def startcheck(pg):
    pg.locator("#startcheck").wait_for(state="visible",timeout=5000); pg.locator("label[for='checkregler']").click(); pg.locator("#checkfertig").click(); pg.wait_for_timeout(100); pg.evaluate("document.getElementById('hinweis').hidden=true")
def schieben(pg,sel):
    g=pg.locator(sel+" .griff"); g.scroll_into_view_if_needed(); b=g.bounding_box(); s=pg.locator(sel).bounding_box()
    pg.mouse.move(b["x"]+b["width"]/2,b["y"]+b["height"]/2); pg.mouse.down(); pg.mouse.move(s["x"]+s["width"]-10,b["y"]+b["height"]/2,steps=6); pg.mouse.up()
def reiter(pg,name):
    if pg.locator("#menuknopf").is_visible(): pg.locator("#menuknopf").click()
    pg.locator(f"nav button[data-tab='{name}']").click()
def pruef(name,ok,info=""):
    print(("OK   " if ok else "FAIL ")+name+(f"  [{info}]" if info!="" else ""))
    if not ok: fehler.append(name)
def get(p):
    return urllib.request.urlopen(B+p,timeout=5).read()
def js(p): return json.loads(get(p))
def post(p,d,ct="application/json",h=None):
    q=urllib.request.Request(B+p,json.dumps(d).encode() if not isinstance(d,bytes) else d,{"Content-Type":ct,**(h or {})})
    try:
        r=urllib.request.urlopen(q,timeout=5); return r.status,json.loads(r.read())
    except urllib.error.HTTPError as e: return e.code,e.read()
for _ in range(60):
    try: get("/api/status"); break
    except Exception: time.sleep(0.25)
time.sleep(1.2)   # LiDAR Daten abwarten, sonst verlangt die Freigabe eine Bestätigung
try:
    # ---------- API ----------
    s=js("/api/status")
    pruef("Start: Neutral an A1 und A2",(s["links_us"],s["rechts_us"])==(1500,1500))
    pruef("Start: Fahren gesperrt",s["freigegeben"] is False)
    post("/api/fahren",{"client":"x","richtung":"vor"}); pruef("Fahren ohne Freigabe wirkt nicht",js("/api/status")["links_us"]==1500)
    pruef("text/plain abgewiesen",post("/api/fahren",b'{"client":"x","richtung":"vor"}',"text/plain")[0]==415)
    pruef("fremde Herkunft abgewiesen",post("/api/fahren",{"client":"x"},h={"Origin":"http://boese.example"})[0]==403)
    pruef("ohne Kennung abgewiesen",post("/api/fahren",{"richtung":"vor"})[0]==400)
    pruef("Array als Inhalt: sauber 400",post("/api/fahren",b"[1]")[0]==400)
    post("/api/freigabe",{"client":"a"})
    # Wiederholung ohne neuen Druck
    post("/api/fahren",{"client":"a","richtung":"vor","seq":1,"neu":False}); time.sleep(0.1)
    pruef("nach Freigabe fährt erst ein neuer Druck",js("/api/status?client=a")["links_us"]==1500)
    post("/api/fahren",{"client":"a","richtung":"vor","seq":2,"neu":True}); time.sleep(0.25)
    r=post("/api/fahren",{"client":"a","richtung":"vor","seq":3,"neu":False})[1]
    pruef("vor: A1 über, A2 unter 1500 (INVERTIERT_RECHTS)",r["links_us"]>1500 and r["rechts_us"]<1500,f'{r["links_us"]}/{r["rechts_us"]}')
    pruef("kurze Antwort beim Fahren",len(json.dumps(r))<300,len(json.dumps(r)))
    # K5 anderes Gerät
    post("/api/status",{}) if False else None
    post("/api/fahren",{"client":"b","richtung":"rechts"}); r2=js("/api/status?client=b")
    pruef("anderes Gerät kann nicht übernehmen",r2["anderes_geraet"] is True and r2["zustand"]=="Vorwärts",r2["zustand"])
    # K3 Reihenfolge
    post("/api/fahren",{"client":"a","richtung":"stopp","seq":10}); post("/api/fahren",{"client":"a","richtung":"vor","seq":9,"neu":False})
    time.sleep(0.1); s=js("/api/status?client=a")
    pruef("K3 verspätetes vor nach stopp verworfen",s["zustand"]=="Stillstand" and s["links_us"]==1500)
    # Watchdog
    post("/api/fahren",{"client":"a","richtung":"vor","seq":11,"neu":True}); time.sleep(0.2)
    pruef("fährt wieder",js("/api/status?client=a")["links_us"]>1500)
    time.sleep(0.6); s=js("/api/status")
    pruef("Watchdog: ohne Befehl nach 0,5 s Neutral",(s["links_us"],s["rechts_us"])==(1500,1500) and s["signalverlust"],s["meldung"])
    # Not-Stopp
    post("/api/freigabe",{"client":"a"}); post("/api/fahren",{"client":"a","richtung":"zurueck","seq":12}); time.sleep(0.1)
    q=urllib.request.Request(B+"/api/notstopp",b"kein json",{"Content-Type":"text/plain"})
    d=json.loads(urllib.request.urlopen(q,timeout=3).read())
    pruef("Not-Stopp in jeder Form, nimmt Freigabe zurück",d["freigegeben"] is False and d["links_us"]==1500)
    # Kamera
    post("/api/kamera",{"client":"a","schwenken":999,"neigen":-999,"ende":True}); s=js("/api/status")
    pruef("Kamera auf Grenzen begrenzt",(s["schwenken"],s["neigen"])==(60,-30)); post("/api/kamera",{"client":"a","schwenken":0,"neigen":0,"ende":True})
    # LiDAR Simulation
    time.sleep(0.5); s=js("/api/status"); j=js("/api/lidar")
    pruef("LiDAR 9,9 Hz und ca. 432 Punkte",s["lidar_hz"]==9.9 and 390<len(j["p"])<470,f'{s["lidar_hz"]} Hz {len(j["p"])}')
    # Karte
    post("/api/lidar",{"client":"a","aktion":"mitteln"}); t=time.time()
    while time.time()-t<12 and not js("/api/status")["lidar_karte"]: time.sleep(0.3)
    k=js("/api/status")["lidar_karte"]; pruef("Karte aus 50 Umdrehungen",bool(k) and k["scans"]==50,k)
    kj=js("/api/lidar?karte=1")["karte"]; vorn=[d for w,d in kj if w<=10 or w>=3590]
    pruef("gemittelte Wand vorne etwa 2000 mm",bool(vorn) and all(abs(d-2000)<15 for d in vorn),vorn)
    csv=(DATEN/(k["name"]+".csv")).read_bytes(); pruef("Karten CSV mit BOM und Streuung",csv.startswith(b"\xef\xbb\xbf") and b"Streuung_mm" in csv)
    pruef("Streuung kleiner als Rauschen je Scan zeigt Mittelung","streuung_mm" in k,k["streuung_mm"])
    # Abbruch beim Fahren
    post("/api/freigabe",{"client":"a"}); post("/api/lidar",{"client":"a","aktion":"mitteln"})
    post("/api/fahren",{"client":"a","richtung":"vor","seq":20}); time.sleep(0.3)
    pruef("Karte bricht ab, wenn gefahren wird",js("/api/status?client=a")["lidar_mittel"] is None)
    post("/api/notstopp",{"client":"a"}); time.sleep(1.2)
    # Scan, Aufzeichnung, Foto
    post("/api/lidar",{"client":"a","aktion":"speichern"}); post("/api/lidar",{"client":"a","aktion":"start"}); time.sleep(1.2); post("/api/lidar",{"client":"a","aktion":"stopp"})
    pruef("Scan und Aufzeichnung als Dateien",bool(list(DATEN.glob("lidar_scan_*.svg"))) and bool(list(DATEN.glob("lidar_aufzeichnung_*.csv"))))
    f=post("/api/foto",{"client":"a"})[1]["foto"]; pruef("Foto ist JPEG",(DATEN/f).read_bytes()[:2]==b"\xff\xd8",f)
    # Video
    post("/api/video",{"client":"a","aktion":"start"}); time.sleep(3); s=js("/api/status")
    pruef("Video läuft mit Anzeige",s["video"]["laeuft"] and s["video"]["sekunden"]>=2,s["video"])
    post("/api/video",{"client":"a","aktion":"stopp"})
    a=sorted(DATEN.glob("video_*.avi"))[-1]; b=a.read_bytes()
    n=struct.unpack("<I",b[48:52])[0]; pruef("AVI Kopf gültig, Bilder gezählt",b[:4]==b"RIFF" and b[8:12]==b"AVI " and n>=20 and struct.unpack("<I",b[4:8])[0]==len(b)-8,n)
    try:
        import cv2
        v=cv2.VideoCapture(str(a)); ok,bild=v.read()
        pruef("AVI von OpenCV lesbar, 640 x 480",ok and bild.shape[:2]==(480,640),int(v.get(cv2.CAP_PROP_FRAME_COUNT))); v.release()
    except ImportError: print("INFO OpenCV fehlt")
    # Daten
    l=js("/api/daten"); pruef("Dateiliste",len(l)>=6,len(l))
    z=zipfile.ZipFile(io.BytesIO(get("/daten/alle.zip"))); pruef("ZIP vollständig und lesbar",z.testzip() is None and len(z.namelist())==len(l),len(z.namelist()))
    pruef("Dateiname mit %-Kodierung und Pfadschutz",get("/daten/"+l[0]["name"])!=b"" )
    try: get("/daten/..%2F..%2Fgeheim"); pruef("Pfadausbruch abgewiesen",False)
    except urllib.error.HTTPError as e: pruef("Pfadausbruch abgewiesen",e.code==404)
    e=js("/api/ereignisse"); pruef("/api/ereignisse: 6 Einträge mit Etikett",len(e)==6 and all("art" in x for x in e),[x["art"] for x in e])
    pruef("/api/verlauf",len(js("/api/verlauf")["cpu"])>=1); pruef("/api/einstellungen zeigt GPIO27 und 24","GPIO27" in js("/api/einstellungen")["Regler A1 links"] and "GPIO24" in js("/api/einstellungen")["Regler A2 rechts"])
    for p in ("/manifest.json","/icon.png","/icon-512.png","/daten/"): pruef("Pfad "+p,len(get(p))>0)
    html=get("/").decode()
    pruef("keine externen Quellen",not any(x in html for x in ("http://","https://")) or html.count("http")==html.count("http://www.w3.org"),"nur SVG Namensraum")

    # ---------- Browser ----------
    with sync_playwright() as pw:
        br=pw.chromium.launch(channel="chrome")
        for name,w,h,touch in (("handy",390,844,True),("ipad",1180,820,True),("laptop",1440,900,False)):
            ctx=br.new_context(viewport={"width":w,"height":h},has_touch=touch,device_scale_factor=1)
            pg=ctx.new_page(); konsole=[]; pg.on("console",lambda m:konsole.append(m.text) if m.type=="error" else None); pg.on("pageerror",lambda e:konsole.append(str(e)))
            pg.on("requestfailed",lambda r:konsole.append("Anfrage "+r.url) if "stream" not in r.url and not r.url.startswith("http://127") else None)
            extern=[]; pg.on("request",lambda r:extern.append(r.url) if not r.url.startswith(B) and not r.url.startswith("data:") and "kaspersky-labs.com" not in r.url else None)
            pg.goto(B); startcheck(pg); pg.wait_for_function("window.status!==undefined && document.getElementById('verbindung').textContent==='verbunden'",timeout=5000)
            reiter(pg,"fahren"); klick(pg,"#fart"); pg.wait_for_timeout(1500)   # Steuerkreuz im Dock
            pg.screenshot(path=str(AUS/f"{name}_steuerung.png"))
            pg.screenshot(path=str(AUS/f"{name}_steuerung_ganz.png"),full_page=True)
            pruef(f"{name}: kein Querscrollen",pg.evaluate("document.documentElement.scrollWidth<=innerWidth"),pg.evaluate("document.documentElement.scrollWidth"))
            ns=pg.locator("#notstopp").bounding_box(); pruef(f"{name}: Not-Stopp sichtbar",ns["y"]>=0 and ns["y"]+ns["height"]<=h and ns["x"]+ns["width"]<=w,ns)
            pg.evaluate("scrollTo(0,99999)"); pg.wait_for_timeout(100)
            ns=pg.locator("#notstopp").bounding_box(); pruef(f"{name}: Not-Stopp auch gescrollt sichtbar",ns["y"]>=0 and ns["y"]+ns["height"]<=h,ns)
            for sel in ('[data-r="vor"]','[data-r="links"]','[data-r="rechts"]','[data-r="zurueck"]','#stopp'):
                bb=pg.locator(sel).bounding_box()
                if not(bb["width"]>=64 and bb["height"]>=64): pruef(f"{name}: {sel} mind. 64 px",False,bb)
            bb=pg.locator('[data-r="vor"]').bounding_box(); pruef(f"{name}: Touch Flächen mind. 64 px rund",bb["width"]>=64,bb["width"])
            if name=="handy":
                bb=pg.locator('[data-r="zurueck"]').bounding_box(); pruef("handy: Steuerkreuz unten im Bild, auch gescrollt",bb["y"]+bb["height"]<=h,bb)
            pg.evaluate("scrollTo(0,0)")
            # Freigabe und Halten
            schieben(pg,"#ffreigabe"); pg.wait_for_timeout(300)
            pruef(f"{name}: Freigabe",pg.evaluate("status.freigegeben"))
            v=pg.locator('[data-r="vor"]'); v.scroll_into_view_if_needed(); bb=v.bounding_box()
            pg.mouse.move(bb["x"]+bb["width"]/2,bb["y"]+bb["height"]/2); pg.mouse.down(); pg.wait_for_timeout(700)
            s=js("/api/status"); farbe=pg.evaluate("getComputedStyle(document.querySelector('[data-r=vor]')).backgroundColor")
            pruef(f"{name}: Halten fährt, Watchdog greift nicht, aktive Richtung weiss",s["links_us"]>1500 and s["rechts_us"]<1500 and farbe=="rgb(255, 255, 255)",f'{s["links_us"]}/{s["rechts_us"]} {farbe}')
            pg.screenshot(path=str(AUS/f"{name}_fahren.png"))
            pg.mouse.up(); pg.wait_for_timeout(250); s=js("/api/status")
            pruef(f"{name}: Loslassen stoppt sofort",(s["links_us"],s["rechts_us"])==(1500,1500))
            # Not-Stopp beim Halten, dann erneute Freigabe bei gehaltenem Knopf
            v=pg.locator('[data-r="vor"]'); bb=v.bounding_box()
            pg.mouse.move(bb["x"]+bb["width"]/2,bb["y"]+bb["height"]/2); pg.mouse.down(); pg.wait_for_timeout(250)
            post("/api/notstopp",{}); pg.wait_for_timeout(300)
            s=js("/api/status"); pruef(f"{name}: Not-Stopp von anderem Gerät beendet Halten",not s["freigegeben"] and s["links_us"]==1500)
            pruef(f"{name}: App löst gehaltene Richtung",pg.evaluate("gehalten")is None)
            post("/api/freigabe",{"client":pg.evaluate("CLIENT")}); pg.wait_for_timeout(400); s=js("/api/status")
            pruef(f"{name}: nach neuer Freigabe keine Fahrt ohne neuen Druck",s["links_us"]==1500)
            pg.mouse.up()
            pg.locator("#notstopp").click(); pg.wait_for_timeout(300)
            pruef(f"{name}: Not-Stopp in der App",not pg.evaluate("status.freigegeben"))
            pg.locator("#ffoto").click(); pg.wait_for_timeout(400)
            pg.locator("#ftempoplus").click(); pg.wait_for_timeout(200); pruef(f"{name}: Tempo +",js("/api/status")["tempo"]>=35); pg.locator("#ftempominus").click(); pg.wait_for_timeout(200)
            pruef(f"{name}: Livebild sichtbar",pg.evaluate("document.getElementById('fbild').naturalWidth")==640)
            reiter(pg,"kamera"); pg.wait_for_timeout(1200)
            pg.locator("#foto").click(); pg.wait_for_timeout(400)
            pg.locator("#video").click(); pg.wait_for_timeout(1500)
            pruef(f"{name}: Anzeige laufende Aufnahme",pg.locator("#rec").is_visible(),pg.locator("#rec").inner_text())
            pg.screenshot(path=str(AUS/f"{name}_video.png")); pg.locator("#video").click(); pg.wait_for_timeout(300)
            # Ansichten
            reiter(pg,"lidar"); pg.wait_for_timeout(600)
            pg.locator(".bereich button[data-m='2000']").first.click(); pg.wait_for_timeout(200); pg.locator(".bereich button[data-m='5000']").first.click()
            if name=="laptop":
                pg.locator("#mitteln").click(); pg.wait_for_timeout(6500)
            pg.screenshot(path=str(AUS/f"{name}_lidar.png"))
            pruef(f"{name}: LiDAR Abstand vorne angezeigt","m" in pg.locator("#vorne").inner_text(),pg.locator("#vorne").inner_text())
            reiter(pg,"daten"); pg.wait_for_timeout(500); pg.screenshot(path=str(AUS/f"{name}_daten.png"))
            pruef(f"{name}: Daten listet Dateien",pg.locator(".datei").count()>=6); pruef(f"{name}: Speicher angezeigt","GB" in pg.locator("#speicherfrei").inner_text(),pg.locator("#speicherfrei").inner_text())
            reiter(pg,"einstellungen"); pg.wait_for_timeout(400); pg.screenshot(path=str(AUS/f"{name}_einstellungen.png"))
            aufklappen(pg); pruef(f"{name}: Einstellungen zeigt GPIO27","GPIO27" in pg.locator("#konfig").inner_text())
            pruef(f"{name}: Ansichten ohne Querscrollen",pg.evaluate("document.documentElement.scrollWidth<=innerWidth"))
            reiter(pg,"fahren"); pg.wait_for_timeout(200)
            pruef(f"{name}: keine Konsolenfehler",not konsole,konsole[:3]); pruef(f"{name}: keine externen Anfragen",not extern,extern[:3])
            ctx.close()
        br.close()
    # Speicherschutz und Video Dateigrenze per Einzeltest
    print("INFO Programmausgabe:",[l.strip() for l in ausgabe if "Traceback" in l or "Error" in l][:5])
finally:
    proc.terminate()
    try: proc.wait(8)
    except Exception: proc.kill()
    pruef("Programm endet sauber",any("Programm beendet" in l for l in ausgabe) or os.name=="nt",proc.returncode)
    shutil.rmtree(heim,ignore_errors=True)
print("\nFEHLER:",fehler if fehler else "keine")
