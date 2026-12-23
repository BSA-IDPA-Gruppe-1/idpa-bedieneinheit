"use strict";
/* Abnahme: führt durch die 19 Tests aus dem Pflichtenheft (Kapitel 3.3). IDPA Gruppe 1, mit KI-Unterstützung.
   Die Prüfung selbst macht abnahme.py auf dem Pi, hier wird nur angezeigt und eingegeben.
   app.js lädt diese Datei. Karte, Dialog und Testleiste baut sie selbst. */
(() => {
const STAENDE = {erfuellt: ["erfüllt", "ok"], nicht: ["nicht erfüllt", "fehler"], begonnen: ["begonnen", "warnung"], offen: ["offen", ""]};
const ZEICHEN = {ok: "✓", teil: "?", fehler: "!", offen: ""};
const FOTO_KANTE = 1600, FOTO_TEIL = 33000;      // 33 kB ergeben 44 kB Text, das passt durch den Fernmodus
const TRENNEN_MAX_S = 180;

const el = (tag, klasse, text, ...kinder) => { const e = auEl(tag, klasse, text); e.append(...kinder); return e; };
function knopf(text, tun, klasse = "") {
  const b = el("button", "pille" + (klasse && " " + klasse), text);
  b.type = "button";
  b.onclick = async () => { b.disabled = true; try { await tun(b); } finally { b.disabled = false; } };
  return b;
}
function link(text, ziel, neuesFenster) {
  const a = el("a", "pille", text); a.href = ziel;
  if (neuesFenster) a.target = "_blank"; else a.download = "";
  return a;
}
const klein = text => el("p", "klein", text);

// Das iPad meldet sich als Mac, hat aber einen Touchscreen
function geraeteart() {
  if (!(navigator.maxTouchPoints > 0)) return "computer";
  return Math.min(screen.width, screen.height) < 600 ? "handy" : "tablet";
}
const abnSenden = (aktion, daten) => apiFehler("/api/abnahme", Object.assign({aktion}, daten));
async function abnHolen(test) {
  try {
    const a = await fetch("/api/abnahme" + (test ? "?test=" + test : ""), {cache: "no-store"});
    return a.ok ? await a.json() : null;
  } catch (e) { return null; }
}

// ---------- Aufbau ----------
const karte = el("div", "tile"), dialog = el("div", "schleier"), inhalt = el("div", "dialog"), leiste = el("div", "leiste");
karte.id = "abnkarte"; dialog.id = "abn"; dialog.hidden = true; leiste.id = "abnleiste"; leiste.hidden = true;
dialog.setAttribute("role", "dialog"); dialog.setAttribute("aria-modal", "true"); dialog.setAttribute("aria-label", "Abnahme");
// Der Kopf bleibt immer derselbe, damit Herunterziehen auf dem Handy geht
const titel = el("h2"), rumpf = el("div"), uebersicht = knopf("Übersicht", () => oeffnen(null)), zu = el("button", "rund");
zu.id = "abnzu"; zu.type = "button"; zu.title = "Schliessen"; zu.setAttribute("aria-label", "Abnahme schliessen");
zu.innerHTML = '<svg class="s"><use href="#i-zu"/></svg>'; zu.onclick = () => schliessen();
inhalt.append(el("div", "kopf", undefined, titel, uebersicht, zu), rumpf);
dialog.dataset.zu = "abnzu"; dialog.append(inhalt);
$("bestaetigung").before(dialog);                 // Rückfragen und «Verbindung verloren» liegen darüber
$("verlust").before(dialog);
dialogAnmelden(dialog);
$("stapel").append(leiste);
const karteninhalt = el("div");
karte.append(el("div", "kopf", undefined, el("h2", "", "Abnahme"), knopf("Tests öffnen", () => oeffnen(null), "weiss")), karteninhalt);
$("v-einstellungen").querySelector(".tile").after(karte);
klappbar(karte);
if ($("gkexport") && !$("gkexport").querySelector('[href="/karte/export.pdf"]')) {
  const a = el("a", "pille", "PDF mit Massen"); a.href = "/karte/export.pdf"; $("gkexport").prepend(a);
}

// ---------- Karte im Bereich System ----------
let liste = null;
function karteZeigen() {
  if (!liste) return;
  const p = liste.tests.filter(t => t.primaer), gut = p.filter(t => t.stand === "erfuellt").length;
  const balken = el("div", "abnbalken", undefined, el("i")); balken.firstChild.style.width = 100 * gut / p.length + "%";
  karteninhalt.replaceChildren(el("div", "", gut + " von " + p.length + " Primärzielen erfüllt"), balken,
    klein("Führt durch alle " + liste.tests.length + " Tests aus dem Pflichtenheft, misst mit und schreibt das Testprotokoll."));
  if (status && status.ausschalten) {
    karteninhalt.append(el("div", "pillen", undefined, knopf("Fahrzeug ausschalten", () => system("ausschalten")), knopf("Neu starten", () => system("neustart"))),
      klein("Ausschalten, bevor der Akku getrennt wird. Das schont die Speicherkarte."));
  }
}
async function system(aktion) {
  const aus = aktion === "ausschalten";
  if (await bestaetigen(aus ? "Fahrzeug ausschalten?" : "Fahrzeug neu starten?", aus
      ? "Der Pi fährt herunter und die Verbindung endet. Einschalten geht danach nur am Fahrzeug: Akku trennen und wieder anschliessen."
      : "Die Verbindung ist etwa eine Minute weg.", aus ? "Ausschalten" : "Neu starten")) await apiFehler("/api/system", {aktion});
}

// ---------- Dialog ----------
let offen = null, bloecke = {}, entwurf = {};      // offen: null = Übersicht, sonst die Nummer des Tests
function oeffnen(test) {
  loslassen();
  offen = test; bloecke = {}; rumpf.replaceChildren(); entwurf = {}; titel.textContent = "Abnahme"; uebersicht.hidden = !test;
  dialog.hidden = false; inhalt.scrollTop = 0;
  return laden();
}
function schliessen() { dialog.hidden = true; }
document.addEventListener("keydown", e => { if (e.key === "Escape" && !dialog.hidden && $("bestaetigung").hidden) schliessen(); });

/* Ein Block wird nur neu gebaut, wenn sich seine Daten geändert haben, und nie, während jemand darin tippt. */
function block(name, daten, bauen) {
  let b = bloecke[name];
  if (!b) { b = bloecke[name] = {el: el("div"), stand: null}; rumpf.append(b.el); }
  const stand = JSON.stringify(daten), a = document.activeElement;
  if (stand === b.stand || (b.stand !== null && a && a.matches("input, textarea") && b.el.contains(a))) return;
  b.stand = stand;
  b.el.replaceChildren(...[bauen()].flat().filter(Boolean));
}

let ladeNr = 0;
async function laden() {
  const test = offen, nr = ++ladeNr, d = await abnHolen(test);
  if (!d) { if (!dialog.hidden && !rumpf.children.length) rumpf.append(klein("Keine Verbindung. Schliessen und nochmals öffnen.")); return; }
  if (!test) { liste = d; karteZeigen(); }
  if (nr !== ladeNr || test !== offen || dialog.hidden) return;
  if (!Object.keys(bloecke).length) rumpf.replaceChildren();
  test ? testZeigen(d) : uebersichtZeigen(d);
}

let feldFertig = Promise.resolve();               // Knöpfe warten darauf, bis die letzte Eingabe gespeichert ist
function eingabe(id, titel, wert, beispiel, zahl, sichern) {
  const i = el("input", "eingabe"); i.id = id; i.value = wert ?? ""; i.placeholder = beispiel || ""; i.autocomplete = "off"; i.maxLength = 120;
  if (zahl) i.inputMode = "decimal";
  i.onchange = () => { feldFertig = Promise.resolve(sichern(i.value)); };
  i.onkeydown = e => { if (e.key === "Enter") i.blur(); };
  const l = el("label", "", titel); l.htmlFor = id;
  return el("div", "", undefined, l, i);
}

// ---------- Übersicht ----------
function uebersichtZeigen(d) {
  block("kopf", 0, () => [klein("Tests aus dem Pflichtenheft. «Fertig» ist das Projekt, wenn alle Primärziele erfüllt sind und alle vier zustimmen.")]);
  block("person", d.kopf, () => el("div", "abnfelder", undefined,
    eingabe("abnpruefer", "Durchgeführt von", d.kopf.pruefer, "Kürzel", false, w => abnSenden("kopf", {pruefer: w})),
    eingabe("abnort", "Ort", d.kopf.ort, "z. B. Werkstatt", false, w => abnSenden("kopf", {ort: w}))));
  for (const [name, primaer] of [["Primärziele", true], ["Sekundärziele", false]]) {
    const t = d.tests.filter(x => x.primaer === primaer);
    block(name, [t, d.aktiv], () => [el("h3", "", name + ", " + t.filter(x => x.stand === "erfuellt").length + " von " + t.length + " erfüllt"), ...t.map(x => {
      const [text, art] = d.aktiv === x.id ? ["läuft", "warnung"] : STAENDE[x.stand];
      const b = el("button", "abntest", undefined, el("b", "", x.id), el("span", "", x.titel, el("div", "klein", x.messwert || x.methode)), el("span", "etikett " + art, text));
      b.type = "button"; b.dataset.test = x.id; b.onclick = () => oeffnen(x.id);
      return b;
    })]);
  }
  block("qs", [d.qs, d.qs_bereit, d.fertig], () => {
    const teile = [el("h3", "", "Qualitätssicherung, " + d.qs.length + " von " + d.qs_von + " bestätigt")];
    for (const q of d.qs) teile.push(el("div", "check", undefined, el("div", "", q.kuerzel, el("div", "klein", q.zeit)), knopf("Zurückziehen", async () => {
      if (await bestaetigen("Bestätigung zurückziehen?", "Die Bestätigung von " + q.kuerzel + " wird gelöscht.", "Zurückziehen")) await tun("bestaetigen", {kuerzel: q.kuerzel, weg: true});
    })));
    if (d.fertig) teile.push(el("div", "abnfazit gut", "Alle Primärziele sind erfüllt und alle vier haben zugestimmt."));
    else if (!d.qs_bereit) teile.push(klein("Zustimmen geht, sobald alle Primärziele erfüllt sind."));
    else {
      const i = eingabe("abnkuerzel", "Kürzel der Person, die zustimmt", "", "z. B. AB", false, () => {});
      teile.push(i, el("div", "pillen", undefined, knopf("Zustimmen", async () => { if (await tun("bestaetigen", {kuerzel: i.querySelector("input").value})) laden(); }, "weiss")));
    }
    return teile;
  });
  block("export", 0, () => [el("h3", "", "Testprotokoll"), el("div", "pillen", undefined, link("Ansehen und drucken", "/abnahme/testprotokoll.html", true),
    link("Excel (CSV)", "/abnahme/testprotokoll.csv"), link("Alles als ZIP", "/abnahme/testprotokoll.zip")),
    klein("Im ZIP liegen auch die Fotos und die LaTeX-Tabellen für die Produktdokumentation.")]);
  block("fehler", d.fehler, () => d.fehler ? el("p", "warnung", d.fehler) : null);
}
async function tun(aktion, daten) {
  const j = await abnSenden(aktion, Object.assign(offen ? {test: offen} : {}, daten));
  await laden();
  return j;
}

// ---------- Ein Test ----------
function testZeigen(d) {
  titel.textContent = d.id + " " + d.titel;
  block("kopf", 0, () => [klein((d.primaer ? "Primärziel" : "Sekundärziel") + ", " + d.methode), el("p", "", d.vorgehen),
    ...d.hinweise.map(klein)]);
  block("start", [d.aktiv, d.fahrt, !!d.ergebnis], () => el("div", "pillen", undefined,
    d.aktiv ? (d.fahrt ? knopf("Zum Fahren", () => { schliessen(); tabWechseln("fahren"); }, "weiss") : "") : knopf("Test starten", () => tun("start", {art: geraeteart()}), "weiss"),
    d.aktiv ? knopf("Pause", () => tun("stopp")) : "",
    knopf("Von vorne", async () => {
      if (await bestaetigen("Test von vorne beginnen?", "Messungen, Eingaben und Fotos dieses Durchgangs werden geleert. Ein abgeschlossenes Ergebnis bleibt im Protokoll.", "Von vorne")) await tun("neu", {art: geraeteart()});
    })));
  block("schritte", d.schritte, () => [el("h3", "", "Punkte, " + d.schritte.filter(s => s.stand === "ok").length + " von " + d.schritte.length), ...d.schritte.map(s => {
    const z = el("div", "abnschritt " + s.stand, undefined, el("i", "", ZEICHEN[s.stand]), el("div", "", s.text, s.wert ? el("div", "klein", s.wert) : ""));
    if (s.haken) z.append(knopf(s.stand === "ok" ? "Zurück" : "Stimmt", () => tun("haken", {name: s.id, an: s.stand !== "ok"})));
    return z;
  })]);
  block("lauf", [d.beschaeftigt, d.hinweis], () => d.beschaeftigt ? el("p", "abnfazit", d.beschaeftigt + " …") : d.hinweis ? el("p", "warnung", d.hinweis) : null);
  block("felder", d.felder, () => d.felder.length ? el("div", "abnfelder", undefined, ...d.felder.map(f =>
    eingabe("abnf-" + f.id, f.titel + (f.einheit ? " in " + f.einheit : ""), typeof f.wert === "number" ? String(f.wert).replace(".", ",") : f.wert, f.beispiel, !!f.einheit,
      w => tun("feld", {name: f.id, wert: w})))) : null);
  block("aktionen", [d.aktionen, !!d.beschaeftigt], () => d.aktionen.length ? el("div", "pillen", undefined, ...d.aktionen.map(a => {
    if (a.link) return link(a.titel, a.link);
    const k = knopf(a.titel, a.id === "trennen" ? trennen : async () => {
      if (document.activeElement) document.activeElement.blur();    // die letzte Eingabe zuerst speichern
      await feldFertig; await tun("tun", {name: a.id});
    }, a.haupt ? "weiss" : "");
    if (a.gesperrt || (d.beschaeftigt && a.haupt)) k.disabled = true;
    if (a.id === "trennen" && window.FERN_LAEUFT) return klein("«Verbindung trennen» geht nur im WLAN des Fahrzeugs.");
    return k;
  })) : null);
  block("werte", d.werte, () => d.werte.length ? el("div", "abnwerte", undefined, ...d.werte.map(w => el("div", w.stufe, undefined, el("span", "klein", w.name), el("b", "", w.wert)))) : null);
  block("tabelle", d.tabelle, () => {
    if (!d.tabelle || !d.tabelle.zeilen.length) return null;
    const t = el("table"), zeile = (z, art) => el("tr", "", undefined, ...z.map(x => el(art, "", x)));
    t.append(zeile(d.tabelle.kopf, "th"), ...d.tabelle.zeilen.map(z => zeile(z, "td")));
    return el("div", "abntabelle", undefined, t);
  });
  block("bild", d.bild, () => { if (!d.bild) return null; const i = el("img", "abnbild"); i.alt = "Grundriss aus dem LiDAR"; i.src = d.bild; return i; });
  block("fotos", d.fotos, () => fotosZeigen(d));
  block("schluss", [d.vorschlag, d.messwert, d.ergebnis, d.verlauf], () => schluss(d));
}

// ---------- Fotos ----------
function fotosZeigen(d) {
  const wahl = el("input"); wahl.type = "file"; wahl.accept = "image/*"; wahl.hidden = true;
  wahl.onchange = () => { if (wahl.files[0]) fotoLaden(wahl.files[0]); };
  const bilder = d.fotos.map(n => {
    const i = el("img"), ziel = "/abnahme/foto/" + encodeURIComponent(n); i.alt = "Foto zum Test"; i.loading = "lazy"; i.src = ziel;
    const x = el("button", "", undefined, el("span", "", "×")); x.type = "button"; x.setAttribute("aria-label", "Foto löschen");
    x.onclick = async () => { if (await bestaetigen("Foto löschen?", "Das Foto wird aus dem Protokoll entfernt.", "Löschen")) tun("foto_weg", {name: n}); };
    return el("div", "", undefined, i, x);
  });
  return [el("h3", "", "Fotos als Beleg"), bilder.length ? el("div", "abnfotos", undefined, ...bilder) : null,
    el("div", "pillen", undefined, knopf("Foto mit diesem Gerät", () => wahl.click()), knopf("Foto mit dem Fahrzeug", () => tun("foto"))), wahl];
}
async function bildLesen(datei) {
  const url = URL.createObjectURL(datei);
  try {
    const i = new Image(); i.src = url; await i.decode();      // dreht nach der EXIF-Angabe
    return i;
  } finally { setTimeout(() => URL.revokeObjectURL(url), 5000); }
}
async function fotoLaden(datei) {
  const test = offen;
  let roh;
  try {
    const bild = await bildLesen(datei), k = Math.min(1, FOTO_KANTE / Math.max(bild.naturalWidth, bild.naturalHeight));
    const c = el("canvas"); c.width = Math.round(bild.naturalWidth * k); c.height = Math.round(bild.naturalHeight * k);
    c.getContext("2d").drawImage(bild, 0, 0, c.width, c.height);
    roh = new Uint8Array(await (await new Promise(r => c.toBlob(r, "image/jpeg", 0.85))).arrayBuffer());
  } catch (e) { hinweis("Dieses Bild lässt sich nicht lesen."); return; }
  const von = Math.ceil(roh.length / FOTO_TEIL);
  for (let teil = 0; teil < von; teil++) {
    let text = ""; for (const b of roh.subarray(teil * FOTO_TEIL, (teil + 1) * FOTO_TEIL)) text += String.fromCharCode(b);
    if (von > 4) hinweis("Foto wird gespeichert, " + Math.round(100 * teil / von) + " %");
    if (!await abnSenden("foto_teil", {test, teil, von, inhalt: btoa(text)})) return;
  }
  hinweis("Foto gespeichert."); laden();
}

// ---------- Abschluss ----------
function schluss(d) {
  const v = d.vorschlag, e = d.ergebnis, teile = [el("h3", "", "Ergebnis")];
  if (e) teile.push(el("div", "abnfazit " + (e.erfuellt ? "gut" : "schlecht"), undefined, el("b", "", e.erfuellt ? "Erfüllt" : "Nicht erfüllt"),
    el("div", "", [e.messwert, e.bemerkung].filter(Boolean).join(". ")), el("div", "klein", e.zeit + (e.simulation ? ", nur Simulation" : ""))));
  teile.push(el("p", "", v.text));
  const feld = (id, titel, wert, zeilen) => {
    const t = el("textarea", "eingabe"); t.id = id; t.rows = zeilen; t.value = entwurf[id] ?? wert; t.maxLength = 600; t.oninput = () => entwurf[id] = t.value;
    const l = el("label", "abnlabel", titel); l.htmlFor = id;
    return [el("div", "", undefined, l, t), t];
  };
  const [m, mt] = feld("abnmesswert", "Messwert für das Protokoll", d.messwert, 2), [b, bt] = feld("abnbemerkung", "Bemerkung", "", 2);
  const ende = async erfuellt => {
    if (erfuellt && v.erfuellt !== true && !await bestaetigen("Trotzdem als erfüllt eintragen?", v.text, "Als erfüllt eintragen")) return;
    if (await abnSenden("abschliessen", {test: d.id, erfuellt, messwert: mt.value, bemerkung: bt.value})) { entwurf = {}; hinweis(d.id + " ist im Testprotokoll."); oeffnen(null); }
  };
  teile.push(m, b, el("div", "pillen", undefined, knopf("Erfüllt", () => ende(true), v.erfuellt === true ? "weiss" : ""), knopf("Nicht erfüllt", () => ende(false), v.erfuellt === false ? "weiss" : "")));
  if (d.verlauf.length) teile.push(klein("Frühere Durchgänge: " + d.verlauf.map(x => x.zeit + " " + (x.erfuellt ? "erfüllt" : "nicht erfüllt")).join(", ")));
  return teile;
}
// ---------- Testleiste beim Fahren ----------
let getrenntBis = 0, warRueckkehr = false;
const GESPERRT = ["/api/herzschlag", "/api/fahren", "/api/status", "/api/kamera", "/api/abnahme"];
const fetchAlt = window.fetch.bind(window);
/* «Verbindung trennen» (F02): Das Gerät schweigt, wie wenn der Funk weg wäre. Der Not-Stopp geht immer durch. */
function trennen() {
  getrenntBis = Date.now() + TRENNEN_MAX_S * 1000; warRueckkehr = false;
  schliessen(); leisteZeigen();
}
function verbinden() { getrenntBis = 0; leisteZeigen(); }
window.fetch = (ziel, opt) => {
  const pfad = String(ziel && ziel.url || ziel).split("?")[0];
  if (Date.now() < getrenntBis && GESPERRT.includes(pfad)) return Promise.reject(new TypeError("Verbindung für den Test getrennt"));
  return fetchAlt(ziel, opt);
};
$("notstopp").addEventListener("pointerdown", verbinden, true);
$("notstopp").addEventListener("click", verbinden, true);

let leisteStand = "";
function leisteZeigen() {
  const a = status && status.abnahme, weg = Date.now() < getrenntBis;
  const zeigen = !!(a && a.test && ((a.fahrt && dialog.hidden && tab === "fahren" && !status.anderes_geraet) || weg));
  const stand = zeigen ? JSON.stringify([a.test, a.fertig, a.von, a.naechstes, a.wert, a.haken, a.trennen, a.beschaeftigt, weg]) : "";
  if (stand === leisteStand) return;
  leisteStand = stand;
  leiste.hidden = !zeigen;
  leiste.classList.toggle("getrennt", weg);
  if (zeigen) {
    const text = weg ? "Verbindung getrennt. Der Not-Stopp wirkt weiter."
      : a.beschaeftigt || (a.naechstes ? "Als Nächstes: " + a.naechstes + (a.wert ? " (" + a.wert + ")" : "") : "Alle Punkte sind erfüllt. Jetzt abschliessen.");
    const teile = [el("span", "", undefined, el("b", "", a.test + " " + a.titel + ", " + a.fertig + " von " + a.von), el("span", "", text))];
    if (weg) teile.push(knopf("Verbinden", verbinden, "weiss"));
    else {
      if (a.trennen && !window.FERN_LAEUFT) teile.push(knopf("Trennen", trennen));
      if (a.haken) teile.push(knopf("Stimmt", () => abnSenden("haken", {test: a.test, name: a.haken, an: true})));
      teile.push(knopf(a.naechstes ? "Öffnen" : "Abschliessen", () => oeffnen(a.test), a.naechstes ? "" : "weiss"));
    }
    leiste.replaceChildren(...teile);
  }
  hinweisLage();
}

// ---------- Takt ----------
let versionKarte = null, versionDialog = null, geraetGemeldet = false, zuletzt = 0;
setInterval(() => {
  if (!pinOk || !status || !status.abnahme) return;
  const a = status.abnahme;
  if (getrenntBis) {
    if (!a.test) verbinden();
    if (status.rueckkehr) warRueckkehr = true;
    if (Date.now() >= getrenntBis || (warRueckkehr && !status.rueckkehr)) verbinden();      // angekommen
  }
  leisteZeigen();
  if (Date.now() < getrenntBis) return;
  if (a.test && !geraetGemeldet) { geraetGemeldet = true; abnSenden("geraet", {art: geraeteart()}); }
  if (!a.test) geraetGemeldet = false;
  if (!dialog.hidden) {
    // Zähler wie die Fahrzeit laufen weiter, ohne dass sich die Version ändert
    if (a.version !== versionDialog || (a.test && a.test === offen && Date.now() - zuletzt > 1000)) { versionDialog = a.version; zuletzt = Date.now(); laden(); }
  } else if (tab === "einstellungen" && a.version !== versionKarte) {
    versionKarte = a.version; abnHolen(null).then(d => { if (d) { liste = d; karteZeigen(); } });
  }
}, 300);
window.abnahme = {oeffnen, geraeteart, trennen, verbinden, get offen() { return offen; }};
})();
