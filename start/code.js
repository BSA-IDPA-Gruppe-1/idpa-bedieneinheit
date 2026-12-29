// Coderegen aus echten Zeilen der Fahrzeugsoftware (code.json). Läuft nur, solange der Abschnitt sichtbar ist
(()=>{const S=document.getElementById("code"),C=S.querySelector("canvas"),X=C.getContext("2d",{alpha:false}),T=document.getElementById("codetext"),K=document.getElementById("codewahl"),D=document.getElementById("codedatei"),
 ruhig=matchMedia("(prefers-reduced-motion: reduce)").matches;let Z=null,B=0,H=0,sp=[],an=false,alt=0,q=1,cw=15,ch=20;
 const neu=(s,oben)=>{s.z=Z.regen[Math.random()*Z.regen.length|0];s.i=0;s.y=oben?-(Math.random()*30|0):Math.random()*(H/ch)|0;s.v=.35+Math.random()*.85;s.r=0};
 const masse=()=>{const b=S.getBoundingClientRect();if(!b.width)return;B=b.width;H=b.height;q=Math.min(devicePixelRatio||1,2);C.width=B*q;C.height=H*q;X.setTransform(q,0,0,q,0,0);cw=B<820?14:16;ch=B<820?18:21;X.fillStyle="#000";X.fillRect(0,0,B,H);X.textAlign="center";X.textBaseline="top";
  X.font="600 "+(B<820?14:17)+"px ui-monospace,SFMono-Regular,Menlo,Consolas,monospace";sp=[];for(let x=cw/2;x<B;x+=cw){const s={x};neu(s,false);sp.push(s)}
  for(let k=0;k<(ruhig?200:130);k++)schritt()};
 const schritt=()=>{X.fillStyle="rgba(0,0,0,.045)";X.fillRect(0,0,B,H);
  for(const s of sp){s.r+=s.v;if(s.r<1)continue;s.r-=1;const y=s.y*ch;if(s.a&&s.ay>=0){X.fillStyle="#000";X.fillRect(s.x-cw/2,s.ay,cw,ch);X.fillStyle=s.v>.85?"#35ff86":"#12b957";X.fillText(s.a,s.x,s.ay)}
   const c=s.i<s.z.length?s.z[s.i]:"";if(c&&c!==" "){X.fillStyle="#e9fff1";X.fillText(c,s.x,y);s.a=c;s.ay=y}else s.a="";s.i++;s.y++;
   if(s.y*ch>H){neu(s,true)}else if(s.i>s.z.length+3){s.z=Z.regen[Math.random()*Z.regen.length|0];s.i=0}}};
 const lauf=t=>{if(!an)return;requestAnimationFrame(lauf);if(window.PAUSE||document.hidden||t-alt<33)return;alt=t;schritt()};
 // Lesbarer Ausschnitt: Zeichen fallen durcheinander und rasten ein
 const HELL=/(#.*$)|("[^"]*")|\b(def|for|in|if|elif|else|return|and|or|not|None|True|False)\b|\b(\d[\w.]*)\b/gm,esc=x=>x.replace(/&/g,"&amp;").replace(/</g,"&lt;");
 const farbig=x=>{let o="",i=0;for(const m of x.matchAll(HELL)){o+=esc(x.slice(i,m.index))+`<span class="${m[1]?"k":m[2]?"s":m[3]?"w":"z"}">${esc(m[0])}</span>`;i=m.index+m[0].length}return o+esc(x.slice(i))};
 let nr=0;const zeig=n=>{const[,d,x]=Z.teile[n],m=++nr,W=Z.regen.join("");[...K.children].forEach((b,i)=>b.setAttribute("aria-pressed",i===n));D.textContent=d;if(ruhig){T.innerHTML=farbig(x);return}
  const t0=performance.now(),r=[...x].map((c,i)=>/\s/.test(c)?0:180+Math.random()*650+i*1.1);T.setAttribute("aria-busy","true");
  const f=t=>{if(m!==nr)return;const e=t-t0;let fertig=true,o="";for(let i=0;i<x.length;i++){if(e>=r[i])o+=x[i];else{fertig=false;o+=W[(Math.random()*W.length)|0].trim()||"0"}}if(fertig){T.innerHTML=farbig(x);T.removeAttribute("aria-busy")}else{T.textContent=o;setTimeout(()=>requestAnimationFrame(f),28)}};requestAnimationFrame(f)};
 fetch("code.json").then(a=>a.json()).then(d=>{Z=d;d.teile.forEach(([n],i)=>{const b=document.createElement("button");b.type="button";b.textContent=n;b.onclick=()=>zeig(i);K.append(b)});T.textContent=d.teile[0][2];T.style.minHeight="0";
  masse();let erst=true;new IntersectionObserver(e=>{const da=e[0].isIntersecting;if(da&&!an&&!ruhig){an=true;requestAnimationFrame(lauf)}else if(!da)an=false;if(da&&erst&&e[0].intersectionRatio>.35){erst=false;zeig(0)}},{threshold:[0,.4]}).observe(S);
  let w=innerWidth;addEventListener("resize",()=>{if(innerWidth!==w){w=innerWidth;masse()}})}).catch(()=>{S.hidden=true});
})();
