"""Rückkehr zum Startpunkt mit dem LiDAR (F02).
Das simulierte Fahrzeug fährt nur 85 % und dreht nur 70 % von dem, was die Reglersignale erwarten lassen.
Aufruf: python3 tests/test_rueckkehr.py [weg|funk|abbruch|lidar|eng|fahrspur|stoerung]   ohne Angabe laufen alle gleichzeitig."""
import math,os,subprocess,sys,tempfile,threading,time
from pathlib import Path
TEILE=("weg","funk","abbruch","lidar","eng","fahrspur","stoerung")
if len(sys.argv)<2:
    ps=[subprocess.Popen([sys.executable,__file__,t],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True) for t in TEILE]
    aus=[p.communicate()[0] for p in ps]; print("".join(aus)); sys.exit(any(p.returncode for p in ps))
TEIL=sys.argv[1]
heim=tempfile.mkdtemp(); os.environ["USERPROFILE"]=heim; os.environ["HOME"]=heim
PROJ=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(PROJ)); sys.dont_write_bytecode=True
import heimweg, navigation as nav
import fahrzeug as f
fehler=[]
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" else ""),flush=True); fehler.append(n) if not ok else None

s=f.Steuerung(sim=True); A=s.automation; H=s.heimweg; w=f.konfig.werte; w["lidar_front_mm"]=w["lidar_heck_mm"]=230
wahr=[0,0,0.0]; WEG,DREH=[0.85],[0.70]; an=[True]; still=[True]; SPUR=[]; platz=[9.0]; rueck=[0,0]
def boden():
    alt=tuple(s.fahrspur.modell_pose); n=0
    while an[0]:
        time.sleep(0.01); neu=tuple(s.fahrspur.modell_pose)
        if neu==alt: continue
        dx,dy,da=f.pose_differenz(alt,neu); alt=neu
        wahr[2]+=DREH[0]*math.degrees(da); r=math.radians(wahr[2])
        wahr[0]+=WEG[0]*dy*math.sin(r)/1000; wahr[1]+=WEG[0]*dy*math.cos(r)/1000; f.SimQuelle.standort=tuple(wahr)
        n+=1; rueck[dy>0]+=abs(dy)
        if n%10==0:
            SPUR.append(tuple(wahr))
            for g in range(0,360,10):          # Luft zwischen Fahrzeug (28 x 21 cm wie im Pflichtenheft) und Hindernis
                r=math.radians(g); rand=min(0.14/max(1e-9,abs(math.cos(r))),0.105/max(1e-9,abs(math.sin(r)))); platz[0]=min(platz[0],f.SimQuelle._distanz(g)/1000-rand)
def app():
    while an[0]:
        if still[0]: s.kontakt("a")
        time.sleep(0.1)
def warte(sek,bis=lambda:False):
    t=time.time()
    while time.time()-t<sek:
        if bis(): time.sleep(0.03); return True          # die Meldung kommt im gleichen Takt, aber erst danach
        time.sleep(0.02)
    return bool(bis())
def hin(x,y,g): wahr[:]=[x,y,g]; f.SimQuelle.standort=tuple(wahr); SPUR.clear(); platz[0]=9.0; time.sleep(0.4)
def frei(): s.kontakt("a"); s.freigeben("a",True)
def dist(x,y): return math.hypot(wahr[0]-x,wahr[1]-y)*100
def steht(): return s.links.signal==0 and s.rechts.signal==0
def lenken(x,y,sek,bis=lambda:False):          # von Hand fahren
    t=time.time()
    while time.time()-t<sek and not bis(): s.fahren_stufenlos(x,y,"a"); time.sleep(0.05)
    s.fahren("stopp","a"); warte(2,steht)
def startpunkt(x,y,g): hin(x,y,g); s.ausgangsort_setzen("a"); time.sleep(1.3); rueck[:]=[0,0]; return (x,y)
def zurueck(sek=60,aktion=True):
    if aktion: s.rueckkehr_aktion("start","a")
    ok=warte(sek,lambda:not s.rueckkehr); time.sleep(0.2); return ok
def unterwegs(): return bool(s.rueckkehr and (H.fahrer or H.lotse and H.lotse.geortet) and not steht())
def richtung(g): return abs(nav.rund(math.radians(wahr[2]-g)))*180/math.pi
for z in (s.schleife,boden,app): threading.Thread(target=z,daemon=True).start()
hin(-0.45,-0.5,0); time.sleep(1.5); frei(); s.tempo_setzen(60,"a")

