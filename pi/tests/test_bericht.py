"""PDF-Bericht nach jeder selbständigen Fahrt: Ablauf mit Foto, Karte und Rückkehr, Raum erfassen, Abbruch, Fehlerfälle. Schnelle Simulation aus simulation/.
Aufruf: python3 tests/test_bericht.py"""
import csv,io,json,math,os,re,subprocess,sys,tempfile,time,types,zlib
from pathlib import Path
PROJ=Path(__file__).resolve().parents[1]; sys.path[:0]=[str(PROJ),str(PROJ/"simulation")]; sys.dont_write_bytecode=True
fehler=[]
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" and not ok else ""),flush=True); fehler.append(n) if not ok else None

def simulation(welt,seed=3):
    import automation,erkundung,fahrspur,heimweg,navigation,sim_welt
    erkundung.SYNCHRON=fahrspur.SYNCHRON=True
    def vorher(sim):
        erkundung.anschliessen(vars(sim.m)); automation.time=heimweg.time=navigation.time=types.SimpleNamespace(monotonic=sim.uhr.monotonic,sleep=time.sleep,time=time.time,strftime=time.strftime,localtime=time.localtime)
    s=sim_welt.Simulation(str(PROJ/"fahrzeug.py"),sim_welt.WELTEN[welt](),tempfile.mkdtemp(),vorher=vorher,vmax=700,zufall=seed); st=s.st; n=[0]
    def foto(client):
        from PIL import Image
        n[0]+=1; name=f"foto_20261223_1500{n[0]:02d}_000.jpg"; Image.new("RGB",(1536,864),"#567").save(s.m.ablage_ordner()/name)
        with st.lock: st.protokoll.schreiben("Foto "+name,st,client)
        return name
    st.foto=foto
    for _ in range(70): s.tick()
    st.freigeben("app",True); st.tempo_setzen(35,"app")
    for _ in range(20): s.tick()
    s.S=st.automation.schreiber; s.dauer=[]; takt=s.S.takt
    def gemessen(jetzt): t=time.thread_time(); takt(jetzt); s.dauer.append(time.thread_time()-t)          # Rechenzeit, sonst zählt die Wartezeit auf andere Tests mit
    s.S.takt=gemessen
    return s
def lauf(s,laeuft,sek):
    ende=s.uhr.t+sek; n=0
    while laeuft() and s.uhr.t<ende:
        s.tick(); time.sleep(0.006); n+=1
        if n%5==0: s.st.kontakt("app")
def warten(s): lauf(s,lambda:s.st.automation.lauf or s.st.ek or s.st.rueckkehr or s.S.fahrt,200); [f.join(60) for f in s.S.faeden]
def start(s,schritte,**k): s.st.automation.aktion({"aktion":"start","automation":dict({"name":"Prüfung (ä) «1»","schritte":schritte,"wiederholen":1,"hindernis":"weiter","tempo":25},**k)},"app")
def pdf_lesen(pfad):
    """(Seiten, Text) ohne fremde Pakete. Prüft auch die Querverweistabelle."""
    d=pfad.read_bytes(); x=int(re.search(rb"startxref\n(\d+)",d)[1]); assert d[x:x+4]==b"xref"
    for i,z in enumerate(re.findall(rb"(\d{10}) 00000 n",d[x:]),1): assert d[int(z):].startswith(b"%d 0 obj"%i),i
    t=b"".join(zlib.decompress(m) for m in re.findall(rb"/Filter /FlateDecode >>\nstream\n(.*?)\nendstream",d,re.S))
    return len(re.findall(rb"/Type /Page ",d)),b" ".join(re.findall(rb"\((.*?)(?<!\\)\) Tj",t)).decode("cp1252")
def dateien(s): o=s.m.ablage_ordner(); return sorted(o.glob("bericht_*.pdf")),sorted(o.glob("bericht_*.csv"))

