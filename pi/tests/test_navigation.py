"""Navigation: Wand, Punkt anfahren, Strecke aufnehmen und abspielen, automatisch zurückkommen.
Das simulierte Fahrzeug fährt nur 85 % und dreht nur 70 % von dem, was die Reglersignale erwarten lassen.
Aufruf: python3 tests/test_navigation.py [wand|punkt|strecke|heim]   ohne Angabe laufen alle gleichzeitig."""
import json,math,os,subprocess,sys,tempfile,threading,time
from pathlib import Path
TEILE=("wand","punkt","strecke","heim")
if len(sys.argv)<2:
    ps=[subprocess.Popen([sys.executable,__file__,t],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True) for t in TEILE]
    aus=[p.communicate()[0] for p in ps]; print("".join(aus)); sys.exit(any(p.returncode for p in ps))
TEIL=sys.argv[1]
heim=tempfile.mkdtemp(); os.environ["USERPROFILE"]=heim; os.environ["HOME"]=heim
PROJ=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(PROJ)); sys.dont_write_bytecode=True
import automation as au
import fahrzeug as f
fehler=[]
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" else ""),flush=True); fehler.append(n) if not ok else None
S=lambda art,**w:dict(art=art,**w)
def ablauf(*s,**w): return dict({"name":"Test","schritte":list(s),"tempo":35},**w)
def raises(fn):
    try: fn(); return None
    except ValueError as e: return str(e)

s=f.Steuerung(sim=True); A=s.automation; f.konfig.werte["lidar_front_mm"]=f.konfig.werte["lidar_heck_mm"]=230
wahr=[0,0,0.0]; WEG,DREH=0.85,0.70; an=[True]; still=[True]; SPUR=[]; platz=[9.0]
def boden():
    alt=tuple(s.fahrspur.modell_pose); n=0
    while an[0]:
        time.sleep(0.01); neu=tuple(s.fahrspur.modell_pose)
        if neu==alt: continue
        dx,dy,da=f.pose_differenz(alt,neu); alt=neu
        wahr[2]+=DREH*math.degrees(da); w=math.radians(wahr[2])
        wahr[0]+=WEG*dy*math.sin(w)/1000; wahr[1]+=WEG*dy*math.cos(w)/1000; f.SimQuelle.standort=tuple(wahr)
        n+=1
        if n%10==0:
            SPUR.append(tuple(wahr))
            for g in range(0,360,10):          # Luft zwischen Fahrzeug (46 x 30 cm) und Hindernis
                r=math.radians(g); rand=min(0.23/max(1e-9,abs(math.cos(r))),0.15/max(1e-9,abs(math.sin(r)))); platz[0]=min(platz[0],f.SimQuelle._distanz(g)/1000-rand)
def app():
    while an[0]:
        if still[0]: s.kontakt("a")
        time.sleep(0.1)
def warte(sek,bis=lambda:A.lauf is None):
    t=time.time()
    while time.time()-t<sek:
        if bis(): time.sleep(0.03); return True          # die Meldung kommt im gleichen Takt, aber erst danach
        time.sleep(0.02)
    return bool(bis())
def hin(x,y,w): wahr[:]=[x,y,w]; f.SimQuelle.standort=tuple(wahr); SPUR.clear(); platz[0]=9.0; time.sleep(0.4)
def frei(): s.kontakt("a"); s.freigeben("a",True)
def tu(aktion,**w): return A.aktion(dict(aktion=aktion,**w),"a")
def start(a): tu("start",id=tu("speichern",automation=a))
def dist(x,y): return math.hypot(wahr[0]-x,wahr[1]-y)*100
def steht(): return s.links.signal==0 and s.rechts.signal==0
def lenken(x,y,sek,bis=lambda:False):          # von Hand fahren
    t=time.time()
    while time.time()-t<sek and not bis(): s.fahren_stufenlos(x,y,"a"); time.sleep(0.05)
    s.fahren("stopp","a"); warte(2,steht)
hin(-0.45,-0.3,0)
for z in (s.schleife,boden,app): threading.Thread(target=z,daemon=True).start()
time.sleep(1.5); frei(); s.tempo_setzen(60,"a")

