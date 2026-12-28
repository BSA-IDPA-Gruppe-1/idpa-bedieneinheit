"""Kollisionsschutz rundum: hinten, Vorderräder, Drehen, Anteile des Fahrbefehls, Hindernismodus, LiDAR-Ausfall.
Der Regeltakt läuft von Hand, die Umgebung liefert der simulierte LiDAR."""
import json,math,os,sys,time,tempfile
from pathlib import Path
heim=tempfile.mkdtemp(); os.environ["USERPROFILE"]=heim; os.environ["HOME"]=heim
sys.path.insert(0,str(Path(__file__).resolve().parents[1])); sys.dont_write_bytecode=True
import fahrzeug as f, erkundung
fehler=[]
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" else ""),flush=True); fehler.append(n) if not ok else None
erkundung.anschliessen(vars(f)); s=f.Steuerung(sim=True); R=s.rundum; seq=[0]
def takte(sek,tun=None,bis=None):
    e=time.monotonic()+sek
    while time.monotonic()<e:
        s.kontakt("a"); tun and tun(); time.sleep(0.02); s.takt(0.02)
        if bis and bis(): return True
    return bis is None
def welt(*kisten): f.SimQuelle.HINDERNISSE=kisten; takte(0.35)
def fahr(x,y,sek=0.5):
    """Joystick halten, gibt (vorwärts, drehen) am Regler zurück."""
    s.fahren("stopp","a"); takte(0.2); n=[True]
    def tun(): seq[0]+=1; s.fahren_stufenlos(x,y,"a",seq[0],n[0]); n[0]=False
    takte(sek,tun); l,r=s.links.soll,s.rechts.soll; s.fahren("stopp","a"); takte(0.1); return (l+r)/2,(l-r)/2
def zu(): return s.kollision_stand()["rundum"]["gesperrt"]
f.SimQuelle.standort=(0.0,0.5,0.0); takte(2,bis=lambda:s.lidar.daten_frisch); s.kontakt("a"); s.freigeben("a"); s.tempo_setzen(40,"a")
def kiste(x,y,b=0.5,t=0.1): return (x-b/2,x+b/2,0.5+y,0.5+y+t)     # Mitte x, nahe Kante y (m ab LiDAR), Breite, Tiefe

welt(); pruef("Freier Raum: nichts gesperrt",zu()==[],zu()); pruef("  alle Richtungen fahren",fahr(0,.7)[0]>0 and fahr(0,-.7)[0]<0 and fahr(.7,0)[1]>0 and fahr(-.7,0)[1]<0)

# --- Hinten ---
welt(kiste(0,-0.55)); v=s.kollision_stand()["rundum"]; pruef("Hinten 30 cm frei: fährt rückwärts, Abstand ab Heck stimmt",zu()==[] and fahr(0,-.7)[0]<0 and abs(v["hinten_mm"]-300)<30,v["hinten_mm"])
welt(kiste(0,-0.35)); pruef("Hinten 10 cm: rückwärts gesperrt",zu()==["zurueck"],zu()); pruef("  steht beim Rückwärtsfahren",fahr(0,-.7)==(0,0))
pruef("  vorwärts bleibt frei",fahr(0,.7)[0]>0); a=fahr(.7,0); b=fahr(-.7,0); pruef("  drehen bleibt frei",a[1]>0 and b[1]<0,(a,b)); pruef("  vorne gilt nicht als gesperrt",s.kollision_zustand=="frei" and not s.kollision_sperre)
d=fahr(.7,-.7); pruef("  rückwärts und lenken: nur das Drehen bleibt",d[0]==0 and d[1]!=0,d)
welt(kiste(0,-0.41)); pruef("  Hysterese: 16 cm bleibt gesperrt",zu()==["zurueck"],s.kollision_stand()["rundum"]["hinten_mm"]); welt(kiste(0,-0.46)); pruef("  ab 17 cm wieder frei",zu()==[],s.kollision_stand()["rundum"]["hinten_mm"])
welt(kiste(0.1,-0.20,0.05,0.05)); pruef("Hinter dem rechten Rad: rückwärts gesperrt","zurueck" in zu(),zu())

# --- Während der Fahrt ---
welt(); s.fahren("stopp","a"); takte(0.1); n=[True]
def rueck(): seq[0]+=1; s.fahren_stufenlos(0,-.7,"a",seq[0],n[0]); n[0]=False
takte(0.4,rueck); fuhr=s.links.signal!=0; f.SimQuelle.HINDERNISSE=(kiste(0,-0.30),); t=time.monotonic(); ok=takte(1,rueck,lambda:s.links.signal==0 and s.rechts.signal==0); t=time.monotonic()-t
pruef("Hindernis taucht hinten auf: hält sofort, ohne neuen Befehl",fuhr and ok and t<0.35,f"{t:.2f} s"); f.SimQuelle.HINDERNISSE=(); s.fahren("stopp","a"); takte(0.3)

# --- Vorderräder ---
welt(kiste(0.11,0.28,0.03,0.05)); pruef("Vor dem rechten Vorderrad: vorwärts gesperrt","vor" in zu(),(zu(),s.kollision_stand()["rundum"]["vorne_mm"])); pruef("  steht vorwärts, rückwärts geht",fahr(0,.7)[0]==0 and fahr(0,-.7)[0]<0)
welt((-0.4,-0.14,0,2),(0.14,0.4,0,2)); pruef("Durchgang 28 cm breit: vorwärts und rückwärts bleiben frei",not {"vor","zurueck"}&set(zu()),zu()); pruef("  fährt hindurch",fahr(0,.7)[0]>0 and fahr(0,-.7)[0]<0); pruef("  drehen ist dort gesperrt",{"links","rechts"}<=set(zu()) and fahr(.7,0)==(0,0) and fahr(-.7,0)==(0,0),zu())
k=fahr(.2,.7); pruef("  leicht lenken bleibt möglich",k[0]>0 and k[1]>0,k)

