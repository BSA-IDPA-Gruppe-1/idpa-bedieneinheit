"""Der LiDAR sitzt verdreht auf dem Fahrzeug (gemessen wurden schon 21° und 44°): Rückkehr und Automation müssen das selbst merken,
die Einstellung «LiDAR Ausrichtung» korrigieren und danach genau fahren. Simulation mit den Motorwerten vom Fahrzeug, siehe
test_echte_motoren.py. Aufruf: python3 tests/test_ausrichtung.py [Name eines Falls]"""
import json,math,os,random,subprocess,sys,time
from pathlib import Path
quelle=Path(__file__).with_name("test_echte_motoren.py"); exec(quelle.read_text(encoding="utf-8").split('if "--lauf" in sys.argv')[0])

def halt(s,n=60):
    for _ in range(n): s.tick()
def offset(s): return s.m.konfig["lidar_offset"]
def starten(s,*schritte,hindernis="stopp"):
    A=s.st.automation; nr=A.aktion({"aktion":"speichern","automation":{"name":"Test","schritte":list(schritte),"wiederholen":1,"hindernis":hindernis,"tempo":25}},"app"); A.aktion({"aktion":"start","id":nr},"app")
def strecke(s,x,y,a): return ((s.x-x)*math.sin(a)+(s.y-y)*math.cos(a))/10,((s.x-x)*math.cos(a)-(s.y-y)*math.sin(a))/10       # vor, seitlich in cm
def lenken(s,x,y,bis,sek=20):
    st,n,ende=s.st,0,s.uhr.t+sek
    while not bis() and s.uhr.t<ende:
        if n%5==0: st.fahren_stufenlos(x,y,"app")
        s.tick(); n+=1
    st.fahren("stopp","app"); halt(s,50)
def zurueck(s,sek=150,unterwegs=None):
    st=s.st; st.rueckkehr_aktion("start","app")
    def laeuft():
        if unterwegs: unterwegs()
        return st.rueckkehr
    selbst(s,laeuft,sek)

def rueckkehr(welt,seed,winkel):
    s=simulation(welt,int(seed),float(winkel)); x0,y0=s.x,s.y; st=s.st; import sim_welt; np=sim_welt.np; z=random.Random(int(seed)); joy,bis,dreht,n=(0,0),0,False,0; ende=s.uhr.t+20
    def frei():
        g=np.radians(np.arange(-60,61,5)); d=np.ravel(sim_welt.strahlen(s.feste(),s.x,s.y,s.a+g)); return float((d*np.cos(g))[np.abs(d*np.sin(g))<150].min())
    while s.uhr.t<ende:
        if n%10==0 and s.uhr.t>=bis:
            if st.rundum.greift and abs(s.vl)+abs(s.vr)<40 and joy[1]>=0: dreht=False; joy=(0,-.8); bis=s.uhr.t+.7      # in einer Ecke: zurücksetzen
            elif not dreht and frei()<650: dreht=True; joy=(z.choice((-.9,.9)),0); bis=s.uhr.t+z.uniform(.5,1.2)
            else: dreht=False; joy=(z.uniform(-.25,.25),.8); bis=s.uhr.t+.2
        if n%5==0: st.fahren_stufenlos(joy[0],joy[1],"app")
        s.tick(); n+=1
    st.fahren("stopp","app"); halt(s,40); k=len(s.kontakte); zurueck(s); cm=math.hypot(s.x-x0,s.y-y0)/10
    return [("findet zurück",cm<=12 and "erreicht" in st.meldung and len(s.kontakte)-k<=1,f"{cm:.0f} cm vom Start, {len(s.kontakte)-k} Kontakte, {st.meldung}"),("Einstellung stimmt",abs(offset(s)-float(winkel))<=3,f"{offset(s)}°")]
def ablauf_genau(welt,seed,winkel):
    s=simulation(welt,int(seed),float(winkel)); st,A=s.st,s.st.automation; aus=[]
    for art,feld,wert in (("drehen","grad",90),("fahren","cm",100),("drehen","grad",-90),("fahren","cm",-40)):
        x,y,a=s.x,s.y,s.a; starten(s,{"art":art,feld:wert}); selbst(s,lambda:A.lauf,60); vor,seite=strecke(s,x,y,a); ist=math.degrees(s.a-a) if art=="drehen" else vor
        aus.append((f"{art} {wert}",abs(ist-wert)<=6 and (art=="drehen" or abs(seite)<=20) and "fertig" in st.meldung,f"{ist:.1f}, {st.meldung}"))
    return aus+[("Einstellung stimmt",abs(offset(s)-float(winkel))<=3,f"{offset(s)}°"),("stösst nicht an",not s.kontakte,len(s.kontakte))]
