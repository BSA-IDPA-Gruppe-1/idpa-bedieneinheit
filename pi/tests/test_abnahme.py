"""Abnahme: alle 19 Tests aus dem Testplan des Pflichtenhefts, Protokoll, Fotos und Exporte.
Aufruf: python3 tests/test_abnahme.py [ablauf|messen|betrieb|export]   ohne Angabe laufen alle gleichzeitig."""
import base64,csv,io,json,math,os,random,re,shutil,subprocess,sys,tempfile,threading,time,zipfile
from pathlib import Path
TEILE=("ablauf","messen","betrieb","export")
if len(sys.argv)<2:
    ps=[subprocess.Popen([sys.executable,__file__,t],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True) for t in TEILE]
    aus=[p.communicate()[0] for p in ps]; print("".join(aus)); sys.exit(any(p.returncode for p in ps))
TEIL=sys.argv[1]
heim=tempfile.mkdtemp(); os.environ["USERPROFILE"]=heim; os.environ["HOME"]=heim
PROJ=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(PROJ)); sys.dont_write_bytecode=True
import abnahme as ab
import fahrzeug as f
fehler=[]
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" else ""),flush=True); fehler.append(n) if not ok else None
def raises(fn):
    try: fn(); return None
    except ValueError as e: return str(e)
s=f.Steuerung(sim=True); X=s.abnahme; H=s.heimweg; still=[True]; an=[True]
def app():
    while an[0]:
        if still[0]: s.kontakt("a")
        time.sleep(0.1)
def warte(sek,bis):
    t=time.time()
    while time.time()-t<sek and not bis(): time.sleep(0.02)
    return bis()
def tu(aktion,test=None,client="a",**w): return X.aktion(dict(aktion=aktion,test=test,**w),client)
def schritt(nr,kennung): return next(x for x in X.ansicht(nr)["schritte"] if x["id"]==kennung)
def stand(nr,kennung): return schritt(nr,kennung)["stand"]
def fahren(x,y,sek,client="a"):
    t=time.time()
    while time.time()-t<sek: s.fahren_stufenlos(x,y,client); time.sleep(0.05)
    s.fahren("stopp",client); warte(2,lambda:not s.links.signal and not s.rechts.signal)
def fertig(nr,bem="",**w): tu("abschliessen",nr,erfuellt=True,bemerkung=bem,**w)
for z in (s.schleife,app): threading.Thread(target=z,daemon=True).start()
time.sleep(1.5); s.kontakt("a"); s.freigeben("a",True)
# Bewegtes Fahrzeug im Testraum
wahr=[-0.45,-0.3,0.0]
def boden():
    alt=tuple(s.fahrspur.modell_pose)
    while an[0]:
        time.sleep(0.01); neu=tuple(s.fahrspur.modell_pose)
        if neu==alt or neu==(0.0,0.0,0.0): alt=neu; continue
        dx,dy,da=f.pose_differenz(alt,neu); alt=neu; wahr[2]+=math.degrees(da); w=math.radians(wahr[2])
        wahr[0]+=dy*math.sin(w)/1000; wahr[1]+=dy*math.cos(w)/1000; f.SimQuelle.standort=tuple(wahr)
f.SimQuelle.standort=tuple(wahr); threading.Thread(target=boden,daemon=True).start(); time.sleep(0.5)
PF=(PROJ/"dokumentation"/"latex"/"produktdokumentation.tex")