if TEIL=="weg":
    p=startpunkt(-0.45,-0.5,0); pruef("Am Startpunkt: Scan gemerkt, noch keine Aufnahme",bool(H.anfang) and H.rekorder is None)
    lenken(0,0.5,30,lambda:wahr[1]>0.5); lenken(0.7,0,20,lambda:wahr[2]>75); lenken(0,0.5,30,lambda:wahr[0]>0.8); weit=dist(*p)
    r=H.rekorder; time.sleep(0.5); l=r.lage(); pruef("Weg aufgenommen, Lage stimmt trotz Schlupf",math.hypot(l[0]/1000-0.45-wahr[0],l[1]/1000-0.5-wahr[1])<0.08,f"{math.hypot(l[0]/1000-0.45-wahr[0],l[1]/1000-0.5-wahr[1])*100:.0f} cm, {len(r.punkte)} Punkte"); rueck[:]=[0,0]
    ok=zurueck(); pruef("Zurück am Startpunkt, ohne dass der Schlupf gelernt war",ok and "erreicht" in s.meldung and dist(*p)<=12,f"von {weit:.0f} auf {dist(*p):.0f} cm, {s.meldung}")
    pruef("Wendet, fährt vorwärts und schaut am Schluss wie am Anfang",rueck[1]>3*rueck[0] and richtung(0)<8,f"rückwärts {rueck[0]/10:.0f} cm, vorwärts {rueck[1]/10:.0f} cm, {richtung(0):.0f}°"); pruef("  ohne anzustossen",platz[0]>0.03,f"{platz[0]*100:.0f} cm Luft")
    pruef("Abweichung laut LiDAR stimmt",abs(H.abweichung_mm/10-dist(*p))<4,f"{H.abweichung_mm/10:.0f} und {dist(*p):.0f} cm"); time.sleep(0.5)
    pruef("Danach beginnt der Weg neu, der Startpunkt bleibt",len(s.spur)<=2 and H.rekorder and H.lauf is None and H.fahrer is None)
    # noch einmal: der Fehler darf sich nicht aufsummieren
    lenken(0,0.5,30,lambda:dist(*p)>70); ok=zurueck(); pruef("Zweite Rückkehr trifft denselben Startpunkt",ok and dist(*p)<=12,f"{dist(*p):.0f} cm")
    # Umweg wird abgekürzt
    p=startpunkt(-0.45,-0.5,0); lenken(0,0.5,30,lambda:wahr[1]>0.6); lenken(0,-0.5,30,lambda:wahr[1]<-0.3); lenken(0,0.5,30,lambda:wahr[1]>0.2); s.rueckkehr_aktion("start","a"); warte(3,lambda:H.fahrer is not None)
    n=nav.laenge(H.fahrer.bekannt.tolist())/10; pruef("Hin und her gefahren: kürzester Weg zurück",n<95,f"{n:.0f} cm statt etwa {(0.6+0.5+0.9+0.5)*100:.0f}"); ok=zurueck(aktion=False); pruef("  und angekommen",ok and dist(*p)<=12,f"{dist(*p):.0f} cm")
    alt=H.rekorder; hin(1.2,1.4,150); time.sleep(2.5); pruef("Nach dem Wegtragen beginnt der Startpunkt neu",H.rekorder is None and bool(H.anfang)); p=(1.2,1.4)
    lenken(0,-0.5,30,lambda:dist(*p)>40); ok=zurueck(); pruef("  und die Rückkehr stimmt auch dort",ok and dist(*p)<=12,f"{dist(*p):.0f} cm, {s.meldung}")
elif TEIL=="funk":
    w["rueckkehr_signalverlust"]=True; p=startpunkt(-0.45,-0.5,0); lenken(0,0.5,30,lambda:wahr[1]>0.4); lenken(0.7,0,20,lambda:wahr[2]>40); lenken(0,0.5,3)
    s.fahren_stufenlos(0,0.5,"a"); still[0]=False; t=time.time(); warte(1.5,lambda:s.signalverlust); pruef("Signalverlust hält sofort an",steht() and not s.rueckkehr,f"{time.time()-t:.1f} s")
    warte(5,lambda:s.rueckkehr); pruef("Rückkehr beginnt nach 3 s",s.rueckkehr and 3<time.time()-t<4.5,f"{time.time()-t:.1f} s"); warte(10,unterwegs)
    still[0]=True; time.sleep(0.5); pruef("Verbindung wieder da: fährt weiter",s.rueckkehr and not s.signalverlust,s.meldung)
    s.fahren("stopp","a",None,False); s.fahren_stufenlos(0,0,"a"); pruef("Verspätetes Loslassen bricht nicht ab",s.rueckkehr); ok=zurueck(aktion=False); pruef("Angekommen",ok and dist(*p)<=12,f"{dist(*p):.0f} cm, {s.meldung}")
