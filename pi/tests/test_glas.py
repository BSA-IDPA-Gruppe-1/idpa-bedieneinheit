"""Glasscheiben: Erkennen, Knopf «Glas», Einzeichnen, Löschen, Karten und Berichte. Ganze Fahrten mit der wirklichen fahrzeug.py in der
Simulation, das Glas verhält sich wie am 30.12.2026 gemessen. Aufruf: python3 tests/test_glas.py [Suchwort]"""
import csv,io,json,math,os,re,shutil,sys,tempfile,zipfile
from pathlib import Path
PROJ=Path(__file__).resolve().parents[1]; sys.path[:0]=[str(PROJ),str(PROJ/"simulation")]; sys.dont_write_bytecode=True
import numpy as np, erkundung as ek, fahrspur, navigation, glas, sim_welt as sw
ek.SYNCHRON=navigation.SYNCHRON=fahrspur.SYNCHRON=True
fehler=[]; nur=sys.argv[1] if len(sys.argv)>1 else ""
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if str(info) and not ok else ""),flush=True); fehler.append(n) if not ok else None
def teil(n):
    if nur and nur.lower() not in n.lower(): return False
    print(n); return True
rng=np.random.default_rng(5)
def scan(w,x,y,a,rausch=9.0,aus=.2):
    """Eine Umdrehung an diesem Ort in der Welt: Punkte im Fahrzeug."""
    n=504; win=np.arange(n)*2*math.pi/n; r=win+a; d=sw.strahlen(w.sicht,x,y,r)
    if len(w.glas):
        g,k=sw.strahlen(w.glas,x,y,r,True); q=w.glas[k]; s=np.degrees(np.arcsin(np.clip(np.abs(np.cos(r-np.arctan2(q[:,2]-q[:,0],q[:,3]-q[:,1]))),0,1)))
        d=np.where((g<d)&(g<sw.GLAS_MM-sw.GLAS_JE_GRAD*s),g,d)
    ok=np.isfinite(d)&(d>30)&(d<12000)&(rng.random(n)>aus); d=np.where(ok,d,0)+rng.normal(0,rausch,n); return np.column_stack((d*np.sin(win),d*np.cos(win)))[ok]
def welt(teile,scheiben=()):
    w=sw.Welt("Test"); w.dazu(teile); w.dazu(scheiben,glas=True); return w.fertig()
class Fahrt:
    """Simulation mit dem Programm. knopf: selbst erkennen ist aus."""
    def __init__(self,name,saat=1,knopf=False,vorher=None,**o):
        self.heim=tempfile.mkdtemp(prefix="glas_"); ek.GEMESSEN.clear(); ek.GELERNT.clear(); ek.Erkunder.GLAS_MERKEN=not knopf
        self.s=sw.Simulation(str(PROJ/"fahrzeug.py"),sw.WELTEN[name]() if isinstance(name,str) else name,self.heim,vorher=lambda sim: ek.anschliessen(vars(sim.m)),zufall=saat,**o)
        self.st=self.s.st; self.m=self.s.m; self.halte=[]; self.phase=""; self.protokoll=[]; alt=self.st.protokoll.schreiben
        def merken(text,*a,**k): self.protokoll.append(text); return alt(text,*a,**k)
        self.st.protokoll.schreiben=merken
    def __enter__(self): return self
    def __exit__(self,*a): shutil.rmtree(self.heim,ignore_errors=True); ek.Erkunder.GLAS_MERKEN=True
    t=property(lambda self:self.s.uhr.t-1000)
    def warten(self,sek):
        for _ in range(int(sek/sw.TICK)): self.s.tick()
    def lauf(self,haken=None,dauer=500):
        def h(sim):
            e=self.st.ek
            if e and e["phase"]!=self.phase:
                self.phase=e["phase"]
                if self.phase=="blockiert": self.halte.append(self.t)
            if haken: haken(self)
        return self.s.lauf(dauer,haken=h)
    def glas(self,**d): return self.st.glas.aktion(d,"app")
    def in_welt(self,p,ursprung=None):
        """Punkte der Gesamtkarte (oder von einer Lage aus) in der Welt."""
        x,y,a=ursprung or self.s.start_lage; c,k=math.cos(a),math.sin(a); p=np.asarray(p,float).reshape(-1,2); return np.column_stack((x+p[:,0]*c+p[:,1]*k,y-p[:,0]*k+p[:,1]*c))
    def scheiben(self): return [self.in_welt([z[1:3],z[3:5]]) for z in self.st.glas.stand()["scheiben"]]
