"""Handy-Ansicht: alles erreichbar, nichts verdeckt, Blätter, Menü, Wischen und Drehen. Nur Simulation, nicht auf dem Pi."""
import json,os,shutil,subprocess,sys,tempfile,time,urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright
PROJ=Path(__file__).resolve().parent.parent; PORT=8086; B=f"http://127.0.0.1:{PORT}"; fehler=[]; aus=[]
AUS=Path(__file__).resolve().parent/"ausgabe"; AUS.mkdir(exist_ok=True)
from bedienung import klick, aufklappen
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" else "")); (fehler.append(n) if not ok else None)
def st(): return json.loads(urllib.request.urlopen(B+"/api/status",timeout=5).read())
def post(p,d): return urllib.request.urlopen(urllib.request.Request(B+p,json.dumps(d).encode(),{"Content-Type":"application/json"}),timeout=5).read()
def startcheck(pg):
    pg.locator("#startcheck").wait_for(state="visible",timeout=8000); pg.wait_for_timeout(400); pg.locator("label[for='checkregler']").click(); pg.locator("#checkfertig").click(); pg.wait_for_timeout(300); pg.evaluate("document.getElementById('hinweis').hidden=true")
def schieben(pg):
    b=pg.locator("#ffreigabe .griff").bounding_box(); s=pg.locator("#ffreigabe").bounding_box(); y=b["y"]+b["height"]/2
    pg.mouse.move(b["x"]+24,y); pg.mouse.down(); pg.mouse.move(s["x"]+s["width"]-10,y,steps=6); pg.mouse.up(); pg.wait_for_timeout(300)
# Bedienelemente ausserhalb, zu klein oder von etwas anderem verdeckt
LAGE="""ids=>ids.flatMap(i=>{const e=document.querySelector(i);if(!e||!e.getClientRects().length)return [i+' unsichtbar'];const r=e.getBoundingClientRect(),a=[];
 if(r.left<-1||r.top<-1||r.right>innerWidth+1||r.bottom>innerHeight+1)a.push(i+' ausserhalb');if(r.width<55.5||r.height<55.5)a.push(i+' zu klein '+Math.round(r.width)+'x'+Math.round(r.height));
 const o=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);if(!(o&&(e.contains(o)||o.contains(e))))a.push(i+' verdeckt von '+(o&&(o.id||o.className)));return a})"""
UEB="""(()=>{const R=['#joy','#pad','#fradarkachel','#fabstand','#faktionen','#fmehr','#flinks','.tempobox','#chipzustand','#statusleiste','.rechts','#menuknopf'].map(i=>[i,document.querySelector(i)]).filter(x=>x[1].getClientRects().length).map(x=>[x[0],x[1].getBoundingClientRect()]);const r=[];
 for(let a=0;a<R.length;a++)for(let b=a+1;b<R.length;b++){const A=R[a][1],B=R[b][1];if(A.left<B.right-1&&B.left<A.right-1&&A.top<B.bottom-1&&B.top<A.bottom-1)r.push(R[a][0]+'/'+R[b][0])}
 return r.filter(x=>x!=='#faktionen/#fmehr')})()"""   # quer steht «Mehr» im freien vierten Feld des Aktionsrasters
