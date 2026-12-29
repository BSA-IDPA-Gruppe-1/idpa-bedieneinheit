"""Automation: Prüfung der Abläufe, Speichern, Fahren und Drehen mit Nachmessen, Hindernisse, alle Abbruchwege.
Das simulierte Fahrzeug fährt nur 85 % und dreht nur 70 % von dem, was die Reglersignale erwarten lassen."""
import json,math,os,sys,tempfile,threading,time
from pathlib import Path
heim=tempfile.mkdtemp(); os.environ["USERPROFILE"]=heim; os.environ["HOME"]=heim
PROJ=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(PROJ)); sys.dont_write_bytecode=True
import automation as au
import fahrzeug as f
fehler=[]
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" else ""),flush=True); fehler.append(n) if not ok else None
def falsch(daten):
    try: au.pruefen(daten); return None
    except ValueError as e: return str(e)
S=lambda art,**w:dict(art=art,**w)
def ablauf(*s,**w): return dict({"name":"Test","schritte":list(s),"tempo":30},**w)

# --- Prüfung der Eingaben ---
pruef("Gültiger Ablauf",au.pruefen(ablauf(S("fahren",cm=50)))=={"name":"Test","schritte":[{"art":"fahren","cm":50}],"wiederholen":1,"hindernis":"warten","tempo":30})
for n,d in {"kein Name":dict(ablauf(S("foto")),name=" "),"keine Schritte":ablauf(),"unbekannte Art":ablauf(S("fliegen")),"zu weit":ablauf(S("fahren",cm=900)),
            "Null":ablauf(S("drehen",grad=0)),"Text statt Zahl":ablauf(S("warten",s="3")),"leer":ablauf(S("warten",s=None)),"NaN":ablauf(S("warten",s=float("nan"))),
            "31 Schritte":ablauf(*[S("foto")]*31),"Rückkehr in der Mitte":ablauf(S("rueckkehr"),S("foto")),"Rückkehr mit Durchgängen":ablauf(S("foto"),S("rueckkehr"),wiederholen=2),
            "Tempo 90 %":ablauf(S("foto"),tempo=90),"Hindernis":ablauf(S("foto"),hindernis="egal"),"keine Liste":{"name":"x","schritte":"foto"},"kein Objekt":[]}.items():
    pruef("Abgewiesen: "+n,falsch(d) is not None,falsch(d))

# --- Fahrzeug in der Simulation, mit Fahrfehlern ---
s=f.Steuerung(sim=True); A=s.automation
wahr=[-0.45,-0.3,0.0]; f.SimQuelle.standort=tuple(wahr); WEG,DREH=0.85,0.70; an=[True]; still=[True]
def boden():
    alt=tuple(s.fahrspur.modell_pose)
    while an[0]:
        time.sleep(0.01); neu=tuple(s.fahrspur.modell_pose)
        dx,dy,da=f.pose_differenz(alt,neu); alt=neu
        wahr[2]+=DREH*math.degrees(da); w=math.radians(wahr[2])
        wahr[0]+=WEG*dy*math.sin(w)/1000; wahr[1]+=WEG*dy*math.cos(w)/1000; f.SimQuelle.standort=tuple(wahr)
def app():
    while an[0]:
        if still[0]: s.kontakt("a")
        time.sleep(0.1)
for z in (s.schleife,boden,app): threading.Thread(target=z,daemon=True).start()
time.sleep(1.5)
def frei():
    s.kontakt("a"); s.freigeben("a",True)
def start(a):
    nr=A.aktion({"aktion":"speichern","automation":a},"a"); A.aktion({"aktion":"start","id":nr},"a"); return nr
def warte(sek,bis=lambda:A.lauf is None):
    t=time.time()
    while time.time()-t<sek:
        if bis(): time.sleep(0.03); return True          # die Meldung kommt im gleichen Takt, aber erst danach
        time.sleep(0.02)
    return bool(bis())
def hin(x,y,w): wahr[:]=[x,y,w]; f.SimQuelle.standort=tuple(wahr); time.sleep(0.4)
def steht(): return s.links.signal==0 and s.rechts.signal==0
def abgewiesen(a,client="a"):
    nr=A.aktion({"aktion":"speichern","automation":a},"a")
    try: A.aktion({"aktion":"start","id":nr},client); return None
    except ValueError as e: return str(e)
pruef("Start ohne Freigabe abgewiesen",abgewiesen(ablauf(S("foto")))); frei()
pruef("Start vom fremden Gerät abgewiesen",abgewiesen(ablauf(S("foto")),"b"))

