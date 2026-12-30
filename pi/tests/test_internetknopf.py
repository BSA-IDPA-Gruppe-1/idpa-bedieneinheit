"""Knopf «Über Internet»: sichtbar, nichts verdeckt, Rückfrage bei Freigabe und bei selbständiger Fahrt, auf der Fernmodus-Seite nicht da."""
import json,os,subprocess,sys,tempfile,time,urllib.request
from playwright.sync_api import sync_playwright
P=os.environ.get("SOFTWARE",os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); PORT=8188; B=f"http://127.0.0.1:{PORT}"; ZIEL="bsa-idpa-gruppe-1.github.io"; f=0
def pruef(n,ok,i=""):
    global f; f+=not ok; print(("OK   " if ok else "FAIL ")+n,i,flush=True)
def st(): return json.loads(urllib.request.urlopen(B+"/api/status",timeout=5).read())
h=tempfile.mkdtemp(); pr=subprocess.Popen([sys.executable,"fahrzeug.py","--sim","--ohne-pin","--port",str(PORT)],cwd=P,env=dict(os.environ,HOME=h,USERPROFILE=h,PYTHONUTF8="1"),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
UEB="""()=>{const R=['.logo','#chipzustand','#ueberinternet','#statusleiste','.rechts','#menuknopf','#fabstand','#fradarkachel'].map(i=>[i,document.querySelector(i)]).filter(x=>x[1]&&x[1].getClientRects().length).map(x=>[x[0],x[1].getBoundingClientRect()]);const r=[];
for(let a=0;a<R.length;a++)for(let b=a+1;b<R.length;b++){const A=R[a][1],B=R[b][1];if(A.left<B.right-1&&B.left<A.right-1&&A.top<B.bottom-1&&B.top<A.bottom-1)r.push(R[a][0]+'/'+R[b][0])}
const c=document.querySelector('#chipzustand b');if(c.scrollWidth>c.clientWidth+1)r.push('Zustand abgeschnitten');return r}"""
try:
    for _ in range(60):
        try: st(); break
        except Exception: time.sleep(.2)
    with sync_playwright() as pw:
        br=pw.chromium.launch(channel="chrome")
        for w,ho in [(360,640),(390,797),(667,331),(844,331),(768,1024),(820,1180),(1024,768),(1366,1000),(1440,900),(1920,1080)]:
            hd=min(w,ho)<700; c=br.new_context(viewport={"width":w,"height":ho},has_touch=hd,is_mobile=hd,device_scale_factor=2 if w in(390,844,1366) else 1); pg=c.new_page(); k=[]; pg.on("pageerror",lambda e:k.append(str(e)))
            pg.route("**/*",lambda r: r.fulfill(body="<title>Webseite</title>",content_type="text/html") if ZIEL in r.request.url else r.continue_())
            pg.goto(B); pg.locator("#startcheck").wait_for(state="visible",timeout=8000); pg.wait_for_timeout(400); pg.locator("label[for='checkregler']").click(); pg.locator("#checkfertig").click(); pg.wait_for_timeout(500); pg.evaluate("document.getElementById('hinweis').hidden=true")
            for z in ("bereit","Automation","Signalverlust"):
                pg.evaluate("z=>{document.getElementById('zustandtext').textContent=z}",z); u=pg.evaluate(UEB)
                if u: break
            r=pg.locator("#ueberinternet").bounding_box(); pruef(f"{w}x{ho} sichtbar, nichts überdeckt",bool(r) and not u and not k and r["height"]>=44,(u,z,k,r and pg.locator("#ueberinternet").inner_text()))
            pg.wait_for_timeout(600)
            if w in(390,1366):
                def frage(z,s):
                    pg.evaluate("s=>{status=Object.assign({},status,s);document.getElementById('ueberinternet').click()}",s); pg.wait_for_timeout(200)
                    t=pg.locator("#besttext").inner_text() if pg.locator("#bestaetigung").is_visible() else ""; return t
                t=frage("frei",{"freigegeben":True,"zustand":"freigegeben"}); pruef("  freigegeben: fragt nach",'noch freigegeben' in t,t); 
                pg.locator("#bestnein").click(); pruef("  Abbrechen bleibt hier",pg.url.startswith(B))
                t=frage("selbst",{"freigegeben":True,"zustand":"Erkundung","weiter_ohne_app":True}); pruef("  fährt selbst: warnt vor Weiterfahren","Hauptschalter" in t,t)
                pg.locator("#bestja").click(); pg.wait_for_url("**"+ZIEL+"/**",timeout=4000); pruef("  Trotzdem wechseln",ZIEL in pg.url,pg.url)
                pg.goto(B); pg.locator("#startcheck").wait_for(state="visible",timeout=8000); pg.wait_for_timeout(400); pg.locator("label[for='checkregler']").click(); pg.locator("#checkfertig").click(); pg.wait_for_timeout(500)
                pg.locator("#ueberinternet").click(); pg.wait_for_url("**"+ZIEL+"/**",timeout=4000); pruef("  gesperrt: wechselt ohne Rückfrage",ZIEL in pg.url)
            c.close()
        # Fernmodus: gleiche app.js, aber FERN_LAEUFT gesetzt
        c=br.new_context(viewport={"width":1366,"height":1000}); pg=c.new_page(); pg.add_init_script("window.FERN_LAEUFT=true"); pg.goto(B); pg.wait_for_timeout(1500); pruef("Fernmodus: Knopf nicht da",pg.locator("#ueberinternet").count()==0); br.close()
finally: pr.kill()
print("FEHLER:",f or "keine"); sys.exit(bool(f))