def verrutscht_rueckkehr():
    s=simulation("schulzimmer",1); x0,y0,a0=s.x,s.y,s.a; lenken(s,0,.8,lambda:math.hypot(s.x-x0,s.y-y0)>2600); st=s.st
    def stoss():
        if not s.lidar_winkel and math.hypot(s.x-x0,s.y-y0)<2100: s.lidar_winkel=30.0
    zurueck(s,150,stoss); cm=math.hypot(s.x-x0,s.y-y0)/10
    return [("verrutscht um 30° während der Rückkehr: kommt an oder bricht ab, ohne anzustossen",s.lidar_winkel==30 and not s.kontakte and not st.rueckkehr and (cm<=15 or "abgebrochen" in st.meldung),f"{cm:.0f} cm vom Start, {offset(s)}°, {st.meldung}")]
def verrutscht_automation():
    s=simulation("schulzimmer",1); A=s.st.automation; x,y,a=s.x,s.y,s.a; starten(s,{"art":"fahren","cm":60},{"art":"warten","s":2},{"art":"fahren","cm":100})
    def laeuft():
        if A.lauf and A.lauf["i"]==1: s.lidar_winkel=30.0
        return A.lauf
    selbst(s,laeuft,90); vor,seite=strecke(s,x,y,a)
    return [("verrutscht um 30° während der Automation: korrigiert unterwegs",s.lidar_winkel==30 and abs(offset(s)-30)<=3 and not s.kontakte,f"{offset(s)}°, {vor:.0f} cm vor, {seite:.0f} cm seitlich, {s.st.meldung}")]
def ruhig():
    """Lange von Hand, mit Kurven und Stössen: Ein richtig sitzender LiDAR darf nie verstellt werden."""
    aus=[]
    for welt,seed in (("wohnung","4"),("langgang","5")):
        s=simulation(welt,int(seed)); st=s.st; import sim_welt; np=sim_welt.np; z=random.Random(int(seed)); joy,bis,dreht,n=(0,0),0,False,0; ende=s.uhr.t+45; anders=0
        def frei():
            g=np.radians(np.arange(-60,61,5)); d=np.ravel(sim_welt.strahlen(s.feste(),s.x,s.y,s.a+g)); return float((d*np.cos(g))[np.abs(d*np.sin(g))<150].min())
        while s.uhr.t<ende:
            if n%10==0 and s.uhr.t>=bis:
                r=z.random()
                if not dreht and frei()<450: dreht=True; joy=(z.choice((-.9,.9)),0) if r<.6 else (z.uniform(-.4,.4),-.7); bis=s.uhr.t+z.uniform(.5,1.2)
                elif r<.03: joy=(0,0); bis=s.uhr.t+1.2
                else: dreht=False; joy=(z.uniform(-.5,.5),.8); bis=s.uhr.t+.2
            if n%5==0: st.fahren_stufenlos(joy[0],joy[1],"app")
            s.tick(); n+=1; anders+=offset(s)!=0
        aus.append((f"{s.weg/1000:.0f} m von Hand durch «{welt}» mit richtigem LiDAR: nichts verstellt",not anders and s.weg>5000,f"{offset(s)}°"))
    return aus
def aufnahme():
    s=simulation("schulzimmer",1,44.0); st,A=s.st,s.st.automation; x0,y0,a0=s.x,s.y,s.a; A.aktion({"aktion":"aufnahme_start","name":"Weg"},"app"); lenken(s,0,.7,lambda:time.sleep(.006) or math.hypot(s.x-x0,s.y-y0)>1500); ziel=(s.x,s.y); ende=s.uhr.t+3; selbst(s,lambda:s.uhr.t<ende,3)       # die Ortung rechnet in echter Zeit
    st.kontakt("app"); nr=A.aktion({"aktion":"aufnahme_stopp"},"app"); halt(s); s.x,s.y,s.a=x0,y0,a0; st.kontakt("app"); st.ausgangsort_setzen("app")
    for i in range(80):
        s.tick(); i%5 or st.kontakt("app")
    A.aktion({"aktion":"strecke_start","id":nr,"tempo":25},"app"); selbst(s,lambda:A.lauf,90); cm=math.hypot(s.x-ziel[0],s.y-ziel[1])/10
    return [("Strecke mit 44° verdrehtem LiDAR aufgenommen und abgefahren",cm<=15 and "fertig" in st.meldung and not s.kontakte,f"{cm:.0f} cm neben dem Ziel, {offset(s)}°, {st.meldung}")]
def aufgebockt():
    s=simulation("zimmer",1); s.bewegen=lambda:None; A=s.st.automation; x,y=s.x,s.y; starten(s,{"art":"fahren","cm":50}); t=selbst(s,lambda:A.lauf,60); text=s.st.meldung
    aus=[("Aufgebockt: Automation endet von selbst mit einer Meldung, nichts verstellt",A.lauf is None and offset(s)==0 and t<60,f"{t:.0f} s, {text}")]
    s.st.notstopp("app"); halt(s); aus.append(("  Not-Stopp und Stand danach",not s.st.freigegeben and s.st.links.signal==0)); return aus