def ablauf():
    import bericht
    s=simulation("testraum"); A=s.st.automation
    start(s,[{"art":"karte"},{"art":"fahren","cm":40},{"art":"foto"},{"art":"drehen","grad":90},{"art":"foto"},{"art":"rueckkehr"}])
    s.tick(); d=A.daten(); pruef("Ablauf startet, ohne gespeichert zu sein",A.lauf is not None and not A.liste); pruef("App bekommt die Schritte der laufenden Fahrt",d["laufend"]["schritte"][1]["cm"]==40 and d["direkt"])
    warten(s); p,c=dateien(s); pruef("Genau ein Bericht, auch mit Rückkehr",len(p)==len(c)==1,p); seiten,t=pdf_lesen(p[0])
    pruef("Mehrere Seiten",seiten>=8,seiten)
    for w in ("Prüfung \\(ä\\) «1»","Abgeschlossen","SIMULATION","Tempo","Abstand vorne","Gefahrene Strecke","Akku","Gemessene LiDAR-Karten","Fotos","90° nach rechts drehen","Inhaltsverzeichnis","Zusammenfassung","Soll und Ist der Bewegungen","Raummasse aus den LiDAR-Karten","Stellsignal der Motorregler","Abstand hinten","Nächstes Hindernis rundum","Leistung, geschätzt","Kennwerte der Messgrössen","Messabweichung des LiDAR laut Datenblatt","Fahrprotokoll","Zurück zum Startpunkt fahren","Startpunkt erreicht"): pruef(f"PDF enthält «{w}»",w in t)
    pruef("Fotos sind eingebettet",p[0].read_bytes().count(b"/DCTDecode")==2)
    z=list(csv.reader(io.StringIO(c[0].read_text(encoding="utf-8-sig")),delimiter=";")); pruef("CSV mit allen Spalten",z[0]==list(bericht.SPALTEN) and len(z[0])==20 and all(len(r)==20 for r in z)); ende=[float(v) for v in z[-1][:5]]
    pruef("Weg endet am Start",math.hypot(ende[1],ende[2])<150,ende); wirklich=s.weg; pruef("Strecke stimmt mit der gefahrenen überein",abs(ende[4]-wirklich)<max(150,.12*wirklich),(ende[4],wirklich))
    v=[dict(zip(z[0],r)) for r in z[1:]]; pruef("Neue Spalten sind gefüllt",all(any(r[k]!="" for r in v) for k in ("Abstand_hinten_mm","Naechstes_Hindernis_mm","Naechstes_Hindernis_Grad","Leistung_geschaetzt_W")) and max(float(r["LiDAR_Punkte"]) for r in v)>300 and 8<float(v[-1]["LiDAR_Hz"])<12,v[-1])
    nr=[int(n) for n in re.findall(r"Abbildung (\d+):",t)]; tn=[int(n) for n in re.findall(r"Tabelle (\d+):",t)]; pruef("Abbildungen und Tabellen fortlaufend nummeriert",nr==list(range(1,len(nr)+1)) and tn==list(range(1,len(tn)+1)) and len(nr)>=5 and len(tn)>=10,(nr,tn)); pruef("Verweise zeigen auf vorhandene Nummern",max(map(int,re.findall(r"Abbildung(?:en \d+ bis)? (\d+)",t)))<=len(nr) and max(map(int,re.findall(r"Tabelle (\d+)",t)))<=len(tn))
    verz=t[t.index("Inhaltsverzeichnis"):].split(" / ")[0]; pruef("Inhaltsverzeichnis mit allen Kapiteln",all(w in verz for w in ("Aufgabe und Ablauf","Messeinrichtung und Verfahren","Fahrgenauigkeit","Statistische Auswertung","Messunsicherheit und Grenzen","Ereignisse","Daten")))
    roh=p[0].read_bytes(); pruef("Schriften sind eingebettet",roh.count(b"/Subtype /Type1C")==4 and b"Helvetica" not in roh)
    b=A.stand_neben()["bericht"]; l=A.daten()["berichte"]; pruef("App meldet «fertig» mit Verweisen",b["stand"]=="fertig" and b["pdf"].endswith(p[0].name) and b["ok"] and b["fotos"]==2,b); pruef("Bericht steht in der Liste",len(l)==1 and l[0]["pdf"]==b["pdf"])
    j=json.loads(next(s.S.ordner.glob("bericht_*.json")).read_text()); k=[x["lage"] for x in j["karten"]]; pruef("Karte am richtigen Ort",len(k)==1 and math.hypot(*k[0][:2])<60,k); m=[x for x in j["schritte"] if x.get("rest") is not None]; pruef("Soll und Ist je Bewegung",[(x["art"],x["soll"]) for x in m]==[("fahren",40),("drehen",90)] and all(abs(x["rest"])<=6 for x in m),j["schritte"]); f=[x["lage"] for x in j["fotos"]]; pruef("Foto vorne aufgenommen",300<f[0][1]<520,f)
    pruef("Schreibt höchstens 5 ms im Regeltakt",sorted(s.dauer)[-3]<.005,max(s.dauer))
    pruef("Bericht im Protokoll",any("Bericht bericht_" in z["text"] for z in s.st.protokoll.letzte(50)))
    p[0].unlink(); pruef("Gelöschter Bericht verschwindet aus der Liste",A.daten()["berichte"]==[])
