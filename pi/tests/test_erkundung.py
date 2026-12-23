"""«Raum selbst erfassen», Version 2, zusammen mit Automation, Rückkehr und Betriebsbuch.
Fährt mit künstlicher Uhr in simulation/testfahrt.py, dazu der Anschluss an das Programm.
Aufruf: python3 tests/test_erkundung.py          Auswahl, etwa 2 Minuten
        python3 tests/test_erkundung.py alle     alle schwierigen Fälle, etwa 10 Minuten"""
import concurrent.futures,json,os,subprocess,sys,tempfile,time,types
from pathlib import Path
heim=tempfile.mkdtemp(); os.environ["USERPROFILE"]=heim; os.environ["HOME"]=heim
PROJ=Path(__file__).resolve().parent.parent; sys.path[:0]=[str(PROJ),str(PROJ/"simulation")]; sys.dont_write_bytecode=True
import testfahrt

def heim_lauf(art,ab,winkel):
    """Mitten in der Erkundung reisst die Verbindung ab (F02) oder der Akku wird tief: Die Rückkehr übernimmt."""
    import erkundung,fahrspur,sim_welt,heimweg,navigation
    erkundung.SYNCHRON=fahrspur.SYNCHRON=True
    def vorher(sim):
        erkundung.anschliessen(vars(sim.m)); heimweg.time=navigation.time=types.SimpleNamespace(monotonic=sim.uhr.monotonic,sleep=time.sleep,time=time.time)
    sim=sim_welt.Simulation(str(PROJ/"fahrzeug.py"),sim_welt.WELTEN["zimmer"](),tempfile.mkdtemp(),vorher=vorher,vmax=700,zufall=1,lidar_winkel=winkel,signal=(lambda t:t<ab) if art=="funk" else None)
    w=sim.m.konfig.werte; w["rueckkehr_signalverlust"]=art=="funk"; akku=sim.st.akku; stand=akku.stand
    def haken(x):
        if art=="akku" and x.uhr.t-1000>ab: w["heim_akku"]=True; akku.stand=lambda:{**stand(),"prozent":10}
        if x.st.rueckkehr: time.sleep(sim_welt.TICK)          # die Rückkehr rechnet nebenher, darum in echter Zeit
    b=sim.lauf(200,haken=haken); b["texte"]=[x for _,x in sim.texte]; print(json.dumps(b),flush=True); os._exit(0)
if "--heim" in sys.argv: heim_lauf(sys.argv[2],float(sys.argv[3]),float(sys.argv[4]))

fehler=[]
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" else ""),flush=True); fehler.append(n) if not ok else None

# Anschluss: neue Einstellung, alte weg, Abstand ab der Kameraspitze
import fahrzeug as f, erkundung
f.konfig.werte["lidar_front_mm"]=0; erkundung.anschliessen(vars(f)); s=f.Steuerung(sim=True); w=f.konfig.werte     # Steuerung lädt die Einstellungen neu
pruef("Einstellung «Erkundung höchstens» ersetzt die alte","erkunden_max" in f.KONFIG_SCHEMA and "erkunden_standorte" not in f.KONFIG_SCHEMA and "erkunden_standorte" not in w)
s.lidar.vorne_mm=500; pruef("Front nicht gemessen: Abstand zählt ab der geschätzten Kameraspitze",s.lidar.vorne_mm==500-erkundung.FRONT_MM,s.lidar.vorne_mm)
w["lidar_front_mm"]=210; s.lidar.vorne_mm=290; pruef("Front gemessen: nicht doppelt abgezogen",s.lidar.vorne_mm==290,s.lidar.vorne_mm); w["lidar_front_mm"]=0
s.lidar.vorne_mm=100; pruef("Näher als die Kameraspitze gibt 0, nie negativ",s.lidar.vorne_mm==0); s.lidar.vorne_mm=None; pruef("Ohne Messung kein Abstand",s.lidar.vorne_mm is None)
s.laeuft=False

FAHRTEN={"Zimmer":["zimmer"],"Zimmer, LiDAR 21 Grad verdreht":["zimmer","lidar_winkel=-21"],"LiDAR 44 Grad verdreht":["testraum","lidar_winkel=-44"],"Vollgestellt":["eng"],"Langer Gang, 31 m":["langgang"]}
KURZ=("Verbindung alle 25 s für 4 s weg","Verbindung länger als 10 s weg")
FAHRTEN.update((n,a) for n,a in testfahrt.FAELLE.items() if "alle" in sys.argv[1:] or n in KURZ)
with concurrent.futures.ThreadPoolExecutor(max(1,(os.cpu_count() or 2)-1)) as pool:
    laeufe={n:pool.submit(testfahrt.einzeln,str(PROJ/"fahrzeug.py"),a) for n,a in FAHRTEN.items()}
    for n,l in laeufe.items():
        b=l.result()
        if "absturz" in b: pruef(n,False,b["absturz"][-300:]); continue
        info=f"{b['deckung']} %, {len(b['kontakte'])} Kontakte, {b['abstand_start_cm']} cm vom Start, {b['schluss']}"
        if n in ("Verbindung länger als 10 s weg","LiDAR fällt ganz aus"): pruef(n+": hält an",not b["kontakte"],info)
        elif n in ("Glastür","Dinge unter der LiDAR-Ebene","Person läuft durch das Zimmer","LiDAR rutscht nach 15 s um 25 Grad"): pruef(n+": kommt zurück",b["abstand_start_cm"]<15,info)
        else: pruef(n,b["deckung"]>=88 and not b["kontakte"] and b["abstand_start_cm"]<12,info)
HEIM={"Verbindung weg, F02 ein: Erkundung endet, fährt heim":("funk","14","0"),"  auch mit verdrehtem LiDAR":("funk","25","-21"),"Akku tief: Erkundung endet, fährt heim":("akku","4","0")}
ps={n:subprocess.Popen([sys.executable,__file__,"--heim",*a],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True) for n,a in HEIM.items()}
for n,p in ps.items():
    z=(p.communicate()[0].strip().splitlines() or [""])[-1]
    try: b=json.loads(z)
    except ValueError: pruef(n,False,z[-300:]); continue
    pruef(n,"Rückkehr" in b["texte"] and any("Startpunkt erreicht" in x for x in b["texte"]) and b["abstand_start_cm"]<12 and not b["kontakte"],f"{b['abstand_start_cm']} cm vom Start, {len(b['kontakte'])} Kontakte, {b['texte'][-1]}")
print("FEHLER:",fehler or "keine",flush=True); os._exit(1 if fehler else 0)
