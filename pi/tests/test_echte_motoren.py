"""Rückkehr (F02) und Automation mit den Motorwerten vom Fahrzeug (Aufzeichnung vom 23.12.2026) in der Simulation aus simulation/.
Ein Mensch am Joystick fährt durch einen Raum und stösst manchmal an, danach fährt es selbst zurück.
Aufruf: python3 tests/test_echte_motoren.py"""
import json,math,os,random,subprocess,sys,tempfile,time,types
from pathlib import Path
PROJ=Path(__file__).resolve().parents[1]; sys.path[:0]=[str(PROJ),str(PROJ/"simulation")]; sys.dont_write_bytecode=True

def simulation(welt,seed,winkel=0.0):
    import automation,erkundung,fahrspur,heimweg,navigation,sim_welt
    erkundung.SYNCHRON=fahrspur.SYNCHRON=True
    def vorher(sim):
        erkundung.anschliessen(vars(sim.m)); automation.time=heimweg.time=navigation.time=types.SimpleNamespace(monotonic=sim.uhr.monotonic,sleep=time.sleep,time=time.time,strftime=time.strftime,localtime=time.localtime)
    s=sim_welt.Simulation(str(PROJ/"fahrzeug.py"),sim_welt.WELTEN[welt](),tempfile.mkdtemp(),vorher=vorher,vmax=700,zufall=seed,lidar_winkel=winkel)
    for _ in range(70): s.tick()
    s.st.freigeben("app",True); s.st.tempo_setzen(35,"app")
    for _ in range(80): s.tick()
    return s
def selbst(s,laeuft,sek):          # die Wegsuche rechnet in einem eigenen Faden, darum etwa in echter Zeit
    t=s.uhr.t; n=0
    while laeuft() and s.uhr.t<t+sek:
        s.tick(); time.sleep(0.008); n+=1
        if n%5==0: s.st.kontakt("app")
    return s.uhr.t-t
def hand(welt,seed,winkel,sek):
    s=simulation(welt,seed,winkel); st=s.st; import sim_welt; np=sim_welt.np; zufall=random.Random(seed)
    def frei():
        g=np.radians(np.arange(-60,61,5)); d=np.ravel(sim_welt.strahlen(s.feste(),s.x,s.y,s.a+g)); return float((d*np.cos(g))[np.abs(d*np.sin(g))<150].min())
    x0,y0=s.x,s.y; ende=s.uhr.t+sek; joy,bis,dreht,n=(0,0),0,False,0
    while s.uhr.t<ende:
        if n%10==0 and s.uhr.t>=bis:
            if st.rundum.greift and abs(s.vl)+abs(s.vr)<40 and joy[1]>=0: dreht=False; joy=(0,-.8); bis=s.uhr.t+.7      # in einer Ecke: zurücksetzen
            elif not dreht and frei()<650: dreht=True; joy=(zufall.choice((-.9,.9)),0); bis=s.uhr.t+zufall.uniform(.5,1.2)
            else: dreht=False; joy=(zufall.uniform(-.25,.25),.8); bis=s.uhr.t+.2
        if n%5==0: st.fahren_stufenlos(joy[0],joy[1],"app")
        s.tick(); n+=1
    st.fahren("stopp","app")
    for _ in range(40): s.tick()
    weg,k=s.weg/1000,len(s.kontakte); st.rueckkehr_aktion("start","app"); t=selbst(s,lambda:st.rueckkehr,150)
    return {"cm":math.hypot(s.x-x0,s.y-y0)/10,"weg_m":weg,"s":t,"kontakte":len(s.kontakte)-k,"text":st.meldung}
def ablauf(welt,seed):
    s=simulation(welt,seed); st,A=s.st,s.st.automation; aus=[]
    for art,feld,wert in (("drehen","grad",90),("fahren","cm",100),("drehen","grad",-90),("fahren","cm",-50),("drehen","grad",180)):
        x,y,a=s.x,s.y,s.a
        nr=A.aktion({"aktion":"speichern","automation":{"name":"Test","schritte":[{"art":art,feld:wert}],"wiederholen":1,"hindernis":"stopp","tempo":25}},"app"); A.aktion({"aktion":"start","id":nr},"app")
        t=selbst(s,lambda:A.lauf,60)
        ist=math.degrees(s.a-a) if art=="drehen" else ((s.x-x)*math.sin(a)+(s.y-y)*math.cos(a))/10
        aus.append((art,wert,round(ist,1),round(t),st.meldung))
    return {"schritte":aus,"kontakte":len(s.kontakte)}
if "--lauf" in sys.argv:
    a=sys.argv[2:]; print(json.dumps(hand(a[1],int(a[2]),float(a[3]),float(a[4])) if a[0]=="hand" else ablauf(a[1],int(a[2]))),flush=True); os._exit(0)

fehler=[]
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" else ""),flush=True); fehler.append(n) if not ok else None
FAHRTEN=[("zimmer",1,0,15),("schulzimmer",1,0,25),("langgang",2,0,25),("wohnung",2,0,25),("gang",1,0,15),("testraum",3,21,25)]
laeufe=[("hand",*map(str,x)) for x in FAHRTEN]+[("ablauf","testraum","1"),("ablauf","schulzimmer","1")]; offen=list(laeufe); erg={}
while offen or any(isinstance(p,subprocess.Popen) for p in erg.values()):          # höchstens 4 gleichzeitig
    if offen and sum(isinstance(p,subprocess.Popen) for p in erg.values())<4: l=offen.pop(0); erg[l]=subprocess.Popen([sys.executable,__file__,"--lauf",*l],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True); continue
    for l,p in erg.items():
        if isinstance(p,subprocess.Popen) and p.poll() is not None: erg[l]=p.stdout.read().strip().splitlines()[-1:] or [""]
    time.sleep(0.2)
for l in laeufe:
    try: b=json.loads(erg[l][0])
    except ValueError: pruef(" ".join(l),False,erg[l][0][-300:]); continue
    if l[0]=="hand": pruef(f"Von Hand durch «{l[1]}», LiDAR {l[3]}° verdreht: findet zurück",b["cm"]<=12 and "erreicht" in b["text"] and b["kontakte"]<=1,f"{b['weg_m']:.0f} m gefahren, zurück in {b['s']:.0f} s, {b['cm']:.0f} cm vom Start, {b['kontakte']} Kontakte, {b['text']}")
    else:
        for art,soll,ist,t,text in b["schritte"]: pruef(f"Automation in «{l[1]}»: {art} {soll}",abs(ist-soll)<=6,f"{ist} in {t} s, {text}")
print("FEHLER:",fehler or "keine",flush=True); os._exit(1 if fehler else 0)
