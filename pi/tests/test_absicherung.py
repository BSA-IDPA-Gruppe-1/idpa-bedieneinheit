"""Not-Stopp, Kollisionsschutz und Verbindungsabbruch in seltenen Abfolgen. Der Regeltakt läuft hier von Hand,
damit zwei Befehle sicher zwischen zwei Takten ankommen."""
import os,sys,time,tempfile
from pathlib import Path
heim=tempfile.mkdtemp(); os.environ["USERPROFILE"]=heim; os.environ["HOME"]=heim
sys.path.insert(0,str(Path(__file__).resolve().parents[1])); sys.dont_write_bytecode=True
import fahrzeug as f, erkundung
fehler=[]
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" else ""),flush=True); fehler.append(n) if not ok else None
erkundung.anschliessen(vars(f)); s=f.Steuerung(sim=True); A=s.automation; seq=[0]
def takte(sek,tun=None,bis=None,still=False):
    e=time.monotonic()+sek
    while time.monotonic()<e:
        if not still: s.kontakt("a")
        if tun: tun()
        time.sleep(0.02); s.takt(0.02)
        if bis and bis(): return True
    return bis is None
def frei(): s.kontakt("a"); s.freigeben("a")
def steht(): return s.links.signal==0 and s.rechts.signal==0 and s.links.soll==0 and s.rechts.soll==0
def vor(neu=False): seq[0]+=1; s.fahren_stufenlos(0,0.7,"a",seq[0],neu)
def welt(vorne): f.SimQuelle.HINDERNISSE=((-0.6,0.6,vorne,vorne+0.1),) if vorne else ()
f.SimQuelle.standort=(-0.45,-0.3,0.0); takte(2,bis=lambda:s.lidar.daten_frisch)
ablauf=A.aktion({"aktion":"speichern","automation":{"name":"Hin","tempo":30,"schritte":[{"art":"warten","s":5},{"art":"fahren","cm":100}]}},"a")
def automation(): frei(); A.aktion({"aktion":"start","id":ablauf},"a"); takte(0.1); assert A.lauf,s.meldung
def erkunden(): frei(); s.erkunden_aktion("start","a"); takte(0.1); assert s.ek,s.meldung

# --- Freigabe: beendet alles, was von selbst fährt, auch wenn dazwischen kein Takt lief ---
for name,start,laeuft in (("Automation",automation,lambda:A.lauf),("Raum erfassen",erkunden,lambda:s.ek)):
    for was,tun in (("Not-Stopp",lambda:s.notstopp("b")),("Freigabe aufheben",lambda:s.sperren("a")),("nochmals freigeben",lambda:None)):
        start(); tun(); frei(); pruef(f"{name}: {was}, sofort wieder freigegeben, fährt nicht weiter",not laeuft() and s.freigegeben and steht(),s.meldung)
        takte(0.1); s.notstopp("a"); takte(0.1)
    start(); s.notstopp("b"); takte(0.1); pruef(f"{name}: Not-Stopp beendet",not laeuft() and not s.freigegeben and steht(),s.meldung)
automation(); s.uebernahme("anfragen","b"); s.uebernahme("antwort","a",True); s.freigeben("b"); pruef("Automation: Übergabe an ein anderes Gerät beendet sie",not A.lauf and steht(),s.meldung)
s.notstopp("a"); takte(0.1)

# --- Stopp-Taste: gilt immer ---
frei(); takte(0.1); s.testfahrt("start",True,"a"); takte(0.4,lambda:s.testfahrt("halten",None,"a")); fuhr=s.links.signal!=0; seq[0]+=1; s.stopp_taste("a",seq[0])
pruef("Stopp beendet auch die Testfahrt",fuhr and steht() and not s.testfahrt_bis); takte(0.1); pruef("  und sie bleibt stehen",steht())
s.testfahrt("start",True,"a"); takte(0.3,lambda:s.testfahrt("halten",None,"a")); s.stopp_taste("b"); pruef("Fremdes Gerät stoppt die Testfahrt nicht",s.testfahrt_bis>0); s.testfahrt("stopp",None,"a")
automation(); s.stopp_taste("a",seq[0]-5); pruef("Verspäteter Stopp beendet die Automation trotzdem",not A.lauf and steht(),s.meldung)
frei(); vor(True); takte(0.3,vor); s.stopp_taste("a",seq[0]-5); pruef("Verspäteter Stopp hält auch von Hand an",steht()); takte(0.15); pruef("  und es fährt ohne neuen Befehl nicht an",steht())
vor(); takte(0.3,vor); pruef("Danach lässt sich weiterfahren",s.links.signal!=0); s.notstopp("a")

