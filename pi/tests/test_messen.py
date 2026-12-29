"""Karte einer gespeicherten PDF: zwei Punkte antippen, Abstand ablesen. Räume mit bekannten Massen, Grundriss, mehrere Karten,
Ziehen, Zoomen, Fehlerfälle. Handy, iPad und Laptop. Nur --sim.
Aufruf: python3 tests/test_messen.py"""
import json,math,os,random,shutil,subprocess,sys,tempfile,time,urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright
PROJ=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(PROJ)); sys.dont_write_bytecode=True
import bericht,raumplan
PORT=8107; B=f"http://127.0.0.1:{PORT}"; fehler=[]
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" and not ok else ""),flush=True); fehler.append(n) if not ok else None
def st(): return json.load(urllib.request.urlopen(B+"/api/status",timeout=3))

def scan(ecken,orte,schritt=0.72):
    """LiDAR-Punkte eines Raums (Ecken in mm) von mehreren Standorten aus, mit 6 mm Streuung."""
    z=random.Random(5); punkte=[]
    for nr,(ox,oy) in enumerate(orte):
        for i in range(int(360/schritt)):
            w=math.radians(i*schritt+z.random()*0.3); vx,vy=math.sin(w),math.cos(w); best=None
            for (ax,ay),(bx,by) in zip(ecken,ecken[1:]+ecken[:1]):
                rx,ry=bx-ax,by-ay; n=vx*ry-vy*rx
                if abs(n)<1e-9: continue
                t=((ax-ox)*ry-(ay-oy)*rx)/n; u=((ax-ox)*vy-(ay-oy)*vx)/n
                if t>0 and 0<=u<=1 and (best is None or t<best): best=t
            if best and best<12000: best+=z.gauss(0,6); punkte.append((ox+best*vx,oy+best*vy,nr))
    return punkte,[{"x":x,"y":y,"winkel":0.0} for x,y in orte]
def rechteck(b,h,x=-900,y=-1100): return [(x,y),(x+b,y),(x+b,y+h),(x,y+h)]
RAEUME={"Zimmer":((6250,3400),[(0,0),(3000,700)]),"Gang":((2000,31000),[(0,0),(100,7000),(0,14000),(50,21000),(0,27000)])}

# --- in der Seite: Stelle auf der Karte antippen ---
WAND="(()=>{const w=plan.karten[plan.nr].waende.flat(),x=w.map(p=>p[0]),y=w.map(p=>p[1]);return [Math.min(...x),Math.min(...y),Math.max(...x),Math.max(...y)]})()"
def ort(pg,x,y):
    b=pg.locator("#plankarte").bounding_box(); p=pg.evaluate("p=>planAuf(p)",[x,y]); return b["x"]+p[0],b["y"]+p[1]
def tipp(pg,x,y,dx=0,dy=0):
    a,b=ort(pg,x,y); pg.mouse.click(a+dx,b+dy); pg.wait_for_timeout(60)
def wert(pg):
    t=pg.locator("#planwert").text_content(); return float(t.replace(" m","").replace(",",".")) if t.endswith(" m") else None
def geladen(pg):
    pg.wait_for_function("!document.getElementById('planblatt').hidden && document.getElementById('planleer').textContent!=='Karte wird geladen …'",timeout=9000); pg.wait_for_timeout(350)
def quer_und_laengs(pg):
    """Beide Raummasse messen, die Tipps liegen bis 9 Pixel neben der Wand (in engen Gängen weniger). Gibt [kurz, lang] zurück."""
    x0,y0,x1,y1=pg.evaluate(WAND); mx,my=x0+(x1-x0)*.37,y0+(y1-y0)*.41; f=min(1,min(x1-x0,y1-y0)*pg.evaluate("plan.skala")/30); f=f if f==1 else f*.7
    tipp(pg,x0,my,6*f,3); tipp(pg,x1,my,-7*f,-6); a=wert(pg) or 0; tipp(pg,mx,y0,2*f,-6*f); tipp(pg,mx,y1,-5*f,7*f); return sorted((a,wert(pg) or 0))
SICHTBAR="(s=>{const e=document.querySelector(s).getBoundingClientRect(),t=document.elementFromPoint(e.left+e.width/2,e.top+e.height/2);return e.width>0&&e.left>=0&&e.right<=innerWidth&&e.bottom<=innerHeight+1&&!!t&&!!t.closest(s)})"
def finger(c,art,*punkte): c.send("Input.dispatchTouchEvent",{"type":art,"touchPoints":[{"x":x,"y":y,"id":i} for i,(x,y) in enumerate(punkte)]})