if TEIL=="wand":
    pruef("Abgewiesen: Seite fehlt",raises(lambda:au.pruefen(ablauf(S("wand",abstand_cm=30,cm=100)))))
    f.SimQuelle.HINDERNISSE=()
    # Erster Scan ungünstig: Wand gemessen, die freie Richtung liegt aber quer (gab KeyError 'ecke' in der Regelschleife)
    echt=au.nav.wand_richtung; mal=[]
    def quer(*w): mal.append(1); return 60 if len(mal)==1 else echt(*w)
    au.nav.wand_richtung=quer; hin(1.45,-0.4,8); start(ablauf(S("wand",seite="rechts",abstand_cm=30,cm=60))); ok=warte(25); au.nav.wand_richtung=echt
    pruef("Wand: erster Scan ungünstig, fährt trotzdem",ok and mal and "fertig" in s.meldung,s.meldung)
    hin(1.45,-0.4,8); start(ablauf(S("wand",seite="rechts",abstand_cm=30,cm=150))); ok=warte(40); q=[(2-x)*100-15 for x,y,w in SPUR if y>0.2]
    pruef("Wand rechts: hält 30 cm Abstand",ok and "fertig" in s.meldung and max(abs(d-30) for d in q)<8,f"{min(q):.0f} bis {max(q):.0f} cm, {s.meldung}")
    hin(-1.5,-0.5,0); start(ablauf(S("wand",seite="links",abstand_cm=30,cm=700))); ok=warte(75); drin=[p for p in SPUR]
    pruef("Wand links: einmal durch 2 Innenecken",ok and "fertig" in s.meldung and wahr[0]>1.0 and wahr[1]<1.6,f"Ende {wahr[0]:.1f}/{wahr[1]:.1f}, {s.meldung}"); pruef("  ohne anzustossen",platz[0]>0.03,f"{platz[0]*100:.0f} cm Luft")
    f.SimQuelle.HINDERNISSE=((-0.4,0.6,0.1,0.9),); hin(-0.85,0.1,0); start(ablauf(S("wand",seite="rechts",abstand_cm=30,cm=260))); ok=warte(45)
    pruef("Aussenecke: fährt um die Kiste herum",ok and "fertig" in s.meldung and wahr[0]>0.0 and wahr[1]>1.0,f"Ende {wahr[0]:.1f}/{wahr[1]:.1f}, {s.meldung}"); pruef("  ohne anzustossen",platz[0]>0.03,f"{platz[0]*100:.0f} cm Luft")
elif TEIL=="punkt":
    hin(-0.45,0.2,0); tu("ziel",x=1300,y=300,tempo=35); bild=lambda:((A.stand() or {}).get("weg") or {}).get("punkte") or []; pruef("Weg für die Anzeige",warte(5,lambda:len(bild())>1),s.meldung); ok=warte(50); pruef("Punkt live angetippt: erreicht",ok and "fertig" in s.meldung and dist(0.85,0.5)<10,f"{dist(0.85,0.5):.0f} cm daneben, {s.meldung}")
    hin(0.3,0.2,0); tu("ziel",x=-1500,y=1300,tempo=35); ok=warte(60); pruef("Punkt schräg vorbei am Hindernis",ok and dist(-1.2,1.5)<10,f"{dist(-1.2,1.5):.0f} cm daneben, {s.meldung}"); pruef("  ohne anzustossen",platz[0]>0.03,f"{platz[0]*100:.0f} cm Luft")
    hin(-0.45,-0.3,0); pruef("Punkt ausserhalb abgewiesen",raises(lambda:tu("ziel",x=9000,y=0))); pruef("Punkt hinter Hindernis abgewiesen",raises(lambda:tu("ziel",x=-1500,y=-200)))
    pruef("Gesamtkarte leer: abgewiesen",raises(lambda:tu("ziel",x=0,y=0,karte="gesamt")))
    tu("ziel",x=0,y=1000,tempo=35); warte(8,lambda:s.links.ist>0.1); s.fahren_stufenlos(0,-0.5,"a"); time.sleep(0.05); pruef("Joystick bricht ab",A.lauf is None and A.lotse is None,s.meldung); s.fahren("stopp","a"); warte(2,steht)
    def los(): hin(-0.45,-0.3,0); s.freigegeben or frei(); tu("ziel",x=0,y=1000,tempo=35); return warte(8,lambda:s.links.ist>0.1)
    ok=los(); s.notstopp("b"); time.sleep(0.05); pruef("Not-Stopp bricht ab",ok and A.lauf is None and A.lotse is None and steht())
    ok=los(); still[0]=False; ok=ok and warte(50); pruef("Signalverlust: fährt allein bis zum Ziel",ok and "fertig" in s.meldung and dist(-0.45,0.7)<10,f"{dist(-0.45,0.7):.0f} cm daneben, {s.meldung}"); warte(12,lambda:not s.freigegeben); pruef("  danach ist die Freigabe weg",not s.freigegeben and steht(),s.meldung); still[0]=True; time.sleep(0.4)
    f.konfig.werte["weiter_ohne_app"]=False; ok=los(); still[0]=False; t=time.time(); warte(3); f.konfig.werte["weiter_ohne_app"]=True; pruef("In den Einstellungen ausgeschaltet: Signalverlust bricht nach 0,5 s ab",ok and time.time()-t<0.8 and steht() and "Signalverlust" in s.meldung,f"{time.time()-t:.2f} s"); still[0]=True; time.sleep(0.4)
    ok=los(); f.SimQuelle.stumm=True; t=time.time(); warte(3); pruef("LiDAR fällt aus: Abbruch",ok and time.time()-t<1.2 and steht(),f"{time.time()-t:.2f} s"); f.SimQuelle.stumm=False