def abstand(p,seg): return sw.abstand_segmente(np.asarray(p,float).reshape(-1,2),np.asarray(seg,float).reshape(-1,4))
def deckt(gefunden,soll,rand=60):
    """Anteil der wirklichen Scheibe, der von einer gemerkten verdeckt ist."""
    a,b=np.array(soll[:2]),np.array(soll[2:]); t=np.linspace(0,1,60)[:,None]; return float((abstand(a+(b-a)*t,[np.concatenate(g) for g in gefunden])<rand).mean()) if gefunden else 0.0

if teil("Scheibe vor dem Fahrzeug finden"):
    raum=sw.kasten(-2000,-2000,2000,4000); w=welt(sw.zug((-2000,1500),(-500,1500))+sw.zug((600,1500),(2000,1500))+raum,sw.zug((-500,1500),(600,1500)))
    for grad,x,name in ((0,0,"gerade davor"),(25,-150,"25 Grad schräg"),(-38,250,"38 Grad schräg"),(5,380,"am Rand")):
        a=math.radians(grad); y=1500-(190+90)/math.cos(a)
        A,B=glas.scheibe_finden(scan(w,x,y,a),190); c,k=math.cos(a),math.sin(a); W=[(x+q[0]*c+q[1]*k,y-q[0]*k+q[1]*c) for q in (A,B)]
        pruef(f"{name}: auf 2 cm genau und bis zum Rahmen",max(abs(q[1]-1500) for q in W)<20 and -720<W[0][0]<=-500 and 600<=W[1][0]<820,[[round(v) for v in q] for q in W])
    A,B=glas.scheibe_finden(scan(w,0,300,0),190,900); pruef("Abstand geschätzt (90 statt 101 cm): rastet auf die Ebene der Wand ein",abs(A[1]-1200)<20 and abs(B[1]-1200)<20,(A,B))
    frei=welt(sw.kasten(-3500,-2000,3500,8000)); A,B=glas.scheibe_finden(scan(frei,0,0,0),190,500); pruef("Mitten im Raum: quer davor im gewählten Abstand",abs(A[1]-690)<15 and abs(B[1]-690)<15 and 500<math.dist(A,B)<3100,(A,B))
    A,B=glas.scheibe_finden(scan(frei,0,0,0),190,500,[(1000,-500),(1000,1500)]); pruef("Quer über den gefahrenen Weg geht sie nicht",B[0]<850,B)
if teil("Glas von anderem unterscheiden"):
    glaswand=welt(sw.kasten(-3000,-2000,3000,5000),sw.zug((-900,1000),(900,1000))); echo=lambda w,x,y,a=0.0,n=0.0: glas.echo(scan(w,x,y,a),n)
    ja=lambda e: bool(e and e[1])
    pruef("Scheibe aus 30 bis 60 cm erkannt",all(ja(e) and abs(e[0]-d)<12 and abs(e[2])<.01 for d in (300,400,500,600) for e in [echo(glaswand,0,1000-d)]),[echo(glaswand,0,1000-d) for d in (300,400,500,600)])
    e=glas.echo(scan(glaswand,0,600,1.0),-1.0); pruef("  auch mit gedrehtem Fahrzeug",ja(e) and abs(e[0]-400)<12,e); pruef("  aus 1 m sieht es nichts",echo(glaswand,0,0) is None)
    wand=welt(sw.kasten(-3000,-2000,3000,1000)); pruef("Eine Wand ist kein Glas",not any(ja(echo(wand,x,1000-d)) for x in (-500,0,700) for d in (250,350,450,600)))
    bein=lambda r: welt(sw.kasten(-3000,-2000,3000,5000)+[(r*math.sin(a),1000+r-r*math.cos(a),r*math.sin(b),1000+r-r*math.cos(b)) for a,b in zip(np.linspace(-3.1,3.1,40)[:-1],np.linspace(-3.1,3.1,40)[1:])])
    mittel=lambda w,x,d: np.mean([e[2] for _ in range(6) for e in [echo(w,x,1000-d)] if ja(e)] or [1]); n=[round(mittel(bein(r),x,d),4) for r in (55,70,90) for x in (-20,0,20) for d in (250,320,400)]; g=[round(mittel(glaswand,x,d),4) for x in (-200,0,200) for d in (250,320,400)]
    pruef("Ein Bein ist gewölbt, eine Scheibe flach (sechs Umdrehungen)",sum(abs(q)<.003 for q in n)<=1 and max(abs(q) for q in g)<.003,(n,g))
    pruef("Eine Türöffnung ist kein Glas",not ja(echo(welt(sw.kasten(-3000,-2000,3000,5000)+sw.zug((-3000,1000),(-450,1000))+sw.zug((450,1000),(3000,1000))),0,600)))
    p=np.array([(0,2000.),(400,2000.),(3000,2000.)]); pruef("Was dahinter liegt",glas.schnitt((0,0),p,[(-500,1000,500,1000)]).round(2).tolist()==[.5,.5,1.0] and glas.durch(p,[(0,0),(0,300)],[(-500,1000,500,1000)]).tolist()==[True,True,False])
