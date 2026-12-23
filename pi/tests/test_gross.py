"""Tablet und Laptop: Aufbau, Bedienung und Blätter auf zehn Bildschirmgrössen. Nur --sim."""
import json,os,subprocess,sys,tempfile,time,urllib.request,shutil
from pathlib import Path
from playwright.sync_api import sync_playwright
PROJ=Path(__file__).resolve().parents[1]; AUS=Path(__file__).resolve().parent/"ausgabe"; AUS.mkdir(exist_ok=True)
PORT=8084; B=f"http://127.0.0.1:{PORT}"; fehler=[]
from bedienung import klick
GROESSEN=((1024,768),(1133,744),(1180,820),(1366,1024),(1280,720),(1440,900),(1920,1080),(768,1024),(820,1180),(1024,1366))
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" and not ok else "")); (fehler.append(n) if not ok else None)
def st(): return json.load(urllib.request.urlopen(B+"/api/status",timeout=3))
def schieben(pg,sel):
    b=pg.locator(sel+" .griff").bounding_box(); s=pg.locator(sel).bounding_box(); y=b["y"]+b["height"]/2
    pg.mouse.move(b["x"]+b["width"]/2,y); pg.mouse.down(); pg.mouse.move(s["x"]+s["width"]-10,y,steps=6); pg.mouse.up()