elif TEIL=="strecke":
    pruef("Strecke im Ablauf ohne Auswahl abgewiesen",raises(lambda:au.pruefen(ablauf(S("strecke",strecke="")))))
    hin(-0.45,-0.5,0); tu("aufnahme_start",name="Probe"); lenken(0,0.5,30,lambda:wahr[1]>0.4); lenken(0.7,0,20,lambda:wahr[2]>78); lenken(0,0.5,30,lambda:wahr[0]>0.9); ziel=tuple(wahr)
    st=A.stand_neben()["aufnahme"]; warte(3,lambda:False); nr=tu("aufnahme_stopp"); d=json.loads((A.strecken_ordner/(nr+".json")).read_text())
    pruef("Aufnahme gespeichert",1.7<d["laenge_m"]<3.2 and d["name"]=="Probe",f"{d['laenge_m']} m, unsicher {d['unsicher_m']} m, {len(d['karte'])} Kartenpunkte, {st}")
    e=d["punkte"][-1]; pruef("  Weg stimmt trotz Schlupf",math.hypot(e[0]/1000-0.45-ziel[0],e[1]/1000-0.5-ziel[1])<0.12,f"{math.hypot(e[0]/1000-0.45-ziel[0],e[1]/1000-0.5-ziel[1])*100:.0f} cm")
    hin(-0.40,-0.45,8); tu("strecke_start",id=nr,tempo=35); ok=warte(60); pruef("Abspielen, 7 cm und 8 Grad schräg gestartet",ok and "fertig" in s.meldung and dist(*ziel[:2])<12,f"{dist(*ziel[:2]):.0f} cm daneben, {s.meldung}"); pruef("  ohne anzustossen",platz[0]>0.03,f"{platz[0]*100:.0f} cm Luft")
    alt=f.SimQuelle.HINDERNISSE; hin(-0.45,-0.5,0); f.SimQuelle.HINDERNISSE=alt+((-0.6,-0.4,0.25,0.35),); time.sleep(0.4); tu("strecke_start",id=nr,tempo=35); ok=warte(75); pruef("Neues Hindernis auf der Strecke: fährt darum herum",ok and "fertig" in s.meldung and dist(*ziel[:2])<15,f"{dist(*ziel[:2]):.0f} cm daneben, {s.meldung}"); pruef("  ohne anzustossen",platz[0]>0.02,f"{platz[0]*100:.0f} cm Luft"); f.SimQuelle.HINDERNISSE=alt
    hin(1.2,1.5,200); tu("strecke_start",id=nr); ok=warte(20); pruef("Falscher Startort: fährt nicht los",ok and "nicht am Anfang" in s.meldung and dist(1.2,1.5)<1,s.meldung)
    a=tu("speichern",automation=ablauf(S("strecke",strecke=nr))); pruef("Benutzte Strecke lässt sich nicht löschen",raises(lambda:tu("strecke_loeschen",id=nr))); neu=au.Automation(s,vars(f),A.datei); pruef("Nach Neustart noch da",nr in neu.strecken)
    tu("loeschen",id=a); tu("strecke_loeschen",id=nr); pruef("Löschen",not A.strecken and not list(A.strecken_ordner.glob("*")))
    tu("aufnahme_start"); tu("aufnahme_verwerfen"); pruef("Verwerfen",A.aufnahme is None and not A.strecken)
