"""«Alles exportieren»: Messbericht über den ganzen Einsatz und nach Fahrten von Hand, Zwischenstand, laufende CSV, Fehlerfälle, Inhaltsangabe.
Schnelle Simulation aus simulation/. Aufruf: python3 tests/test_export.py"""
import csv,io,json,math,os,random,re,subprocess,sys,time
from pathlib import Path
src=Path(__file__).with_name("test_bericht.py").read_text(encoding="utf-8").split("def ablauf():")[0]; exec(src)

def fahrer(s,sek,seed=1):
    """Jemand am Joystick fährt durch den Raum und dreht vor Wänden ab."""
    import sim_welt; np=sim_welt.np; z=random.Random(seed); st=s.st
    def frei():
        g=np.radians(np.arange(-60,61,5)); d=np.ravel(sim_welt.strahlen(s.feste(),s.x,s.y,s.a+g)); return float((d*np.cos(g))[np.abs(d*np.sin(g))<150].min())
    ende=s.uhr.t+sek; joy,bis,dreht,n=(0,0),0,False,0
    while s.uhr.t<ende:
        if n%10==0 and s.uhr.t>=bis:
            if st.rundum.greift and abs(s.vl)+abs(s.vr)<40 and joy[1]>=0: dreht=False; joy=(0,-.8); bis=s.uhr.t+.7      # in einer Ecke: zurücksetzen
            elif not dreht and frei()<650: dreht=True; joy=(z.choice((-.9,.9)),0); bis=s.uhr.t+z.uniform(.5,1.2)
            else: dreht=False; joy=(z.uniform(-.25,.25),.8); bis=s.uhr.t+.2
        if n%5==0: st.fahren_stufenlos(joy[0],joy[1],"app"); st.kontakt("app")
        s.tick(); n+=1
        if n%4==0: time.sleep(.004)
    st.fahren("stopp","app")
def steht(s,sek): lauf(s,lambda:True,sek)
def einsatz(s,aktion,**k): s.st.einsatz_aktion(dict({"aktion":aktion},**k),"app"); s.tick(); s.tick()
def fertig(s): [f.join(90) for f in s.S.faeden+s.S.einsatz.faeden]
def tabelle(text): return list(csv.reader(io.StringIO(text),delimiter=";"))