def raum():
    s=simulation("zimmer"); s.st.erkunden_aktion("start","app"); lauf(s,lambda:not s.S.fahrt,5); pruef("«Raum erfassen» schreibt mit",bool(s.S.fahrt)); warten(s); p,_=dateien(s); pruef("Bericht nach «Raum erfassen»",len(p)==1,s.st.meldung)
    j=json.loads(next(s.S.ordner.glob("bericht_*.json")).read_text()); g=j["gesamtkarte"]; pruef("Gesamtkarte im Bericht",len(g["punkte"])>200 and len(g["standorte"])>1); _,t=pdf_lesen(p[0]); pruef("Ergebnis im PDF","Raum selbst erfassen" in t and "Erkundung fertig" in t and "Abgeschlossen" in t)
    xy=[(q[1],q[2]) for q in j["proben"] if q[1] is not None]; pruef("Weg liegt in der Karte",xy and math.hypot(*xy[-1])<200,xy[-1:])
def abbruch():
    s=simulation("testraum"); A=s.st.automation; pruef("Ohne Fahrt kein Bericht",A.stand_neben()["bericht"] is None)
    start(s,[{"art":"foto"},{"art":"fahren","cm":60},{"art":"warten","s":60}]); lauf(s,lambda:True,12); s.st.not_stopp("app") if hasattr(s.st,"not_stopp") else s.st.notstopp("app"); warten(s)
    p,_=dateien(s); pruef("Bericht auch nach Not-Stopp",len(p)==1); _,t=pdf_lesen(p[0]); pruef("Bericht nennt den Not-Stopp","Nicht vollständig" in t and "Not-Stopp" in t); pruef("Not vollständig in der App",not A.stand_neben()["bericht"]["ok"])
    s.st.freigeben("app",True); [s.tick() for _ in range(20)]
    start(s,[{"art":"warten","s":4}],name="Erste"); warten_lauf=lambda:lauf(s,lambda:A.lauf,30); warten_lauf(); start(s,[{"art":"warten","s":5}],name="Zweite"); warten(s)
    n=[b["name"] for b in A.daten()["berichte"]]; pruef("Zwei Fahrten gleich nacheinander, zwei Berichte",set(n[:2])=={"Erste","Zweite"} and len(n)==3,n)
    start(s,[{"art":"warten","s":1}],name="Kurz"); warten(s); pruef("Unter 3 s ohne Weg kein Bericht",len(A.daten()["berichte"])==3)
