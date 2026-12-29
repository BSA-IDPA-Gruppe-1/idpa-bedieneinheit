"""Verbindung weg, während das Fahrzeug selbst fährt: ganzes Programm mit App in Echtzeit in einem simulierten Zimmer.
Es fährt weiter, misst fertig und kommt heim. Die App sagt, was gilt. Von Hand hält es sofort an. Aufruf: python3 tests/test_ohne_verbindung.py"""
import json,os,shutil,subprocess,sys,tempfile,time,urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright
PROJ=Path(__file__).resolve().parents[1]; PORT=8111; B=f"http://127.0.0.1:{PORT}"; fehler=[]
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" and not ok else ""),flush=True); fehler.append(n) if not ok else None
def get(p): return json.load(urllib.request.urlopen(B+p,timeout=5))
def st(): return get("/api/status")
def lage(): return get("/sim/lage")
def schieben(pg,sel):
    b=pg.locator(sel+" .griff").bounding_box(); s=pg.locator(sel).bounding_box(); y=b["y"]+b["height"]/2
    pg.mouse.move(b["x"]+b["width"]/2,y); pg.mouse.down(); pg.mouse.move(s["x"]+s["width"]-6,y,steps=6); pg.mouse.up()
def bis(tun,sek=20):
    ende=time.time()+sek
    while time.time()<ende:
        if tun(): return True
        time.sleep(.1)
    return False
def seite(br,w=390,h=844,check=True):
    ctx=br.new_context(viewport={"width":w,"height":h},has_touch=w<1400); pg=ctx.new_page(); pg.k=[]; pg.on("pageerror",lambda e:pg.k.append(str(e))); pg.goto(B)
    if check:
        pg.locator("#startcheck").wait_for(state="visible"); pg.locator("label[for='checkregler']").click(); pg.locator("#checkfertig").click()
    pg.wait_for_function("document.getElementById('verbindung').textContent==='verbunden'"); return ctx,pg
def frei(pg): pg.evaluate("tabWechseln('fahren')"); schieben(pg,"#v-fahren .schieber:visible" if pg.locator("#v-fahren .schieber:visible").count() else ".schieber:visible"); pruef("  freigegeben",bis(lambda:st()["freigegeben"]and pg.evaluate("status.freigegeben&&!status.anderes_geraet"),3))
def steht_nach_stopp():
    """Nach dem Stopp rollt es aus voller Fahrt noch rund 11 cm (im Keller gemessen), danach steht es."""
    a=lage()["weg_m"]; time.sleep(1.4); b=lage()["weg_m"]; time.sleep(.6); return "  es steht",b-a<.2 and lage()["weg_m"]-b<.01,(round(b-a,2),round(lage()["weg_m"]-b,3))
def erkunden(pg):
    pg.evaluate("void $('ferkunden').onclick()"); pg.locator("#bestja").wait_for(state="visible"); t=pg.locator("#besttext").inner_text(); pg.locator("#bestja").click(); return t
class Programm:
    def __init__(self,welt="zimmer",**konfig):
        self.heim=tempfile.mkdtemp(); (Path(self.heim)/"erkundung").mkdir()
        self.p=subprocess.Popen([sys.executable,"-u",str(PROJ/"simulation"/"echtzeit.py"),str(PROJ/"fahrzeug.py"),welt,"--port",str(PORT),"--heim",self.heim],stdout=subprocess.DEVNULL,stderr=subprocess.STDOUT)
        assert bis(lambda:self.da(),20); time.sleep(1.5)
        if konfig: post("/api/konfig",{"werte":konfig})
    def da(self):
        try: return st()["lidar"]
        except OSError: return False
    def __enter__(self): return self
    def __exit__(self,*a): self.p.kill(); self.p.wait(); shutil.rmtree(self.heim,ignore_errors=True)
