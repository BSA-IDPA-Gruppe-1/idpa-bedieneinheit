"""Glasscheiben in der App: Knopf «Glas» während der Fahrt, Abstand wählen, Rückgängig, in der Karte einzeichnen und löschen.
Ganzes Programm mit App in Echtzeit in einem simulierten Gang mit Glastür. Aufruf: python3 tests/test_glas_app.py"""
import json,math,shutil,subprocess,sys,tempfile,time,urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright
PROJ=Path(__file__).resolve().parents[1]; PORT=8113; B=f"http://127.0.0.1:{PORT}"; fehler=[]
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" and not ok else ""),flush=True); fehler.append(n) if not ok else None
def get(p): return json.load(urllib.request.urlopen(B+p,timeout=5))
def st(): return get("/api/status")
def lage(): return get("/sim/lage")
def bis(tun,sek=20):
    ende=time.time()+sek
    while time.time()<ende:
        try:
            if tun(): return True
        except OSError: pass
        time.sleep(.1)
    return False
def seite(br,w=390,h=844,check=True):
    ctx=br.new_context(viewport={"width":w,"height":h},has_touch=w<1400); pg=ctx.new_page(); pg.k=[]; pg.on("pageerror",lambda e:pg.k.append(str(e))); pg.goto(B)
    if check: pg.locator("#startcheck").wait_for(state="visible"); pg.locator("label[for='checkregler']").click(); pg.locator("#checkfertig").click()
    pg.wait_for_function("document.getElementById('verbindung').textContent==='verbunden'"); return ctx,pg
def frei(pg):
    pg.evaluate("tabWechseln('fahren')"); g=pg.locator(".schieber:visible .griff").first.bounding_box(); s=pg.locator(".schieber:visible").first.bounding_box(); y=g["y"]+g["height"]/2
    pg.mouse.move(g["x"]+g["width"]/2,y); pg.mouse.down(); pg.mouse.move(s["x"]+s["width"]-6,y,steps=6); pg.mouse.up(); pruef("  freigegeben",bis(lambda:st()["freigegeben"] and pg.evaluate("status.freigegeben&&!status.anderes_geraet"),3))
def tippen(pg,x,y):
    """Punkt der sichtbaren Karte (mm) antippen."""
    p=pg.evaluate("([x,y])=>{const c=$('grossradar'),r=c.getBoundingClientRect();return [r.left+(wandler.ox+x*wandler.s)*r.width/c.width,r.top+(wandler.oy-y*wandler.s)*r.height/c.height]}",[x,y]); pg.mouse.click(*p); pg.wait_for_timeout(450)