for grad in (90,-90):
    a0=wahr[2]; start(ablauf(S("drehen",grad=grad))); ok=warte(40); pruef(f"Drehen {grad}: auf 6 Grad genau trotz 30 % Schlupf",ok and abs(wahr[2]-a0-grad)<6,f"{wahr[2]-a0:.1f}, Faktor {A.faktor_dreh:.2f}")
hin(-0.45,-0.3,0)
for cm in (80,-60):
    y0=wahr[1]; start(ablauf(S("fahren",cm=cm))); ok=warte(40); pruef(f"Fahren {cm} cm: auf 6 cm genau",ok and abs((wahr[1]-y0)*100-cm)<6,f"{(wahr[1]-y0)*100:.1f} cm, Faktor {A.faktor_weg:.2f}")
hin(-0.45,-0.3,0); start(ablauf(S("bis_hindernis",abstand_cm=40))); ok=warte(40); rest=2.0-wahr[1]-0.25
pruef("Bis Hindernis: 40 cm ab Front (Annahme 25 cm)",ok and 0.33<rest<0.45,f"{rest*100:.0f} cm")
hin(-0.45,1.2,0); start(ablauf(S("fahren",cm=200),S("warten",s=1),hindernis="weiter")); m=[]
while A.lauf: m.append(2.0-wahr[1]-0.25); time.sleep(0.02)
time.sleep(0.1)
pruef("Hindernis, «Nächster Schritt»: hält mit Abstand und macht weiter","fertig" in s.meldung and min(m)>0.10,f"{min(m)*100:.0f} cm")
hin(-0.45,1.2,0); start(ablauf(S("fahren",cm=200),hindernis="stopp")); pruef("Hindernis, «Sofort stoppen»",warte(20) and "Hindernis vorne" in s.meldung,s.meldung)
hin(-0.45,1.6,0); t=time.time(); start(ablauf(S("fahren",cm=30),hindernis="warten")); pruef("Hindernis, «warten»: stoppt nach 10 s",warte(20) and 9.5<time.time()-t<13 and "Hindernis" in s.meldung,f"{time.time()-t:.1f} s")
hin(-0.45,-0.55,0); y0=wahr[1]; start(ablauf(S("fahren",cm=-100),hindernis="stopp")); pruef("Rückwärts: sieht das Hindernis hinten",warte(20) and "hinten" in s.meldung and wahr[1]>-0.73,f"{s.meldung} {wahr[1]:.2f}")
hin(-0.45,1.76,0); a0=wahr[2]; start(ablauf(S("drehen",grad=90),hindernis="stopp")); pruef("Zu wenig Platz zum Drehen: bleibt stehen",warte(10) and "Platz" in s.meldung and wahr[2]==a0,s.meldung)
hin(-0.45,-0.3,0)

# --- Abbruch: jeder Weg hält sofort ---
def unterwegs():
    hin(-0.45,-0.3,0)
    if not s.freigegeben: frei()
    warte(2,steht); start(ablauf(S("fahren",cm=200))); return warte(5,lambda:s.links.ist>0.05)
for n,tun,text in (("Joystick",lambda:s.fahren_stufenlos(0,-0.5,"a"),"manuelle"),("Stopp-Taste",lambda:s.stopp_taste("a"),"manuelle"),("Knopf",lambda:A.aktion({"aktion":"stopp"},"a"),"gestoppt"),
                   ("Not-Stopp",lambda:s.notstopp("b"),"")):
    ok=unterwegs(); tun(); time.sleep(0.05); vor=s.links.ist>0; pruef("Abbruch durch "+n,ok and A.lauf is None and not vor and text in s.meldung,s.meldung); s.fahren("stopp","a")
ok=unterwegs(); A.aktion({"aktion":"stopp"},"b"); pruef("Fremdes Gerät kann nicht stoppen (ausser Not-Stopp)",ok and A.lauf is not None); A.aktion({"aktion":"stopp"},"a")
ok=unterwegs(); still[0]=False; ok=ok and warte(30); pruef("Signalverlust: Der Ablauf geht allein weiter",ok and "fertig" in s.meldung or "Hindernis" in s.meldung,s.meldung); warte(12,lambda:not s.freigegeben); pruef("  danach ist die Freigabe weg",not s.freigegeben and steht() and "Freigabe aufgehoben" in s.meldung,s.meldung); still[0]=True; time.sleep(0.4)
f.konfig.werte["weiter_ohne_app"]=False; ok=unterwegs(); still[0]=False; t=time.time(); warte(3); f.konfig.werte["weiter_ohne_app"]=True; pruef("Ausgeschaltet: Signalverlust bricht nach 0,5 s ab",ok and 0.3<time.time()-t<0.8 and steht() and "Signalverlust" in s.meldung,f"{time.time()-t:.2f} s"); still[0]=True; time.sleep(0.4)
pruef("Fährt nach Signalverlust nicht von selbst weiter",A.lauf is None and steht())
ok=unterwegs(); f.SimQuelle.stumm=True; t=time.time(); warte(3); pruef("LiDAR fällt aus: Abbruch",ok and time.time()-t<1.2 and "LiDAR" in s.meldung,f"{time.time()-t:.2f} s"); f.SimQuelle.stumm=False; time.sleep(1.5)
ok=unterwegs(); s.erkunden_aktion("start","a"); s.rueckkehr_aktion("start","a"); s.testfahrt("start",True,"a"); pruef("Während der Automation startet nichts anderes",ok and A.lauf and not s.ek and not s.rueckkehr and not s.testfahrt_bis)
pruef("Zweiter Start abgewiesen",abgewiesen(ablauf(S("foto"))),""); A.aktion({"aktion":"stopp"},"a")