GANG=np.array(sw.gedreht(sw.zug((-1020,6000),(-1020,7100)),24)[0])
if teil("Glastür in der Wand eines Gangs, von selbst"):
    with Fahrt("glasgang") as f:
        b=f.lauf(); s=f.scheiben(); pruef("Erkennt sie im Vorbeifahren, ohne anzuhalten",len(s)==1 and not f.halte and not b["kontakte"],(len(s),f.halte,b["kontakte"]))
        pruef("  auf 5 cm genau, ganz verdeckt",s and abstand(s[0],GANG).max()<130 and deckt(s,GANG,50)==1.0,(abstand(s[0],GANG).round() if s else "",deckt(s,GANG,50)))
        pruef("Der ganze Gang ist erfasst, zurück am Start",b["deckung"]>=98 and b["abstand_start_cm"]<5 and "ganzer Raum" in b["schluss"],b)
        g=f.st.gesamtkarte; q=f.in_welt([k[:2] for k in g.punkte]); n,mitte=np.array((-math.cos(math.radians(24)),math.sin(math.radians(24)))),(GANG[:2]+GANG[2:])/2
        weit=((q-mitte)@n>250).sum(); pruef("Nichts von hinter der Scheibe in der Karte",weit==0,weit); ist=float(re.search(r"(\d+) m² Boden",b["schluss"])[1]); pruef("  und nicht in der Bodenfläche (16 x 1,9 m)",27<=ist<=32,ist)
        pruef("  die Scheibe selbst ist eine Wand",(abstand(q,GANG)<40).sum()>15); o=next(Path(f.heim).glob("**/raumkarte_*.csv")).parent; D={k:next(o.glob("raumkarte_*."+k)) for k in ("csv","dxf","svg","pdf","png")}
        zeilen=[z for z in D["csv"].read_text(encoding="utf-8-sig").splitlines() if z.startswith("# Glas")]; pruef("CSV: Zeile je Scheibe",len(zeilen)==1 and len(zeilen[0].split(";"))==5,zeilen)
        import ezdxf; dx=ezdxf.readfile(D["dxf"]); l=[e for e in dx.modelspace().query("LINE") if e.dxf.layer=="GLAS"]; pruef("DXF: eigene Ebene GLAS",len(l)==1 and 1.0<math.dist(tuple(l[0].dxf.start)[:2],tuple(l[0].dxf.end)[:2])<1.4)
        pruef("SVG und PDF: hellblau mit Beschriftung",glas.FARBE in D["svg"].read_text(encoding="utf-8") and ">Glas<" in D["svg"].read_text(encoding="utf-8")); from PIL import Image; im=np.asarray(Image.open(D["png"]).convert("RGB")).astype(int); blau=np.argwhere(np.abs(im-[0x3a,0xa5,0xdd]).sum(axis=2)<12); schwarz=np.argwhere(im.sum(axis=2)<120); gruen=np.argwhere(np.abs(im-[0x1a,0x9c,0x5b]).sum(axis=2)<12); weg=np.argwhere(np.abs(im-[0x2f,0x7d,0xe1]).sum(axis=2)<12)
        nah=lambda a,b: float(np.median([np.hypot(*(b-q).T).min() for q in a[::max(1,len(a)//200)]])); enden=[blau[blau[:,0].argmin()],blau[blau[:,0].argmax()]]; pruef("PNG: hellblau von Rahmen zu Rahmen, der Start am Anfang des Wegs",len(blau)>200 and nah(enden,schwarz)<8 and nah(gruen,weg)<25,(len(blau),nah(enden,schwarz),nah(gruen,weg))); shutil.copy(D["png"],"/tmp/glas_karte.png"); shutil.copy(D["pdf"],"/tmp/glas_plan.pdf")
        import einsatzkarte,raumplan; k=einsatzkarte.karten(o); plan=einsatzkarte.laden(k[0]); pruef("Einsatzbericht: Scheibe wieder gelesen, in der Zeichnung und in der Tabelle",len(k)==1 and len(glas.der_karte(plan.standorte))==1 and any("Glasscheibe" in a and "1," in w for a,w in einsatzkarte.zeilen(plan,())),(len(k),einsatzkarte.zeilen(plan,())))
        t=einsatzkarte.bericht_teile(o,{},raumplan.Svg)[0]; pruef("  Legende nennt sie","hellblau: Glas" in t["text"] and ">Glas<" in t["zeichnung"],t["text"])
if teil("Knopf «Glas»"):
    with Fahrt("glasgang",knopf=True) as f:
        b=f.lauf(); ohne=(b["zeit"],len(f.halte)); pruef("Ohne Knopf und ohne Erkennung hält es mehrmals davor an",ohne[1]>=3,ohne)
    with Fahrt("glasgang",knopf=True) as f:
        z={}
        def h(f):
            if f.halte and "halt" not in z: f.glas(aktion="halt"); z["halt"]=f.t; z["weg"]=f.s.weg
            elif "halt" in z and "nr" not in z and f.t-z["halt"]>5: z["steht"]=(f.st.ek["phase"],f.st.glas.stand()["wartet"],f.s.weg-z["weg"],f.st.ek["text"]); z["nr"]=f.glas(aktion="vorne",abstand=0); z["seit"]=f.t
            elif "seit" in z and "weiter" not in z and f.st.ek and f.st.ek["phase"]=="fahren": z["weiter"]=f.t-z["seit"]
        b=f.lauf(h); s=f.scheiben(); pruef("Es hält an und wartet auf die Antwort",z.get("steht",("",))[0]=="glas" and z["steht"][1] and z["steht"][2]<120 and "Glasscheibe" in z["steht"][3],z.get("steht"))
        pruef("Danach fährt es von selbst weiter",z.get("weiter",99)<8,z.get("weiter")); pruef("  die Scheibe ist ganz verdeckt",z.get("nr")==1 and deckt(s,GANG,60)==1.0,deckt(s,GANG,60)); pruef("  es hält dort nicht mehr an",len(f.halte)==1,f.halte)
        pruef("  und wird schneller fertig, mit dem ganzen Gang",b["zeit"]<ohne[0]-60 and b["deckung"]>=98 and "ganzer Raum" in b["schluss"] and not b["kontakte"],(ohne,b)); pruef("Protokoll nennt sie",any("Glasscheibe gemerkt, 1," in t for t in f.protokoll))
    with Fahrt("glasgang",knopf=True) as f:
        z={}
        def h(f):
            if f.t>25 and "halt" not in z: f.glas(aktion="halt"); z["halt"]=f.t
            elif "halt" in z and "zu" not in z and f.t-z["halt"]>3: z["phase"]=f.st.ek["phase"]; f.glas(aktion="weiter"); z["zu"]=f.t
            elif "zu" in z and "faehrt" not in z and f.st.ek and f.st.ek["phase"]=="fahren": z["faehrt"]=f.t-z["zu"]; f.st.ek["max"]=1; f.st._erkunden_beenden("Test zu Ende.")
        f.lauf(h,90); pruef("Blatt geschlossen ohne Antwort: fährt weiter",z.get("phase")=="glas" and z.get("faehrt",99)<4 and not f.st.glas.liste,z)
if teil("In der Karte einzeichnen und löschen"):
    with Fahrt("glasgang",knopf=True) as f:
        f.warten(1.5); x,y,a=f.s.x,f.s.y,f.s.a; im=lambda p:((p[0]-x)*math.cos(a)-(p[1]-y)*math.sin(a),(p[0]-x)*math.sin(a)+(p[1]-y)*math.cos(a)); nr=f.glas(aktion="linie",a=im(GANG[:2]),b=im(GANG[2:]),karte="live")
        pruef("Vor dem Losfahren in der Live-Ansicht eingezeichnet",nr==1 and f.st.glas.stand()["scheiben"][0][5]=="Hand"); b=f.lauf(); s=f.scheiben(); pruef("  nach dem Einmessen immer noch am richtigen Ort",s and abstand(s[0],GANG).max()<60,abstand(s[0],GANG).round() if s else ""); pruef("  es fährt gar nicht erst hin",not f.halte and b["deckung"]>=98,(f.halte,b["deckung"]))
        n=len(f.st.gesamtkarte.punkte); f.glas(aktion="linie",a=(-600,3000),b=(700,3000),karte="gesamt"); g=f.st.gesamtkarte; pruef("Nach der Fahrt in der Gesamtkarte: steht auch in ihren Dateien",len(g.standorte[0]["glas"])==2 and len(g.punkte)<n and "# Glas 2;" in next(Path(f.heim).glob("**/lidar_gesamtkarte.csv")).read_text(encoding="utf-8-sig"),(n,len(g.punkte)))
        f.glas(aktion="loeschen",nr=2); pruef("Eine löschen",[z[0] for z in f.st.glas.stand()["scheiben"]]==[1] and len(g.standorte[0]["glas"])==1); f.glas(aktion="loeschen"); pruef("Alle löschen",not f.st.glas.stand()["scheiben"] and not g.standorte[0]["glas"])
        for d,text in (({"aktion":"loeschen","nr":7},"gibt es nicht mehr"),({"aktion":"linie","a":[0,0],"b":[10,0]},"zwischen 10 cm"),({"aktion":"linie","a":[0,0]},"Zwei Punkte"),({"aktion":"vorne","abstand":9000},"höchstens 4 m"),({"aktion":"ja"},"nicht mehr dort"),({"aktion":"x"},"Unbekannte")):
            try: f.glas(**d); pruef("Abgewiesen: "+text,False)
            except ValueError as e: pruef("Abgewiesen: "+text,text in str(e),e)
    with Fahrt("glasgang") as f:
        z={}
        def h(f):
            if f.t>13 and "nr" not in z:                 # quer im Gang, 4,5 m vor dem Start: falsch
                z["nr"]=f.glas(aktion="linie",a=navigation.zur_spur(f.s.start_lage,[(900,4000)])[0].tolist(),b=navigation.zur_spur(f.s.start_lage,[(2900,3100)])[0].tolist(),karte="gesamt")
            elif "nr" in z and "weg" not in z and f.t>21: z["weit"]=max(q[1] for q in f.s.bahn); f.glas(aktion="loeschen",nr=z["nr"]); z["weg"]=1
        b=f.lauf(h); pruef("Falsche Scheibe quer im Gang: so weit fährt es nicht",z.get("weit",9e9)<3700,z); pruef("  gelöscht: der ganze Gang wird doch noch erfasst",b["deckung"]>=98 and "ganzer Raum" in b["schluss"],b)
if teil("Weitere Räume mit Glas"):
    for name,saat,anzahl in (("glastuer",1,2),("glastuer",3,2),("glasfront",1,2),("glasfront",4,2)):
        with Fahrt(name,saat) as f:
            b=f.lauf(); soll=np.array(f.s.welt.glas); d=[deckt(f.scheiben(),q,60) for q in soll]; pruef(f"{name} {saat}: Scheiben verdeckt, höchstens zweimal angehalten",min(d)>.8 and len(f.scheiben())>=anzahl and len(f.halte)<=2 and len(b["kontakte"])<=1,(d,f.halte,b["kontakte"])); pruef("  ganzer Raum, zurück am Start",b["deckung"]>=98 and b["abstand_start_cm"]<5,b)
if teil("Wo kein Glas ist, merkt es sich keines"):
    for name,saat in (("zimmer",3),("eng",5),("wohnung",2),("schulzimmer",2),("schwarz",7)):
        with Fahrt(name,saat) as f: b=f.lauf(); pruef(f"{name}: keine Scheibe",not f.st.glas.liste and b["deckung"]>=82,(f.scheiben(),b["deckung"]))
if teil("Rückkehr, neuer Startpunkt, weggetragen"):
    with Fahrt("glasgang",knopf=True) as f:
        f.warten(1.5); f.st.freigeben("app",True); f.warten(.4)
        def fahren(x,y,sek):
            for i in range(int(sek/sw.TICK)):
                if i%8==0: f.st.fahren_stufenlos(x,y,"app",None,i==0)
                f.s.tick()
            f.st.stopp_taste("app",None); f.warten(1.2)
        fahren(24,55,2.6); fahren(0,60,3.2); ab=(f.s.x,f.s.y); f.glas(aktion="vorne",abstand=1000); s=f.st.glas.in_gesamtkarte(); vorher=f.in_welt([q for q in f.st.glas.im_fahrzeug()[0][:2]]+[q for q in f.st.glas.im_fahrzeug()[0][2:]],(f.s.x,f.s.y,f.s.a)); pruef("Von Hand gefahren, dann markiert",math.dist(ab,(0,0))>1000 and len(s)==1,ab)
        f.st.rueckkehr_aktion("start","app"); f.warten(1); gestartet=f.st.rueckkehr
        for _ in range(3000):
            f.s.tick()
            if not f.st.rueckkehr: break
        pruef("Rückkehr mit einer Scheibe im Rücken",gestartet and math.dist((f.s.x,f.s.y),(0,0))<80,(f.s.x,f.s.y,f.st.meldung))
        f.st.ausgangsort_setzen("app"); f.warten(1); l=f.st.glas.im_fahrzeug()[0]; nachher=f.in_welt([l[:2],l[2:]],(f.s.x,f.s.y,f.s.a)); pruef("Neuer Startpunkt: Die Scheibe bleibt am gleichen Ort",np.abs(nachher-vorher.reshape(-1,2)).max()<120,(vorher.round(),nachher.round()))
        f.s.x+=900; f.s.y+=2600; f.s.a+=1.1; f.warten(5); pruef("Weggetragen: Die Scheiben sind vergessen",not f.st.glas.liste and any("anderen Ort" in t for t in f.protokoll),f.st.glas.liste)
if teil("Falsch erkannt"):
    with Fahrt("glasgang") as f:
        z={}
        def h(f):
            e=f.st.ek
            if e and f.t>14 and "da" not in z and e["phase"]=="fahren":                        # in der Mitte des Gangs, dem Weg entlang, dort steht nichts
                x,y,a=e.lage(); u=lambda v,q:(x+v*math.sin(a)+q*math.cos(a),y+v*math.cos(a)-q*math.sin(a)); z["da"]=f.st.glas._dazu(u(-500,-300),u(2500,-300),"selbst"); z["t"]=f.t
            elif "da" in z and "weg" not in z and not any(s["nr"]==z["da"] for s in f.st.glas.liste): z["weg"]=f.t-z["t"]
        b=f.lauf(h); pruef("Sieht der LiDAR aus der Nähe hindurch, ist es kein Glas mehr",z.get("weg",99)<8 and any("doch kein Glas" in t for t in f.protokoll),z); pruef("  die Fahrt wird vollständig",b["deckung"]>=98,b["deckung"])
    with Fahrt("glasgang",knopf=True) as f:
        z={}
        def h(f):
            e=f.st.ek
            if e and e["modus"]=="heimweg" and "da" not in z and f.s.y>6000: z["da"]=1; c=f.st.automation.karte_ursprung; a,b=(navigation.zur_spur(f.s.start_lage,[q])[0] for q in ((800,3300),(3000,2300))); f.st.glas._dazu(a,b,"selbst")
        ek.Erkunder.GLAS_MERKEN=True; b=f.lauf(h); pruef("Versperrt eine selbst erkannte Scheibe den Rückweg, gilt sie nicht",z.get("da") and b["abstand_start_cm"]<5 and any("gelten nicht mehr" in t for t in f.protokoll),(z,b["schluss"],b["abstand_start_cm"]))
print(f"\n{'Alles in Ordnung' if not fehler else str(len(fehler))+' Fehler: '+'; '.join(fehler)}"); sys.exit(bool(fehler))