def post(p,d): return json.load(urllib.request.urlopen(urllib.request.Request(B+p,json.dumps(dict(d,client="t")).encode(),{"Content-Type":"application/json"}),timeout=5))
VERLUST="#verlust"
with sync_playwright() as pw:
    br=pw.chromium.launch(channel="chrome")
    print("Raum erfassen, zweimal ohne Verbindung")
    with Programm("schulzimmer") as P:
        ctx,pg=seite(br); frei(pg); t=erkunden(pg); pruef("Vor dem Losfahren steht, was ohne Verbindung gilt","fährt es allein fertig" in t and "Hauptschalter" in t,t); pruef("Es fährt los",bis(lambda:lage()["weg_m"]>.6,25),lage())
        ctx.set_offline(True); a=lage()["weg_m"]; pg.locator(VERLUST).wait_for(state="visible",timeout=4000); pg.wait_for_timeout(400); t=pg.locator(VERLUST).inner_text(); pg.screenshot(path="/tmp/ohne_1.png")
        pruef("App: Fahrzeug fährt weiter, Not-Stopp wirkt nicht","fährt selbst weiter" in t and "Not-Stopp in der App wirkt erst wieder" in t and "Hauptschalter" in t and "steht" not in t.split("\n")[0],t)
        time.sleep(12); b=lage(); s=st(); pruef("Nach 12 s ohne Verbindung fährt es immer noch",b["weg_m"]>a+1.0 and s["erkundung"] and s["freigegeben"],(a,b["weg_m"],s["meldung"])); pruef("  das Fahrzeug hat den Verlust bemerkt",b["ohne_app"])
        if s["erkundung"]:
            ctx.set_offline(False); pg.locator(VERLUST).wait_for(state="hidden",timeout=6000); pg.wait_for_function("document.getElementById('zustandtext').textContent==='Erkundung'",timeout=5000); pg.screenshot(path="/tmp/ohne_2.png")
            pruef("Verbindung wieder da: Fahrt läuft weiter, Knopf zum Stoppen ist da",st()["erkundung"] and pg.locator("#laufstopp").is_visible() and not pg.locator("#fmeldung").is_visible())
        ctx.set_offline(True); ok=bis(lambda:not st()["erkundung"] and st()["zustand"]=="Stillstand",150); l=lage(); pruef("Misst ohne Verbindung fertig und kommt heim",ok and l["start_cm"]<6 and not l["kontakte"],l)
        pruef("Danach ist die Freigabe weg",bis(lambda:not st()["freigegeben"],14)); o=Path(P.heim)/"erkundung"/"daten"; pruef("Karte ist gespeichert",bis(lambda:len(list(o.glob("raumkarte_*.pdf")))==1,12) and list(o.glob("raumkarte_*.csv")),[x.name for x in o.glob("*")])
        ctx.set_offline(False); pg.locator(VERLUST).wait_for(state="hidden",timeout=6000); pg.wait_for_timeout(600); t=pg.locator("#hinweis").inner_text(); pruef("App meldet das Ergebnis",("Erkundung" in t or "Startpunkt" in t),t); pruef("  bereit für die nächste Fahrt",pg.locator("#zustandtext").inner_text()=="bereit"); pg.screenshot(path="/tmp/ohne_3.png")
        pruef("Bericht nach der Fahrt",bis(lambda:(st()["automation_neben"]["bericht"] or {}).get("stand")=="fertig",40)); pruef("Keine Skriptfehler",not pg.k,pg.k); ctx.close()
    print("Handy weg, zweites Gerät übernimmt")
    with Programm() as P:
        ctx,pg=seite(br); frei(pg); erkunden(pg); bis(lambda:lage()["weg_m"]>.5,25); ctx.close(); time.sleep(11); ctx,pg=seite(br,1440,900,check=False); pg.wait_for_timeout(500)
        pruef("Zweites Gerät sieht die Fahrt",pg.locator("#zustandtext").inner_text()=="Erkundung" and st()["erkundung"],pg.locator("#zustandtext").inner_text()); pg.evaluate("tabWechseln('fahren')"); pg.wait_for_timeout(300); pg.screenshot(path="/tmp/ohne_4.png")
        t=pg.locator("#fmeldung").inner_text(); pruef("  und liest, dass es übernehmen kann","übernimmt" in t,t); pg.locator("#laufstopp").click(); pruef("  «Stopp» hält an",bis(lambda:not st()["erkundung"],2),st()["meldung"]); pruef(*steht_nach_stopp())
        pruef("  danach steuert dieses Gerät",pg.evaluate("status.freigegeben&&!status.anderes_geraet&&!status.signalverlust")); w=lage()["weg_m"]; pg.keyboard.down("w"); time.sleep(.8); pg.keyboard.up("w"); pruef("  auch von Hand",lage()["weg_m"]-w>.05,lage()); pruef("  ohne Skriptfehler",not pg.k,pg.k); ctx.close()
    print("Von Hand, F02 und ausgeschaltete Einstellung")
    with Programm(rueckkehr_signalverlust=False,weiter_ohne_app=False) as P:
        ctx,pg=seite(br); pruef("App liest die Einstellung",bis(lambda:pg.evaluate("status.weiter_ohne_app")is False,3)); frei(pg); t=erkunden(pg); pruef("Ausgeschaltet: kein Hinweis auf die Weiterfahrt","allein fertig" not in t,t); bis(lambda:lage()["weg_m"]>.5,25)
        ctx.set_offline(True); pg.locator(VERLUST).wait_for(state="visible",timeout=4000); t=pg.locator(VERLUST).inner_text(); pruef("  App: Fahrzeug steht","Fahrzeug steht" in t and "fährt selbst" not in t,t); w=lage()["weg_m"]; time.sleep(2); pruef("  es steht wirklich",lage()["weg_m"]-w<.05); ok=bis(lambda:not st()["erkundung"],14); pruef("  nach 10 s bricht es ab",ok)
        ctx.close()
    with Programm(rueckkehr_signalverlust=True) as P:
        ctx,pg=seite(br); pruef("App liest die Einstellung F02",bis(lambda:pg.evaluate("status.rueckkehr_aktiv")is True,3)); frei(pg)
        pg.keyboard.down("w"); bis(lambda:lage()["weg_m"]>.6,8); pruef("Von Hand gefahren",bis(lambda:st()["rueckweg_m"]>.3,2),(lage()["weg_m"],st()["rueckweg_m"])); ctx.set_offline(True); t0=time.time(); w=lage()["weg_m"]; steht=bis(lambda:abs(st()["links_prozent"])<1 and abs(st()["rechts_prozent"])<1,2); dauer=time.time()-t0; pruef("Von Hand: ohne Verbindung innert 1 s neutral",steht and dauer<1.0,round(dauer,2))
        pg.locator(VERLUST).wait_for(state="visible",timeout=4000); pg.wait_for_timeout(300); t=pg.locator(VERLUST).inner_text(); pruef("  App nennt die Rückkehr nach 3 s","nach 3 s selbst zum Startpunkt zurück" in t and "steht" in t,t); pg.screenshot(path="/tmp/ohne_5.png"); pruef("F02: fährt von selbst zurück",bis(lambda:st()["zustand"]=="Rückkehr",6)); weit=lage()["start_cm"]; pruef("  bis zum Startpunkt",bis(lambda:st()["zustand"]!="Rückkehr",30) and lage()["start_cm"]<12<weit,(weit,lage()))
        pg.keyboard.up("w"); ctx.set_offline(False); pg.locator(VERLUST).wait_for(state="hidden",timeout=6000); pruef("  ohne Skriptfehler",not pg.k,pg.k); ctx.close()
    print("Not-Stopp ohne Verbindung")
    with Programm() as P:
        ctx,pg=seite(br); frei(pg); erkunden(pg); bis(lambda:lage()["weg_m"]>.5,25); ctx.set_offline(True); pg.locator(VERLUST).wait_for(state="visible",timeout=4000); pg.locator("#notstopp").click(); time.sleep(1.5); pruef("Erreicht das Fahrzeug nicht, wie angeschrieben",bool(st()["erkundung"]))
        ctx.set_offline(False); pruef("  wirkt, sobald die Verbindung da ist",bis(lambda:not st()["freigegeben"],3),st()["meldung"]); pruef(*steht_nach_stopp()); ctx.close()
    br.close()
print("FEHLER:",fehler or "keine",flush=True); os._exit(1 if fehler else 0)