def festgefahren():
    """Etwas, das der LiDAR nicht sieht, hält das Fahrzeug fest: Es darf nicht weiter Gas geben. Danach geht es normal weiter."""
    s=simulation("schulzimmer",1); st,A=s.st,s.st.automation; starten(s,{"art":"fahren","cm":40}); selbst(s,lambda:A.lauf,40); frei=s.bewegen; s.bewegen=lambda:None; aus=[]
    for art,feld,wert in (("fahren","cm",60),("drehen","grad",90)):
        starten(s,{"art":art,feld:wert}); t=selbst(s,lambda:A.lauf,40); aus.append((f"Steckt fest beim {art}: bricht ab",t<9 and "steckt fest" in st.meldung and not s.kontakte,f"{t:.0f} s, {st.meldung}")); halt(s,150); st.kontakt("app"); st.freigeben("app")
    s.bewegen=frei; x,y,a=s.x,s.y,s.a; starten(s,{"art":"fahren","cm":60}); selbst(s,lambda:A.lauf,40); vor=strecke(s,x,y,a)[0]; aus.append(("  wieder frei: der nächste Ablauf fährt",abs(vor-60)<=6 and "fertig" in st.meldung,f"{vor:.0f} cm, {st.meldung}"))
    for i in range(2):                               # abbrechen und 3 s später in die gleiche Richtung neu starten
        starten(s,{"art":"fahren","cm":-50}); selbst(s,lambda:A.lauf and abs(st.links.ist)<.1,20); fuhr=bool(A.lauf); A.aktion({"aktion":"stopp"},"app"); halt(s,150); st.kontakt("app"); st.freigeben("app")
        aus.append((f"Abgebrochen und neu gestartet ({i+1}): hält sich nicht für festgefahren",fuhr))
    return aus
def eng():
    s=simulation("eng",1,21.0); A=s.st.automation; starten(s,{"art":"fahren","cm":30}); selbst(s,lambda:A.lauf,60)
    return [("Enger Ort: stösst beim Einmessen nicht an",not s.kontakte,f"{offset(s)}°, {s.st.meldung}")]
def einstellung():
    s=simulation("schulzimmer",1,20.0); st=s.st; x0,y0,a0=s.x,s.y,s.a; st.fahrspur.ausrichtung.dazu=lambda *a:None; lenken(s,0,.8,lambda:math.hypot(s.x-x0,s.y-y0)>1500)       # Messung aus: nur die Einstellung
    vor=list(st.spur_pose); st.konfig_aendern({"werte":{"lidar_offset":20}},"app"); st.kontakt("app"); halt(s,60); nach=st.spur_pose; zu=math.dist(vor[:2],nach[:2]); w=math.degrees(nach[2]-vor[2])
    zurueck(s); cm=math.hypot(s.x-x0,s.y-y0)/10
    return [("Von Hand eingestellt, mitten in der Fahrt: Ort bleibt, Blickrichtung dreht mit",offset(s)==20 and zu<60 and abs(abs(w)-20)<4,f"{zu:.0f} mm, {w:.0f}°"),("  danach findet es zurück",cm<=15 and "erreicht" in st.meldung,f"{cm:.0f} cm, {st.meldung}")]

FAELLE=["rueckkehr zimmer 2 44","rueckkehr testraum 3 -44","rueckkehr wohnung 2 21","ablauf_genau schulzimmer 1 44","ablauf_genau testraum 1 -44","ablauf_genau testraum 1 0","verrutscht_rueckkehr","verrutscht_automation","ruhig","aufnahme","aufgebockt","festgefahren","eng","einstellung"]
if "--lauf" in sys.argv:
    a=sys.argv[sys.argv.index("--lauf")+1:]; print("ERG"+json.dumps(globals()[a[0]](*a[1:])),flush=True); os._exit(0)
fehler=[]
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" else ""),flush=True); fehler.append(n) if not ok else None
offen=[l for l in FAELLE if len(sys.argv)<2 or sys.argv[1] in l]; laufend=[]
while offen or laufend:                              # höchstens 3 gleichzeitig
    if offen and len(laufend)<3: l=offen.pop(0); laufend.append((l,subprocess.Popen([sys.executable,__file__,"--lauf",*l.split()],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True))); continue
    for l,p in list(laufend):
        if p.poll() is None: continue
        laufend.remove((l,p)); text=p.stdout.read(); zeile=next((z for z in text.splitlines() if z.startswith("ERG")),None)
        if zeile is None: pruef(l,False,text[-500:]); continue
        for n,ok,*info in json.loads(zeile[3:]): pruef((l.replace("_"," ")+"°: " if len(l.split())>1 else "")+n,ok,info[0] if info else "")
    time.sleep(0.2)
print("FEHLER:",fehler or "keine",flush=True); os._exit(1 if fehler else 0)