# --- Übrige Schritte ---
hin(-0.45,-0.3,0); start(ablauf(S("kamera",schwenken=30,neigen=-10),S("foto"),S("karte"),S("markierung"),S("video_start"),S("warten",s=1),S("video_stopp"),wiederholen=2)); st=A.stand()
ok=warte(60); dateien=[p.name for p in Path(heim).rglob("*") if p.is_file()]
pruef("Kamera, Foto, Karte, Markierung, Video, 2 Durchgänge",ok and "fertig" in s.meldung and s.schwenken.winkel==30 and s.neigen.winkel==-10,s.meldung); pruef("  2 LiDAR-Karten gespeichert",sum(n.startswith("lidar_karte") and n.endswith("csv") for n in dateien)==2)
pruef("  Stand für die App",st["von"]==7 and st["runden"]==2 and st["schritt"]==1)
start(ablauf(S("video_start"),S("warten",s=30))); warte(5,lambda:s.video.aktiv); lief=bool(s.video.aktiv); A.aktion({"aktion":"stopp"},"a"); time.sleep(1); pruef("Abbruch beendet das eigene Video",not s.video.aktiv,"Video lief" if lief else "keine Kamera in dieser Simulation")
hin(-0.45,-0.3,0); start(ablauf(S("wache",minuten=1))); time.sleep(4); pruef("Wache: ruhig, kein Alarm",A.lauf and A.stand()["alarme"]==0); f.SimQuelle.test_mm=600; time.sleep(1.5); n=A.stand()["alarme"]; pruef("Wache: Bewegung erkannt",n==1 and "Wache" in s.meldung,s.meldung); f.SimQuelle.test_mm=None; A.aktion({"aktion":"stopp"},"a")
hin(-0.45,-0.3,0); start(ablauf(S("fahren",cm=80),S("rueckkehr"))); ok=warte(30); pruef("Schluss «Zurück zum Startpunkt» übergibt an die Rückkehr",ok and s.rueckkehr); ok=warte(60,lambda:not s.rueckkehr); pruef("  zurück am Startpunkt",ok and math.hypot(wahr[0]+0.45,wahr[1]+0.3)<0.25,f"{math.hypot(wahr[0]+0.45,wahr[1]+0.3)*100:.0f} cm daneben")
start(ablauf(S("erkunden"))); ok=warte(10); pruef("Schluss «Raum selbst erfassen» übergibt",ok and s.ek is not None); s.notstopp("a"); time.sleep(0.2)

# --- Speichern ---
n=len(A.liste); neu=au.Automation(s,vars(f),A.datei); pruef("Nach Neustart noch da",neu.liste==A.liste and n>5 and abs(neu.faktor_dreh-A.faktor_dreh)<0.01,n)
nr=A.liste[0]["id"]; A.aktion({"aktion":"speichern","automation":dict(ablauf(S("foto")),id=nr,name="Neu")},"a"); pruef("Ändern behält die Kennung",A.liste[0]["name"]=="Neu" and len(A.liste)==n)
A.aktion({"aktion":"loeschen","id":nr},"a"); pruef("Löschen",len(A.liste)==n-1)
A.datei.write_text("{kaputt"); neu=au.Automation(s,vars(f),A.datei); pruef("Beschädigte Datei: startet leer und hebt sie auf",neu.liste==[] and neu.fehler and A.datei.with_suffix(".defekt").exists())

# --- Abstand bis Front ---
hin(-0.45,1.0,0); v0=s.lidar.vorne_mm; f.konfig.werte["lidar_front_mm"]=200; time.sleep(0.4); v1=s.lidar.vorne_mm; pruef("Abstand vorne zählt ab Front",150<v0-v1<250,(round(v0),round(v1)))
an[0]=False; s.laeuft=False
print("FEHLER:",fehler or "keine"); os._exit(1 if fehler else 0)
