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
    """Mitten in der Erkundung reisst die Verbindung ab oder der Akku wird tief. art: allein (macht ohne App fertig), funk (das ist
    ausgeschaltet, F02 fährt zurück), akku oder stopp (jemand bricht ab)."""
    import automation,erkundung,fahrspur,sim_welt,heimweg,navigation
    erkundung.SYNCHRON=fahrspur.SYNCHRON=navigation.SYNCHRON=True; sim_welt.RECHENZEIT.update(vorbereiten=0.3,_fahrer_bauen=0.6,_nachmessen=1.2)
    def vorher(sim):
        erkundung.anschliessen(vars(sim.m)); faeden=sim_welt.faeden(sim.uhr)
        for m in (heimweg,automation): m.threading=faeden
        for m in (heimweg,automation,navigation): m.time=sim.uhr
    sim=sim_welt.Simulation(str(PROJ/"fahrzeug.py"),sim_welt.WELTEN["zimmer" if art in ("allein","stopp") else "keller"](),tempfile.mkdtemp(),vorher=vorher,zufall=1,lidar_winkel=winkel,signal=None if art in ("akku","stopp") else (lambda t:t<ab))
    w=sim.m.konfig.werte; w["weiter_ohne_app"]=art!="funk"; w["rueckkehr_signalverlust"]=art=="funk"; akku=sim.st.akku; stand=akku.stand; weg=[]
    def haken(x):
        if art=="akku" and x.uhr.t-1000>ab: w["heim_akku"]=True; akku.stand=lambda:{**stand(),"prozent":10}
        if art=="stopp" and x.uhr.t-1000>ab and x.st.ek: weg.append((round(x.weg/1000,1),len(x.st.gesamtkarte.standorte))); x.st.erkunden_aktion("stopp",x.st.aktiver_client)
    b=sim.lauf(400,haken=haken)
    for _ in range(700): sim.tick()
    b=dict(sim.bericht(sim.st.meldung),texte=[x for _,x in sim.texte],frei=sim.st.freigegeben,weg=weg,karten=sorted(x.suffix for x in sim.m.ablage_ordner().glob("raumkarte_*"))); print(json.dumps(b),flush=True); os._exit(0)
def zwei_fahrten(art):
    """Zwei Fahrten nacheinander im gleichen Programm. luft: zuerst mit den Rädern in der Luft. boden: zuerst auf Teppich, dann auf glattem Boden."""
    import erkundung,fahrspur,sim_welt,navigation
    erkundung.SYNCHRON=fahrspur.SYNCHRON=navigation.SYNCHRON=True
    sim=sim_welt.Simulation(str(PROJ/"fahrzeug.py"),sim_welt.WELTEN["zimmer"](),tempfile.mkdtemp(),vorher=lambda x:erkundung.anschliessen(vars(x.m)),zufall=3); aus=[]
    for nr in (0,1):
        if art=="boden": sim.boden=((1.6,0.8,2.2,0.7),(0.8,1.2,0.8,1.3))[nr]
        elif nr==0: sim.echter_motor=lambda l,r:(0.0,0.0)
        else: del sim.echter_motor
        tempo=[0.0]; b=sim.lauf(300,haken=lambda x:tempo.__setitem__(0,max(tempo[0],abs(x.vl+x.vr)/2))); aus.append(dict(b,tempo=round(tempo[0])))
    print(json.dumps(aus),flush=True); os._exit(0)
if "--zwei" in sys.argv: zwei_fahrten(sys.argv[2])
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
        if n=="LiDAR fällt ganz aus": pruef(n+": hält an",not b["kontakte"],info)
        elif n in ("Glastür","Dinge unter der LiDAR-Ebene","Person läuft durch das Zimmer","LiDAR rutscht nach 15 s um 25 Grad"): pruef(n+": kommt zurück",b["abstand_start_cm"]<15,info)
        else: pruef(n,b["deckung"]>=88 and not b["kontakte"] and b["abstand_start_cm"]<12,info)
HEIM={"Verbindung weg: misst allein fertig und kommt zurück":("allein","9","0"),"Verbindung weg, F02 ein, Weiterfahren aus: Erkundung endet, fährt heim":("funk","30","0"),"  auch mit verdrehtem LiDAR":("funk","40","-21"),"Akku tief: Erkundung endet, fährt heim":("akku","20","0"),"Früh abgebrochen: Karte ist trotzdem gespeichert":("stopp","15","0")}
ps={n:subprocess.Popen([sys.executable,__file__,"--heim",*a],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True) for n,a in HEIM.items()}
for n,p in ps.items():
    z=(p.communicate()[0].strip().splitlines() or [""])[-1]
    try: b=json.loads(z)
    except ValueError: pruef(n,False,z[-300:]); continue
    da=b["abstand_start_cm"]<12 and not b["kontakte"]; info=f"{b['abstand_start_cm']} cm vom Start, {len(b['kontakte'])} Kontakte, {b['deckung']} % erfasst, {b['schluss']}"
    if HEIM[n][0]=="stopp": pruef(n,b["karten"]==[".csv",".dxf",".pdf",".png",".svg"] and "Gesamtkarte gespeichert" in " ".join(b["texte"]+[b["schluss"]]),(b["weg"],b["karten"],b["schluss"])); continue
    if HEIM[n][0]=="allein": pruef(n,da and "ganzer Raum erfasst" in b["schluss"] and "Freigabe aufgehoben" in b["schluss"] and not b["frei"] and b["deckung"]>=88,info)
    else: pruef(n,da and "Rückkehr" in b["texte"] and any("Startpunkt erreicht" in x for x in b["texte"]),info)
for art,n in (("luft","Zuerst mit den Rädern in der Luft: bricht mit Hinweis ab, danach fährt es normal"),("boden","Vom Teppich auf glatten Boden: fährt nicht zu schnell los")):
    z=(subprocess.run([sys.executable,__file__,"--zwei",art],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True).stdout.strip().splitlines() or [""])[-1]
    try: a,b=json.loads(z)
    except ValueError: pruef(n,False,z[-300:]); continue
    erst="bewegt sich nicht" in a["schluss"] if art=="luft" else "erfasst" in a["schluss"]
    pruef(n,erst and "ganzer Raum erfasst" in b["schluss"] and b["tempo"]<700 and not b["kontakte"] and b["deckung"]>=88 and b["abstand_start_cm"]<12,f"{a['schluss'][:70]} | {b['tempo']} mm/s, {b['deckung']} %, {b['abstand_start_cm']} cm vom Start")
print("FEHLER:",fehler or "keine",flush=True); os._exit(1 if fehler else 0)
