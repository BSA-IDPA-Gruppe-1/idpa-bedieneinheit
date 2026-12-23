"""Zuverlässigkeit (NF05): Betriebsbuch, Taktwächter, Neustart nach Absturz, Ausschalten, kurzer Dauertest.
Aufruf: python3 tests/test_betrieb.py [Sekunden Dauertest, Standard 20]"""
import importlib,json,os,random,resource,signal,socket,subprocess,sys,tempfile,threading,time,urllib.request
from pathlib import Path
heim=tempfile.mkdtemp(); os.environ["USERPROFILE"]=heim; os.environ["HOME"]=heim
PROJ=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(PROJ)); sys.dont_write_bytecode=True; os.environ["PYTHONDONTWRITEBYTECODE"]="1"
DAUER=float(sys.argv[1]) if len(sys.argv)>1 else 20
fehler=[]
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" else ""),flush=True); fehler.append(n) if not ok else None
def warte(sek,bis):
    t=time.time()
    while time.time()-t<sek and not bis(): time.sleep(0.05)
    return bis()
def raises(fn):
    try: fn(); return None
    except ValueError as e: return str(e)
# ---- Programm als eigener Prozess, wie auf dem Pi
import waechter as w
with socket.socket() as so: so.bind(("127.0.0.1",0)); PORT=so.getsockname()[1]
buch=Path(heim)/"erkundung"/"betrieb.json"; buch.parent.mkdir(parents=True,exist_ok=True)
pruef("Vor dem ersten Start tut der Wächter nichts",w.pruefen(0)[0].startswith("nichts zu tun"))
kinder=[subprocess.Popen([sys.executable,"fahrzeug.py","--sim","--ohne-pin","--port",str(PORT)],cwd=PROJ,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)]
def bereit(): l=w.letzter_lauf(); return bool(l and l["art"]=="laeuft" and w.lebt(l) and w.antwortet(l))
pruef("Programm startet",warte(20,bereit)); pid=w.letzter_lauf()["pid"]
pruef("Läuft es, tut der Wächter nichts",w.pruefen(0)==("läuft",0))
os.kill(pid,signal.SIGKILL); kinder[0].wait(); t=time.time(); e=w.pruefen(0)[0]; ok=warte(20,lambda:bereit() and w.letzter_lauf()["pid"]!=pid); pruef("Absturz: Wächter startet neu",e=="neu gestartet" and ok,f"{time.time()-t:.1f} s bis zur Antwort")
def pc():
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/status",timeout=5) as a: return json.load(a)
st=pc(); pruef("Nach dem Neustart gesperrt",st["freigegeben"] is False); l=json.loads(buch.read_text())["laeufe"]; pruef("Absturz steht im Betriebsbuch",[x["art"] for x in l]==["absturz","laeuft"],[x["art"] for x in l])
pid=w.letzter_lauf()["pid"]; os.kill(pid,signal.SIGSTOP); taub=[]; n=0
for _ in range(3):
    if n<2: e,n=w.pruefen(n); taub.append(e)
e,n=w.pruefen(2); ok=warte(20,lambda:bereit() and w.letzter_lauf()["pid"]!=pid); pruef("Antwortet es dreimal nicht, wird es ersetzt",e=="neu gestartet" and ok and len(taub)==2,taub)
os.kill(w.letzter_lauf()["pid"],signal.SIGTERM); ok=warte(10,lambda:w.letzter_lauf()["art"]=="beendet"); time.sleep(1); pruef("Gewollt beendet: kein Neustart",ok and w.pruefen(0)[0].startswith("nichts zu tun"))
d=json.loads(buch.read_text()); d["laeufe"][-1].update(art="laeuft",pid=999999,befehl=[sys.executable,"-c","pass","fahrzeug.py"]); buch.write_text(json.dumps(d)); aus=[w.pruefen(0)[0] for _ in range(6)]; pruef("Höchstens 5 Neustarts in 10 Minuten",aus.count("neu gestartet")==3 and aus[-1]=="wartet",aus)
d["laeufe"][-1]["boot"]="anderer Systemstart"; buch.write_text(json.dumps(d)); pruef("Nach einem Neustart des Pi startet nur crontab",w.pruefen(0)[0]=="nichts zu tun, der Pi ist neu gestartet")
pruef("Wächter-Log",sum("neu gestartet" in z for z in w.LOG.read_text().splitlines())==5)
# ---- im selben Prozess
import betrieb, fahrzeug as f
f.PIN_AKTIV=False; s=f.Steuerung(sim=True); b=s.betrieb; pruef("Strom weg wird erkannt und ist kein Absturz",b.vorher["art"]=="strom" and b.punkt()["stufe"]=="ok",b.punkt()["wert"]); threading.Thread(target=s.schleife,daemon=True).start(); time.sleep(1)
def fahr(x,y,sek):
    t=time.time()
    while time.time()-t<sek: s.kontakt("a"); s.fahren_stufenlos(x,y,"a"); time.sleep(0.05)