if TEIL=="ablauf":
    u=X.uebersicht(); pruef("19 Tests, 13 Primärziele",len(u["tests"])==19 and sum(t["primaer"] for t in u["tests"])==13 and all(t["stand"]=="offen" for t in u["tests"]))
    pruef("Nummern wie im Testplan",sorted(t["id"] for t in u["tests"])==sorted([f"F0{i}" for i in range(1,9)]+[f"NF{i:02d}" for i in range(1,12)]))
    pruef("Unbekannter Test und Aktion abgewiesen",raises(lambda:tu("start","F99")) and raises(lambda:tu("tanzen","F01")) and raises(lambda:X.ansicht("F99")))
    pruef("Jeder Test lässt sich anzeigen",all(json.dumps(X.ansicht(t["id"])) for t in u["tests"]))
    # F01 mit Handy und Tablet, Bewegung vom LiDAR bestätigt
    tu("start","F01",art="handy"); s.tempo_setzen(60,"a"); st=s.status("a")["abnahme"]; pruef("Testleiste zeigt den laufenden Test",st["test"]=="F01" and st["von"]==9 and st["naechstes"]=="Handy vorwärts",st)
    for x,y in ((0,1),(0,-1),(-1,0),(1,0)): fahren(x,y,1.3); time.sleep(0.8)
    d=X.daten["tests"]["F01"]["arbeit"]["geraete"].get("handy",{}); pruef("F01: vier Richtungen am Handy, vom LiDAR bestätigt",len(d)==4 and all(e["stand"]=="ok" for e in d.values()),{k:v["wert"] for k,v in d.items()})
    tu("geraet",art="tablet",client="b"); s.freigeben("a") if False else None; s.sperren("a"); s.kontakt("b"); s.freigeben("b",True)
    def appb():
        while an[0] and s.aktiver_client=="b": s.kontakt("b"); time.sleep(0.1)
    threading.Thread(target=appb,daemon=True).start()
    for x,y in ((0,1),(0,-1),(-1,0),(1,0)): fahren(x,y,1.3,"b"); time.sleep(0.8)
    d=X.daten["tests"]["F01"]["arbeit"]["geraete"].get("tablet",{}); pruef("F01: und am Tablet",len(d)==4 and all(e["stand"]=="ok" for e in d.values()),{k:v["wert"] for k,v in d.items()})
    v=X.ansicht("F01")["vorschlag"]; pruef("Noch offen: von Hand bestätigen",v["erfuellt"] is None and "folgt allen Befehlen" in v["text"],v); tu("haken","F01",name="gesehen",an=True); v=X.ansicht("F01"); pruef("Vorschlag erfüllt mit Messwert",v["vorschlag"]["erfuellt"] is True and "mit LiDAR bestätigt" in v["messwert"],v["messwert"])
    pruef("Nicht erfüllt braucht eine Begründung",raises(lambda:tu("abschliessen","F01",erfuellt=False)) and raises(lambda:tu("abschliessen","F01"))); fertig("F01")
    e=X.ergebnis("F01"); pruef("Ergebnis gespeichert, als Simulation markiert",e["erfuellt"] and e["simulation"] and len(e["schritte"])==9 and X.aktiv is None)
    s.sperren("b"); s.kontakt("a"); s.freigeben("a",True)
    # Felder
    tu("start","NF02"); pruef("Zahl mit Komma, Grenzen",not raises(lambda:tu("feld","NF02",name="laenge",wert="27,5")) and raises(lambda:tu("feld","NF02",name="laenge",wert="400")) and raises(lambda:tu("feld","NF02",name="laenge",wert="lang")) and raises(lambda:tu("feld","NF02",name="tiefe",wert="1")))
    tu("feld","NF02",name="breite",wert=22); pruef("Zu breit wird erkannt",stand("NF02","breite")=="fehler" and stand("NF02","laenge")=="ok" and X.ansicht("NF02")["vorschlag"]["erfuellt"] is False,X.ansicht("NF02")["vorschlag"])
    tu("feld","NF02",name="breite",wert=""); pruef("Feld leeren",stand("NF02","breite")=="offen"); tu("abschliessen","NF02",erfuellt=False,bemerkung="Kamera steht vor"); tu("start","NF02",neu=1); tu("neu","NF02"); pruef("Neu beginnen leert, das alte Ergebnis bleibt",X.ergebnis("NF02")["bemerkung"]=="Kamera steht vor" and not X.arbeit("NF02")["felder"])
    fertig("NF02",messwert="27 x 20 x 19 cm"); pruef("Verlauf behält den ersten Durchgang",len(X.ansicht("NF02")["verlauf"])==1 and X.ansicht("NF02")["ergebnis"]["messwert"]=="27 x 20 x 19 cm")
    # Bestätigung der vier Personen
    pruef("Bestätigen erst nach allen Primärzielen",raises(lambda:tu("bestaetigen",kuerzel="A")))
    for t in u["tests"]:
        if t["primaer"] and not (X.ergebnis(t["id"]) or {}).get("erfuellt"): fertig(t["id"])
    for k in ("AA","BB","CC"): tu("bestaetigen",kuerzel=k)
    pruef("Doppelt und leer abgewiesen",raises(lambda:tu("bestaetigen",kuerzel="aa")) and raises(lambda:tu("bestaetigen",kuerzel=" "))); pruef("Drei von vier: noch nicht fertig",not X.uebersicht()["fertig"]); tu("bestaetigen",kuerzel="DD"); d=X.abzug(); sim=X._fazit(d); [t["ergebnis"].update(simulation=False) for t in d["tests"].values() if t["ergebnis"]]; pruef("Alle vier: fertig, aber nicht mit Ergebnissen aus der Simulation",X.uebersicht()["fertig"] and "einstimmig" in X._fazit(d) and "gilt nicht als Abnahme" in sim); pruef("Fünfte Person abgewiesen",raises(lambda:tu("bestaetigen",kuerzel="EE")))
    fertig("F03"); pruef("Primärziel neu geprüft: Bestätigung beginnt neu",not X.daten["qs"] and "von vorne" in X.hinweis); tu("kopf",pruefer=" Gruppe  1 ",ort="Labor"); pruef("Kopf",X.daten["kopf"]=={"pruefer":"Gruppe 1","ort":"Labor"})
    # Neustart: alles noch da
    time.sleep(1.3); neu=ab.Abnahme(s,vars(f),X.ordner); pruef("Nach Neustart noch da",neu.uebersicht()["tests"]==X.uebersicht()["tests"] and neu.daten["kopf"]["ort"]=="Labor"); X.datei.write_text("{kaputt"); neu=ab.Abnahme(s,vars(f),X.ordner); pruef("Beschädigte Datei: beginnt neu, alte bleibt",neu.fehler and not neu.daten["tests"] and list(X.ordner.glob("protokoll_defekt_*")))
