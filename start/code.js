// Code-Hintergrund: echte Funktionen der Fahrzeugsoftware (code.json) laufen langsam nach oben, farbig wie im Editor. Läuft nur, solange der Abschnitt sichtbar ist
(()=>{const S=document.getElementById("code"),G=document.getElementById("codegrund"),T=document.getElementById("codetext"),K=document.getElementById("codewahl"),D=document.getElementById("codedatei"),
 ruhig=matchMedia("(prefers-reduced-motion: reduce)").matches,
 HELL=/(#.*$)|("[^"\n]*")|\b(self|True|False|None)\b|\b(def|class|for|while|in|is|if|elif|else|try|except|finally|raise|with|as|return|and|or|not|pass|break|continue|lambda)\b|\b(\d[\w.]*)\b|([A-Za-z_]\w*)(?=\()/gm,
 esc=x=>x.replace(/&/g,"&amp;").replace(/</g,"&lt;"),
 farbig=x=>{let o="",i=0;for(const m of x.matchAll(HELL)){o+=esc(x.slice(i,m.index))+`<span class="${"kseWzf"[[1,2,3,4,5,6].findIndex(n=>m[n])]}">${esc(m[0])}</span>`;i=m.index+m[0].length}return o+esc(x.slice(i))};
 let Z=null,nr=0;
 // Der Ausschnitt schreibt sich Zeile für Zeile
 const zeig=n=>{const[,d,x]=Z.teile[n],m=++nr;[...K.children].forEach((b,i)=>b.setAttribute("aria-pressed",i===n));D.textContent=d;T.innerHTML=farbig(x).split("\n").map((z,i)=>`<span class="zl" style="animation-delay:${i*55}ms">${z||" "}</span>`).join("");T.scrollTop=0};
 fetch("code.json?v=8").then(a=>a.json()).then(d=>{Z=d;d.teile.forEach(([n],i)=>{const b=document.createElement("button");b.type="button";b.textContent=n;b.onclick=()=>zeig(i);K.append(b)});zeig(0);
  // jede Spalte doppelt, damit sie ohne Sprung von vorne beginnt
  G.innerHTML=d.hg.map(x=>{const h=farbig(x);return`<div><pre>${h}</pre><pre>${h}</pre></div>`}).join("");
  let erst=true;new IntersectionObserver(e=>{const da=e[0].isIntersecting;G.classList.toggle("an",da&&!ruhig);if(da&&erst&&e[0].intersectionRatio>.35){erst=false;zeig(0)}},{threshold:[0,.4]}).observe(S)}).catch(()=>{S.hidden=true});
})();
