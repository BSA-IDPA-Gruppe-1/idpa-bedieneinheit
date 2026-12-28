"""Kollisionsschutz rundum in der App: Banner, Marken am Joystick und Steuerkreuz, Rand, Kachel, LiDAR-Ansicht, auch mit älterem Fahrzeugprogramm.
Aufruf: python3 tests/test_rundum_app.py"""
import json,os,subprocess,sys,tempfile,time,urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright
PROJ=Path(__file__).resolve().parents[1]; PORT=8123; B=f"http://127.0.0.1:{PORT}"; fehler=[]
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" and not ok else ""),flush=True); fehler.append(n) if not ok else None
def stand(): return json.load(urllib.request.urlopen(B+"/api/status",timeout=5))
def bis(f,sek=4):
    ende=time.time()+sek
    while time.time()<ende:
        if f(): return True
        time.sleep(.05)
    return False
def ort(x,y,w,soll):
    urllib.request.urlopen(urllib.request.Request(B+"/api/sim",json.dumps({"client":"sim","standort":[x,y,w]}).encode(),{"Content-Type":"application/json"}))
    return bis(lambda:stand()["kollision"]["rundum"]["gesperrt"]==soll)
heim=tempfile.mkdtemp(); env=dict(os.environ,HOME=heim,USERPROFILE=heim,PYTHONUTF8="1")
p=subprocess.Popen([sys.executable,"-u",str(PROJ/"fahrzeug.py"),"--sim","--ohne-pin","--port",str(PORT)],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
def da():
    try: stand(); return True
    except OSError: return False
try:
    pruef("Programm antwortet",bis(da,20))
    with sync_playwright() as pw:
        b=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM") or ("/opt/pw-browsers/chromium" if os.path.exists("/opt/pw-browsers/chromium") else None))
        for geraet,w,h in (("iPad",1180,820),("Laptop",1440,900),("Handy hoch",390,664),("Handy quer",844,331)):
            js=[]; c=b.new_context(viewport={"width":w,"height":h}); s=c.new_page(); s.on("pageerror",lambda e:js.append(str(e))); ort(0,0,0,[]); s.goto(B)
            s.evaluate("fetch('/api/uebernahme',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({client:CLIENT,sofort:true})}).catch(()=>0)") if s.evaluate("typeof CLIENT!=='undefined'") else None
            s.wait_for_timeout(900)
            if s.locator("#startcheck").is_visible(): s.locator("label[for='checkregler']").click(); s.locator("#checkfertig").click()
            klassen=lambda:sorted(k for k in s.locator("#joy").get_attribute("class").split() if k.startswith("zu-"))
            banner=lambda:s.locator("#fbanner").inner_text().strip() if s.locator("#fbanner").is_visible() else ""
            rand=lambda:s.locator("#fbildbereich").get_attribute("data-rand") or ""
            rot=lambda v:s.evaluate("v=>getComputedStyle(document.getElementById('joyzu')).getPropertyValue(v).trim()",v)
            pruef(f"{geraet}: Freie Fahrt ohne Marke, Rand und Banner",bis(lambda:klassen()==[] and "Hindernis" not in banner() and rand()==""),(klassen(),banner(),rand()))
            ort(0,-0.77,0,["zurueck"])
            pruef(f"{geraet}: Hindernis hinten, Banner nennt rückwärts",bis(lambda:banner()=="Hindernis hinten, rückwärts gesperrt"),banner())
            pruef(f"{geraet}:   nur die Marke unten am Joystick und der untere Rand",klassen()==["zu-zurueck"] and rand()=="zurueck" and rot("--z")!="transparent" and rot("--v")=="transparent",(klassen(),rand(),rot("--z"),rot("--v")))
            pruef(f"{geraet}:   Kachel zeigt den Abstand hinten",s.locator("#fabstandlabel").inner_text().lower()=="abstand hinten" and "cm" in s.locator("#fabstandwert").inner_text() and s.locator("#fabstandtext").inner_text()=="Rückwärts gesperrt",s.locator("#fabstand").inner_text())
            f=s.evaluate("""()=>{const r=q=>document.querySelector(q).getBoundingClientRect(),a=r('#fbanner'),j=r('#joyzu'),k=r('#joy');return {b:a.left>=0&&a.right<=innerWidth,j:Math.abs(j.width-k.width)<6,ueber:document.documentElement.scrollWidth<=innerWidth}}""")
            pruef(f"{geraet}:   Banner und Marke liegen im Bild",all(f.values()),f)
            pruef(f"{geraet}:   Knopf «zurück» am Steuerkreuz ist markiert",s.evaluate("[...document.querySelectorAll('.pad button.zu')].map(b=>b.dataset.r)")==["zurueck"])
            ort(-1.85,1.2,0,["links","rechts"])
            pruef(f"{geraet}: Wand daneben, Marken links und rechts, noch kein Banner",bis(lambda:klassen()==["zu-links","zu-rechts"] and "Hindernis" not in banner() and rand()==""),(klassen(),banner(),rand()))
            pruef(f"{geraet}:   Kachel wieder mit Abstand vorne",bis(lambda:s.locator("#fabstandlabel").inner_text().lower()=="abstand vorne"))
            if geraet=="iPad":
                s.evaluate("freigeben()"); bis(lambda:stand()["zustand"]!="Gesperrt",2); s.wait_for_timeout(300); j=s.locator("#joy").bounding_box(); x,y=j["x"]+j["width"]/2,j["y"]+j["height"]/2
                s.mouse.move(x,y); s.mouse.down(); s.mouse.move(x+j["width"]*.4,y,steps=4)
                pruef("Drehversuch: Banner und Rand nennen die Seite",bis(lambda:banner()=="Hindernis, Drehen nach rechts gesperrt" and rand()=="rechts"),(banner(),rand())); st=stand(); pruef("  Räder stehen",st["links_us"]==1500==st["rechts_us"],(st["links_us"],st["rechts_us"])); s.mouse.up()
            s.evaluate("tabWechseln('lidar')"); ort(0,-0.77,0,["zurueck"]); s.wait_for_timeout(400)
            pruef(f"{geraet}: LiDAR-Ansicht mit Abstand hinten",s.locator("#hintenzeile").get_attribute("hidden") is None and "cm" in s.locator("#hinten").text_content(),s.locator("#hinten").text_content())
            z=s.evaluate("[0,90,180,270].map(w=>Math.round(zoneMm(w,150)))"); k=stand()["kollision"]; pruef(f"{geraet}:   Zone folgt dem Umriss",z==[150+k["front_mm"],150+k["rundum"]["halb_mm"],150+k["rundum"]["heck_mm"],150+k["rundum"]["halb_mm"]],z)
            pruef(f"{geraet}: keine Skriptfehler",js==[],js); c.close()
        # Älteres Programm auf dem Fahrzeug (Fernmodus-Seite ist neuer): Antworten ohne «rundum»
        js=[]; c=b.new_context(viewport={"width":1180,"height":820}); s=c.new_page(); s.on("pageerror",lambda e:js.append(str(e)))
        s.add_init_script("const p=JSON.parse;JSON.parse=(t,r)=>{const o=p(t,r);const w=o=>{if(o&&typeof o==='object'){if(o.rundum&&o.gesperrt===undefined)delete o.rundum;Object.values(o).forEach(w)}};w(o);return o};const j=Response.prototype.json;Response.prototype.json=async function(){return JSON.parse(await this.text())}")
        s.goto(B); s.wait_for_timeout(1500); s.evaluate("tabWechseln('lidar')"); s.wait_for_timeout(500)
        pruef("Älteres Programm: Zeile hinten bleibt weg, Zone als Kreis, keine Fehler",s.evaluate("status.kollision&&!status.kollision.rundum") and s.locator("#hintenzeile").get_attribute("hidden") is not None and s.evaluate("zoneMm(90,150)===zoneMm(0,150)") and js==[],js)
        b.close()
finally: p.terminate(); p.wait()
print("FEHLER:",fehler or "keine"); sys.exit(1 if fehler else 0)
