"""Flüssiger fahren: Bremsrampe, sofortiges Halten, Doppeltipp, LiDAR Rate, Sendetakt bei langsamem Internet."""
import http.client,json,os,subprocess,sys,tempfile,threading,time
from pathlib import Path
heim=tempfile.mkdtemp(); os.environ["USERPROFILE"]=heim; os.environ["HOME"]=heim
PROJ=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(PROJ)); sys.dont_write_bytecode=True
import fahrzeug as f
from playwright.sync_api import sync_playwright
fehler=[]
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" else ""),flush=True); fehler.append(n) if not ok else None

# --- Regler einzeln ---
def regler(inv=False): return f.Regler("T",1,inv,1.0,f.SimPWM)
def lauf(r,n,t=0.0):
    werte=[]
    for i in range(n): r.takt(0.02,t+i*0.02); werte.append(round(r.ist,3))
    return werte
r=regler(); r.soll=0.6; lauf(r,30); r.soll=0.0; w=lauf(r,15)
pruef("Loslassen: Gas läuft in rund 0,2 s aus",w[0]>0.5 and w[4]>0.2 and w[10]==0.0 and w==sorted(w,reverse=True),w[:12])
r=regler(); r.soll=0.6; lauf(r,30); r.hart=True; r.soll=0.0; pruef("Hart: sofort null",lauf(r,1)==[0.0])
r=regler(); r.soll=0.6; lauf(r,30); r.soll=0.3; pruef("Weniger Gas: gleitet auf den neuen Wert, nicht darunter",lauf(r,20)[-1]==0.3 and min(lauf(r,5))==0.3)
r=regler(); r.soll=0.6; lauf(r,30); r.soll=-0.6; w=lauf(r,40); pruef("Richtungswechsel: über null, dann rückwärts",w[0]>0.5 and 0.0 in w and w[-1]==-0.6,w[:14])
r=regler(); r.soll=0.6; lauf(r,30); r.sofort_neutral(); pruef("sofort_neutral bleibt sofort",r.signal==0 and r.ist==0)
a,b=regler(True),regler(False); a.soll=b.soll=0.3
pruef("Beide Seiten fahren gleichzeitig an",lauf(a,20)==lauf(b,20) and all(True for _ in [0]) and abs(a.signal)==abs(b.signal))
a,b=regler(True),regler(False); a.soll=b.soll=0.3; gleich=True
for i in range(20): a.takt(0.02,i*0.02); b.takt(0.02,i*0.02); gleich&=abs(a.signal+b.signal)<1e-9
pruef("Reglersignale links und rechts in jedem Takt gleich",gleich)
f.konfig.werte["bremsrampe"]=20.0; r=regler(); r.soll=0.6; lauf(r,30); r.soll=0.0; pruef("Bremsrampe 20: wie früher sofort",lauf(r,1)==[0.0]); f.konfig.werte["bremsrampe"]=3.0

# --- Steuerung: Sicherheitsstopps ohne Rampe ---
s=f.Steuerung(sim=True); threading.Thread(target=s.schleife,daemon=True).start(); time.sleep(1.2)
s.lidar.laeuft=False; time.sleep(.3)                # LiDAR Abstände unten von Hand
def fahrend():
    s.notstopp("a"); s.lidar.vorne_mm=2000; s.kontakt("a"); s.freigeben("a",True); t=time.time()
    while time.time()-t<0.6: frisch(); s.kontakt("a"); s.fahren("vor","a"); time.sleep(0.03)
    return s.links.ist
def frisch(): s.lidar.letzte_umdrehung=s.lidar.letztes_paket=time.monotonic()
def nach(ms): time.sleep(ms/1000); return s.links.ist,s.rechts.ist
g=fahrend(); s.fahren("stopp","a"); w=nach(50); pruef("Loslassen: nach 50 ms noch Gas",0<w[0]<g,(round(g,2),w)); w=nach(300); pruef("  nach 350 ms steht es",w==(0,0),w)
fahrend(); s.stopp_taste("a"); pruef("Stopp-Taste: sofort",nach(0)==(0,0))
fahrend(); s.stopp_taste("fremd"); pruef("Stopp-Taste eines fremden Geräts wirkt nicht",s.links.ist>0)
fahrend(); s.notstopp("b"); pruef("Not-Stopp: sofort",nach(0)==(0,0) and not s.freigegeben)
g=fahrend(); s.lidar.vorne_mm=100; frisch(); w=nach(60); pruef("Kollisionsschutz: sofort, ohne Rampe",s.kollision_sperre and w==(0,0),(round(g,2),w))
fahrend(); t=time.time()
while s.links.ist and time.time()-t<2: time.sleep(0.005)
pruef("Signalverlust: steht nach 0,5 s",0.4<time.time()-t<0.6,f"{time.time()-t:.2f} s")
s.laeuft=False