# Bedienteile, die sich nie überdecken und nie über den Rand ragen dürfen
UEB="""(()=>{const R=['#joy','#pad','#kjoy','#fradarkachel','#fabstand','#fantrieb','#faktionen','#flinks','.tempobox','#kopfzeile','#reiter'].map(i=>[i,document.querySelector(i)]).filter(x=>x[1]&&x[1].getClientRects().length).map(x=>[x[0],x[1].getBoundingClientRect()]);
const r=[];for(let a=0;a<R.length;a++)for(let b=a+1;b<R.length;b++){const A=R[a][1],B=R[b][1];if(A.left<B.right-1&&B.left<A.right-1&&A.top<B.bottom-1&&B.top<A.bottom-1)r.push(R[a][0]+'/'+R[b][0])}return r})()"""
RAUS="""(()=>[...document.querySelectorAll('#kopfzeile button,#v-fahren button,#joy,#kjoy,.schieber,.tempobox')].filter(e=>e.getClientRects().length).filter(e=>{const r=e.getBoundingClientRect();return r.left<-1||r.top<-1||r.right>innerWidth+1||r.bottom>innerHeight+1}).map(e=>e.id||e.textContent.trim()))()"""
VERDECKT="""(()=>['#notstopp','#fmehr','#flinks .griff','#kmitte','#fradarkachel canvas','#hilfe'].filter(s=>{const e=document.querySelector(s);if(!e||!e.getClientRects().length)return false;const r=e.getBoundingClientRect(),t=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return !t||!(e===t||e.contains(t)||t.contains(e))}))()"""
KARTEN="""(()=>{const a=[];const lauf=e=>{for(const k of e.children){const d=getComputedStyle(k).display;if(d==='none')continue;if(d==='contents'){lauf(k);continue}a.push([k.querySelector('h2')?.textContent||k.id||k.className,k.getBoundingClientRect()])}};lauf(document.querySelector('.view.aktiv, .view:not([hidden])'));
const r=[];for(let i=0;i<a.length;i++)for(let j=i+1;j<a.length;j++){const p=a[i][1],q=a[j][1];if(p.width&&q.width&&p.left<q.right-1&&q.left<p.right-1&&p.top<q.bottom-1&&q.top<p.bottom-1)r.push(a[i][0]+'/'+a[j][0])}return r})()"""
heim=tempfile.mkdtemp(); env=dict(os.environ,USERPROFILE=heim,HOME=heim,PYTHONUTF8="1")
proc=subprocess.Popen([sys.executable,"-u",str(PROJ/"fahrzeug.py"),"--sim","--ohne-pin","--port",str(PORT)],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
try:
    for _ in range(60):
        try: st(); break
        except OSError: time.sleep(.2)
    with sync_playwright() as pw:
        br=pw.chromium.launch(channel="chrome")
        for w,h in GROESSEN:
            n=f"{w}x{h}"; ctx=br.new_context(viewport={"width":w,"height":h},has_touch=w<1440); pg=ctx.new_page(); k=[]
            pg.on("pageerror",lambda e:k.append(str(e))); pg.on("console",lambda m:k.append(m.text) if m.type=="error" else None)
            pg.goto(B); pg.locator("#startcheck").wait_for(state="visible",timeout=5000); pg.locator("label[for='checkregler']").click(); pg.locator("#checkfertig").click()
            pg.wait_for_function("document.getElementById('verbindung').textContent==='verbunden'",timeout=5000)
            pg.locator("nav button[data-tab='fahren']").click(); pg.wait_for_timeout(500)
            for modus in ("Joystick","Steuerkreuz"):
                u=pg.evaluate(UEB); pruef(f"{n}: {modus}: nichts überdeckt sich",not u,u); x=pg.evaluate(RAUS); pruef(f"{n}: {modus}: nichts ausserhalb",not x,x)
                v=pg.evaluate(VERDECKT); pruef(f"{n}: {modus}: Bedienteile erreichbar",not v,v)
                klick(pg,"#fart")
            pruef(f"{n}: Kopf in einer Zeile",pg.locator("#kopfzeile").bounding_box()["height"]<=84,pg.locator("#kopfzeile").bounding_box()["height"])
            pruef(f"{n}: Schrift der Knöpfe nicht abgeschnitten",pg.evaluate("[...document.querySelectorAll('#faktionen .wort,#reiter button span,#statusleiste')].every(e=>e.scrollWidth<=e.clientWidth+1)"))
            # Fahren und Kamera schwenken
            schieben(pg,"#ffreigabe"); pg.wait_for_timeout(300); pruef(f"{n}: Schieben gibt frei",st()["freigegeben"])
            pruef(f"{n}: «freigegeben» ganz lesbar",pg.evaluate("[...document.querySelectorAll('#flinks *')].filter(e=>e.getClientRects().length&&!e.children.length).every(e=>e.scrollWidth<=e.clientWidth+1||getComputedStyle(e).display==='inline')"))
            b=pg.locator("#joy").bounding_box(); mx,my=b["x"]+b["width"]/2,b["y"]+b["height"]/2
            pg.mouse.move(mx,my); pg.mouse.down(); pg.mouse.move(mx,my-b["height"]*.4,steps=4); pg.wait_for_timeout(700); s=st(); pruef(f"{n}: Joystick fährt vorwärts",s["links_prozent"]!=0 and s["rechts_prozent"]!=0,(s["links_prozent"],s["rechts_prozent"])); pg.mouse.up(); pg.wait_for_timeout(500)
            # Blätter von rechts, Not-Stopp bleibt frei
            for knopf,blatt,zu in (("#fmehr","#mehrdialog","#mehrzu"),("#statusleiste","#statusblatt","#statuszu")):
                pg.locator(knopf).click(); pg.wait_for_timeout(450); d=pg.locator(blatt+" .dialog").bounding_box(); ns=pg.locator("#notstopp").bounding_box()
                pruef(f"{n}: {blatt} rechts, unter dem Kopf",abs(d["x"]+d["width"]-w)<=1 and d["y"]>=ns["y"]+ns["height"]-1 and d["y"]+d["height"]<=h+1,d)
                pruef(f"{n}: {blatt}: Not-Stopp erreichbar",pg.evaluate("(()=>{const r=document.querySelector('#notstopp').getBoundingClientRect();return !!document.elementFromPoint(r.left+r.width/2,r.top+r.height/2).closest('#notstopp')})()"))
                pg.locator(zu).click(); pg.wait_for_timeout(300); pruef(f"{n}: {blatt} schliesst",not pg.locator(blatt).is_visible())
            pg.locator("#notstopp").click(); pg.wait_for_timeout(300); pruef(f"{n}: Not-Stopp sperrt",not st()["freigegeben"])
            for t in ("kamera","lidar","automation","daten","einstellungen"):
                pg.locator(f"nav button[data-tab='{t}']").click(); pg.wait_for_timeout(500); u=pg.evaluate(KARTEN); pruef(f"{n}: {t}: Karten überdecken sich nicht",not u,u); pruef(f"{n}: {t}: kein Querscrollen",pg.evaluate("document.documentElement.scrollWidth<=innerWidth"))
            pruef(f"{n}: keine Skriptfehler",not k,k[:3]); ctx.close()
        # Drehen beim Offenlassen eines Blatts
        ctx=br.new_context(viewport={"width":1180,"height":820},has_touch=True); pg=ctx.new_page(); pg.goto(B); pg.locator("label[for='checkregler']").click(); pg.locator("#checkfertig").click(); pg.locator("nav button[data-tab='fahren']").click(); pg.wait_for_timeout(300)
        pg.locator("#fmehr").click(); pg.wait_for_timeout(400); pg.set_viewport_size({"width":820,"height":1180}); pg.wait_for_timeout(500)
        if pg.locator("#mehrzu").is_visible(): pg.locator("#mehrzu").click(); pg.wait_for_timeout(300)
        u=pg.evaluate(UEB); pruef("Drehen: danach überdeckt sich nichts",not u,u); pruef("Drehen: Antrieb sichtbar",pg.locator("#fseite #fantrieb").is_visible()); ctx.close(); br.close()
finally:
    proc.terminate(); proc.wait(8); shutil.rmtree(heim,ignore_errors=True)
print("\nFEHLER:",fehler if fehler else "keine"); os._exit(0)