# --- Drehen: nur die Seite, auf der etwas anstösst ---
def ecke(grad,mm,g=0.03): x,y=math.sin(math.radians(grad))*mm/1000,math.cos(math.radians(grad))*mm/1000; return (x-g/2,x+g/2,0.5+y-g/2,0.5+y+g/2)
# Umriss ohne Messrauschen: zwei Punkte knapp neben Kamera oder Heck, jede Seite für sich
def stoesst(grad,mm): p=[(math.sin(math.radians(grad+k))*mm,math.cos(math.radians(grad+k))*mm) for k in (-.4,0,.4)]; return tuple(n for n,w in (("links",-1),("rechts",1)) if R._anstossen(p,w*math.radians(30)))
for wo,grad,mm,soll in (("Vorne rechts neben der Kamera",21.5,260,("rechts",)),("Vorne links neben der Kamera",-21.5,260,("links",)),("Hinten rechts neben dem Heck",148,183,("links",)),("Hinten links neben dem Heck",-148,183,("rechts",)),("Dicht neben dem rechten Rad",75,150,("links","rechts"))):
    g=stoesst(grad,mm); pruef(f"{wo}: gesperrt ist Drehen nach {' und '.join(soll)}",g==soll,g)
welt(ecke(148,183,0.02)); ok=takte(2,bis=lambda:"links" in zu() and "rechts" not in zu()); pruef("Hinten rechts, mit LiDAR gemessen: nur Drehen nach links gesperrt",ok,zu()); x,y=fahr(.7,0),fahr(-.7,0); pruef("  dreht nach rechts, nicht nach links",x[1]>0 and y==(0,0),(x,y))
welt(ecke(90,400)); pruef("Seitlich 40 cm weg: nichts gesperrt",zu()==[],zu())

# --- Rundum zu: Hindernismodus hilft, danach gilt der Schutz wieder ---
welt((-0.5,0.5,0.8,0.9),(-0.5,0.5,0.2,0.28),(-0.3,-0.14,0,1),(0.14,0.3,0,1)); pruef("Eingeklemmt: alles gesperrt",set(zu())=={"vor","zurueck","links","rechts"},zu())
s.hindernismodus(True,"a"); takte(0.1); pruef("Hindernismodus hebt alles auf",zu()==[] and fahr(0,-.7)[0]<0,zu()); s.hindernismodus(False,"a"); takte(0.3); pruef("  danach wieder gesperrt",len(zu())==4,zu())

# --- LiDAR fällt aus ---
welt(kiste(0,-0.32)); s.fahren("stopp","a"); takte(0.1); n[0]=True; takte(0.3,rueck); steht=s.links.signal==0; f.SimQuelle.stumm=True; los=[False]
def schau(): rueck(); los[0]|=s.links.signal!=0
takte(1.2,schau); pruef("LiDAR fällt hinten am Hindernis aus: fährt mit gehaltenem Joystick nicht los",steht and s.kollision_zustand=="inaktiv" and not los[0])
s.fahren("stopp","a"); takte(0.2); pruef("  nach dem Loslassen wie ohne LiDAR",zu()==[]); f.SimQuelle.stumm=False; takte(2,bis=lambda:"zurueck" in zu()); pruef("  LiDAR wieder da: Schutz wieder da","zurueck" in zu())

# --- Einstellung ---
f.konfig.werte["schutz_rundum"]=False; takte(0.1); pruef("Ausgeschaltet: wie bisher nur vorne",s.kollision_stand()["rundum"] is None and fahr(0,-.7)[0]<0); f.konfig.werte["schutz_rundum"]=True; takte(0.3); pruef("Eingeschaltet: sperrt wieder","zurueck" in zu())
vorher=s.kollision_stand()["rundum"]["hinten_mm"]; f.konfig.werte["lidar_heck_mm"]=200; takte(0.3); pruef("Gemessenes Heck zählt",30<vorher-s.kollision_stand()["rundum"]["hinten_mm"]<75,s.kollision_stand()["rundum"]["hinten_mm"]); f.konfig.werte["lidar_heck_mm"]=0
pruef("Ab Werk eingeschaltet",f.KONFIG_SCHEMA["schutz_rundum"][0] is True)

# --- Automation bleibt unverändert: prüft selbst ---
welt(kiste(0,-0.35)); s._rk_setzen(-0.3,-0.3); pruef("Eigene Fahrten setzen den Regler weiterhin selbst",s.links.soll<0 and s.rechts.soll<0); s._rk_setzen(0,0)
t=time.perf_counter(); [setattr(R,"nr",None) or R.takt(True) for _ in range(50)]; t=(time.perf_counter()-t)/50*1000; pruef("Rechenzeit pro Umdrehung klein",t<12,f"{t:.1f} ms")
j=json.dumps(s.status("a")["kollision"]); pruef("Zustand für die App lesbar",'"rundum"' in j,j[:200])
print("FEHLER:",fehler or "keine"); os._exit(bool(fehler))