def blau(pg): return pg.evaluate("()=>{const c=$('grossradar'),d=c.getContext('2d').getImageData(0,0,c.width,c.height).data;let n=0;for(let i=0;i<d.length;i+=4)if(Math.abs(d[i]-0x5b)+Math.abs(d[i+1]-0xc0)+Math.abs(d[i+2]-0xf2)<30)n++;return n}")
heim=tempfile.mkdtemp(); (Path(heim)/"erkundung").mkdir()
p=subprocess.Popen([sys.executable,"-u",str(PROJ/"simulation"/"echtzeit.py"),str(PROJ/"fahrzeug.py"),"glastuer","--port",str(PORT),"--heim",heim,"--start=-900,3900,-13","--glas-zeigen"],stdout=subprocess.DEVNULL,stderr=subprocess.STDOUT)
try:
    assert bis(lambda:st()["lidar"],25); time.sleep(1.5)
    with sync_playwright() as pw:
        br=pw.chromium.launch(channel="chrome"); ctx,pg=seite(br); frei(pg); print("Während der Fahrt")
        pruef("Steht es, gibt es keinen Knopf in der Leiste",not pg.locator("#laufglas").is_visible() and not pg.locator("#glasleiste").is_visible())
        pg.evaluate("tabWechseln('automation')"); pg.evaluate("auRaum()"); pg.wait_for_timeout(400); pruef("Blatt «Raum erfassen» bietet das Markieren an",pg.locator("#austartmehr button").inner_text()=="Glasscheibe markieren"); pg.locator("#austartlos").click(); pruef("Es fährt los",bis(lambda:lage()["weg_m"]>.75,25),lage())
        pruef("Knopf «Glas vorne» neben «Stoppen»",pg.locator("#aulaufglas").is_visible() and pg.locator("#aulaufstopp").is_visible()); pg.evaluate("tabWechseln('fahren')"); pg.wait_for_timeout(300); pruef("Leiste im Bereich Fahren: Glas und Stoppen",pg.locator("#laufglas").is_visible() and pg.locator("#laufstopp").is_visible()); pg.screenshot(path="/tmp/glas_1.png")
        l=pg.locator("#laufleiste").bounding_box(); pruef("  passt auf das Handy",l["x"]>=0 and l["x"]+l["width"]<=390 and l["height"]<70,l); bis(lambda:st()["erkundung"]["text"]=="fährt und misst",10)
        pg.locator("#laufglas").click(); pruef("Blatt geht auf",pg.locator("#glasblatt").is_visible()); pruef("Das Fahrzeug hält an und wartet",bis(lambda:st()["glas"]["wartet"],2)); time.sleep(1.5); w=lage()["weg_m"]; time.sleep(2); pruef("  es steht wirklich",lage()["weg_m"]-w<.01); pruef("  das Blatt sagt es",pg.locator("#glaswartet").is_visible()); pg.screenshot(path="/tmp/glas_2.png")
        pg.locator("#glaszu").click(); pruef("Geschlossen ohne Antwort: Es fährt weiter",bis(lambda:not st()["glas"]["wartet"],3) and bis(lambda:lage()["weg_m"]>w+.15,8) and not st()["glas"]["scheiben"])
        pg.locator("#laufglas").click(); bis(lambda:st()["glas"]["wartet"],3); time.sleep(1); pg.locator("#glaswahl button",has_text="1 m").click(); pruef("Abstand gewählt: Scheibe gemerkt, Blatt zu",bis(lambda:len(st()["glas"]["scheiben"])==1,3) and bis(lambda:not pg.locator("#glasblatt").is_visible(),2),st()["glas"])
        pg.locator("#glasleiste").wait_for(state="visible",timeout=2000); t=pg.locator("#glastext").inner_text(); pruef("Leiste nennt sie, mit «Rückgängig»",t.startswith("Glasscheibe gemerkt, ") and " m breit" in t and pg.locator("#glasnein").inner_text()=="Rückgängig" and not pg.locator("#glasja").is_visible(),t); pg.screenshot(path="/tmp/glas_3.png")
        pruef("Es fährt von selbst weiter",bis(lambda:not st()["glas"]["wartet"],3)); pg.locator("#glasnein").click(); pruef("Rückgängig: wieder weg",bis(lambda:not st()["glas"]["scheiben"],3)); pruef("  die Leiste auch",bis(lambda:not pg.locator("#glasleiste").is_visible(),3))
        pg.locator("#laufstopp").click(); pruef("Stoppen",bis(lambda:not st()["erkundung"],3)); time.sleep(1.5)
        print("In der Karte"); pg.evaluate("tabWechseln('lidar')"); pg.locator('#kartenmodus [data-k="gesamt"]').click(); pg.wait_for_function("gesamtDaten&&gesamtDaten.punkte.length>50"); pg.evaluate("$('glasknopf').click()"); pg.wait_for_timeout(300); pruef("Einzeichnen: Hilfe erscheint","Ende der Scheibe" in pg.locator("#glashilfe").inner_text() and "Ende" in pg.locator("#hinweis").inner_text()); pg.evaluate("window.scrollTo(0,0);document.querySelector('#v-lidar .side').scrollTop=0;$('v-lidar').scrollTop=0")
        d=get("/api/gesamtkarte")["punkte"]; a=min(d,key=lambda q:abs(q[1]-1500)+(q[0]>0)*9e9); b=min(d,key=lambda q:abs(q[1]-1500)+(q[0]<0)*9e9); tippen(pg,*a[:2]); pruef("  nach dem ersten Punkt","andere Ende" in pg.locator("#glashilfe").inner_text()); tippen(pg,*b[:2]); s=st()["glas"]["scheiben"]
        pruef("Zwei Punkte angetippt: Die Scheibe liegt dort",len(s)==1 and math.dist(s[0][1:3],a[:2])<80 and math.dist(s[0][3:5],b[:2])<80,(a,b,s)); pg.wait_for_timeout(500); pruef("  hellblau in der Karte",blau(pg)>300,blau(pg)); pg.screenshot(path="/tmp/glas_4.png")
        pg.locator('#kartenmodus [data-k="live"]').click(); pg.wait_for_timeout(500); pruef("  auch in der Live-Ansicht",blau(pg)>300,blau(pg)); g=st()["glas"]; (px,py,gr)=g["lage"]; w=math.radians(gr); q=[((x-px)*math.cos(w)-(y-py)*math.sin(w),(x-px)*math.sin(w)+(y-py)*math.cos(w)) for x,y in (g["scheiben"][0][1:3],g["scheiben"][0][3:5])]; m=((q[0][0]+q[1][0])/2,(q[0][1]+q[1][1])/2)
        tippen(pg,*m); pruef("Linie antippen: Frage zum Löschen",pg.locator("#bestaetigung").is_visible() and "Glasscheibe löschen" in pg.locator("#besttitel").inner_text()); pg.screenshot(path="/tmp/glas_5.png"); pg.locator("#bestja").click(); pruef("  gelöscht",bis(lambda:not st()["glas"]["scheiben"],3)); pg.wait_for_timeout(400); pruef("  und nicht mehr gezeichnet",blau(pg)<20,blau(pg))
        pg.evaluate("$('glasknopf').click()"); pg.wait_for_timeout(200); pg.evaluate("$('messen').click()"); pruef("Messen und Einzeichnen schliessen sich aus",pg.evaluate("mess.an&&!glasAn")); pg.evaluate("$('messen').click()")
        pg.evaluate("$('glasknopf').click()"); pg.evaluate("$('glasvorne').click()"); pg.wait_for_timeout(300); pruef("Im Stand «Steht davor»: gleiches Blatt, nichts wartet",pg.locator("#glasblatt").is_visible() and not pg.locator("#glaswartet").is_visible()); pg.locator("#glaswahl button").first.click(); pruef("  Direkt davor",bis(lambda:len(st()["glas"]["scheiben"])==1,3)); pg.wait_for_function("status.glas.scheiben.length===1&&!$('glasalle').disabled&&!$('glasalle').hidden"); pg.evaluate("void $('glasalle').click()"); pg.locator("#bestja").click(); pruef("Alle löschen",bis(lambda:not st()["glas"]["scheiben"],3))
        print("Nachfrage, zweites Gerät, ältere Programmstände"); t=pg.evaluate("()=>{status.glas=Object.assign({},status.glas,{frage:true});glasAnzeigen(status);return [$('glastext').textContent,$('glasleiste').hidden,$('glasja').hidden,$('glasnein').textContent]}"); pg.screenshot(path="/tmp/glas_6.png"); pruef("Nachfrage: Steht hier eine Glasscheibe? Nein, Ja",t==["Steht hier eine Glasscheibe?",False,False,"Nein"],t)
        c2,p2=seite(br,1440,900,check=False); p2.evaluate("tabWechseln('lidar')"); p2.wait_for_timeout(500); pruef("Zweites Gerät schaut nur zu",p2.evaluate("status.anderes_geraet&&$('glasvorne').disabled&&$('glasalle').disabled")); p2.screenshot(path="/tmp/glas_7.png"); pruef("  ohne Skriptfehler",not p2.k,p2.k); c2.close()
        pg.evaluate("glasAnzeigen(Object.assign({},status,{glas:undefined}))"); pruef("Ohne Glas im Status ist alles versteckt",not pg.evaluate("['glaszeile','glasfeld','laufglas','aulaufglas','glasleiste'].some(i=>!$(i).hidden)"))
        for w,h in ((320,568),(844,390),(820,1180),(1440,900)):
            pg.set_viewport_size({"width":w,"height":h}); pg.evaluate("tabWechseln('fahren');$('glasblatt').hidden=false"); pg.wait_for_timeout(350); k=[pg.locator("#glaswahl button").nth(i).bounding_box() for i in range(4)]; pruef(f"Blatt auf {w} x {h}: alle Knöpfe im Bild",all(q["x"]>=0 and q["x"]+q["width"]<=w and q["y"]>=0 and q["y"]+q["height"]<=h+(60 if h<600 else 0) and q["height"]>=44 for q in k),k); pg.screenshot(path=f"/tmp/glas_{w}.png"); pg.evaluate("$('glasblatt').hidden=true")
        pruef("Keine Skriptfehler",not pg.k,pg.k); br.close()
finally: p.kill(); p.wait(); shutil.rmtree(heim,ignore_errors=True)
print(f"\n{'Alles in Ordnung' if not fehler else str(len(fehler))+' Fehler: '+'; '.join(fehler)}"); sys.exit(bool(fehler))
