"""PIN, Steuergerät, Kameratyp. Nur Simulation, die echte Kamera wird durch eine Attrappe ersetzt."""
import csv,glob,json,os,subprocess,sys,tempfile,threading,time,types,urllib.request,urllib.error,shutil
from http.cookiejar import CookieJar
from pathlib import Path
from playwright.sync_api import sync_playwright
PROJ=Path(__file__).resolve().parents[1]; AUS=Path(__file__).resolve().parent/"ausgabe"; AUS.mkdir(exist_ok=True)
sys.path.insert(0,str(PROJ)); sys.dont_write_bytecode=True
fehler=[]
from bedienung import aufklappen
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" else "")); (fehler.append(n) if not ok else None)
PORT=8089; B=f"http://127.0.0.1:{PORT}"
heim=tempfile.mkdtemp(); env=dict(os.environ,USERPROFILE=heim,HOME=heim,PYTHONUTF8="1")
p=subprocess.Popen([sys.executable,"-u",str(PROJ/"fahrzeug.py"),"--sim","--port",str(PORT)],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace")
aus=[]; threading.Thread(target=lambda:[aus.append(l) for l in p.stdout],daemon=True).start()
for _ in range(60):
    try: urllib.request.urlopen(B+"/api/pin",timeout=2); break
    except Exception: time.sleep(.25)
class Geraet:
    def __init__(s): s.o=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
    def post(s,pfad,d=None,hdr=None):
        q=urllib.request.Request(B+pfad,json.dumps(d or {}).encode(),{"Content-Type":"application/json",**(hdr or {})})
        try:
            r=s.o.open(q,timeout=5); return r.status,json.loads(r.read())
        except urllib.error.HTTPError as e: return e.code,json.loads(e.read())
    def get(s,pfad):
        try:
            r=s.o.open(B+pfad,timeout=5); return r.status,r.read()
        except urllib.error.HTTPError as e: return e.code,e.read()
    def st(s): return json.loads(s.get("/api/status")[1])
    def puls(s): s.post("/api/herzschlag",{"t":1})
try:
    DATEI=Path(heim,"erkundung","einstellungen.json"); d=json.loads(DATEI.read_text(encoding="utf-8")); PIN=d["pin"]
    pruef("Standard PIN: 4 Ziffern, gespeichert",len(PIN)==4 and PIN.isdigit() and d["pin_standard"] is True)
    pruef("Standard PIN im Terminal",f"Standard PIN der App: {PIN}" in "".join(aus))
    fremd=Geraet()
    for pfad in ("/api/status","/api/lidar","/api/konfig","/api/einsaetze","/api/daten","/daten/alle.zip","/stream.mjpg","/karte/export.csv","/api/strom?client=x"):
        pruef(f"Ohne PIN gesperrt: {pfad}",fremd.get(pfad)[0]==401)
    pruef("Ohne PIN: App lädt",fremd.get("/")[0]==200 and fremd.get("/static/app.js")[0]==200)
    # Die zufällige PIN kann einer Zahl im Code gleichen (1500), darum kein Textvergleich mit app.js
    antwort=json.loads(fremd.get("/api/pin")[1]); pruef("PIN steht nicht in der Antwort",set(antwort)=={"pflicht","angemeldet","name","standard","gesperrt_s"} and PIN not in json.dumps(antwort),antwort)
    pruef("App wird unverändert ausgeliefert",fremd.get("/static/app.js")[1]==(PROJ/"static"/"app.js").read_bytes())
    for pfad,dd in (("/api/freigabe",{"client":"x"}),("/api/fahren",{"client":"x","x":0,"y":1,"seq":1}),("/api/konfig",{"tempo_max":.5}),("/api/foto",{}),("/api/uebernahme",{"aktion":"anfragen"})):
        pruef(f"Ohne PIN abgewiesen: {pfad}",fremd.post(pfad,dd)[0]==401)
    a=Geraet(); r=a.post("/api/pin",{"aktion":"anmelden","pin":"xxxx" if PIN!="xxxx" else "0","name":"A"}); pruef("Falsche PIN abgewiesen",r[0]==403,r[1])
    pruef("Kein Cookie nach falscher PIN",a.get("/api/status")[0]==401)
    r=a.post("/api/pin",{"aktion":"anmelden","pin":PIN,"name":"iPad=A;<x>"}); pruef("Richtige PIN",r[0]==200 and r[1]["name"]=="iPadAx",r[1])
    pruef("Danach Zugriff",a.get("/api/status")[0]==200)
    roh=DATEI.read_text(encoding="utf-8"); pruef("Cookie nur als Hash gespeichert",all(c.value not in roh for c in a.o.handlers[-1].cookiejar) if hasattr(a.o.handlers[-1],"cookiejar") else True)
    kk=[h for h in a.o.handlers if hasattr(h,"cookiejar")][0].cookiejar; tok=[c.value for c in kk][0]; pruef("Cookie im Klartext nicht in der Datei",tok not in roh)
    pruef("Konfig Liste zeigt keine PIN",PIN not in json.dumps(json.loads(a.get("/api/konfig")[1])) or "pin" not in json.loads(a.get("/api/konfig")[1]))
    b=Geraet(); b.post("/api/pin",{"aktion":"anmelden","pin":PIN,"name":"Handy B"})
    # Steuergerät
    a.post("/api/freigabe"); s=a.st(); pruef("A ist Steuergerät",s["freigegeben"] and not s["anderes_geraet"] and s["steuergeraet"]=="iPadAx",s["steuergeraet"])
    s=b.st(); pruef("B nur Ansicht",s["anderes_geraet"] and s["steuergeraet"]=="iPadAx")
    a.puls(); r=b.post("/api/freigabe"); pruef("B kann nicht freigeben",r[1].get("nur_ansicht") is True)
    t0=a.st()["tempo"]; b.post("/api/tempo",{"tempo":20}); pruef("B ändert Tempo nicht",a.st()["tempo"]==t0)
    b.post("/api/fahren",{"x":0,"y":1,"seq":1}); pruef("B fährt nicht",a.st()["links_us"]==1500)
    b.post("/api/foto"); b.post("/api/kamera",{"schwenken":30}); pruef("B bewegt die Kamera nicht",a.st()["schwenken"]==0)
    # falsche Kennung im Body nützt nichts
    kennung=[k for k,v in json.loads(DATEI.read_text(encoding="utf-8"))["geraete"].items() if v["name"]=="iPadAx"][0]
    b.post("/api/fahren",{"client":kennung,"x":0,"y":1,"seq":99}); pruef("Fremde Kennung im Text wirkt nicht",a.st()["links_us"]==1500)
    fremd.post("/api/herzschlag",{"client":kennung,"t":1})
    # Fahren A, Übernahme
    r=a.post("/api/fahren",{"x":0,"y":1,"seq":1,"neu":True}); time.sleep(.15); a.post("/api/fahren",{"x":0,"y":1,"seq":2,"neu":False}); pruef("A fährt",a.st()["links_us"]!=1500,a.st()["links_us"])
    b.post("/api/uebernahme",{"aktion":"anfragen"}); a.post("/api/fahren",{"x":0,"y":1,"seq":3,"neu":False}); s=a.st(); pruef("A sieht die Anfrage, fährt weiter",s["uebernahme_anfrage"]=="Handy B" and s["links_us"]!=1500); pruef("B wartet",b.st()["uebernahme_stand"]=="wartet")
    a.post("/api/uebernahme",{"aktion":"antwort","ja":False}); s=b.st(); pruef("Abgelehnt: A steuert weiter",s["uebernahme_stand"]=="abgelehnt" and s["freigegeben"]); a.post("/api/fahren",{"x":0,"y":0,"seq":4})
    a.puls(); b.post("/api/uebernahme",{"aktion":"anfragen"}); r=b.post("/api/uebernahme",{"aktion":"antwort","ja":True}); pruef("B kann sich nicht selbst bestätigen",a.st()["freigegeben"])
    c=Geraet(); c.post("/api/pin",{"aktion":"anmelden","pin":PIN,"name":"C"})
    a.post("/api/uebernahme",{"aktion":"antwort","ja":True}); s=a.st(); pruef("Übergabe: Stillstand, keine Freigabe",not s["freigegeben"] and s["links_us"]==1500)
    r=c.post("/api/freigabe"); pruef("C kann die reservierte Freigabe nicht nehmen",not c.st()["freigegeben"])
    r=b.post("/api/freigabe"); s=b.st(); pruef("B gibt selbst frei",s["freigegeben"] and s["steuergeraet"]=="Handy B",s["steuergeraet"])
    # Not-Stopp von jedem
    r=fremd.post("/api/notstopp",{}); pruef("Not-Stopp ohne PIN wirkt",r[0]==200 and r[1]["freigegeben"] is False,r[1]); pruef("Antwort ohne PIN ohne Details","links_us" not in r[1]); s=b.st(); pruef("Danach steht es",not s["freigegeben"] and s["links_us"]==1500)
    b.post("/api/freigabe"); r=fremd.post("/api/notstopp",None,{"Origin":"http://fremd.example"}); pruef("Not-Stopp auch mit fremder Herkunft",not b.st()["freigegeben"])
    b.post("/api/freigabe"); c.puls(); r=c.post("/api/notstopp",{}); pruef("Not-Stopp von Zuschauer",not b.st()["freigegeben"])
    q=urllib.request.Request(B+"/api/notstopp",b"kein json",{"Content-Type":"text/plain"}); pruef("Not-Stopp auch mit kaputten Daten",urllib.request.urlopen(q,timeout=3).status==200)
    # Protokoll
    time.sleep(1.2); csvs=glob.glob(str(Path(heim,"erkundung","daten","fahrprotokoll_*.csv"))); txt=open(csvs[0],encoding="utf-8-sig").read()
    pruef("Protokoll: Gerät bei der Freigabe",f"Freigabe, Gerät iPadAx ({kennung})" in txt); pruef("Protokoll: Not-Stopp ohne PIN","ohne PIN" in txt); pruef("Protokoll: Übernahme","Übernahme angenommen" in txt); pruef("Protokoll enthält keine PIN",f";{PIN};" not in txt)
    # PIN Sperre
    z=Geraet(); [z.post("/api/pin",{"aktion":"anmelden","pin":"zz","name":"z"}) for _ in range(5)]; r=z.post("/api/pin",{"aktion":"anmelden","pin":PIN,"name":"z"}); pruef("Nach 5 Fehlversuchen gesperrt",r[0]==403 and "warten" in r[1]["fehler"],r[1]); r=fremd.post("/api/notstopp",{}); pruef("Sperre betrifft Not-Stopp nicht",r[0]==200)
    # Kamera in der Simulation
    a.post("/api/sim",{"kamera_modell":"ov5647"}); s=a.st(); pruef("OV5647: Typ, kein Autofokus",s["kamera_typ"]["name"]=="OV5647" and not s["kamera_typ"]["autofokus"] and s["kamera_blickwinkel"]==54,s["kamera_blickwinkel"])
    k=[x for x in json.loads(a.get("/api/startcheck")[1]) if x["name"]=="Kamera"][0]; pruef("Startcheck OV5647",k["wert"]=="OV5647" and k["stufe"]=="ok",k); r=a.post("/api/kamera_fokus"); pruef("OV5647: Fokus meldet",  "keinen Autofokus" in r[1]["meldung"])
    a.post("/api/sim",{"kamera_modell":"imx708"}); s=a.st(); pruef("Module 3: Typ und Autofokus",s["kamera_typ"]["name"]=="Camera Module 3 (IMX708)" and s["kamera_typ"]["autofokus"] and s["kamera_blickwinkel"]==66)
    k=[x for x in json.loads(a.get("/api/startcheck")[1]) if x["name"]=="Kamera"][0]; pruef("Startcheck Module 3 warnt zu IR",k["stufe"]=="warnung" and "Infrarotsperrfilter" in k["tun"] and "Autofokus" in k["wert"],k)
    # Browser
    with sync_playwright() as w:
        br=w.chromium.launch(channel="chrome"); ctx=br.new_context(viewport={"width":390,"height":844}); g=ctx.new_page(); fj=[]; g.on("pageerror",lambda e:fj.append(str(e)))
        g.goto(B); g.locator("#pinschleier").wait_for(state="visible"); pruef("PIN Dialog beim ersten Öffnen",True); pruef("Not-Stopp sichtbar, oben",g.locator("#notstopp").is_visible()); g.screenshot(path=str(AUS/"p8_handy_pin.png"))
        g.wait_for_timeout(16000) # Fehlversuchsperre von oben läuft ab
        g.wait_for_timeout(15000)
        a.post("/api/freigabe"); g.locator("#notstopp").click(); g.wait_for_timeout(500); pruef("Not-Stopp im PIN Dialog wirkt",not a.st()["freigegeben"]); pruef("Rückmeldung im Dialog","Not-Stopp" in g.locator("#pinfehler").inner_text())
        g.fill("#pinfeld","zzzz"); g.click("#pinok"); g.wait_for_timeout(300); pruef("Falsche PIN: Meldung","falsch" in g.locator("#pinfehler").inner_text(),g.locator("#pinfehler").inner_text())
        g.fill("#pinfeld",PIN); g.fill("#pinname","Handy Test"); g.click("#pinok"); g.wait_for_load_state(); g.wait_for_timeout(1500); pruef("Nach der PIN keine Sperre",not g.locator("#pinschleier").is_visible() and g.evaluate("pinOk===true"))
        pruef("Startcheck meldet Standard PIN","Standard PIN" in g.locator("#checkliste").inner_text()); g.screenshot(path=str(AUS/"p8_handy_startcheck.png"))
        g.reload(); g.wait_for_timeout(800); pruef("Gerät bleibt angemeldet",not g.locator("#pinschleier").is_visible())
        g.evaluate("startcheckZu&&startcheckZu()"); a.post("/api/freigabe"); a.puls(); g.wait_for_timeout(500); a.puls(); pruef("Zuschauer: Leiste Nur Ansicht","Nur Ansicht" in g.locator("#geraetleiste").inner_text()); g.screenshot(path=str(AUS/"p8_handy_ansicht.png"))
        def puls_a():
            for _ in range(30):
                a.puls(); time.sleep(.1)
        g.click("#uebanfragen")
        def anfrage_da():  # Der Klick im Browser kommt erst kurz danach beim Programm an
            for _ in range(30):
                a.puls()
                if a.st()["uebernahme_anfrage"]=="Handy Test": return True
                time.sleep(.1)
            return False
        pruef("Anfrage kommt bei A an",anfrage_da())
        a.post("/api/uebernahme",{"aktion":"antwort","ja":True}); g.wait_for_timeout(700); pruef("Rückmeldung: bestätigt","bestätigt" in g.locator("#geraetleiste").inner_text()); pruef("Nicht von selbst freigegeben",not a.st()["freigegeben"])
        # Handy ist Steuergerät, Anfrage als Leiste
        g.evaluate("senden('/api/freigabe',{})"); g.wait_for_timeout(400); b.puls(); b.post("/api/uebernahme",{"aktion":"anfragen"}); g.wait_for_timeout(700); pruef("Steuergerät: Rückfrage sichtbar",g.locator("#uebja").is_visible() and "Handy B" in g.locator("#geraetleiste").inner_text()); g.screenshot(path=str(AUS/"p8_handy_rueckfrage.png")); g.click("#uebnein"); g.wait_for_timeout(400); pruef("Ablehnen",b.st()["uebernahme_stand"]=="abgelehnt"); g.evaluate("senden('/api/sperren',{})")
        # Kamera im Browser
        g.evaluate("tabWechseln('kamera')"); g.wait_for_timeout(700); pruef("Module 3: Knopf Fokus neu",g.locator("#kfokus").is_visible()); pruef("Hinweis zu IR","Infrarotsperrfilter" in g.locator("#kirhinweis").inner_text()); g.locator("#kfokus").scroll_into_view_if_needed(); g.screenshot(path=str(AUS/"p8_handy_kamera_m3.png")); g.click("#kfokus"); g.wait_for_timeout(300); pruef("Fokus ausgelöst","Fokus" in g.evaluate("status.meldung"))
        a.post("/api/sim",{"kamera_modell":"ov5647"}); g.wait_for_timeout(700); pruef("OV5647: kein Knopf",not g.locator("#kfokus").is_visible()); pruef("OV5647: Hinweis IR LEDs","IR LEDs schalten" in g.locator("#kirhinweis").inner_text())
        # PIN ändern
        g.evaluate("tabWechseln('einstellungen')"); g.wait_for_timeout(500); aufklappen(g); g.fill("#pinalt","1"); g.fill("#pinneu","4321"); g.click("#pinaendern"); g.wait_for_timeout(300); pruef("Falsche alte PIN","falsch" in g.locator("#pinantwort").inner_text())
        g.fill("#pinalt",PIN); g.fill("#pinneu","12a"); g.click("#pinaendern"); g.wait_for_timeout(300); pruef("Neue PIN geprüft","4 Ziffern" in g.locator("#pinantwort").inner_text())
        neu="4321" if PIN!="4321" else "1234"; g.fill("#pinalt",PIN); g.fill("#pinneu",neu); g.click("#pinaendern"); g.wait_for_timeout(400); pruef("PIN geändert","geändert" in g.locator("#pinantwort").inner_text()); g.locator("#pinkarte").scroll_into_view_if_needed(); g.screenshot(path=str(AUS/"p8_handy_zugang.png"))
        d=json.loads(DATEI.read_text(encoding="utf-8")); pruef("Datei: neue PIN, nicht Standard, Einstellungen bleiben",d["pin"]==neu and d["pin_standard"] is False and "tempo_max" in d)
        pruef("Andere Geräte müssen neu anmelden",a.get("/api/status")[0]==401); pruef("Eigenes Gerät bleibt",g.evaluate("fetch('/api/status').then(r=>r.status)")==200); r=Geraet().post("/api/pin",{"aktion":"anmelden","pin":PIN,"name":"n"}); pruef("Alte PIN gilt nicht mehr",r[0]==403)
        a.post("/api/konfig",{}) ; pruef("Keine Skriptfehler",not fj,fj[:2]); ctx.close(); br.close()
finally:
    p.terminate(); p.wait(8)
pruef("Kein Programmfehler",not [l for l in aus if "Traceback" in l],[l for l in aus if "Traceback" in l][:2])
# PIN bleibt nach Neustart
p=subprocess.Popen([sys.executable,"-u",str(PROJ/"fahrzeug.py"),"--sim","--port",str(PORT)],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace")
aus=[]; threading.Thread(target=lambda:[aus.append(l) for l in p.stdout],daemon=True).start()
for _ in range(60):
    if "Beenden:" in "".join(aus): break
    time.sleep(.25)
pruef("Neustart: eigene PIN, keine Anzeige im Terminal","Eigene PIN aktiv" in "".join(aus) and "Standard PIN" not in "".join(aus),"".join(aus)[:300] if "Eigene PIN aktiv" not in "".join(aus) else ""); p.terminate(); p.wait(8)
r=subprocess.run([sys.executable,str(PROJ/"fahrzeug.py"),"--ohne-pin"],env=env,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=30); pruef("--ohne-pin ohne --sim wird abgewiesen",r.returncode!=0 and "nur zusammen" in r.stderr)
shutil.rmtree(heim,ignore_errors=True)
# ---- Attrappe statt echter Kamera: Regler je nach Typ
h0=tempfile.mkdtemp(); os.environ["USERPROFILE"]=h0; os.environ["HOME"]=h0
import fahrzeug as f
class Attrappe:
    MODELL="ov5647"; REGLER={"Brightness":1}
    @classmethod
    def global_camera_info(c): return [{"Model":c.MODELL}]
    def __init__(s): s.gesetzt=[]; s.camera_controls=dict(s.REGLER); s.laeuft=False
    def create_video_configuration(s,**k): return k
    def configure(s,k): pass
    def set_controls(s,c): s.gesetzt.append(dict(c))
    def start_recording(s,*a): s.laeuft=True
    def stop_recording(s): s.laeuft=False
m=types.ModuleType("picamera2"); m.Picamera2=Attrappe; sys.modules["picamera2"]=m
sys.modules["picamera2.encoders"]=types.SimpleNamespace(JpegEncoder=lambda **k:None); sys.modules["picamera2.outputs"]=types.SimpleNamespace(FileOutput=lambda x:None)
l=f.Livebild(False); pruef("OV5647: läuft ohne Autofokus",l.kamera and not l.autofokus and l.typ["name"]=="OV5647" and l.fehler is None,l.fehler); pruef("OV5647: kein AfMode gesendet",not any("AfMode" in c for c in l.kamera.gesetzt)); pruef("OV5647: Fokus harmlos","keinen" in l.fokus_neu())
n=dict(l.einstellungen,aufloesung="320x240"); pruef("OV5647: Einstellung geht",l.einstellen(n) is None)
Attrappe.MODELL="imx708"; Attrappe.REGLER={"Brightness":1,"AfMode":1,"AfTrigger":1}
l=f.Livebild(False); pruef("Module 3 erkannt",l.autofokus and "IMX708" in l.typ["name"] and l.typ["ir"] is False); d_,e_,s_=f.autofokus_werte(); pruef("Module 3: AfMode kontinuierlich",{"AfMode":d_} in l.kamera.gesetzt,l.kamera.gesetzt)
pruef("Fokus ohne Bild: Hinweis","Livebild" in l.fokus_neu()); l.anfordern(); txt=l.fokus_neu(); pruef("Fokus mit Bild: Auto und Trigger",{"AfMode":e_,"AfTrigger":s_} in l.kamera.gesetzt,txt); time.sleep(2.3); pruef("Danach wieder kontinuierlich",l.kamera.gesetzt[-1]=={"AfMode":d_},l.kamera.gesetzt[-1])
vor=len(l.kamera.gesetzt); n=dict(l.einstellungen,nacht=True); l.einstellen(n); pruef("Nachtmodus: Autofokus bleibt",{"AfMode":d_} in l.kamera.gesetzt[vor:] and any("AnalogueGain" in c for c in l.kamera.gesetzt[vor:]))
l.loslassen()
for mod,name,bw,ir in (("imx708_noir","Camera Module 3 NoIR (IMX708)",66,True),("imx708_wide","Camera Module 3 Wide (IMX708)",102,False),("imx708_wide_noir","Camera Module 3 Wide NoIR (IMX708)",102,True)):
    t=f.kamera_typ(mod); pruef(f"Typ {mod}",t["name"]==name and t["blickwinkel"]==bw and t["ir"] is ir)
t=f.kamera_typ(None); pruef("Typ unbekannt: kein Absturz",t["name"]=="unbekannt" and t["ir"] is None)
print("\nFEHLER:",fehler if fehler else "keine"); os._exit(0)
