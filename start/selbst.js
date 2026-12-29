// Abschnitt «Es fährt auch selbst»: Raum von oben, vier selbständige Fahrten als Animation (Masse in Metern).
// Vereinfacht nachgebaut: LiDAR als Strahlen auf die Wände, Wegsuche im 5-cm-Raster. Läuft nur, solange der Abschnitt sichtbar ist.
(()=>{const $=i=>document.getElementById(i),C=$("karte"),c=C.getContext("2d"),K=$("selbstwahl"),ST=$("kartenstand"),L=document.createElement("canvas"),l=L.getContext("2d"),
 ruhig=matchMedia("(prefers-reduced-motion: reduce)").matches,B=5.4,H=3.6,Z=.05,NX=108,NY=72,START=[.75,.9,Math.PI/2],
 AUSSEN=[[.2,.2],[5.2,.2],[5.2,3.4],[3.9,3.4],[3.9,3],[3.1,3],[3.1,3.4],[.2,3.4]],FEST=[[2.06,.2,2.14,1.9],[3.3,1.3,3.9,1.9],[1,2.2,1.25,2.45],[4.5,.2,5.2,.6]],
 weit=(a,b)=>Math.hypot(a[0]-b[0],a[1]-b[1]),komma=x=>x.toFixed(1).replace(".",","),kreis=a=>Math.atan2(Math.sin(a),Math.cos(a));
let hind=[],seg=[],frei=[],pkt=[],da=new Set(),boden=[],spur=[],soll=null,ziel=null,auto,dreh=0,strahl=[],dt=0,m=1,lauf=null,modus=0,neu=null,kiste=null,sicht=false,raf=0,alt=0;
const stand=t=>{if(ST.textContent!==t)ST.textContent=t};
// Wände und freie Fläche
const welt=e=>{hind=[...FEST,...e];seg=AUSSEN.map((p,i)=>[...p,...AUSSEN[(i+1)%AUSSEN.length]]);for(const[a,b,x,y]of hind)seg.push([a,b,x,b],[x,b,x,y],[x,y,a,y],[a,y,a,b]);
 frei=new Float32Array(NX*NY);for(let j=0;j<NY;j++)for(let i=0;i<NX;i++){const x=(i+.5)*Z,y=(j+.5)*Z;let d=9,n=false;for(const[a,b,e,f]of seg){const u=e-a,v=f-b,t=Math.max(0,Math.min(1,((x-a)*u+(y-b)*v)/(u*u+v*v)));d=Math.min(d,Math.hypot(x-a-t*u,y-b-t*v))}
  for(let k=0,o=AUSSEN.length-1;k<AUSSEN.length;o=k++){const[p,q]=AUSSEN[k],[r,s]=AUSSEN[o];if(q>y!==s>y&&x<(r-p)*(y-q)/(s-q)+p)n=!n}
  if(!n||hind.some(h=>x>h[0]&&x<h[2]&&y>h[1]&&y<h[3]))d=0;frei[j*NX+i]=d}};
const platz=(x,y)=>frei[Math.max(0,Math.min(NY-1,y/Z|0))*NX+Math.max(0,Math.min(NX-1,x/Z|0))]||0;
// Kürzester Weg mit Abstand zu den Wänden, danach geglättet
const weg=(a,b)=>{const id=p=>(p[1]/Z|0)*NX+(p[0]/Z|0),s=id(a),e=id(b),g=new Float32Array(NX*NY).fill(1e9),v=new Int32Array(NX*NY).fill(-1),h=[[0,s]];g[s]=0;
 const rein=x=>{let i=h.push(x)-1;while(i){const p=i-1>>1;if(h[p][0]<=h[i][0])break;[h[p],h[i]]=[h[i],h[p]];i=p}},raus=()=>{const t=h[0],x=h.pop();if(h.length){h[0]=x;let i=0;for(;;){let k=2*i+1;if(k>=h.length)break;if(k+1<h.length&&h[k+1][0]<h[k][0])k++;if(h[i][0]<=h[k][0])break;[h[k],h[i]]=[h[i],h[k]];i=k}}return t};
 while(h.length){const[k,n]=raus();if(n===e)break;if(k>g[n]+1e-4)continue;const x=n%NX,y=n/NX|0;for(let q=-1;q<2;q++)for(let p=-1;p<2;p++)if(p||q){const o=(y+q)*NX+x+p,d=frei[o];if(!(d>.2))continue;const w=g[n]+Math.hypot(p,q)*(1+Math.max(0,.36-d)*9);if(w<g[o]){g[o]=w;v[o]=n;rein([w,o])}}}
 if(v[e]<0)return null;let r=[];for(let n=e;n!==s&&n>=0;n=v[n])r.push([(n%NX+.5)*Z,((n/NX|0)+.5)*Z]);r.push([a[0],a[1]]);r.reverse();r[r.length-1]=[b[0],b[1]];
 const o=[r[0]];for(let i=0;i<r.length-1;){let j=r.length-1;for(;j>i+1;j--){const n=Math.ceil(weit(r[i],r[j])/.04);let ok=true;for(let k=1;k<n&&ok;k++)ok=platz(r[i][0]+(r[j][0]-r[i][0])*k/n,r[i][1]+(r[j][1]-r[i][1])*k/n)>.27;if(ok)break}o.push(r[j]);i=j}return o};
const dicht=p=>{const o=[p[0]];for(let i=1;i<p.length;i++){const n=Math.ceil(weit(p[i-1],p[i])/.06);for(let k=1;k<=n;k++)o.push([p[i-1][0]+(p[i][0]-p[i-1][0])*k/n,p[i-1][1]+(p[i][1]-p[i-1][1])*k/n])}return o};
const lang=p=>p.reduce((s,q,i)=>i?s+weit(p[i-1],q):0,0);
// LiDAR: Strahlen rundum, nächster Treffer
const messe=(x,y,n=240)=>{const o=[];for(let i=0;i<n;i++){const w=i/n*2*Math.PI,u=Math.cos(w),v=Math.sin(w);let t=12;for(const[a,b,e,f]of seg){const p=e-a,q=f-b,d=u*q-v*p;if(Math.abs(d)<1e-9)continue;const r=((a-x)*q-(b-y)*p)/d,s=((a-x)*v-(b-y)*u)/d;if(r>0&&r<t&&s>=0&&s<=1)t=r}o.push([x+u*t,y+v*t])}return o};
const zelle=p=>(p[1]/.04|0)*1000+(p[0]/.04|0);
const aufnehmen=(p,mitBoden)=>{if(mitBoden){boden.push(p);malBoden(p)}for(const q of p){const z=zelle(q);if(!da.has(z)){da.add(z);const r=[q[0]+(Math.random()-.5)*.018,q[1]+(Math.random()-.5)*.018];pkt.push(r);malPunkt(r)}}};
const malPunkt=p=>{l.fillStyle="#dfe5ee";l.beginPath();l.arc(p[0]*m,p[1]*m,Math.max(1,.011*m),0,7);l.fill()},malBoden=p=>{l.globalCompositeOperation="destination-over";l.fillStyle="#131a26";l.beginPath();p.forEach((q,i)=>l[i?"lineTo":"moveTo"](q[0]*m,q[1]*m));l.fill();l.globalCompositeOperation="source-over"};
const leer=voll=>{pkt=[];da=new Set();boden=[];l.clearRect(0,0,L.width,L.height);spur=[];soll=ziel=kiste=null;auto=[...START];if(voll)for(const p of[[.75,.9],[1.6,2.8],[2.7,1],[4.5,1.2],[4.5,2.6]])aufnehmen(messe(...p),true)};
// Fahren: grosse Richtungsfehler auf der Stelle drehen, sonst beim Rollen lenken
function*fahre(p,rueck,text,halt){for(let i=1;i<p.length;i++){for(;;){const d=weit(auto,p[i]);if(d<.035)break;let w=Math.atan2(p[i][1]-auto[1],p[i][0]-auto[0]);if(rueck)w+=Math.PI;const f=kreis(w-auto[2]),mx=2.6*dt;auto[2]+=Math.max(-mx,Math.min(mx,f));if(Math.abs(f)<.4){const s=Math.min(.62*dt,d),r=rueck?-1:1;auto[0]+=Math.cos(auto[2])*s*r;auto[1]+=Math.sin(auto[2])*s*r}
   if(!spur.length||weit(spur[spur.length-1],auto)>.03)spur.push([auto[0],auto[1]]);if(text)stand(text(lang([auto,...p.slice(i)])));if(halt&&halt(i))return i;yield}}return-1}
function*warte(s){for(let t=0;t<s;t+=dt)yield}
const ZIELE=[[4.5,2.7],[2.7,.7],[1.5,2.9],[4.2,1],[.7,2]];let zn=0;
const FAHRT=[function*(){leer(true);let s=.8;for(;;){for(let t=0;t<s&&!neu;t+=dt){if(s>1)stand("Ziel erreicht. Tippe auf einen anderen Punkt.");yield}
   const wahl=neu;neu=null;const z=wahl||ZIELE[zn++%ZIELE.length],p=platz(...z)>.2?weg(auto,z):null;if(!p){stand("Dort ist kein Platz. Wähle einen anderen Punkt.");yield*warte(2);s=3;continue}
   ziel=z;soll=p;spur=[];yield*warte(.4);yield*fahre(p,false,r=>`Fährt selbst zum Ziel, noch ${komma(r)} m`,()=>neu);s=wahl?7:3}},
 function*(){welt([]);leer(true);const p=[START,[1.6,2],[2.62,2.45],[2.62,.8],[3.6,.75],[4.55,1.7]].map(q=>[q[0],q[1]]);let r=[p[0]];for(let i=1;i<p.length;i++)r=r.concat(weg(p[i-1],p[i]).slice(1));r=dicht(r);soll=r;
  stand("Aufgenommene Strecke");yield*warte(1.4);const neuKiste=[2.5,1.45,2.76,1.71];welt([neuKiste]);let i=0;
  for(;;){const eng=q=>platz(...q)<.2,rest=r.slice(i),e=yield*fahre([[auto[0],auto[1]],...rest],false,x=>`Fährt die Strecke nach, noch ${komma(x)} m`,k=>rest.slice(k-1,k+9).some(eng));if(e<0)break;
   i+=e-1;aufnehmen(messe(auto[0],auto[1]));kiste=neuKiste;stand("Neues Hindernis auf der Strecke, fährt darum herum");yield*warte(1);let j=i;while(j<r.length&&!eng(r[j]))j++;while(j<r.length&&(eng(r[j])||platz(...r[j])<.26))j++;
   const u=weg(auto,r[Math.min(j,r.length-1)]);if(!u)break;yield*fahre(u);i=j}
  stand("Strecke fertig");yield*warte(3.4)},
 function*(){welt([]);leer(false);let n=0;const K=[];for(let y=.45;y<3.3;y+=.3)for(let x=.45;x<5.1;x+=.3)if(platz(x,y)>.27)K.push([x,y]);
  for(;;){n++;stand(`Misst an Standort ${n}`);const s=messe(auto[0],auto[1]);dreh=.0001;for(let t=0;t<1.1;t+=dt){dreh=t/1.1;yield}dreh=0;aufnehmen(s,true);
   let b=null,bw=0;for(const k of K){let f=0;const sah=new Set();for(const q of messe(...k,150)){const z=zelle(q),x=z%1000,y=z/1000|0;if(sah.has(z))continue;sah.add(z);let nah=false;for(let a=-1;a<2&&!nah;a++)for(let e=-1;e<2;e++)if(da.has((y+a)*1000+x+e)){nah=true;break}if(!nah)f++}if(f<9)continue;const w=f/(1+weit(auto,k)*.8);if(w>bw){bw=w;b=k}}
   if(!b||n>8)break;const p=weg(auto,b);if(!p)break;const d=dicht(p),e=[d[0]];for(let i=1,x=0;i<d.length&&x<.8;i++){x+=weit(d[i-1],d[i]);e.push(d[i])}soll=e;stand("Fährt in eine freie, neue Richtung");yield*fahre(e)}
  soll=null;yield*fahre(weg(auto,START),false,()=>"Ganzer Raum erfasst, fährt zurück");stand(`Fertig: ${n} Standorte, wieder am Startpunkt`);yield*warte(4)},
 function*(){welt([]);leer(true);const p=weg(START,[4.6,2.6]);yield*warte(.5);yield*fahre(p,false,()=>"Du steuerst, das Fahrzeug merkt sich den Weg");for(let s=10;s>=0;s--){stand(`Akku tief, fährt in ${s} s zurück`);yield*warte(.28)}
  const r=[...spur].reverse();spur=[];soll=r;yield*fahre(r.filter((q,i)=>i%4===0||i===r.length-1),true,x=>`Fährt den gleichen Weg zurück, noch ${komma(x)} m`);stand("Wieder am Startpunkt");yield*warte(3.4)}];
const linie=(p,f,b,s=[])=>{if(!p||p.length<2)return;c.setLineDash(s);c.strokeStyle=f;c.lineWidth=b;c.lineJoin=c.lineCap="round";c.beginPath();p.forEach((q,i)=>c[i?"lineTo":"moveTo"](q[0]*m,q[1]*m));c.stroke();c.setLineDash([])};
const male=t=>{const w=C.width,h=C.height;c.fillStyle="#000";c.fillRect(0,0,w,h);c.strokeStyle="#12161d";c.lineWidth=1;c.beginPath();for(let x=.2;x<B;x+=.5){c.moveTo(x*m,0);c.lineTo(x*m,h)}for(let y=.2;y<H;y+=.5){c.moveTo(0,y*m);c.lineTo(w,y*m)}c.stroke();c.globalAlpha=1;c.drawImage(L,0,0);
 const u=Math.max(1.5,.018*m),[x,y,a]=auto;linie(soll,"#4f8dff",u,[u*3,u*3]);linie(spur,"#e8132b",u*1.5);
 // Neues Hindernis
 if(kiste){const[a,b,e,f]=kiste.map(q=>q*m);c.fillStyle="#ffc46b";c.fillRect(a,b,e-a,f-b)}
 // Startpunkt
 c.strokeStyle="#fff";c.lineWidth=u*.8;c.beginPath();c.arc(START[0]*m,START[1]*m,.06*m,0,7);c.stroke();
 if(ziel){const p=ruhig?0:t/900%1;c.strokeStyle="#ff4d5e";c.lineWidth=u;c.beginPath();c.arc(ziel[0]*m,ziel[1]*m,.05*m,0,7);c.stroke();c.globalAlpha=1-p;c.beginPath();c.arc(ziel[0]*m,ziel[1]*m,(.05+p*.13)*m,0,7);c.stroke();c.globalAlpha=1}
 // Laserstrahlen: beim Messen einmal rundum, sonst ein drehender Fächer
 const s=messe(x,y,180),n=dreh?Math.round(dreh*180):26,o=dreh?0:(ruhig?0:t/1000*130|0);c.lineWidth=Math.max(1,u*.4);for(let i=0;i<n;i++){const q=s[(i+o)%180];c.strokeStyle=`rgba(255,60,80,${dreh?.22:i/n*.34})`;c.beginPath();c.moveTo(x*m,y*m);c.lineTo(q[0]*m,q[1]*m);c.stroke();if(i>n-26){c.fillStyle="#ff6b7a";c.fillRect(q[0]*m-u*.7,q[1]*m-u*.7,u*1.4,u*1.4)}}
 // Fahrzeug von oben: sechs Räder, Gehäuse, LiDAR
 c.save();c.translate(x*m,y*m);c.rotate(a);c.fillStyle="#8d0f1c";for(const p of[-.115,0,.115])for(const q of[-.11,.075])c.fillRect((p-.045)*m,q*m,.09*m,.035*m);c.fillStyle="#e9edf3";c.beginPath();c.roundRect(-.15*m,-.07*m,.3*m,.14*m,.025*m);c.fill();c.fillStyle="#000";c.beginPath();c.arc(-.02*m,0,.042*m,0,7);c.fill();c.fillStyle="#e8132b";c.beginPath();c.moveTo(.13*m,0);c.lineTo(.07*m,-.035*m);c.lineTo(.07*m,.035*m);c.fill();c.restore()};
const gross=()=>{const b=C.clientWidth;if(!b)return;const d=Math.min(3,Math.max(1.5,devicePixelRatio||1));C.width=L.width=Math.round(b*d);C.height=L.height=Math.round(b*d*H/B);m=C.width/B;for(const p of boden)malBoden(p);for(const p of pkt)malPunkt(p);if(auto)male(performance.now())};
const waehle=(n,z)=>{modus=n;neu=z||null;dreh=0;[...K.children].forEach((b,i)=>b.setAttribute("aria-pressed",i===n));if(n===0)welt([]);lauf=FAHRT[n]();
 if(ruhig){dt=.05;for(let i=0;i<4000&&!lauf.next().done&&(n||!ziel||weit(auto,ziel)>.04);i++);male(0)}else{dt=0;lauf.next();male(performance.now())}};
const bild=t=>{raf=0;if(!sicht)return;raf=requestAnimationFrame(bild);if(window.PAUSE)return;dt=Math.min(.05,(t-alt)/1000);alt=t;if(lauf.next().done){lauf=FAHRT[modus]();lauf.next()}male(t)};
[...K.children].forEach((b,i)=>b.onclick=()=>waehle(i));
C.onclick=e=>{const r=C.getBoundingClientRect(),z=[(e.clientX-r.left)/r.width*B,(e.clientY-r.top)/r.height*H];modus||ruhig?waehle(0,z):neu=z};
new ResizeObserver(gross).observe(C);
new IntersectionObserver(e=>{sicht=e[e.length-1].isIntersecting;if(!sicht)return;if(!lauf){gross();waehle(0)}if(!ruhig&&!raf){alt=performance.now();raf=requestAnimationFrame(bild)}},{rootMargin:"80px"}).observe(C);
})();