elif TEIL=="abbruch":
    p=startpunkt(-0.45,-0.5,0)
    for name,tat in (("Joystick übernimmt",lambda:s.fahren_stufenlos(0,0.3,"a")),("Stopp hält an",lambda:s.stopp_taste("a")),("Knopf hält an",lambda:s.rueckkehr_aktion("stopp","a")),("Not-Stopp hält an",lambda:s.notstopp("b"))):
        s.freigegeben or frei(); lenken(0,0.5,8,lambda:dist(*p)>45); s.rueckkehr_aktion("start","a"); warte(8,unterwegs); fuhr=unterwegs(); tat(); time.sleep(0.1); s.fahren("stopp","a"); warte(1,steht)
        pruef(name,fuhr and not s.rueckkehr and H.lauf is None and H.lotse is None and H.fahrer is None and steht(),s.meldung)
    s.freigegeben or frei(); ok=zurueck(); pruef("Danach findet es immer noch heim",ok and dist(*p)<=12,f"{dist(*p):.0f} cm, {s.meldung}")
elif TEIL=="lidar":                        # fällt während der Rückkehr aus und kommt wieder
    w["rueckkehr_signalverlust"]=True; p=startpunkt(-0.45,-0.5,0)
    lenken(0,0.5,30,lambda:dist(*p)>70); still[0]=False; warte(6,lambda:s.rueckkehr); warte(8,unterwegs); f.SimQuelle.stumm=True; t=time.time(); warte(3,lambda:not s.rueckkehr); pruef("LiDAR fällt aus: hält an",steht() and time.time()-t<1.2 and s.freigegeben,s.meldung)
    time.sleep(12); pruef("  wartet auf den LiDAR",not s.rueckkehr and s.freigegeben and steht()); f.SimQuelle.stumm=False; ok=warte(6,lambda:s.rueckkehr); pruef("  versucht es wieder, sobald er läuft",ok); ok=zurueck(aktion=False); pruef("  und kommt an",ok and dist(*p)<=12,f"{dist(*p):.0f} cm, {s.meldung}")
    warte(3,lambda:not s.freigegeben); pruef("Angekommen ohne Verbindung: Freigabe aufgehoben",not s.freigegeben,s.meldung); still[0]=True
elif TEIL=="eng":
    # Sackgasse, 44 cm breit: kein Platz zum Wenden
    f.SimQuelle.HINDERNISSE=((-1.2,-0.67,-0.2,1.6),(-0.23,0.4,-0.2,1.6)); p=startpunkt(-0.45,-0.7,0); lenken(0,0.5,30,lambda:wahr[1]>1.1); g=wahr[2]; ok=zurueck(90)
    pruef("Aus der Sackgasse rückwärts heraus",ok and "erreicht" in s.meldung and dist(*p)<12,f"{dist(*p):.0f} cm, {s.meldung}"); pruef("  ohne Wenden, ohne anzustossen",max(abs(x[2]) for x in SPUR)<45 and platz[0]>0.02,f"höchstens {max(abs(x[2]) for x in SPUR):.0f}°, {platz[0]*100:.0f} cm Luft")
    # Neues Hindernis auf dem Rückweg
    f.SimQuelle.HINDERNISSE=(); p=startpunkt(-0.45,-0.6,0); lenken(0,0.5,30,lambda:wahr[1]>1.2); f.SimQuelle.HINDERNISSE=((-0.55,-0.35,0.2,0.35),); platz[0]=9; ok=zurueck(90)
    pruef("Neues Hindernis auf dem Rückweg: fährt darum herum",ok and "erreicht" in s.meldung and dist(*p)<10,f"{dist(*p):.0f} cm, {s.meldung}"); pruef("  ohne anzustossen",platz[0]>0.02,f"{platz[0]*100:.0f} cm Luft")
elif TEIL=="fahrspur":
    w["rueckkehr_lidar"]=False; A.faktor_weg,A.faktor_dreh=0.85,0.75; p=startpunkt(-0.45,-0.5,0); lenken(0,0.5,30,lambda:wahr[1]>0.5); ok=zurueck(); warte(3,lambda:H.abweichung_mm is not None); d=dist(*p)
    pruef("Ohne LiDAR-Ortung: fährt nach der Fahrspur wie bisher",ok and s.meldung=="Startpunkt erreicht.",f"{d:.0f} cm daneben"); pruef("  Abweichung wird trotzdem gemessen",H.abweichung_mm is not None and abs(H.abweichung_mm/10-d)<6,f"laut LiDAR {H.abweichung_mm or 0:.0f} mm"); A.faktor_weg=A.faktor_dreh=1.0
    w["rueckkehr_lidar"]=True
    # aufgebockt: Räder drehen, der LiDAR sieht keine Bewegung
    WEG[0]=DREH[0]=0.0; p=startpunkt(-0.45,-0.3,0); lenken(0,0.5,4); time.sleep(0.5); s.rueckkehr_aktion("start","a"); warte(8,lambda:H.lauf is None); lief=s.rueckkehr and H.lauf is None; ok=zurueck(60,False); pruef("Aufgebockt: Prüfung der Räder wie bisher möglich",lief and ok and "erreicht" in s.meldung,s.meldung)
    # LiDAR erst nach dem Losfahren da
    WEG[0],DREH[0]=0.85,0.70; hin(-0.45,-0.6,0); f.SimQuelle.stumm=True; time.sleep(1); s.ausgangsort_setzen("a"); time.sleep(0.3); lenken(0,0.5,1.2); f.SimQuelle.stumm=False; time.sleep(1.5); frei(); lenken(0,0.5,30,lambda:wahr[1]>0.6); pruef("LiDAR kommt erst unterwegs: Aufnahme ab dort",H.rekorder is not None); ok=zurueck(); pruef("  findet zurück",ok and "erreicht" in s.meldung and dist(-0.45,-0.6)<20,f"{dist(-0.45,-0.6):.0f} cm, {s.meldung}")