def ganzer_einsatz():
    import bericht
    s=simulation("testraum"); st=s.st; E=s.S.einsatz; ort=(s.x,s.y,s.a)
    einsatz(s,"start",name="Keller Süd",objekt="Haus 3",bediener="Team",notiz="Feucht")
    ordner=s.m.einsaetze.ordner; pruef("Einsatz schreibt ab dem Start mit",E.fahrt is not None and E.fahrt["ordner"]==str(ordner))
    steht(s,4); start(s,[{"art":"fahren","cm":20},{"art":"warten","s":3}],name="Kurze Probe"); lauf(s,lambda:st.automation.lauf,60); steht(s,17); fahrer(s,14); st.foto("app"); steht(s,20)
    c=list(ordner.glob("bericht_*_Einsatz-Keller-Sued.csv")); pruef("Messwerte liegen schon während des Einsatzes auf der Karte",len(c)==1 and len(tabelle(c[0].read_text(encoding="utf-8-sig")))>60)
    z=s.S.fuer_export(ordner); namen=sorted(z); pruef("Zwischenstand des laufenden Einsatzes",len(namen)==3 and any(n.endswith(".pdf") for n in namen) and "INHALT.txt" in z,namen); pruef("  Einsatz läuft weiter",E.fahrt is not None and not list(ordner.glob("bericht_*Einsatz*.pdf")))
    s.x,s.y,s.a=ort; steht(s,1); fahrer(s,8,3); steht(s,2); weg=s.weg
    einsatz(s,"ende"); pruef("Aufzeichnung endet mit dem Einsatz",E.fahrt is None); z=s.S.fuer_export(ordner); fertig(s)
    p=sorted(ordner.glob("bericht_*.pdf")); pruef("Ein Bericht über den Einsatz und einer über die Automation",len(p)==2,p)
    haupt=next(x for x in p if "Einsatz-Keller-Sued" in x.name); seiten,t=pdf_lesen(haupt)
    for w in ("Keller Süd","Ganzer Einsatz","Haus 3","Feucht","Fahrt von Hand","Stillstand","Automation «Kurze Probe»","Temperatur des Raspberry Pi","SIMULATION","Davon entfallen"): pruef(f"Messbericht nennt «{w}»",w in t)
    pruef("Kein Wort von einer selbständigen Fahrt im Titel","Selbständige Fahrt, vom" not in t and "selbständig «" not in t); pruef("Mehrere Seiten",seiten>=7,seiten)
    v=tabelle(haupt.with_suffix(".csv").read_text(encoding="utf-8-sig")); z0=[dict(zip(v[0],r)) for r in v[1:]]; pruef("CSV vollständig",v[0]==list(bericht.SPALTEN) and all(len(r)==20 for r in v) and len(z0)>100,len(z0))
    pruef("Temperatur in jeder Zeile",all(r["CPU_C"] for r in z0)); pruef("Stellsignale von Hand",max(float(r["Gas_links_%"]) for r in z0)>10); zeit=[float(r["Zeit_s"]) for r in z0]; pruef("Zeit läuft ohne Lücke weiter",zeit==sorted(zeit) and max(b-a for a,b in zip(zeit,zeit[1:]))<2.5)
    pruef("Strecke stimmt mit der gefahrenen überein",abs(float(z0[-1]["Strecke_mm"])-weg)<max(200,.15*weg),(z0[-1]["Strecke_mm"],weg))
    j=json.loads(next(s.S.ordner.glob("bericht_*Einsatz-Keller*.json")).read_text()); a=[x["art"] for x in j["schritte"]]; pruef("Abschnitte in der richtigen Reihenfolge",a==["stand","automation","stand","hand","stand","hand"][:len(a)] and len(a)==6,a)
    pruef("Abschnitte lückenlos",all(abs(x["bis"]-y["ab"])<.11 for x,y in zip(j["schritte"],j["schritte"][1:])),[(x["ab"],x["bis"]) for x in j["schritte"]]); pruef("Foto im Bericht",len(j["fotos"])==1)
    inhalt=z["INHALT.txt"].decode("utf-8-sig"); pruef("Inhaltsangabe nennt den Messbericht zuerst",inhalt.index("Messbericht über den ganzen Einsatz")<inhalt.index("Messberichte der einzelnen")<inhalt.index("Einsatzbericht mit Fotos") and haupt.name in inhalt and "Hinweis" not in inhalt,inhalt)
    l=st.automation.daten()["berichte"]; pruef("Beide Berichte in der Liste der App",len(l)==2 and all(b["pdf"].startswith("/einsatz/") for b in l),l)
    pruef("Schreibt höchstens 5 ms im Regeltakt",sorted(s.dauer)[-3]<.005,max(s.dauer))
def von_hand():
    s=simulation("testraum"); ort=(s.x,s.y,s.a); E=s.S.einsatz; pruef("Ohne Einsatz und Bewegung keine Aufzeichnung",E.fahrt is None)
    fahrer(s,16); pruef("Fahrt von Hand läuft mit",E.fahrt is not None); steht(s,63); pruef("  endet nach einer Minute Stillstand",E.fahrt is None); fertig(s)
    p,c=dateien(s); pruef("  ein Bericht unter «Ohne Einsatz»",len(p)==len(c)==1 and "Fahrt-von-Hand" in p[0].name,p); _,t=pdf_lesen(p[0]); pruef("  Titel und Text passen","Von Hand gesteuerte Fahrt" in t and "Diese Fahrt von Hand begann" in t and "ohne Einsatz" in t)
    z=tabelle(c[0].read_text(encoding="utf-8-sig")); pruef("  ohne den Stillstand am Schluss",float(z[-1][0])<25,z[-1][0])
    fahrer(s,2,5); steht(s,63); fertig(s); pruef("Kurzes Rangieren gibt keinen Bericht",len(dateien(s)[0])==1)
    s.x,s.y,s.a=ort; fahrer(s,14,3); einsatz(s,"start",name="Zweiter"); pruef("Einsatz beginnt: Fahrt davor wird abgeschlossen",E.fahrt["daten"]["art"]=="einsatz"); fertig(s); pruef("  mit eigenem Bericht",len(list(s.m.DATENORDNER.glob("bericht_*.pdf")))==2)
    s.st.freigeben("app",True); start(s,[{"art":"warten","s":4}]); lauf(s,lambda:s.st.automation.lauf,30); steht(s,1); einsatz(s,"ende"); steht(s,4); fertig(s)
