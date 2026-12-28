"""Bereich «Automation» in der App: Aufgabe antippen, einstellen, freigeben, losfahren, Bericht öffnen. Handy, iPad und Laptop. Nur --sim.
Aufruf: python3 tests/test_automation_app.py"""
import json,os,shutil,subprocess,sys,tempfile,time,urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright
PROJ=Path(__file__).resolve().parents[1]; PORT=8106; B=f"http://127.0.0.1:{PORT}"; fehler=[]
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" and not ok else ""),flush=True); fehler.append(n) if not ok else None
def st(): return json.load(urllib.request.urlopen(B+"/api/status",timeout=3))
def schieben(pg,sel):
    b=pg.locator(sel+" .griff").bounding_box(); s=pg.locator(sel).bounding_box(); y=b["y"]+b["height"]/2
    pg.mouse.move(b["x"]+b["width"]/2,y); pg.mouse.down(); pg.mouse.move(s["x"]+s["width"]-10,y,steps=6); pg.mouse.up()
BLATT="#austartblatt"; IMBILD="(s=>{const e=document.querySelector(s).getBoundingClientRect(),t=document.elementFromPoint(e.left+e.width/2,e.top+e.height/2);return e.width>0&&e.bottom<=innerHeight+1&&!!t&&!!t.closest(s)})"
heim=tempfile.mkdtemp(); env=dict(os.environ,USERPROFILE=heim,HOME=heim,PYTHONUTF8="1")
proc=subprocess.Popen([sys.executable,"-u",str(PROJ/"fahrzeug.py"),"--sim","--ohne-pin","--port",str(PORT)],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
try:
    for _ in range(80):
        try: st(); break
        except OSError: time.sleep(.2)
    with sync_playwright() as pw:
        br=pw.chromium.launch(channel="chrome")
        for n,w,h in (("Handy",390,844),("Handy quer",844,390),("iPad",1180,820),("iPad hoch",820,1180),("Laptop",1440,900)):
            ctx=br.new_context(viewport={"width":w,"height":h},has_touch=w<1440); pg=ctx.new_page(); k=[]; pg.on("pageerror",lambda e:k.append(str(e))); pg.on("console",lambda m:k.append(m.text) if m.type=="error" else None)
            pg.goto(B); pg.locator("#startcheck").wait_for(state="visible"); pg.locator("label[for='checkregler']").click(); pg.locator("#checkfertig").click(); pg.wait_for_function("document.getElementById('verbindung').textContent==='verbunden'")
            pg.evaluate("tabWechseln('automation')"); pg.wait_for_timeout(500)
            pruef(f"{n}: neun Aufgaben zur Auswahl",pg.locator("#auwahl .aukachel").count()==9); pruef(f"{n}: Texte nicht abgeschnitten",pg.evaluate("[...document.querySelectorAll('#auwahl b')].every(e=>e.scrollWidth<=e.clientWidth+1)")); pruef(f"{n}: kein Querscrollen",pg.evaluate("document.querySelector('#v-automation').scrollWidth<=document.querySelector('#v-automation').clientWidth+1"))
            # Jede Aufgabe öffnet ihr Blatt, die Freigabe ist ohne Blättern erreichbar
            for name in ("Raum erfassen","Hohlraum prüfen","Gang abfahren","Rundumfoto","Patrouille","Wache","Zurück zum Startpunkt"):
                pg.locator("#auwahl .aukachel",has_text=name).first.click(); pg.wait_for_timeout(420)
                ok=pg.locator(BLATT).is_visible() and pg.locator("#austartfolge li").count()>0; pruef(f"{n}: «{name}» zeigt den Ablauf",ok); pruef(f"{n}: «{name}»: Freigabe sofort erreichbar",pg.evaluate(IMBILD+"('#austartblatt .griff')")); pruef(f"{n}: «{name}»: Not-Stopp frei",pg.evaluate(IMBILD+"('#notstopp')")); pruef(f"{n}: «{name}»: ohne Freigabe kein «Losfahren»",not pg.locator("#austartlos").is_visible()); pg.locator("#austartzu").click(); pg.wait_for_timeout(250)
            pruef(f"{n}: Blatt geschlossen",not pg.locator(BLATT).is_visible())
            # Einstellen ändert den gezeigten Ablauf
            pg.locator("#auwahl .aukachel",has_text="Gang abfahren").click(); pg.wait_for_timeout(420); pg.locator("#austartwerte").get_by_role("button",name="links").click(); pg.get_by_label("Strecke grösser").click(); t=pg.locator("#austartfolge li").first.inner_text(); pruef(f"{n}: Einstellungen im Ablauf",t.startswith("3,5 m der Wand links"),t)
            pg.locator("#austartmehr button",has_text="Anpassen").click(); pg.wait_for_timeout(300); pruef(f"{n}: «Anpassen» öffnet die Schritte",pg.locator("#auschritte li").count()==4 and not pg.locator("#auhaupt").is_visible())
            # Eigener Ablauf: Schritte antippen, speichern, starten
            pg.locator("#auzu").click(); pg.locator("#auneu").click(); pg.locator("#auspeichern").click(); pg.wait_for_timeout(200); pruef(f"{n}: ohne Namen nicht gespeichert",pg.locator("#aueditor").is_visible())
            pg.locator("#auname").fill("Test "+n); p=pg.locator("#aupalette")
            for x in ("Zurück zum Startpunkt","Drehen","Foto"): p.get_by_role("button",name=x,exact=True).click()
            pruef(f"{n}: Rückkehr bleibt am Schluss",[b.split(". ")[1] for b in pg.locator("#auschritte b").all_inner_texts()]==["Drehen","Foto","Zurück zum Startpunkt"],pg.locator("#auschritte b").all_inner_texts())
            pg.locator("#auschritte li").first.get_by_role("button",name="links").click(); pg.get_by_label("Winkel kleiner").click(); pg.get_by_label("Schritt 3 entfernen").click(); pg.get_by_label("Schritt 2 nach oben").click(); pg.locator("#auspeichernstart").click(); pg.locator(BLATT).wait_for(state="visible"); pg.wait_for_timeout(420)
            pruef(f"{n}: gespeicherter Ablauf öffnet das Startblatt",pg.locator("#austartfolge li").all_inner_texts()==["Foto machen","75° nach links drehen"],pg.locator("#austartfolge li").all_inner_texts())
            a=[x for x in json.load(urllib.request.urlopen(B+"/api/automation"))["automationen"] if x["name"]=="Test "+n]; pruef(f"{n}: auf dem Fahrzeug gespeichert",len(a)==1 and a[0]["schritte"]==[{"art":"foto"},{"art":"drehen","grad":-75}],a)
            schieben(pg,BLATT+" .schieber"); pg.locator("#austartlos").wait_for(state="visible",timeout=3000); pruef(f"{n}: Freigabe im Blatt",st()["freigegeben"]); pruef(f"{n}: «Losfahren» ganz sichtbar",pg.evaluate(IMBILD+"('#austartlos')")); pg.locator("#austartzu").click(); pg.wait_for_timeout(250)
            # Losfahren, Schritte verfolgen, Bericht
            pg.evaluate("auAblaufBlatt({id:null,name:'Kurz',tempo:25,wiederholen:1,hindernis:'warten',schritte:[{art:'foto'},{art:'warten',s:4}]},{})"); pg.wait_for_timeout(420); pg.locator("#austartlos").click(); pg.locator("#aulauf").wait_for(state="visible",timeout=3000); pg.wait_for_timeout(900)
            pruef(f"{n}: Schritte der Fahrt sichtbar",pg.locator("#aulaufliste li").count()==2 and pg.locator("#aulaufliste .jetzt").count()==1); pruef(f"{n}: Stoppen ohne Blättern erreichbar",pg.evaluate("document.querySelector('#v-automation').scrollTop=0,"+IMBILD+"('#aulaufstopp')")); pruef(f"{n}: Auswahl während der Fahrt weg",not pg.locator("#auwahl").is_visible())
            pg.locator("#auergcsv").wait_for(state="visible",timeout=20000); u=pg.locator("#auergpdf").get_attribute("href"); r=urllib.request.urlopen(B+u); d=r.read(); pruef(f"{n}: Bericht erscheint von selbst",r.headers["Content-Type"]=="application/pdf" and d[:5]==b"%PDF-",u); pg.wait_for_timeout(400); pruef(f"{n}: Bericht in der Liste",pg.locator("#auberichte .aubericht").first.inner_text().startswith("Kurz"))
            c=urllib.request.urlopen(B+pg.locator("#auergcsv").get_attribute("href")).read().decode("utf-8-sig"); pruef(f"{n}: Messwerte als CSV",c.startswith("Zeit_s;X_mm")); pg.locator("#auergzu").click(); pg.wait_for_timeout(400); pruef(f"{n}: Ergebnis lässt sich schliessen",not pg.locator("#auergebnis").is_visible())
            pg.evaluate("auAblaufBlatt({id:null,name:'Stopp',tempo:25,wiederholen:1,hindernis:'warten',schritte:[{art:'warten',s:60}]},{})"); pg.wait_for_timeout(420); pg.locator("#austartlos").click(); pg.locator("#aulauf").wait_for(state="visible",timeout=3000); pg.locator("#aulaufstopp").click(); pg.wait_for_timeout(500); pruef(f"{n}: Stoppen hält an",st()["automation"] is None)
            pg.locator("#auwahl .aukachel",has_text="Strecke nachfahren").click(); pg.wait_for_timeout(420); pruef(f"{n}: Strecken-Blatt",pg.locator("#auaufnahme").is_enabled()); pg.locator("#austreckenzu").click(); pg.wait_for_timeout(250)
            pg.locator("#auwahl .aukachel",has_text="Zu einem Punkt").click(); pg.wait_for_timeout(300); pruef(f"{n}: «Zu einem Punkt» öffnet die Karte",pg.locator("#hinhilfe").is_visible())
            pg.locator("#notstopp").click(); pg.wait_for_timeout(250); pruef(f"{n}: keine Skriptfehler",not k,k[:3]); ctx.close()
        br.close()
finally:
    proc.terminate(); proc.wait(8); shutil.rmtree(heim,ignore_errors=True)
print("\nFEHLER:",fehler if fehler else "keine"); os._exit(1 if fehler else 0)