elif TEIL=="stoerung":
    # Umgebung unterwegs völlig verändert: Übergabe an die Fahrspur
    f.SimQuelle.HINDERNISSE=(); p=startpunkt(-0.45,-0.5,0); lenken(0,0.5,30,lambda:wahr[1]>0.6); s.rueckkehr_aktion("start","a"); warte(8,unterwegs); H.fahrer.karte.einpassen=lambda *a,**k:None; H.fahrer.karte.suchen=lambda *a,**k:None; ok=zurueck(90,False)
    pruef("Ort nicht mehr erkannt: fährt nach der Fahrspur weiter",ok and s.meldung.startswith("Startpunkt erreicht") and dist(*p)<35,f"{dist(*p):.0f} cm, {s.meldung}")
    # Der LiDAR hat nicht die ganze Fahrt verfolgt: aufgenommener Weg wie bisher, Lage am Anfang unklar, unterwegs wieder erkannt
    kennt,s.fahrspur.kennt_weg=s.fahrspur.kennt_weg,lambda:False
    p=startpunkt(-0.45,-0.5,0); lenken(0,0.5,30,lambda:wahr[1]>0.8); m=H.m["lage_bestimmen"]; H.m["lage_bestimmen"]=lambda *a:None; s.rueckkehr_aktion("start","a"); warte(12,lambda:H.lotse and not steht()); blind=H.lauf and H.lauf["blind"]; H.m["lage_bestimmen"]=m; H.lotse.lage_bestimmen=m; ok=zurueck(60,False)
    pruef("Ohne Karte der Fahrt: Ort erst unterwegs wieder erkannt",blind and ok and dist(*p)<10,f"{dist(*p):.0f} cm, {s.meldung}")
    p=startpunkt(-0.45,-0.5,0); lenken(0,0.5,30,lambda:wahr[1]>0.6); s.rueckkehr_aktion("start","a"); warte(8,unterwegs); H.lotse.lage_bestimmen=lambda *a:None; ok=zurueck(60,False)
    pruef("  Ort unterwegs verloren: fährt nach der Fahrspur weiter",ok and s.meldung=="Startpunkt erreicht, nur geschätzt." and H.abweichung_mm is None and dist(*p)<35,f"{dist(*p):.0f} cm, {s.meldung}")
    heimweg.STECKT_S=6.0; p=startpunkt(-0.45,-0.5,0); lenken(0,0.5,30,lambda:wahr[1]>0.6); s.rueckkehr_aktion("start","a"); warte(8,unterwegs); WEG[0]=DREH[0]=0.0; ok=warte(25,lambda:not s.rueckkehr); pruef("  Räder drehen durch: Abbruch statt endlos",ok and steht() and "nicht vorwärts" in s.meldung,s.meldung); WEG[0],DREH[0]=0.85,0.70
    s.fahrspur.kennt_weg=kennt
    # bleibt hängen
    p=startpunkt(-0.45,-0.5,0); lenken(0,0.5,30,lambda:wahr[1]>0.6); s.rueckkehr_aktion("start","a"); warte(8,unterwegs); WEG[0]=DREH[0]=0.0; t=time.time(); ok=warte(90,lambda:not s.rueckkehr); pruef("Räder drehen durch: Abbruch statt endlos",ok and steht() and "erreicht" not in s.meldung,f"nach {time.time()-t:.0f} s: {s.meldung}"); WEG[0],DREH[0]=0.85,0.70
    # langer Weg: Vorbereitung darf den Regeltakt nicht aufhalten
    n=4000; punkte=[(i*50.0,500*math.sin(i/40)) for i in range(n)]; t=time.time(); weg=nav.ohne_schleifen(punkte); pruef("200 m Weg kürzen",time.time()-t<2,f"{time.time()-t:.2f} s, {nav.laenge(weg.tolist())/1000:.0f} m")
an[0]=False; s.laeuft=False
print(TEIL,"FEHLER:",fehler or "keine",flush=True); os._exit(1 if fehler else 0)