# --- App im Browser: LiDAR Rate und Sendetakt ---
PORT=8089; B=f"http://127.0.0.1:{PORT}"
proc=subprocess.Popen([sys.executable,str(PROJ/"fahrzeug.py"),"--sim","--ohne-pin","--port",str(PORT)],env=dict(os.environ,PYTHONUTF8="1"),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
def anfrage(pfad,d=None):
    k=http.client.HTTPConnection("127.0.0.1",PORT,timeout=3); k.request("GET" if d is None else "POST",pfad,None if d is None else json.dumps(d),{"Content-Type":"application/json"}); return json.loads(k.getresponse().read())
# Internet nachgebildet: jede Richtung 140 ms plus Schwankung, Reihenfolge bleibt, alle 5 s ein Aussetzer bis 350 ms (kürzer als der Watchdog)
NETZ="""window.FERN_LAEUFT=true;(()=>{const echt=window.fetch.bind(window);let z=7;const zufall=()=>(z=(z*16807)%2147483647)/2147483647;
const leitung=()=>{let frei=0,naechst=performance.now()+5000;return ()=>{const j=performance.now();if(j>naechst){frei=Math.max(frei,j+150+200*zufall());naechst=j+5000;}
frei=Math.max(frei,j+140-60*Math.log(1-zufall()));return new Promise(r=>setTimeout(r,frei-j));};};const hin=leitung(),her=leitung();
window.fetch=async(u,o={})=>{if(!/fahren|herzschlag/.test(u))return echt(u,o);const{signal,...rest}=o;
return await new Promise((ok,nein)=>{if(signal)signal.addEventListener("abort",()=>nein(new DOMException("x","AbortError")));(async()=>{await hin();const a=await echt(u,rest);await her();ok(a);})().catch(nein);});};})();"""
try:
    time.sleep(4)
    with sync_playwright() as w:
        br=w.chromium.launch(channel="chrome")
        for name,skript in (("WLAN",None),("schwaches Internet",NETZ)):
            ctx=br.new_context(viewport={"width":1180,"height":820}); pg=ctx.new_page(); jf=[]; pg.on("pageerror",lambda e:jf.append(str(e)))
            if skript: pg.add_init_script(skript)
            pg.goto(B); pg.wait_for_timeout(2500)
            if not skript:
                n=pg.evaluate("new Promise(r=>{const a=new Set(),i=setInterval(()=>a.add(lidarNr),10);setTimeout(()=>{clearInterval(i);r(a.size/4)},4000)})")
                pruef("LiDAR: rund 10 Bilder pro Sekunde in der App",8<=n<=12,n)
            cid=pg.evaluate("CLIENT"); anfrage("/api/freigabe",{"client":cid,"ohne_schutz":True}); pg.wait_for_timeout(500)
            anfrage("/api/tempo",{"client":cid,"tempo":0.1})
            dauer=6 if not skript else 25
            pg.evaluate("s=>{tab='fahren';druecken('links');}",0); ende=time.time()+dauer; verluste=steht=anz=0; alt=False; pg.wait_for_timeout(600)
            while time.time()<ende:
                st=anfrage("/api/status?client=beobachter"); anz+=1; steht+=st["zustand"]=="Stillstand"; verluste+=st["signalverlust"] and not alt; alt=st["signalverlust"]; pg.wait_for_timeout(20)
            pruef(f"{name}: kein Signalverlust in {dauer} s Fahrt",verluste==0 and steht==0,f"{verluste} Verluste, steht {100*steht//anz} %")
            pg.evaluate("loslassen()"); pg.wait_for_timeout(1200); st=anfrage("/api/status?client=beobachter"); pruef(f"{name}: steht nach dem Loslassen",st["links_us"]==st["rechts_us"]==1500)
            pruef(f"{name}: keine Skriptfehler",not jf,jf[:2]); anfrage("/api/notstopp",{"client":cid}); ctx.close()
        br.close()
finally: proc.terminate()
print("FEHLER:",fehler or "keine"); os._exit(1 if fehler else 0)