elif TEIL=="heim":
    w=f.konfig.werte; pruef("Ausgeschaltet ab Werk",not w["heim_akku"] and not w["heim_wlan"])
    start(ablauf(S("drehen",grad=90),S("drehen",grad=-90))); warte(40)       # lernt den Schlupf, die Rückkehr braucht ihn
    hin(-0.45,-0.3,0)
    # Gesamtkarte: Ausgangsort hier, danach wegfahren und einen Punkt der Karte anfahren
    s.lidar_aktion("mitteln","a"); warte(12,lambda:s.lidar.mittel is None and s.lidar.karte_info); s.karte_aktion({"aktion":"hinzufuegen"},"a")
    lenken(0,0.5,30,lambda:wahr[1]>0.5); s.ausgangsort_setzen("a"); lenken(0,0.5,30,lambda:wahr[1]>0.8)
    tu("ziel",x=0,y=0,karte="gesamt",tempo=35); ok=warte(60); pruef("Punkt in der Gesamtkarte, auch nach neuem Startpunkt",ok and dist(-0.45,-0.3)<10,f"{dist(-0.45,-0.3):.0f} cm daneben, {s.meldung}")
    hin(-0.45,-0.3,0); s.ausgangsort_setzen("a"); ort=tuple(wahr)
    lenken(0,0.5,30,lambda:math.hypot(wahr[0]-ort[0],wahr[1]-ort[1])>0.7)
    w["heim_akku"]=True; time.sleep(1); pruef("Akku voll: keine Vorwarnung",A.heim is None)
    s.akku.verbraucht_wh=s.akku.nutzbar_wh()*0.85; ok=warte(2,lambda:A.heim); t=time.time(); pruef("Akku tief: Vorwarnung",ok and "15 %" in A.stand_neben()["heim"]["text"],A.stand_neben()["heim"] or [s.akku.stand()["prozent"],s.freigegeben,s.signalverlust,s.rueckkehr,s.lidar.daten_frisch,len(s.spur),s.spur_pose[:2],A.heim_ruhe,s.meldung]); tu("heim_nein"); time.sleep(1); pruef("«Hier bleiben» gilt",A.heim is None)
    A.heim_ruhe.clear(); warte(2,lambda:A.heim); time.sleep(5); lenken(0,0.3,0.5); r=A.stand_neben()["heim"]["rest_s"]; pruef("Von Hand fahren verlängert die Frist",r>=7,f"{r} s")
    ok=warte(13,lambda:s.rueckkehr); pruef("Fährt danach selbst zurück",ok,s.meldung); still[0]=False; time.sleep(1.2); weiter=s.rueckkehr and s.signalverlust; still[0]=True; time.sleep(0.4); pruef("Kurzer Signalverlust: Rückkehr läuft weiter",weiter and s.rueckkehr and not s.signalverlust)
    ok=warte(60,lambda:not s.rueckkehr); pruef("Am Startpunkt",ok and "erreicht" in s.meldung and dist(*ort[:2])<25,f"{dist(*ort[:2]):.0f} cm daneben, {s.meldung}"); w["heim_akku"]=False
    lenken(0,0.5,30,lambda:dist(*ort[:2])>70); w["heim_wlan"]=True; s.wlan_dbm=-54; time.sleep(0.5); w["heim_wlan_dbm"]=-50; t=time.time(); ok=warte(12,lambda:A.heim); pruef("WLAN schwach: Vorwarnung erst nach 8 s",ok and 7<time.time()-t<10 and "WLAN" in A.heim["text"],f"{time.time()-t:.1f} s"); s.notstopp("a"); time.sleep(0.4); pruef("Not-Stopp: keine Rückkehr",A.heim is None and not s.rueckkehr)
an[0]=False; s.laeuft=False
print(TEIL,"FEHLER:",fehler or "keine",flush=True); os._exit(1 if fehler else 0)
