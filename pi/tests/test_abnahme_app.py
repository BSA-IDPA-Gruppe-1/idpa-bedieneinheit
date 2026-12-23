"""Abnahme in der App: Karte, Übersicht, Test führen, Testleiste, Verbindung trennen (F02), Fotos, Protokoll. Nur --sim.
Aufruf: python3 tests/test_abnahme_app.py [handy|handy_quer|tablet|laptop]   ohne Angabe laufen alle gleichzeitig."""
import json,os,subprocess,sys,tempfile,threading,time,urllib.request
from pathlib import Path
GERAETE={"handy":(390,844,True),"handy_quer":(844,390,True),"tablet":(1180,820,True),"laptop":(1366,768,False)}
if len(sys.argv)<2:
    ps=[subprocess.Popen([sys.executable,__file__,t],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True) for t in GERAETE]
    aus=[p.communicate()[0] for p in ps]; print("".join(aus)); sys.exit(any(p.returncode for p in ps))
from playwright.sync_api import sync_playwright
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parent))
from bedienung import aufklappen
NAME=sys.argv[1]; w,h,touch=GERAETE[NAME]
PROJ=Path(__file__).resolve().parents[1]; AUS=Path(__file__).resolve().parent/"ausgabe"; AUS.mkdir(exist_ok=True)
PORT=8110+list(GERAETE).index(NAME); B=f"http://127.0.0.1:{PORT}"; fehler=[]
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+f"{NAME}: {n}"+(f"  [{info}]" if info!="" else ""),flush=True); fehler.append(n) if not ok else None
heim=tempfile.mkdtemp(); env=dict(os.environ,USERPROFILE=heim,HOME=heim,PYTHONUTF8="1")
proc=subprocess.Popen([sys.executable,str(PROJ/"fahrzeug.py"),"--sim","--ohne-pin","--port",str(PORT)],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
def hol(p): return urllib.request.urlopen(B+p,timeout=5).read()
for _ in range(100):
    try: hol("/api/pin"); break
    except OSError: time.sleep(0.1)
def ansicht(t=""): return json.loads(hol("/api/abnahme"+("?test="+t if t else "")))
def tippen(pg,sel): pg.locator(sel).first.click()
def messen(pg,wo):
    """Nichts ragt hinaus, Berührflächen gross genug, Not-Stopp frei."""
    r=pg.evaluate("""()=>{const d=document.querySelector('#abn .dialog'),b=d.getBoundingClientRect(),n=document.getElementById('notstopp').getBoundingClientRect(),
      o=document.elementFromPoint(n.x+n.width/2,n.y+n.height/2); const k=[...d.querySelectorAll('button,a.pille,input:not([hidden])')].filter(e=>e.offsetParent);
      return {breit:d.scrollWidth-d.clientWidth,links:b.left>=0&&b.right<=innerWidth,klein:k.filter(e=>e.getBoundingClientRect().height<43.5).map(e=>e.textContent||e.id),not:!!o&&o.id==='notstopp',
      raus:k.filter(e=>e.getBoundingClientRect().right>b.right+1).map(e=>e.textContent||e.id)}}""")
    pruef(f"{wo}: passt, Not-Stopp frei",r["breit"]<=0 and r["links"] and not r["klein"] and not r["raus"] and r["not"],r)
def bild(pg,n): pg.screenshot(path=str(AUS/f"abn_{NAME}_{n}.png"))
try:
    with sync_playwright() as pw:
        br=pw.chromium.launch(channel="chrome"); ctx=br.new_context(viewport={"width":w,"height":h},screen={"width":w,"height":h},has_touch=touch,is_mobile=NAME!="laptop",accept_downloads=True); pg=ctx.new_page()
        meldungen=[]; pg.on("pageerror",lambda e:meldungen.append(str(e))); pg.on("console",lambda m:meldungen.append(m.text) if m.type=="error" else None)
        pg.goto(B); pg.locator("#startcheck").wait_for(state="visible",timeout=8000); pg.locator("label[for='checkregler']").click(); tippen(pg,"#checkfertig"); pg.wait_for_timeout(300)
        if not pg.evaluate("!!window.abnahme"):       # solange app.js die Datei noch nicht selbst lädt
            pg.add_style_tag(path=str(PROJ/"static"/"abnahme.css")); pg.add_script_tag(path=str(PROJ/"static"/"abnahme.js"))
        pruef("Gerät erkannt",pg.evaluate("abnahme.geraeteart()")=={"laptop":"computer","handy_quer":"handy"}.get(NAME,NAME),pg.evaluate("abnahme.geraeteart()"))
        pg.evaluate("tabWechseln('einstellungen')"); pg.locator("#abnkarte .kopf").wait_for(timeout=4000); aufklappen(pg); pg.locator("#abnkarte .abnbalken").wait_for(timeout=4000); pruef("Karte im Bereich System","0 von 13 Primärzielen" in pg.locator("#abnkarte").inner_text()); bild(pg,"1_karte")
        tippen(pg,"#abnkarte .pille.weiss"); pg.locator("#abn .abntest").first.wait_for(); pruef("Übersicht mit 19 Tests",pg.locator("#abn .abntest").count()==19); messen(pg,"Übersicht"); bild(pg,"2_uebersicht")
        pg.fill("#abnpruefer","T1"); pg.fill("#abnort","Testraum"); pg.keyboard.press("Enter"); pg.wait_for_timeout(500); pruef("Kopf gespeichert",ansicht()["kopf"]=={"pruefer":"T1","ort":"Testraum"},ansicht()["kopf"])
        # NF02: Felder, Haken, Foto, Abschluss
        tippen(pg,"[data-test=NF02]"); pg.locator("text=Test starten").click(); pg.locator("#abnf-laenge").wait_for()
        for f,x in (("laenge","27,5"),("breite","20.9"),("hoehe","19")): pg.fill("#abnf-"+f,x)
        pg.locator("#abnf-hoehe").press("Enter"); pg.wait_for_timeout(600); v=ansicht("NF02"); pruef("Eingaben mit Komma und Punkt",[f["wert"] for f in v["felder"]][:3]==[27.5,20.9,19.0],v["messwert"])
        foto=Path(heim)/"handy.jpg"; ex=Image.Exif(); ex[0x0112]=6; Image.effect_noise((3000,2000),60).convert("RGB").save(foto,"JPEG",quality=90,exif=ex); pg.locator("#abn input[type=file]").set_input_files(str(foto)); pg.locator(".abnfotos img").first.wait_for(timeout=15000)
        n=ansicht("NF02")["fotos"][0]; q=Path(heim)/"erkundung"/"abnahme"; q=next(q.rglob(n)); im=Image.open(q); pruef("Foto verkleinert und richtig gedreht",im.size==(1067,1600),f"{im.size}, {q.stat().st_size//1024} kB")
        messen(pg,"Test"); bild(pg,"3_test"); pg.evaluate("document.querySelector('#abn .dialog').scrollTop=1e5"); pg.wait_for_timeout(300); bild(pg,"4_test_unten")
        pg.locator("#abn >> text='Erfüllt'").last.click(); pg.locator("#bestaetigung").wait_for(state="visible"); pg.wait_for_timeout(500); pruef("Offene Punkte: Rückfrage liegt obenauf",pg.evaluate("(()=>{const b=document.getElementById('bestja').getBoundingClientRect();return document.elementFromPoint(b.x+b.width/2,b.y+b.height/2).id})()")=="bestja"); tippen(pg,"#bestnein")
        pg.locator("#abn >> text='Nicht erfüllt'").last.click(); pg.wait_for_timeout(500); pruef("Nicht erfüllt braucht eine Begründung",ansicht("NF02")["ergebnis"] is None and "begründen" in pg.locator("#hinweis").inner_text(),pg.locator("#hinweis").inner_text())
        pg.fill("#abnbemerkung","Höhe mit Kamera 21 cm"); pg.locator("#abn >> text='Nicht erfüllt'").last.click(); pg.locator("[data-test=NF02] .etikett.fehler").wait_for(timeout=4000); e=ansicht("NF02")["ergebnis"]; pruef("Ergebnis im Protokoll",e["erfuellt"] is False and e["bemerkung"]=="Höhe mit Kamera 21 cm" and e["messwert"].startswith("27,5"),e["messwert"])
        # F01: Testleiste beim Fahren
        tippen(pg,"[data-test=F01]"); pg.locator("text=Test starten").click(); pg.locator("text=Zum Fahren").click(); pg.locator("#abnleiste").wait_for(state="visible"); pg.wait_for_timeout(400); pruef("Testleiste zeigt den nächsten Schritt","F01 Fernsteuerung" in pg.locator("#abnleiste").inner_text() and "Als Nächstes" in pg.locator("#abnleiste").inner_text(),pg.locator("#abnleiste").inner_text().replace("\n"," | "))
        r=pg.evaluate("""()=>{const l=document.getElementById('abnleiste').getBoundingClientRect(),n=document.getElementById('notstopp').getBoundingClientRect(),j=['#joy','#ffreigabe','#fbanner'].map(s=>document.querySelector(s)).filter(e=>e&&e.offsetParent).map(e=>e.getBoundingClientRect());return {frei:l.top>=n.bottom-1||l.right<=n.left||l.left>=n.right,steuerung:j.every(q=>l.bottom<=q.top||l.top>=q.bottom||l.right<=q.left||l.left>=q.right),rand:l.left>=0&&l.right<=innerWidth}}"""); pruef("Leiste verdeckt nichts",all(r.values()),r); bild(pg,"5_leiste")
        pg.evaluate("senden('/api/freigabe',{ohne_schutz:true})"); pg.wait_for_timeout(300)
        art=pg.evaluate("abnahme.geraeteart()"); pg.evaluate("(async()=>{for(let i=0;i<14;i++){await senden('/api/fahren',{x:0,y:0.6,seq:++seq,neu:true});await pause(90)} await senden('/api/fahren',{richtung:'stopp',seq:++seq})})()"); pg.wait_for_timeout(700)
        s=[x for x in ansicht("F01")["schritte"] if x["id"]==f"{art}_vor"]; pruef("Fahrbefehl zählt für dieses Gerät",art=="computer" or (s and s[0]["stand"]!="offen"),s)
        # F02: Verbindung trennen
        pg.evaluate("abnahme.oeffnen('F02')"); pg.locator("#abn button:text-is('Test starten')").click(); pg.locator("#abn button:text-is('Verbindung trennen')").wait_for(); pg.wait_for_timeout(300); pg.locator("#abn button:text-is('Verbindung trennen')").click(); pg.wait_for_timeout(1700)
        st=json.loads(hol("/api/status")); pruef("Getrennt: Fahrzeug merkt den Signalverlust",st["signalverlust"],st["meldung"]); pruef("Leiste bleibt bedienbar",pg.locator("#abnleiste button:text-is('Verbinden')").is_visible()); bild(pg,"6_getrennt")
        pg.locator("#abnleiste button:text-is('Verbinden')").click(); pg.wait_for_timeout(900); st=json.loads(hol("/api/status")); pruef("Wieder verbunden",not st["signalverlust"] and pg.locator("#verlust").is_hidden(),st["meldung"])
        pg.evaluate("abnahme.trennen()"); pg.wait_for_timeout(900); pg.locator("#notstopp").dispatch_event("pointerdown"); pg.wait_for_timeout(500); st=json.loads(hol("/api/status")); pruef("Not-Stopp wirkt auch getrennt",not st["freigegeben"] and "Not-Stopp" in st["meldung"],st["meldung"])
        # Protokoll, Ausschalten
        pg.evaluate("abnahme.oeffnen(null)"); pg.locator("#abn >> text='Excel (CSV)'").wait_for()
        with pg.expect_download() as d: pg.locator("#abn >> text='Excel (CSV)'").click()
        pruef("Protokoll laden","NF02" in Path(d.value.path()).read_text(encoding="utf-8-sig"),d.value.suggested_filename); tippen(pg,"#abnzu")
        pg.evaluate("tabWechseln('einstellungen')"); pg.locator("#abnkarte >> text=Fahrzeug ausschalten").click(); tippen(pg,"#bestja"); pg.wait_for_timeout(500); pruef("Ausschalten (Simulation)","fährt herunter" in json.loads(hol("/api/status"))["meldung"])
        pruef("Keine Fehler in der Konsole",not [m for m in meldungen if "Verbindung für den Test" not in m and "ERR_ABORTED" not in m and "status of 400" not in m],meldungen[:3]); br.close()
finally: proc.terminate(); proc.wait()
print(NAME,"FEHLER:",fehler or "keine",flush=True); sys.exit(1 if fehler else 0)