heim=Path(tempfile.mkdtemp()); env=dict(os.environ,USERPROFILE=str(heim),HOME=str(heim),PYTHONUTF8="1")
proc=subprocess.Popen([sys.executable,"-u",str(PROJ/"fahrzeug.py"),"--sim","--ohne-pin","--port",str(PORT)],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
try:
    for _ in range(80):
        try: st(); break
        except OSError: time.sleep(.2)
    with sync_playwright() as pw:
        br=pw.chromium.launch(channel="chrome")
        def seite(w,h):
            ctx=br.new_context(viewport={"width":w,"height":h},has_touch=w<1440); pg=ctx.new_page(); pg.k=[]; pg.on("pageerror",lambda e:pg.k.append(str(e)))
            pg.goto(B); pg.locator("#startcheck").wait_for(state="visible"); pg.locator("label[for='checkregler']").click(); pg.locator("#checkfertig").click(); pg.wait_for_function("document.getElementById('verbindung').textContent==='verbunden'")
            pg.evaluate("tabWechseln('automation')"); pg.wait_for_timeout(500); return ctx,pg
        # Echte Fahrt in der Simulation: der Bericht lässt sich sofort ausmessen
        ctx,pg=seite(390,844); pg.evaluate("senden('/api/freigabe',{an:true})"); pg.wait_for_timeout(400)
        pg.evaluate("auAblaufBlatt({id:null,name:'Messung',tempo:25,wiederholen:1,hindernis:'warten',schritte:[{art:'karte'},{art:'warten',s:1}]},{})"); pg.wait_for_timeout(420); pg.locator("#austartlos").click()
        pg.locator("#auergcsv").wait_for(state="visible",timeout=40000); pg.wait_for_timeout(300); pg.locator("#auergkarte").click(); geladen(pg)
        pruef("Ergebnis der Fahrt: «In der Karte messen» öffnet die Karte",pg.evaluate("plan.karten.length")>=1 and pg.locator("#planname").text_content().startswith("Messung, "),pg.locator("#planleer").text_content())
        pg.locator("#planzu").click(); pg.wait_for_timeout(250); pruef("Karte lässt sich schliessen",not pg.locator("#planblatt").is_visible()); pg.locator("#notstopp").click(); pg.wait_for_timeout(300); ctx.close()
        # Berichte mit bekannten Räumen: die Aufzeichnung dieser Fahrt mit anderen Messpunkten
        b=heim/"erkundung"/"berichte"; liste=json.loads((b/"liste.json").read_text(encoding="utf-8")); alt=liste[-1]; roh=json.loads((b/(alt["datei"]+".json")).read_text(encoding="utf-8")); D=Path(alt["ordner"]); plaene={}
        for i,(name,((br_,ho),orte)) in enumerate(RAEUME.items(),1):
            punkte,standorte=scan(rechteck(br_,ho),orte); datei=f"bericht_2026122{i}_120000_{name}"
            d=dict(roh,name=name,karten=[],bilder=[],gesamtkarte={"lage":[0,0,0],"punkte":punkte,"standorte":standorte})
            (D/(datei+".pdf")).write_bytes(bericht.Bericht(d).alles()); (D/(datei+".csv")).write_text("Zeit_s;X_mm\n"); liste.append(dict(alt,id=name,name=name,datei=datei))
            plaene[name]=heim/(name+"_plan.pdf"); plaene[name].write_bytes(raumplan.plan_pdf(punkte,standorte))
        gleich=[{"x":0.0,"y":0.0,"winkel":0.0}]; p1=[p[:2] for p in scan(rechteck(4000,3000),[(0,0)])[0]]; p2=[p[:2] for p in scan(rechteck(4000,3000,-1900,-1400),[(0,0)])[0]]
        d=dict(roh,name="Zwei Karten",gesamtkarte=None,bilder=[],karten=[{"t":1.0,"lage":[0,0,0],"punkte":p1},{"t":5.0,"lage":[1000,300,0],"punkte":p2}]); d["karten"]=[dict(roh["karten"][0],**k) for k in d["karten"]] if roh["karten"] else d["karten"]
        (D/"bericht_20261223_120000_Zwei.pdf").write_bytes(bericht.Bericht(d).alles()); (D/"bericht_20261223_120000_Zwei.csv").write_text("a\n"); liste.append(dict(alt,id="Zwei",name="Zwei Karten",datei="bericht_20261223_120000_Zwei"))
        (b/"liste.json").write_text(json.dumps(liste),encoding="utf-8")
        for n,w,h in (("Handy",390,844),("Handy klein",360,640),("Handy quer",844,390),("iPad",1180,820),("iPad hoch",820,1180),("Laptop",1440,900)):
            ctx,pg=seite(w,h); zeile=lambda name:pg.locator("#auberichte .aubericht",has=pg.locator("b",has_text=name)).first
            pruef(f"{n}: «Messen» bei jedem Bericht",pg.locator("#auberichte .aubericht").count()==4 and pg.locator("#auberichte button",has_text="Messen").count()==4); pruef(f"{n}: Zeilen der Berichte passen",pg.evaluate("[...document.querySelectorAll('#auberichte .aubericht')].every(z=>z.scrollWidth<=z.clientWidth+1&&z.querySelector('b').scrollWidth<=z.querySelector('b').clientWidth+1)"))
            for name,((br_,ho),_) in RAEUME.items():
                soll=sorted((br_/1000,ho/1000)); zeile(name).get_by_role("button",name="messen").click(); geladen(pg)
                if name=="Zimmer":
                    pruef(f"{n}: Not-Stopp frei",pg.evaluate(SICHTBAR+"('#notstopp')")); pruef(f"{n}: Knöpfe und Schliessen erreichbar",all(pg.evaluate(SICHTBAR+f"('{s}')") for s in ("#planneu","#planganz","#planpdf","#planzu"))); k=pg.locator("#plankarte").bounding_box(); pruef(f"{n}: Karte gross genug",k["width"]*k["height"]>0.28*w*(h-60),(k["width"],k["height"]))
                    pruef(f"{n}: Hinweis vor dem ersten Punkt",pg.locator("#planhilfe").text_content().startswith("Ersten Punkt"))
                ist=quer_und_laengs(pg); pruef(f"{n}: {name} im Bericht richtig gemessen",all(abs(a-s)<=0.02 for a,s in zip(ist,soll)),(ist,soll)); pg.locator("#planzu").click(); pg.wait_for_timeout(200)
                pg.locator("#plandatei").set_input_files(str(plaene[name])); geladen(pg); ist=quer_und_laengs(pg); pruef(f"{n}: {name} im Grundriss vom Gerät richtig gemessen",all(abs(a-s)<=0.02 for a,s in zip(ist,soll)),(ist,soll)); pruef(f"{n}: ohne Fahrzeug kein Knopf zur PDF",not pg.locator("#planpdf").is_visible()); pg.locator("#planzu").click(); pg.wait_for_timeout(200)
            # Mehrere Karten in einem Bericht
            zeile("Zwei Karten").get_by_role("button",name="messen").click(); geladen(pg); t=pg.locator("#planwahl button").all_inner_texts(); pruef(f"{n}: Karten zur Auswahl",t==["Ganze Fahrt","Karte A","Karte B"],t)
            pg.locator("#planwahl button").nth(1).click(); pg.wait_for_timeout(200); ist=quer_und_laengs(pg); pruef(f"{n}: Karte A richtig gemessen",abs(ist[0]-3)<=.02 and abs(ist[1]-4)<=.02,ist)
            # Ecken, neuer Anfang, Ziehen, Zoomen
            x0,y0,x1,y1=pg.evaluate(WAND); tipp(pg,x0,y0,5,-5); pruef(f"{n}: dritter Tipp beginnt neu",wert(pg) is None and pg.evaluate("plan.punkte.length")==1); tipp(pg,x1,y1,-4,6); pruef(f"{n}: von Ecke zu Ecke",abs(wert(pg)-5)<=.02 and pg.evaluate("plan.punkte.every(p=>p.art==='Ecke')"),(wert(pg),pg.evaluate("plan.punkte")))
            vor=pg.evaluate("plan.skala"); a,b_=ort(pg,x0,y0); pg.mouse.move(a+30,b_-40); pg.mouse.wheel(0,-300); pg.wait_for_timeout(150); pruef(f"{n}: Mausrad zoomt, der Abstand bleibt",pg.evaluate("plan.skala")>1.3*vor and abs(wert(pg)-5)<=.02); pg.locator("#planganz").click(); pg.wait_for_timeout(100); pruef(f"{n}: «Ganze Karte» stellt zurück",abs(pg.evaluate("plan.skala")/vor-1)<.01)
            a=ort(pg,x1,y1); z=ort(pg,x1,y0); pg.mouse.move(*a); pg.mouse.down(); pg.mouse.move(z[0],z[1]-8,steps=7); mitten=wert(pg); pg.mouse.move(z[0]-1,z[1]-1,steps=3); pg.mouse.up(); pg.wait_for_timeout(80); pruef(f"{n}: Punkt verschieben",any(abs(wert(pg)-s)<=.02 for s in (3,4)) and mitten is not None and pg.evaluate("plan.punkte.length")==2,(mitten,wert(pg)))
            pg.locator("#planneu").click(); pruef(f"{n}: «Neu messen» löscht die Punkte",wert(pg) is None and pg.locator("#planneu").is_disabled())
            mitte=ort(pg,(x0+x1)/2,(y0+y1)/2); pg.mouse.move(*mitte); pg.mouse.down(); pg.mouse.move(mitte[0]+40,mitte[1]+25,steps=5); pg.mouse.up(); neu=ort(pg,(x0+x1)/2,(y0+y1)/2); pruef(f"{n}: Karte verschieben setzt keinen Punkt",abs(neu[0]-mitte[0]-40)<9 and abs(neu[1]-mitte[1]-25)<9 and pg.evaluate("plan.punkte.length")==0,(mitte,neu))
            if w<1440:
                pg.locator("#planganz").click(); pg.wait_for_timeout(100); c=ctx.new_cdp_session(pg); vor=pg.evaluate("plan.skala"); mx,my=ort(pg,(x0+x1)/2,(y0+y1)/2)
                finger(c,"touchStart",(mx-30,my),(mx+30,my)); [finger(c,"touchMove",(mx-30-6*i,my),(mx+30+6*i,my)) for i in range(1,11)]; finger(c,"touchEnd"); pg.wait_for_timeout(150); pruef(f"{n}: zwei Finger zoomen, ohne einen Punkt zu setzen",2.5<pg.evaluate("plan.skala")/vor<3.5 and pg.evaluate("plan.punkte.length")==0,(pg.evaluate("plan.skala")/vor,pg.evaluate("plan.punkte.length")))
                pg.locator("#planganz").click(); pg.wait_for_timeout(100)
                for x,y in ((x0,y0+(y1-y0)*.4),(x1,y0+(y1-y0)*.4)): a=ort(pg,x,y); finger(c,"touchStart",a); finger(c,"touchEnd"); pg.wait_for_timeout(90)
                pruef(f"{n}: mit dem Finger messen",any(abs((wert(pg) or 0)-s)<=.02 for s in (3,4)),wert(pg))
            pg.keyboard.press("Escape"); pg.wait_for_timeout(250); pg.locator("#planblatt").is_visible() and pg.locator("#planzu").click()
            pruef(f"{n}: keine Skriptfehler",not pg.k,pg.k[:3]); ctx.close()
        # Einsätze: «Messen» bei jeder PDF in der Dateiliste
        ctx,pg=seite(390,844); pg.evaluate("tabWechseln('daten')"); pg.wait_for_timeout(900); n=pg.locator("#v-daten button:visible",has_text="Messen").count(); pruef("Einsätze: «Messen» bei den PDF-Dateien",n>=3,n)
        if n: pg.locator("#v-daten button:visible",has_text="Messen").first.click(); geladen(pg); pruef("Einsätze: Karte offen",pg.evaluate("plan.karten.length")>=1,pg.locator("#planleer").text_content()); pg.locator("#planzu").click(); pg.wait_for_timeout(200)
        # Fehlerfälle: klare Meldung, kein Absturz
        leer=raumplan.Pdf(210,297); leer.text(20,200,"Ohne Karte",5); (heim/"leer.pdf").write_bytes(leer.ausgeben("Leer")); (heim/"text.pdf").write_text("Das ist nur Text."); voll=plaene["Zimmer"].read_bytes(); (heim/"halb.pdf").write_bytes(voll[:len(voll)//3])
        for datei,text in (("leer.pdf","keine Karte mit Massstab"),("text.pdf","keine PDF"),("halb.pdf","nicht lesen")):
            pg.locator("#plandatei").set_input_files(str(heim/datei)); geladen(pg); t=pg.locator("#planleer").text_content(); pruef(f"Meldung bei {datei}",text in t and pg.locator("#planganz").is_disabled(),t); pg.locator("#planzu").click(); pg.wait_for_timeout(200)
        pg.evaluate("tabWechseln('automation')"); pg.wait_for_timeout(600); (D/"bericht_20261222_120000_Gang.pdf").rename(heim/"weg.pdf"); pg.evaluate("planOeffnen('/daten/bericht_20261222_120000_Gang.pdf','Gang')"); geladen(pg); t=pg.locator("#planleer").text_content(); pruef("Meldung bei gelöschter PDF","gibt es auf dem Fahrzeug nicht mehr" in t,t); pruef("keine Skriptfehler",not pg.k,pg.k[:3]); ctx.close()
        br.close()
finally:
    proc.terminate(); proc.wait(8); shutil.rmtree(heim,ignore_errors=True)
print("\nFEHLER:",fehler if fehler else "keine"); os._exit(1 if fehler else 0)