IMMER=["#notstopp","#fmehr","#ffoto","#fvideo","#fmark","#ftempoplus","#ftempominus"]
GROESSEN=[(390,664),(375,553),(360,560),(390,797),(412,839),(844,331),(800,290),(667,331)]
TEIL=int(os.environ.get('HANDY_TEIL','-1'))   # 0 bis 3: nur ein Viertel der Grössen, auf eigenem Port
if TEIL>=0: GROESSEN=GROESSEN[TEIL::4]; PORT+=20+TEIL; B=f"http://127.0.0.1:{PORT}"
heim=tempfile.mkdtemp(); env=dict(os.environ,HOME=heim,USERPROFILE=heim,PYTHONUTF8="1")
proc=subprocess.Popen([sys.executable,"fahrzeug.py","--sim","--ohne-pin","--port",str(PORT)],cwd=PROJ,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
import threading; threading.Thread(target=lambda:[aus.append(l) for l in proc.stdout],daemon=True).start()
try:
    for _ in range(60):
        try: st(); break
        except Exception: time.sleep(.2)
    with sync_playwright() as pw:
        br=pw.chromium.launch(channel="chrome")
        for w,h in GROESSEN:
            n=f"{w}x{h}"; quer=w>h
            ctx=br.new_context(viewport={"width":w,"height":h},has_touch=True,is_mobile=True,device_scale_factor=2); pg=ctx.new_page()
            k=[]; pg.on("pageerror",lambda e:k.append(str(e)))
            pg.goto(B); startcheck(pg)
            x=pg.evaluate(LAGE,IMMER+["#joy","#ffreigabe"]); pruef(f"{n}: Fahren ohne Scrollen ganz bedienbar",not x,x)
            x=pg.evaluate(UEB); pruef(f"{n}: nichts überlappt",not x,x)
            pruef(f"{n}: Fahren scrollt nicht",pg.evaluate("(()=>{const v=document.getElementById('v-fahren');return v.scrollHeight<=v.clientHeight+1&&document.documentElement.scrollWidth<=innerWidth&&document.documentElement.scrollHeight<=innerHeight})()"))
            # Blatt «Mehr»
            pg.locator("#fmehr").tap(); pg.wait_for_timeout(450); x=pg.evaluate(LAGE,["#fnacht","#fhindernis","#fart","#notstopp","#mehrzu"]); pruef(f"{n}: Blatt Mehr offen, Not-Stopp frei",not x,x)
            pg.locator("#fnacht").tap(); pg.wait_for_timeout(300); pruef(f"{n}: Nachtmodus aus dem Blatt",st()["kamera_einstellungen"]["nacht"] and pg.locator("#fnacht").get_attribute("aria-pressed")=="true"); pg.locator("#fnacht").tap(); pg.wait_for_timeout(200)
            if not quer:
                g=pg.locator("#mehrdialog .kopf").bounding_box(); X,Y=g["x"]+80,g["y"]+20
                pg.mouse.move(X,Y); pg.mouse.down(); pg.mouse.move(X,Y+40,steps=3); pg.wait_for_timeout(300); pg.mouse.up(); pg.wait_for_timeout(300); pruef(f"{n}: kurzes Ziehen lässt das Blatt offen",pg.locator("#fart").is_visible())
                pg.mouse.move(X,Y); pg.mouse.down(); pg.mouse.move(X,Y+180,steps=5); pg.mouse.up(); pg.wait_for_timeout(400); pruef(f"{n}: Herunterziehen schliesst das Blatt",not pg.locator("#mehrdialog").is_visible())
            else: pg.locator("#mehrzu").tap(); pg.wait_for_timeout(300); pruef(f"{n}: Blatt schliesst",not pg.locator("#mehrdialog").is_visible())
            # Steuerkreuz
            klick(pg,"#fart"); x=pg.evaluate(LAGE,IMMER+["#ffreigabe",'[data-r="vor"]','[data-r="links"]','[data-r="rechts"]','[data-r="zurueck"]',"#stopp"]); pruef(f"{n}: Steuerkreuz ganz bedienbar",not x,x); x=pg.evaluate(UEB); pruef(f"{n}: Steuerkreuz überlappt nicht",not x,x); klick(pg,"#fart")
            # Statusblatt
            pg.locator("#statusleiste").tap(); pg.wait_for_timeout(450); t=pg.locator("#statusblatt").inner_text(); pruef(f"{n}: Statusblatt mit allen Werten",all(a in t for a in ("Latenz","WLAN","Akku","CPU","Speicher","A1 links")),len(t)); x=pg.evaluate(LAGE,["#notstopp","#statuszu"]); pruef(f"{n}: Statusblatt schliessbar",not x,x)
            pg.locator("#statuszu").tap(); pg.wait_for_timeout(300)
            # Freigeben, fahren, Hinweis darf die Bedienung nie verdecken
            schieben(pg); pruef(f"{n}: Schieben gibt frei",st()["freigegeben"]); pg.evaluate("hinweis('Probe mit etwas mehr Text, damit der Hinweis mehrzeilig wird und breit')"); pg.wait_for_timeout(250)
            x=pg.evaluate(LAGE,IMMER+["#joy"]); pruef(f"{n}: Hinweis verdeckt nichts",not x,x); pg.evaluate("document.getElementById('hinweis').hidden=true")
            j=pg.locator("#joy").bounding_box(); cx,cy=j["x"]+j["width"]/2,j["y"]+j["height"]/2; pg.mouse.move(cx,cy); pg.mouse.down(); pg.mouse.move(cx,cy-j["height"]/2,steps=3); pg.wait_for_timeout(350); pruef(f"{n}: Joystick fährt",st()["links_us"]>1500,st()["links_us"])
            # Drehen des Handys beim Fahren: Das Fahrzeug muss stehen bleiben
            pg.set_viewport_size({"width":h if h<w else 844,"height":w if h<w else 331}); pg.wait_for_timeout(500); s=st(); pruef(f"{n}: Drehen beim Fahren stoppt",s["links_us"]==1500,s["links_us"]); pg.mouse.up(); pg.wait_for_timeout(150)
            pruef(f"{n}: nach dem Drehen bedienbar",not pg.evaluate(LAGE,IMMER+["#joy"]),pg.evaluate(LAGE,IMMER+["#joy"])); pg.set_viewport_size({"width":w,"height":h}); pg.wait_for_timeout(400)
            pg.locator("#notstopp").tap(); pg.wait_for_timeout(300); pruef(f"{n}: Not-Stopp",not st()["freigegeben"])
            # Alle Bereiche
            for t in ("kamera","lidar","automation","daten","einstellungen"):
                if quer and pg.locator("#menuknopf").is_visible(): pg.locator("#menuknopf").tap(); pg.wait_for_timeout(350)
                pg.locator(f"nav button[data-tab='{t}']").tap(); pg.wait_for_timeout(350)
                pruef(f"{n}: Bereich {t} offen, kein Querscrollen",pg.evaluate("tab")==t and pg.evaluate("document.documentElement.scrollWidth<=innerWidth") and pg.evaluate(f"(()=>{{const v=document.getElementById('v-{t}');return v.scrollWidth<=v.clientWidth+1}})()"))
                x=pg.evaluate(f"[...document.querySelectorAll('#v-{t} button, #v-{t} input:not([type=checkbox]), #v-{t} select')].filter(e=>e.getClientRects().length&&e.offsetHeight<55.5&&getComputedStyle(e).visibility!=='hidden').map(e=>(e.id||e.textContent)+':'+e.offsetHeight)"); pruef(f"{n}: {t} Berührflächen",not x,x)
            pg.evaluate("document.getElementById('hilfedialog').hidden=false"); pg.wait_for_timeout(400); x=pg.evaluate(LAGE,["#hilfezu","#notstopp"]); pruef(f"{n}: Dialog in jedem Bereich schliessbar",not x,x); pg.locator("#hilfezu").tap(); pg.wait_for_timeout(300)
            # System: Karten klappen, offen bleibt offen
            zu=pg.evaluate("document.querySelectorAll('#v-einstellungen .klappbar:not(.offen)').length"); pruef(f"{n}: System zeigt zuerst nur Titel",zu>=8,zu)
            kopf=pg.locator("#konfigfelder .karte .kopf h2").first; kopf.scroll_into_view_if_needed(); kopf.tap(); pg.wait_for_timeout(400); pruef(f"{n}: Karte klappt auf",pg.locator("#kf-tempo_max").is_visible() and kopf.get_attribute("aria-expanded")=="true")
            post("/api/konfig",{"client":"a","werte":{"tempo_max":0.5}}); pg.evaluate("konfigFelder()"); pg.wait_for_timeout(400); pruef(f"{n}: Karte bleibt nach Änderung offen",pg.locator("#kf-tempo_max").is_visible() and float(pg.locator("#kf-tempo_max").input_value()) in (0.5,50),pg.locator("#kf-tempo_max").input_value()); post("/api/konfig",{"client":"a","werte":{"tempo_max":0.6}})
            if quer:
                pg.locator("nav button[data-tab='fahren']").tap(); pg.wait_for_timeout(400); pg.locator("#menuknopf").tap(); pg.wait_for_timeout(350); offen=pg.locator("#reiter").is_visible(); pg.touchscreen.tap(w/2,h/2); pg.wait_for_timeout(400); pruef(f"{n}: Menü öffnet und schliesst beim Tippen daneben",offen and not pg.locator("#reiter").is_visible())
            pruef(f"{n}: keine Konsolenfehler",not k,k[:3]); ctx.close()
        br.close()
finally:
    proc.terminate(); proc.wait(8); shutil.rmtree(heim,ignore_errors=True)
print("Programmfehler:",[l.strip() for l in aus if "Traceback" in l or "Error" in l][:5])
print("\nFEHLER:",fehler if fehler else "keine"); os._exit(0)