elif TEIL=="messen":
    # F02
    tu("start","F02"); pruef("F02: Rückkehr zuerst ausgeschaltet",stand("F02","ein")=="offen"); tu("tun","F02",name="einschalten"); tu("tun","F02",name="startpunkt"); time.sleep(1.3); s.tempo_setzen(60,"a"); ab.F02_STRECKE_MM=700; t=time.time()
    while time.time()-t<20 and s.status_rueckweg_m()<0.9: s.fahren_stufenlos(0,0.8,"a"); time.sleep(0.05)
    still[0]=False; warte(8,lambda:s.rueckkehr); warte(60,lambda:not s.rueckkehr); time.sleep(0.6); a=X.arbeit("F02")["ablauf"]; pruef("F02: Ablauf erkannt",stand("F02","getrennt")=="ok" and a.get("getrennt")=="während der Fahrt" and stand("F02","da")=="ok" and a.get("lidar_mm") is not None,a); still[0]=True
    tu("feld","F02",name="abstand",wert=7); v=X.ansicht("F02"); pruef("F02: Vorschlag und Messwert",v["vorschlag"]["erfuellt"] is True and "Abstand 7 cm" in v["messwert"] and "LiDAR" in v["messwert"],v["messwert"]); fertig("F02"); time.sleep(0.3); s.freigeben("a",True)
    # F05
    tu("start","F05"); tu("tun","F05",name="pruefen"); pruef("Zweite Messung gleichzeitig abgewiesen",raises(lambda:tu("tun","F05",name="pruefen"))); ok=warte(40,lambda:X.beschaeftigt is None); k=X.arbeit("F05").get("kamera"); pruef("F05: Bild der Simulation steht still, das wird gemeldet",ok and k and not k["schwenken"]["bewegt"] and stand("F05","schwenken")=="teil" and k["fps"]>10,k or X.hinweis)
    from PIL import Image
    gross=Image.open(PROJ/"static"/"sim.jpg").convert("RGB"); W,H=gross.size; q=lambda x,y:(lambda p:(gross.crop((x,y,x+W*7//10,y+H*7//10)).save(p,"JPEG"),p.getvalue())[1])(io.BytesIO())
    r,u,g=ab.bildverschiebung(q(0,0),q(W//10,0)); r2,u2,g2=ab.bildverschiebung(q(0,0),q(0,H//10)); pruef("F05: verschobenes Bild wird erkannt",abs(abs(r)-14.3)<2 and abs(u)<2 and abs(abs(u2)-14.3)<2 and abs(r2)<2 and min(g,g2)>7,f"{r:.0f}/{u:.0f} % Güte {g:.0f}, {r2:.0f}/{u2:.0f} % Güte {g2:.0f}")
    # F06
    tu("start","F06"); tu("tun","F06",name="bild"); b=X.arbeit("F06")["bild"]; pruef("F06: Bild gemessen und als Foto abgelegt",b["hell"]>0 and len(X.arbeit("F06")["fotos"])==1,b); tu("tun","F06",name="nacht"); pruef("F06: Nachtmodus",s.livebild.einstellungen["nacht"]); tu("tun","F06",name="nacht")
    # F07: 4 x 3 m
    f.SimQuelle.HINDERNISSE=(); wahr[:]=[0.2,0.4,0]; f.SimQuelle.standort=tuple(wahr); time.sleep(0.5); tu("start","F07"); tu("tun","F07",name="messen"); pruef("F07: Messen gesperrt, während es misst",X.ansicht("F07")["aktionen"][0]["gesperrt"]); warte(12,lambda:s.lidar.mittel is None and s.lidar.karte_info); pruef("F07: Wände erkannt",stand("F07","masse")=="ok",schritt("F07","masse")["wert"])
    tu("feld","F07",name="breite",wert="4.01"); tu("feld","F07",name="laenge",wert="3"); pruef("F07: Abweichung in der Toleranz, Länge und Breite vertauscht",stand("F07","abweichung")=="ok",X.ansicht("F07")["messwert"]); tu("feld","F07",name="laenge",wert="3.4"); pruef("F07: 40 cm daneben wird erkannt",stand("F07","abweichung")=="fehler",schritt("F07","abweichung")["wert"])
    k=f.konfig
    # NF08
    tu("start","NF08"); tu("feld","NF08",name="distanz",wert=12); tu("feld","NF08",name="wand",wert="Betonwand"); ab.NF08_FAHRT_S=2; tu("tun","NF08",name="hier"); s.fahren_stufenlos(0,0.3,"a"); fahren(0.6,0,2.5); pruef("NF08: Fahrt ohne Unterbruch",stand("NF08","fahrt")=="ok" and stand("NF08","funk")=="ok",X.ansicht("NF08")["messwert"])
    k.werte["rueckkehr_signalverlust"]=False; still[0]=False; time.sleep(0.9); still[0]=True; time.sleep(0.4); pruef("NF08: Unterbruch wird gezählt",stand("NF08","funk")=="fehler" and X.arbeit("NF08")["zaehler"]["signalverluste"]==1 and X.arbeit("NF08")["zaehler"]["luecke_ms"]>=450,X.arbeit("NF08")["zaehler"]["luecke_ms"])
    # NF09
    s.fahren("stopp","a"); time.sleep(0.5); tu("start","NF09"); pruef("NF09: ohne Massband abgewiesen",raises(lambda:tu("tun","NF09",name="messen")))
    for y,soll in ((1.5,51.5),(1.0,101.5),(0.0,201.4),(0.5,151.6),(-0.5,251.5)):
        wahr[:]=[0.2,y,0]; f.SimQuelle.standort=tuple(wahr); time.sleep(0.5); tu("feld","NF09",name="soll",wert=soll); tu("tun","NF09",name="messen"); warte(10,lambda:X.beschaeftigt is None)
    v=X.ansicht("NF09"); pruef("NF09: fünf Vergleiche, systematisch 15 mm zu kurz",len(v["tabelle"]["zeilen"])==5 and stand("NF09","genug")=="ok" and stand("NF09","gleich")=="ok",v["messwert"]); korr=[a for a in v["aktionen"] if a["id"]=="korrektur"]; pruef("NF09: Korrektur angeboten",bool(korr) and korr[0]["titel"][10:13] in ("+14","+15","+16"),korr)
    tu("tun","NF09",name="korrektur"); pruef("NF09: Korrektur gespeichert, Messung beginnt neu",13<=k["lidar_korrektur_mm"]<=17 and not X.arbeit("NF09")["messungen"],k["lidar_korrektur_mm"]); time.sleep(0.5); tu("feld","NF09",name="soll",wert=251.5); tu("tun","NF09",name="messen"); warte(10,lambda:X.beschaeftigt is None); m=X.arbeit("NF09")["messungen"][-1]; pruef("NF09: danach stimmt es",abs(m["ist"]-m["soll"])<4,f"{m['ist']-m['soll']:+.1f} mm")
    # NF10, NF11
    tu("start","NF10"); tu("tun","NF10",name="beginn"); time.sleep(1.1); tu("tun","NF10",name="ende"); tu("tun","NF10",name="check"); pruef("NF10: Laden und Startcheck",stand("NF10","ende")=="ok" and X.arbeit("NF10")["check"],X.ansicht("NF10")["messwert"])
    ab.LAUFZEIT_S=2; s.freigegeben or s.freigeben("a",True); tu("start","NF11"); tu("tun","NF11",name="voll"); fahren(0.7,0,2.6); pruef("NF11: Fahrzeit zählt",stand("NF11","zeit")=="ok" and stand("NF11","voll")=="ok",X.ansicht("NF11")["messwert"]); z=X.arbeit("NF11")["zaehler"]; z["fahrt_s"]=2000.0; z["dauer_s"]=2300.0; s.akku.verbraucht_wh=12.0; tu("tun","NF11",name="leer"); a=[x["titel"] for x in X.ansicht("NF11")["aktionen"] if x["id"]=="anpassen"]; alt=k["akku_motoren_w"]; tu("tun","NF11",name="anpassen"); pruef("NF11: Akku-Schätzung wird angepasst",bool(a) and k["akku_motoren_w"]!=alt,f"{a}, vorher {alt} W")
elif TEIL=="betrieb":
    # NF05, NF01, NF04, NF07, NF03, NF06, F03
    f.SimQuelle.HINDERNISSE=(); wahr[:]=[0.2,0.4,0]; f.SimQuelle.standort=tuple(wahr); time.sleep(0.4)
    tu("start","NF05"); ab.NF05_FAHRTEN=1; fahren(0.7,0,3.4); pruef("NF05: Fahrt gezählt, keine Störung",stand("NF05","fahrten")=="ok" and stand("NF05","absturz")=="ok" and stand("NF05","fehler")=="ok",X.ansicht("NF05")["messwert"]); f.SimQuelle.stumm=True; time.sleep(1.2); f.SimQuelle.stumm=False; time.sleep(0.8); pruef("NF05: LiDAR Ausfall wird gezählt",stand("NF05","lidar")=="fehler")
    s.sperren("a"); tu("start","NF01"); s.freigeben("a",True); fahren(0,0.5,0.6); fahren(0.7,0,0.6); s.kamera_setzen(20,0,True,"a"); s.foto("a"); time.sleep(0.3); offen=[x["id"] for x in X.ansicht("NF01")["schritte"] if x["stand"]=="offen"]; pruef("NF01: Aufgaben erkannt",not {"freigabe","vor","drehen","kamera","foto"}&set(offen) and "stopp" in offen,offen)
    s.lidar_aktion("mitteln","a"); warte(12,lambda:s.lidar.mittel is None); time.sleep(0.5); s.sperren("a"); time.sleep(0.3); tu("feld","NF01",name="hilfe",wert=0); tu("haken","NF01",name="fremd",an=True); pruef("NF01: ganz erledigt",X.ansicht("NF01")["vorschlag"]["erfuellt"] is True,X.ansicht("NF01")["messwert"])
    tu("start","NF04"); tu("tun","NF04",name="check"); pruef("NF04: Startcheck",X.arbeit("NF04")["check"]["text"].startswith("Startcheck"),X.arbeit("NF04")["check"]["text"])
    tu("start","NF07"); tu("feld","NF07",name="material",wert="601.49"); tu("feld","NF07",name="weiteres",wert="60"); pruef("NF07: Rechnung",X.ansicht("NF07")["messwert"].startswith("Material CHF 661.49") and len(X.ansicht("NF07")["werte"])==2,X.ansicht("NF07")["messwert"])
    tu("start","NF03"); tu("feld","NF03",name="gewicht",wert=3); pruef("NF03: genau 3 kg ist nicht unter 3 kg",stand("NF03","gewicht")=="fehler"); tu("feld","NF03",name="gewicht",wert="2,4"); pruef("NF03: 2,4 kg",stand("NF03","gewicht")=="ok",X.ansicht("NF03")["messwert"])
    pruef("Anderes Gerät darf nicht messen",s.freigeben("a",True) or raises(lambda:tu("tun","F07",client="z",name="messen")))
    # Foto vom Handy in Stücken
    from PIL import Image
    p=io.BytesIO(); Image.effect_noise((900,700),80).convert("RGB").save(p,"JPEG",quality=85); roh=p.getvalue(); st=[roh[i:i+33000] for i in range(0,len(roh),33000)]; tu("start","NF06")
    for i,t in enumerate(st): tu("foto_teil","NF06",teil=i,von=len(st),inhalt=base64.b64encode(t).decode())
    n=list(X.arbeit("NF06")["fotos"]); pruef("Foto vom Handy kommt ganz an",len(n)==1 and (X.fotos/n[0]).read_bytes()==roh,f"{len(roh)//1024} kB in {len(st)} Teilen"); pruef("Kein JPEG abgewiesen",raises(lambda:tu("foto_teil","NF06",teil=0,von=1,inhalt=base64.b64encode(b"<svg>").decode()))); pruef("Abruf nur mit gültigem Namen",X.abruf("foto/"+n[0]) and not X.abruf("foto/../protokoll.json") and not X.abruf("foto/x.jpg")); tu("foto_weg","NF06",name=n[0]); pruef("Foto löschen",not X.arbeit("NF06")["fotos"] and not (X.fotos/n[0]).exists())
    # Fehler im Test darf das Fahren nicht stören
    tu("start","F03"); X.tests["F03"].takt=lambda *a:1/0; time.sleep(0.3); pruef("Fehler in einem Test hält das Fahrzeug nicht an",X.aktiv is None and s.fehler is None and s.freigegeben,X.hinweis)
elif TEIL=="export":
    f.SimQuelle.HINDERNISSE=(); wahr[:]=[0.2,0.4,0]; f.SimQuelle.standort=tuple(wahr); time.sleep(0.4)
    tu("start","F08"); tu("tun","F08",name="pruefen"); warte(20,lambda:X.beschaeftigt is None); e=X.arbeit("F08")["exporte"]; pruef("F08: ohne Aufnahmen offen, nicht falsch",e["Foto"]["stand"]=="offen" and e["Karte PNG"]["stand"]=="offen" and not any(x["stand"]=="fehler" for x in e.values()),{k:v["text"] for k,v in e.items() if v["stand"]=="fehler"})
    s.einsatz_aktion({"aktion":"start","name":"Abnahme"},"a")
    s.lidar_aktion("mitteln","a"); warte(12,lambda:s.lidar.mittel is None and s.lidar.karte_info); s.foto("a"); s.video_aktion("start","a"); time.sleep(2.5); s.video_aktion("stopp","a"); time.sleep(1.0)
    tu("tun","F08",name="pruefen"); warte(40,lambda:X.beschaeftigt is None); e=X.arbeit("F08")["exporte"]; pruef("F08: alle Exporte gelesen",sum(x["stand"]=="ok" for x in e.values())>=9 and not any(x["stand"]=="fehler" for x in e.values()),{k:v["text"] for k,v in e.items()})
    p=X.abruf("testpaket.zip")[0]; z=zipfile.ZipFile(io.BytesIO(p)); pruef("Testpaket vollständig",z.testzip() is None and {"karte.pdf","karte.dxf","karte.png","INHALT.txt"}<=set(z.namelist()) and any(n.endswith(".avi") for n in z.namelist()),z.namelist())
    avi=X and ab.Exporte(X).neueste("video_*.avi"); d=avi.read_bytes(); defekt=avi.with_name("video_defekt.avi"); defekt.write_bytes(d[:len(d)//2]); pruef("Abgeschnittenes Video wird erkannt",raises(lambda:ab.avi_pruefen(defekt))); defekt.unlink()
    # Protokoll mit Sonderzeichen
    for t in X.tests: fertig(t,bem="Prüfung & 50 % <ok> «_#»" if t in ("F01","NF09") else "",messwert="12,5 m & 100 %" if t=="NF08" else None)
    tu("abschliessen","NF03",erfuellt=False,bemerkung="3,2 kg, zu schwer")
    c=list(csv.reader(io.StringIO(X.abruf("testprotokoll.csv")[0].decode("utf-8-sig")),delimiter=";")); pruef("CSV: 19 Zeilen, 9 Spalten",len(c)==20 and all(len(z)==9 for z in c)); h=X.abruf("testprotokoll.html")[0].decode(); pruef("HTML: maskiert, alle Tests, Simulation sichtbar",h.count("<td><b>")==19 and "&lt;ok&gt;" in h and "Simulation" in h)
    pruef("Alle Exporte sagen, dass es eine Simulation war",all("Simulation" in X.abruf(n)[0].decode("utf-8-sig") for n in ("testprotokoll.csv","testprotokoll_tabellen.tex")))
    z=zipfile.ZipFile(io.BytesIO(X.abruf("testprotokoll.zip")[0])); pruef("ZIP vollständig",{"testprotokoll.html","testprotokoll.csv","testprotokoll.json","testprotokoll.tex","testprotokoll_tabellen.tex","preambel.tex"}<=set(z.namelist()),z.namelist()[:8])
    o=Path(tempfile.mkdtemp()); z.extractall(o); Path("/tmp/testprotokoll_probe").mkdir(exist_ok=True)
    if shutil.which("pdflatex"):
        for _ in (1,2): r=subprocess.run(["pdflatex","-interaction=nonstopmode","-halt-on-error","testprotokoll.tex"],cwd=o,capture_output=True,text=True,errors="replace")
        log=(o/"testprotokoll.log").read_text(errors="replace"); pruef("LaTeX lässt sich übersetzen",r.returncode==0 and "Overfull \\hbox (1" not in log,(re.findall(r"^! .*",log,re.M) or re.findall(r"Overfull[^\n]*",log))[:3]); shutil.copy(o/"testprotokoll.pdf","/tmp/testprotokoll_probe/") if r.returncode==0 else None
    else: print("--   LaTeX übersprungen, pdflatex fehlt")
    pruef("Leeres Protokoll geht auch",ab.Abnahme(s,vars(f),Path(tempfile.mkdtemp())/"x").html().count("<tr>")>=19)
an[0]=False; s.laeuft=False
print(TEIL,"FEHLER:",fehler or "keine",flush=True); os._exit(1 if fehler else 0)
