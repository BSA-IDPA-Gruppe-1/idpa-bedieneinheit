"""Videos als MP4 (videos.py) und Abspielen auf dem iPhone (Range). Mit PyAV, sonst nur die Teile ohne.
Aufruf: python3 tests/test_videos.py"""
import io,os,sys,tempfile,threading,time,urllib.request
from pathlib import Path
heim=tempfile.mkdtemp(); os.environ["USERPROFILE"]=heim; os.environ["HOME"]=heim
PROJ=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(PROJ)); sys.dont_write_bytecode=True
import fahrzeug as f, videos, abnahme
fehler=[]
def pruef(n,ok,info=""):
    print(("OK   " if ok else "FAIL ")+n+(f"  [{info}]" if info!="" else ""),flush=True); fehler.append(n) if not ok else None
def warte(sek,bis):
    t=time.time()
    while time.time()-t<sek and not bis(): time.sleep(0.05)
    return bis()
for k,g,soll in (("bytes=0-1",100,(0,1)),("bytes=10-",100,(10,99)),("bytes=-5",100,(95,99)),("bytes=90-500",100,(90,99)),("bytes=100-",100,None),("bytes=-",100,None),("bytes=5-2",100,None),(None,100,None),("bytes=0-1,5-6",100,None),("bytes=0-",0,None)):
    if videos.bereich(k,g)!=soll: pruef(f"Range {k}",False,videos.bereich(k,g))
pruef("Range Kopfzeilen",not fehler)
s=f.Steuerung(sim=True); f.PIN_AKTIV=False; threading.Thread(target=s.schleife,daemon=True).start()
srv=f.Webserver(("127.0.0.1",0),f.handler_erstellen(s)); threading.Thread(target=srv.serve_forever,daemon=True).start(); URL=f"http://127.0.0.1:{srv.server_address[1]}"
def hol(p,**k):
    a=urllib.request.urlopen(urllib.request.Request(URL+p,headers=k)); return a.status,dict(a.headers),a.read()
time.sleep(1.0); s.video_aktion("start","a"); time.sleep(2.2); pruef("Während der Aufnahme wird nicht umgewandelt",not s._zeit_fuer_mp4()); s.video_aktion("stopp","a"); avi=abnahme.Exporte(s.abnahme).neueste("video_*.avi"); n,sek=abnahme.avi_pruefen(avi); pruef("AVI vollständig",n>30,f"{n} Bilder, {sek:.1f} s")
if videos.verfuegbar():
    import av
    mp4=avi.with_suffix(".mp4"); t=time.time(); ok=warte(30,mp4.exists); pruef("MP4 entsteht von selbst",ok,f"{time.time()-t:.1f} s, {avi.stat().st_size//1024} kB AVI, {mp4.stat().st_size//1024 if ok else 0} kB MP4")
    with av.open(str(mp4)) as c:
        v=c.streams.video[0]; m=sum(1 for _ in c.decode(v)); pruef("MP4: H.264, gleich viele Bilder und gleiche Dauer",v.codec_context.name=="h264" and v.codec_context.pix_fmt=="yuv420p" and m==n and abs(float(c.duration)/1e6-sek)<0.2,f"{m} Bilder, {float(c.duration)/1e6:.2f} s")
    roh=mp4.read_bytes(); pruef("Abspielen beginnt sofort (Index vorne)",roh.index(b"moov")<roh.index(b"mdat")); pruef("Zeit wie beim Original, nichts Halbes liegt herum",abs(mp4.stat().st_mtime-avi.stat().st_mtime)<1 and not list(avi.parent.glob("*.teil")))
    st,k,b=hol("/daten/"+mp4.name+"?ansicht=1",Range="bytes=0-1"); pruef("iPhone: Teilabruf",st==206 and b==roh[:2] and k["Content-Range"]==f"bytes 0-1/{len(roh)}" and k["Content-Type"]=="video/mp4",k.get("Content-Range")); st,k,b=hol("/daten/"+mp4.name); pruef("Ganz laden geht weiterhin",st==200 and b==roh)
    # beschädigt, Neustart, ausgeschaltet
    d=avi.read_bytes(); kaputt=avi.with_name("video_20200101_000000.avi"); kaputt.write_bytes(d[:len(d)//2]); s.umwandler.dazu(kaputt); ok=warte(20,lambda:kaputt.with_suffix(".mp4").exists() or s.umwandler.fehler); pruef("Abgeschnittenes Video: was da ist, wird gerettet",ok and kaputt.is_file(),s.umwandler.fehler or f"{kaputt.with_suffix('.mp4').stat().st_size//1024} kB")
    leer=avi.with_name("video_20200101_000001.avi"); leer.write_bytes(b"RIFF"); s.umwandler.dazu(leer); warte(10,lambda:s.umwandler.fehler); pruef("Unbrauchbares Video: Meldung, kein Absturz",bool(s.umwandler.fehler) and not leer.with_suffix(".mp4").exists() and s.fehler is None,s.umwandler.fehler); leer.unlink()
    mp4.unlink(); (avi.parent/"video_x.teil").write_bytes(b"x"); s.umwandler.nachholen([avi.parent]); ok=warte(30,mp4.exists); pruef("Nach einem Neustart wird nachgeholt und aufgeräumt",ok and not (avi.parent/"video_x.teil").exists())
    f.konfig.werte["video_mp4"]=False; mp4.unlink(); s.umwandler.dazu(avi); time.sleep(1); pruef("Ausschalten",not mp4.exists() and not s.umwandler.offen)
else: print("--   MP4 übersprungen, PyAV fehlt")
s.laeuft=False; print("FEHLER:",fehler or "keine",flush=True); os._exit(1 if fehler else 0)