s.kontakt("a"); s.freigeben("a",True); fahr(0.6,0,1.0); vorher=s.links.signal; pruef("Fahrzeug fährt",vorher!=0,vorher); pruef("Ausschalten während der Fahrt gesperrt",raises(lambda:b.system("ausschalten","a"))=="Zuerst anhalten")
faeden=threading.active_count(); fahr(0.6,0,0.5); vorher=s.links.signal; s.lock.acquire(); t=time.time(); warte(2,lambda:b.haengt); neutral=s.links.signal==0 and s.rechts.signal==0; s.lock.release(); pruef("Regelschleife hängt: Regler in unter 0,8 s auf Neutral",vorher!=0 and b.haengt and neutral and time.time()-t<0.8,f"{time.time()-t:.2f} s"); time.sleep(0.5); pruef("Danach geht es weiter",not b.haengt and b.lauf["haenger"]==1 and s.fehler is None)
s.fahren("stopp","a"); warte(2,lambda:not s.links.signal and not s.rechts.signal); pruef("Unbekannte Aktion abgewiesen",raises(lambda:b.system("rm","a"))); b.system("ausschalten","a"); pruef("Ausschalten: gesperrt, Meldung (Simulation)",b.sim_system=="ausschalten" and not s.freigegeben,s.meldung)
buch2=Path(heim)/"kaputt.json"; buch2.write_text("{halb"); k=betrieb.Betrieb(s,vars(f),buch2); pruef("Kaputtes Betriebsbuch wird ersetzt",len(json.loads(buch2.read_text())["laeufe"])==1)
# ---- Dauertest: zufällige Bedienung
m0=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss; b.lauf["takt_max_ms"]=0; t=time.time(); random.seed(1); s.freigeben("a",True); s.livebild.anfordern()
while time.time()-t<DAUER:
    z=random.random()
    if z<0.6: fahr(random.uniform(-1,1),random.uniform(-1,1),0.4)
    elif z<0.7: s.foto("a")
    elif z<0.8: s.kamera_setzen(random.uniform(-60,60),random.uniform(-30,30),True,"a")
    elif z<0.9: s.sperren("a"); s.freigeben("a",True)
    else: s.status("a"); time.sleep(0.2)
    s.kontakt("a")
s.fahren("stopp","a"); s.livebild.loslassen(); time.sleep(1); m1=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
pruef(f"Dauertest {DAUER:.0f} s ohne Fehler",s.fehler is None and b.lauf["programmfehler"]==0 and b.lauf["haenger"]==1,f"längster Takt {b.lauf['takt_max_ms']} ms"); pruef("Keine Fäden und kein Speicher bleiben liegen",threading.active_count()<=faeden+3 and m1-m0<60000,f"{threading.active_count()} statt {faeden} Fäden, {(m1-m0)//1024} MB mehr")
s.laeuft=False; print("FEHLER:",fehler or "keine",flush=True)
for p in Path("/proc").glob("[0-9]*/environ"):      # nur Prozesse aus diesem Testordner
    try:
        if heim.encode() in p.read_bytes() and int(p.parent.name)!=os.getpid(): os.kill(int(p.parent.name),signal.SIGKILL)
    except (OSError,ValueError): pass
os._exit(1 if fehler else 0)