def fehlerfaelle():
    s=simulation("testraum"); A=s.st.automation; s.S._messen=lambda *a:1/0; start(s,[{"art":"fahren","cm":30},{"art":"warten","s":2}]); warten(s)
    pruef("Fehler beim Mitschreiben hält die Fahrt nicht an","fertig" in s.st.meldung or s.weg>200,(s.st.meldung,s.weg)); pruef("App meldet den Fehler",A.stand_neben()["bericht"]["stand"]=="fehler")
    del s.S._messen; s.S.ordner=Path("/proc/gibtesnicht"); start(s,[{"art":"warten","s":4}]); warten(s); pruef("Kein Platz zum Schreiben: gemeldet statt abgestürzt",A.stand_neben()["bericht"]["stand"]=="fehler",A.stand_neben()["bericht"])
    for tempo in (15,40):
        x,y,a=s.x,s.y,s.a; d=-1 if tempo==15 else 1; start(s,[{"art":"fahren","cm":40*d}],tempo=tempo); lauf(s,lambda:A.lauf,60); ist=((s.x-x)*math.sin(a)+(s.y-y)*math.cos(a))/10; pruef(f"Tempo {tempo} %: 40 cm",abs(ist-40*d)<=6,(round(ist,1),s.st.meldung))
    try: start(s,[]); pruef("Leerer Ablauf abgewiesen",False)
    except ValueError: pruef("Leerer Ablauf abgewiesen",True)
def zeichnen():
    import bericht
    leer={"name":"X","zeit":"2026-12-28T10:00:00","einsatz":None,"simulation":False,"version":"2","proben":[],"schritte":[{"art":"warten","text":"warten","runde":1,"nr":1,"ab":0,"bis":0,"weg_mm":0,"grad":0}],"ereignisse":[],"fotos":[],"karten":[],"bilder":[],"gesamtkarte":None,"teile":[{"art":"automation","text":"","ok":True}],"einstellungen":[],"sperre_mm":150,"warnung_mm":300,"dauer_s":0,"weg_mm":0}
    pruef("Bericht ohne Messwerte",bericht.bericht_pdf(leer).startswith(b"%PDF"))
    pruef("Keine «–0»",bericht.zahl(-.001,2)=="0,00" and bericht.zahl(-1.25,1) in ("–1,2","–1,3") and bericht.vorzeichen(-.2)=="±0" and bericht.vorzeichen(3)=="+3")
    w=bericht.statistik([(0,1.0),(1,None),(2,3.0),(3,3.0)],4); pruef("Kennwerte nach Zeit gewichtet",w[0]==3 and w[1]==1 and w[3]==3 and abs(w[2]-7/3)<.01 and abs(w[4]-.943)<.01,w); pruef("Sprung bei ±180° unterbricht die Linie",bericht.ohne_sprung([(0,170),(1,-170)])==[(0,170),(1,None),(1,-170)])
    from berichtschrift import SCHRIFTEN; pruef("Schrift hat alle Zeichen",all(b for _,br,_,_ in SCHRIFTEN.values() for b,c in zip(br,range(32,256)) if bytes([c]).decode("cp1252","ignore") not in ("","\x7f")))
    n=9000; lang=dict(leer,name="Sehr langer Name "*4,dauer_s=3600,weg_mm=90000,proben=[[i*.4,round(3e4*math.sin(i/900)),round(2e4*math.cos(i/700)),i%360-180,i*10,20,20,None if i%50<5 else 500+i%900,90,-60,55.0,1] for i in range(n)],
        ereignisse=[{"t":i,"text":"Ein Ereignis mit langem Text "*(1+i%6),"lage":[0,0,0]} for i in range(300)],schritte=[dict(leer["schritte"][0],ab=i*36,bis=i*36+36) for i in range(100)],fotos=[{"datei":"/gibt/es/nicht.jpg","t":i,"lage":[i*50,0,0],"vorne_mm":None} for i in range(45)])
    t=time.time(); d=bericht.bericht_pdf(lang); pruef("Lange Fahrt mit vielen Ereignissen",len(d)<3e6 and time.time()-t<10,(len(d),time.time()-t))
if len(sys.argv)>1: globals()[sys.argv[1]](); os._exit(1 if fehler else 0)
teile=[(n,subprocess.Popen([sys.executable,__file__,n],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)) for n in ("ablauf","raum","abbruch","fehlerfaelle","zeichnen")]
for n,p in teile:
    aus=p.communicate(timeout=300)[0]; print(aus,end="")
    if p.returncode: fehler.append(n)
print("FEHLER:",fehler or "keine",flush=True); os._exit(1 if fehler else 0)