# --- Fehler in der Regelschleife: es bleibt nichts übrig, das wieder losfahren könnte ---
def panne():
    o=s.rechts.takt; s.rechts.takt=lambda *a:(_ for _ in ()).throw(RuntimeError("PWM kaputt"))
    try: s.takt(0.02)
    except RuntimeError as e: s._schleifenfehler(e)
    s.rechts.takt=o
welt(None); frei(); vor(True); takte(0.3,vor); fuhr=s.links.signal!=0; panne(); pruef("Fehler beim Fahren: steht, gesperrt",fuhr and steht() and not s.freigegeben,s.meldung)
f.SimQuelle.test_mm=50; bewegt=[False]
def schauen(): bewegt[0]|=not steht()
takte(1,schauen,lambda:s.kollision_sperre); f.SimQuelle.test_mm=None; takte(1,schauen,lambda:not s.kollision_sperre); takte(0.2,schauen); pruef("  auch wenn ein Hindernis kommt und geht",not bewegt[0])
s.tempo_setzen(40,"a"); takte(0.2,schauen); pruef("  auch wenn das Tempo verstellt wird",not bewegt[0])
frei(); takte(0.1); s.testfahrt("start",True,"a"); takte(0.2,lambda:s.testfahrt("halten",None,"a")); panne(); pruef("Fehler in der Testfahrt: Testfahrt beendet",not s.testfahrt_bis and steht())

# --- LiDAR fällt genau vor dem Hindernis aus ---
frei(); f.SimQuelle.test_mm=100; takte(1,bis=lambda:s.kollision_sperre); vor(True); takte(0.3,vor); pruef("Hindernis vorne: vorwärts gesperrt",s.kollision_sperre and steht())
f.SimQuelle.stumm=True; bewegt[0]=False; takte(2,lambda:(vor(),schauen()),lambda:s.kollision_zustand=="inaktiv"); takte(0.5,lambda:(vor(),schauen()))
pruef("LiDAR fällt davor aus: fährt mit gehaltenem Joystick nicht los",s.kollision_zustand=="inaktiv" and not bewegt[0])
seq[0]+=1; s.fahren_stufenlos(0,-0.7,"a",seq[0],False); takte(0.2,lambda:s.fahren_stufenlos(0,-0.7,"a",None,False)); pruef("  rückwärts geht",s.links.soll<0 and s.rechts.soll<0)
s.fahren("stopp","a"); takte(0.1); vor(True); takte(0.3,vor); pruef("  nach dem Loslassen wie beschrieben ohne Schutz fahrbar",s.links.soll>0)
s.fahren("stopp","a"); f.SimQuelle.stumm=False; f.SimQuelle.test_mm=None; takte(3,bis=lambda:s.lidar.daten_frisch and s.kollision_zustand=="frei"); pruef("LiDAR wieder da: Schutz wieder aktiv",s.kollision_zustand=="frei",s.kollision_zustand)

# --- Fahrspur löschen, während es selbst fährt: Sonst wäre der Startpunkt plötzlich hier ---
frei(); s.ausgangsort_setzen("a"); s.spur+= [[0.0,20.0*i] for i in range(1,30)]; s.rueckkehr_aktion("start","a"); n=len(s.spur); s.fahrspur_loeschen("a") if hasattr(s,"fahrspur_loeschen") else s.spur_loeschen()
pruef("Fahrspur löschen während der Rückkehr abgewiesen",s.rueckkehr and len(s.spur)==n,s.meldung); s.notstopp("a"); takte(0.1)
if hasattr(s,"fahrspur_loeschen"): s.fahrspur_loeschen("a")
pruef("  im Stand geht es",len(s.spur)==1)

# --- Verbindung weg ---
frei(); s.kontakt("a"); vor(True); takte(0.3,vor); t=time.monotonic(); takte(2,bis=steht,still=True); pruef("Verbindung weg: steht nach 0,5 s",0.3<time.monotonic()-t<0.65,f"{time.monotonic()-t:.2f} s")
takte(0.2,still=True); vorher=s.signalverlust; seq[0]+=1; s.kontakt("a"); s.fahren_stufenlos(0,0.7,"a",seq[0],False); takte(0.1); pruef("Verbindung wieder da",vorher and not s.signalverlust); s.notstopp("a")
s.laeuft=False
print("FEHLER:",fehler or "keine",flush=True); os._exit(1 if fehler else 0)