def raum():
    s=simulation("zimmer"); einsatz(s,"start",name="Raum"); o=s.m.einsaetze.ordner; s.st.erkunden_aktion("start","app"); lauf(s,lambda:s.st.ek or s.st.rueckkehr,250); steht(s,5); einsatz(s,"ende"); fertig(s)
    p=[x.name for x in o.glob("bericht_*.pdf")]; pruef("Raum erfassen im Einsatz: beide Berichte",len(p)==2,p); j=json.loads(next(s.S.ordner.glob("bericht_*Einsatz*.json")).read_text()); q=j["proben"][-1]
    pruef("Ort läuft über den Neubeginn der Karte weiter",math.hypot(q[1],q[2])<400,q[1:3]); pruef("Weg ohne Sprung",max(math.dist(a[1:3],b[1:3]) for a,b in zip(j["proben"],j["proben"][1:]))<700); pruef("Aufnahmen auch während der Raumerfassung",len(j["bilder"])>4,len(j["bilder"]))
def fehlerfaelle():
    import bericht
    s=simulation("testraum"); E=s.S.einsatz; echt=E._messen; E._messen=lambda *a:1/0; einsatz(s,"start",name="Kaputt"); fahrer(s,4); o=s.m.einsaetze.ordner
    pruef("Fehler beim Mitschreiben hält die Fahrt nicht auf",s.weg>300 and E.fahrt is None and any("Messbericht nicht möglich" in x["text"] for x in s.st.protokoll.letzte(50)),s.weg)
    start(s,[{"art":"fahren","cm":20},{"art":"warten","s":2}],name="Trotzdem"); lauf(s,lambda:s.st.automation.lauf or s.S.fahrt,40); fertig(s); pruef("  der Bericht der Automation kommt trotzdem",len(list(o.glob("bericht_*Trotzdem*.pdf")))==1)
    einsatz(s,"ende"); z=s.S.fuer_export(o,lambda p:1/0); t=z["INHALT.txt"].decode("utf-8-sig"); pruef("Export ohne Messbericht und LaTeX sagt, was fehlt","LaTeX-Projekt liess sich nicht" in t and "keinen Messbericht" in t,t)
    del E._messen; steht(s,1); einsatz(s,"start",name="Wieder gut"); fahrer(s,5); o=s.m.einsaetze.ordner; einsatz(s,"ende"); z=s.S.fuer_export(o,lambda p:{"bericht.tex":b"x"}); pruef("Nächster Einsatz schreibt wieder mit",len(list(o.glob("bericht_*Einsatz*.pdf")))==1 and z["latex/bericht.tex"]==b"x")
    d=json.loads(next(s.S.ordner.glob("bericht_*Wieder*.json")).read_text()); d["proben"]=[[i*.2]+d["proben"][-1][1:] for i in range(24000)]; d["dauer_s"]=4800; e=d["ereignisse"][:1]or[{"t":0,"text":"x","lage":[0,0,0]}]; d["ereignisse"]=e*900; d["schritte"]=[dict(d["schritte"][0],ab=i*24,bis=i*24+24) for i in range(200)]
    t=time.time(); b=bericht.bericht_pdf(d); pruef("80 min Einsatz wird in vernünftiger Zeit gezeichnet",len(b)<4e6 and time.time()-t<20,(len(b),time.time()-t))
    f=E._leer("einsatz","L",None,None,0); f["daten"]["bilder"]=[{}]*bericht.BILDER_MAX; pruef("Langer Einsatz: Aufnahmen werden ausgedünnt",E._bild_noetig(f) and len(f["daten"]["bilder"])==bericht.BILDER_MAX//2 and f["bild_mm"]==2*bericht.BILD_MM)
def karte():
    """Aufnahmen aus einem Raum 6 x 4 m mit Nische, die Ortung wandert dabei weg."""
    import bericht
    from navigation import plus
    z=random.Random(4); E=[(-3000,-2000),(3000,-2000),(3000,2000),(800,2000),(800,1200),(-200,1200),(-200,2000),(-3000,2000)]; pruef("Lage umrechnen",max(abs(a-b) for a,b in zip(plus((100,200,.7),bericht.ursprung_relativ((100,200,.7),(-50,900,1.9))),(-50,900,1.9)))<1e-6)
    def sicht(lage):
        p=[]
        for i in range(420):
            w=i*2*math.pi/420; vx,vy=math.sin(w+lage[2]),math.cos(w+lage[2]); best=9e9
            for (ax,ay),(bx,by) in zip(E,E[1:]+E[:1]):
                ex,ey=bx-ax,by-ay; n=vx*ey-vy*ex
                if abs(n)>1e-9:
                    t=((ax-lage[0])*ey-(ay-lage[1])*ex)/n; u=((ax-lage[0])*vy-(ay-lage[1])*vx)/n
                    if t>0 and 0<=u<=1: best=min(best,t)
            r=best+z.gauss(0,8); p.append([round(r*math.sin(w)),round(r*math.cos(w))])
        return p
    wahr=[(2000*math.cos(i/9)*.9,-600+900*math.sin(i/9),i/9*1.3) for i in range(bericht.BILDER_MAX)]; drift=[(x+i*7,y-i*5,a+i*.006) for i,(x,y,a) in enumerate(wahr)]; drift[0]=wahr[0]
    d={"karten":[],"bilder":[{"t":float(i),"lage":list(l),"punkte":sicht(w)} for i,(l,w) in enumerate(zip(drift,wahr))],"proben":[[float(i),l[0],l[1],math.degrees(l[2])]+[0]*16 for i,l in enumerate(drift)],"fotos":[{"t":59.0,"lage":list(drift[-1])}],"gesamtkarte":None}
    t=time.time(); bericht.karte_ausrichten(d); t=time.time()-t; ab=[math.dist(b["lage"][:2],w[:2]) for b,w in zip(d["bilder"],wahr)]
    pruef("Weggewanderte Aufnahmen liegen wieder aufeinander",math.dist(drift[-1][:2],wahr[-1][:2])>450 and max(ab)<50,(round(max(ab)),round(math.dist(drift[-1][:2],wahr[-1][:2])))); pruef("  Weg und Foto ziehen mit",math.dist(d["weg"][-1][:2],wahr[-1][:2])<50 and math.dist(d["fotos"][0]["karte"][:2],wahr[-1][:2])<50); pruef("  schnell genug (der Export wartet 40 s)",t<25,t)
    p,o,g=bericht.karte_vorbereiten(d); pruef("  Raummasse stimmen",g["laenge_mm"] and abs(g["laenge_mm"]-6000)<60 and abs(g["breite_mm"]-4000)<60,(g["laenge_mm"],g["breite_mm"])); n=len(bericht.waende_bereinigen(g["waende"],p)); pruef("  jede Wand einmal",8<=n<=11,(len(g["waende"]),n))
    leer=[((0,0,0),[]),((1,2,3),[[1,1]]*3)]; pruef("Leere Aufnahmen stören nicht",len(bericht.aufnahmen_ausrichten(leer))==2)
if len(sys.argv)>1: globals()[sys.argv[1]](); os._exit(1 if fehler else 0)
teile=[(n,subprocess.Popen([sys.executable,__file__,n],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)) for n in ("ganzer_einsatz","von_hand","raum","fehlerfaelle","karte")]
for n,p in teile:
    aus=p.communicate(timeout=400)[0]; print(aus,end="")
    if p.returncode: fehler.append(n)
print("FEHLER:",fehler or "keine",flush=True); os._exit(1 if fehler else 0)
