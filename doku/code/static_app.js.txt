"use strict";
const CLIENT = Math.random().toString(36).slice(2, 10);
const $ = id => document.getElementById(id);
const pause = ms => new Promise(r => setTimeout(r, ms));
const komma = (w, n = 1) => w.toFixed(n).replace(".", ",");
// Der Status kommt 5 bis 15 Mal pro Sekunde, meist mit gleichen Werten. Darum schreiben diese Helfer nur,
// wenn sich etwas ändert: Sonst rechnet der Browser jedes Mal Stil und Anordnung neu und das Bild ruckelt.
const setz = (el, feld, wert) => { if (el[feld] !== wert) { el[feld] = wert; return true; } return false; };
const txt = (id, text) => setz(typeof id === "string" ? $(id) : id, "textContent", String(text));
const zeig = (id, an) => setz($(id), "hidden", !an);                  // meldet, ob sich etwas geändert hat
const aus = (id, zu) => setz($(id), "disabled", !!zu);
const kl = (el, name, an) => { an = !!an; if (el.classList.contains(name) !== an) el.classList.toggle(name, an); };
const attr = (el, name, wert) => { wert = String(wert); if (el.getAttribute(name) !== wert) el.setAttribute(name, wert); };
const stilAlt = new WeakMap();
function stil(el, name, wert) {
  let m = stilAlt.get(el);
  if (!m) stilAlt.set(el, m = {});
  if (m[name] === wert) return;
  m[name] = wert; el.style.setProperty(name, wert);
}
// Handy: gleiche Grenze wie in app.css
const HANDY = window.matchMedia("(max-width:720px), (max-height:520px)");
// Tablet hoch oder breiter Bildschirm: Der Antrieb hat neben dem Bild Platz (gleiche Grenzen wie in app.css)
const ANTRIEB_SICHTBAR = window.matchMedia("(min-width:721px) and (min-height:521px) and (orientation:portrait), (min-width:1560px) and (min-height:861px)");
const ruetteln = ms => { if (navigator.vibrate) try { navigator.vibrate(ms); } catch (e) {} };

let gehalten = null;          // aktive Fahreingabe: Richtung oder "joy"
let joyX = 0, joyY = 0;       // Joystick, je -1 bis 1, y vorwärts positiv
let neuOffen = false;         // neuer Druck ist beim Pi noch nicht bestätigt
let seq = Date.now();         // Laufnummer der Fahrbefehle, steigt auch über ein Neuladen
let pinOk = false;            // Status und Daten erst nach der PIN
let befehleOffen = 0;         // Fahrbefehle und Herzschläge ohne Antwort
let druckNr = 0;              // zählt jeden neuen Druck
// Im WLAN höchstens 2 offene Anfragen, damit für den Not-Stopp immer eine Verbindung frei bleibt.
// Übers Internet läuft alles über einen Kanal, dort dürfen es mehr sein (Antwort dauert länger).
const MAX_OFFEN = window.FERN_LAEUFT ? 8 : 2;
let letzteAntwort = 0;
let status = null;
let tab = "fahren";
let takt = 0;

async function senden(pfad, daten) {
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), 800);
  const start = performance.now();
  try {
    const opt = daten === undefined
      ? { signal: ctrl.signal, cache: "no-store" }
      : { method: "POST", signal: ctrl.signal, headers: {"Content-Type": "application/json"},
          body: JSON.stringify(Object.assign({client: CLIENT, t: start}, daten)) };
    const url = daten === undefined ? pfad + "?client=" + CLIENT + "&t=" + start : pfad;
    const antwort = await fetch(url, opt);
    const json = await antwort.json();
    if (antwort.status === 401) { pinZeigen(); return null; }
    if (!antwort.ok) return null;
    letzteAntwort = Date.now();
    // Zeitstempel im Herzschlag: Der Server schickt ihn unverändert zurück
    if (json.t !== undefined && json.t !== null) latenzMerken(performance.now() - Number(json.t));
    if (json.links_us !== undefined) anzeigen(json);
    return json;
  } catch (e) {
    return null;
  } finally {
    clearTimeout(t);
  }
}

function fahrbefehl(eingabe) {
  const daten = eingabe === "joy" ? {x: joyX, y: joyY} : {richtung: eingabe};
  daten.seq = ++seq;
  daten.neu = neuOffen;
  // Beim Joystick gilt der Druck erst als bestätigt, wenn er die Totzone verlassen hat
  const wirkt = eingabe !== "joy" || Math.abs(daten.x) > 0.08 || Math.abs(daten.y) > 0.08, druck = druckNr;
  return senden("/api/fahren", daten).then(j => { if (j && wirkt && eingabe === gehalten && druck === druckNr) neuOffen = false; return j; });
}

// Alle 100 ms: Fahrbefehl wiederholen. Sonst alle 200 ms ein Herzschlag per POST für den Watchdog.
// Status und Daten kommen über den Ereignisstrom. Fällt er aus, holt der Takt den Status selbst.
async function herzschlag() {
  const ctrl = new AbortController(), t = setTimeout(() => ctrl.abort(), 800), start = performance.now();
  try {
    const a = await fetch("/api/herzschlag", {method: "POST", signal: ctrl.signal, headers: {"Content-Type": "application/json"},
                                              body: JSON.stringify({client: CLIENT, t: start})});
    const j = await a.json();
    letzteAntwort = Date.now();
    if (j.t !== undefined && j.t !== null) latenzMerken(performance.now() - Number(j.t));
  } catch (e) {
  } finally { clearTimeout(t); }
}
setInterval(async () => {
  verbindung(Date.now() - letzteAntwort < 800);
  takt++;
  // Fester Takt, nicht auf die Antwort warten: Eine langsame Antwort darf den Watchdog (0,5 s) nicht auslösen.
  // Überholt ein Befehl einen anderen, verwirft der Pi den älteren (Laufnummer seq).
  if (befehleOffen >= MAX_OFFEN || (!gehalten && takt % 2)) return;
  befehleOffen++;
  try {
    if (gehalten) await fahrbefehl(gehalten);
    else if (pinOk && Date.now() - letzterStrom > 1500) await senden("/api/status");
    else await herzschlag();
  } finally { befehleOffen--; }
}, 100);

// ---------- Ereignisstrom (Server-Sent Events) ----------
let strom = null, letzterStrom = 0, stromMitLidar = null;
function lidarNoetig() { return tab === "steuerung" || tab === "lidar" || tab === "fahren" || assistArt === "lidar"; }
function stromStart(neu) {
  if (!pinOk) return;
  const mit = lidarNoetig() && !document.hidden;
  if (!neu && strom && mit === stromMitLidar && strom.readyState !== 2) return;
  if (strom) strom.close();
  stromMitLidar = mit;
  strom = new EventSource("/api/strom?client=" + CLIENT + "&lidar=" + (mit ? 1 : 0));
  const ein = (art, tun) => strom.addEventListener(art, e => { letzterStrom = Date.now(); tun(JSON.parse(e.data)); });
  ein("status", anzeigen);
  ein("ereignisse", l => { letzteEreignisse = l; ereignisseZeigen(); });
  ein("verlauf", v => { cpuWerte = v.cpu; if (tab === "einstellungen") cpuZeichnen(); });
  ein("lidar", lidarDaten);
  ein("karte", k => { kartePunkte = k; radarZeichnen(); });
}

let latenz = null, verlustSeit = null;
let latenzGezeigt = 0;
function latenzMerken(ms) {
  latenz = latenz === null ? ms : latenz * 0.8 + ms * 0.2;
  const jetzt = Date.now();
  if (jetzt - latenzGezeigt < 400) return;       // ruhige Zahl statt Flackern
  latenzGezeigt = jetzt;
  stufe("st-lat", "Latenz", Math.round(latenz) + " ms", latenz > 300 ? "fehl" : latenz > 100 ? "warn" : "");
}
// Name und Wert getrennt: Das Handy zeigt nur Wert oder Symbol, das Statusblatt beides
const statusWerte = {};
function stufe(id, name, wert, klasse, zusatz) {
  const el = $(id), b = el.lastElementChild;
  if (zusatz) {
    if (b.childNodes.length !== 2) { const z = document.createElement("span"); z.className = "lang"; b.replaceChildren("", z); }
    if (b.firstChild.data !== wert) b.firstChild.data = wert;
    txt(b.lastChild, zusatz);
  } else txt(b, wert);
  setz(el, "className", "st " + klasse + (el.classList.contains("st-b") ? " st-b" : ""));
  statusWerte[id] = [name, wert + (zusatz || ""), klasse];
}
// Fährt das Fahrzeug selbst, macht es auch ohne Verbindung fertig. Der Not-Stopp in der App erreicht es dann aber nicht.
const faehrtSelbst = s => !!s && (s.zustand === "Rückkehr" || s.zustand === "Erkundung" || s.zustand === "Automation");
const faehrtOhneApp = s => faehrtSelbst(s) && (s.zustand === "Rückkehr" || !!s.weiter_ohne_app);
const OHNE_APP = "Ohne Verbindung fährt es allein fertig, dann hält es nur der Hauptschalter an.";
// Was das Fahrzeug tut, solange dieses Gerät keine Verbindung hat: [Titel, Erklärung]
function verlustText(s) {
  const nichts = " Der Not-Stopp in der App wirkt erst wieder mit Verbindung. Sofort anhalten geht nur am Hauptschalter.";
  if (faehrtOhneApp(s)) return ["Verbindung weg, das Fahrzeug fährt selbst weiter",
    (s.zustand === "Rückkehr" ? "Es fährt zum Startpunkt zurück und bleibt dort stehen."
      : s.zustand === "Erkundung" ? "Es misst den Raum fertig und kehrt zum Startpunkt zurück." : "Es fährt den Ablauf fertig und bleibt dann stehen.") + nichts];
  if (s && s.freigegeben && !s.anderes_geraet && s.rueckkehr_aktiv && s.rueckweg_m > 0)
    return ["Verbindung verloren, Fahrzeug steht", "Kommt sie nicht wieder, fährt es nach 3 s selbst zum Startpunkt zurück." + nichts];
  return ["Verbindung verloren, Fahrzeug steht", ""];
}
let verlustFahrt = false, wiederDa = false;       // fuhr es beim Verlust selbst; warten auf den ersten Status danach
function verbindung(ok) {
  kl($("punkt"), "ok", ok);
  txt("verbindung", ok ? "verbunden" : "keine Verbindung");
  if (ok) {
    if (verlustSeit !== null) {
      verlustSeit = null;
      $("verlust").hidden = true;
      if (bildTab) bildStarten(bildTab);    // Bild neu verbinden
      stromStart(true);
      if (verlustFahrt) wiederDa = true;       // der nächste Status sagt, was inzwischen geschah
      else hinweis("Verbindung wieder da. Zum Fahren neu drücken.");
    }
    return;
  }
  txt("zustandtext", "keine Verbindung");
  setz($("zustandpunkt"), "className", "dot bad");
  latenz = null;
  stufe("st-lat", "Latenz", "–", "leise");
  if (letzteAntwort && Date.now() - letzteAntwort > 1000) {
    if (verlustSeit === null) {
      verlustSeit = Date.now();
      allesLoesen();                  // nach der Wiederverbindung fährt erst ein neuer Druck
      verlustFahrt = faehrtOhneApp(status);
      const [titel, mehr] = verlustText(status);
      txt("verlusttitel", titel); txt("verlusthilfe", mehr); zeig("verlusthilfe", !!mehr);
      $("verlust").hidden = false;
    }
    txt("verlustzeit", "Verbinde neu, seit " + Math.round((Date.now() - verlustSeit) / 1000) + " s");
  }
}

function zeit(s) { return Math.floor(s / 60) + " min " + String(s % 60).padStart(2, "0") + " s"; }
function uhr(t) { return Math.floor(t / 60) + ":" + String(t % 60).padStart(2, "0"); }

// Neutral in der Mitte, vorwärts nach rechts, rückwärts nach links
function balken(id, prozent) {
  stil($(id), "transform", "scaleX(" + Math.max(-1, Math.min(1, prozent / 100)) + ")");
  txt(id.slice(0, 2) + "p", (prozent > 0 ? "+" : "") + prozent + " %");
}

// Nur das sichtbare Bild zieht den Stream, ohne Zuschauer kodiert der Pi nicht
const BILDER = {fahren: ["fbild", "fkeinbild", "fstand"], kamera: ["kbild", "kkeinbild", "kstand"]};
let bildTab = null, bildWarten = null;
// Beim Wechsel bleibt das letzte Bild abgedunkelt stehen, bis das neue da ist. Kein schwarzes Aufblitzen.
function standbildMerken(b) {
  if (!b.naturalWidth) return;
  for (const [, , s] of Object.values(BILDER)) {
    const c = $(s);
    if (c.width !== 480) { c.width = 480; c.height = 360; }
    try { c.getContext("2d").drawImage(b, 0, 0, c.width, c.height); c.hidden = false; } catch (e) { c.hidden = true; }
  }
}
function bildStarten(wo) {
  const [b, k, s] = BILDER[wo];
  clearInterval(bildWarten);
  // Der Text liegt hinter dem Bild, das erste Bild deckt ihn zu
  $(k).textContent = "Livebild wird geladen";
  $(b).src = "/stream.mjpg?" + Date.now(); $(b).hidden = false;
  const seit = Date.now();
  bildWarten = setInterval(() => {
    const da = $(b).naturalWidth > 0, vorbei = Date.now() - seit > 4000;
    if (!da && !vorbei) return;
    clearInterval(bildWarten);
    $(s).hidden = true;                 // ein altes Bild darf nie länger stehen bleiben
    if (!da) $(k).textContent = "Livebild nicht verfügbar. Fahren ist trotzdem möglich.";
  }, 120);
}
function livebildSteuern() {
  const soll = status && status.kamera && !document.hidden && BILDER[tab] ? tab : null;
  if (soll === bildTab) return;
  if (bildTab) {
    const b = $(BILDER[bildTab][0]);
    clearInterval(bildWarten);
    standbildMerken(b);
    b.removeAttribute("src"); b.hidden = true;
  }
  bildTab = soll;
  if (soll) bildStarten(soll);
}

const RICHTUNGEN = document.querySelectorAll("[data-r]");
function sperrenAnzeigen() {
  const darf = status && status.freigegeben && !status.anderes_geraet && !status.testfahrt;
  RICHTUNGEN.forEach(b => setz(b, "disabled", !darf));
  kl($("joy"), "gesperrt", !darf);
}

function zustandText(s) {
  if (s.anderes_geraet) return "anderes Gerät steuert";
  if (s.signalverlust && !faehrtSelbst(s)) return "Signalverlust";
  if (!s.freigegeben) return "bereit";
  if (s.zustand === "Rückkehr") return "Rückkehr";
  if (s.zustand === "Erkundung") return "Erkundung";
  if (s.zustand === "Automation") return "Automation";
  return s.zustand === "Stillstand" ? "freigegeben" : "fährt";
}

function abstandText(mm) {
  return mm === null || mm === undefined ? "–" : mm >= 1000 ? komma(mm / 1000, 2) + " m" : Math.round(mm / 10) + " cm";
}
// Zeigt den Abstand in Fahrtrichtung: vorne, beim Rückwärtsfahren hinten (nur mit «rundum» vom Fahrzeug)
function abstandAnzeigen(vorne) {
  const rundum = status && status.kollision && status.kollision.rundum;
  const nurHinten = !!rundum && rundum.gesperrt.includes("zurueck") && !rundum.gesperrt.includes("vor");
  const hinten = !!rundum && (nurHinten || status.zustand === "Rückwärts");
  const mm = hinten ? rundum.hinten_mm : vorne;
  txt("fabstandlabel", hinten ? "Abstand hinten" : "Abstand vorne");
  kl($("fabstand"), "hinten", hinten);
  txt("vorne", abstandText(vorne));
  zeig("hintenzeile", !!rundum);
  if (rundum) txt("hinten", abstandText(rundum.hinten_mm));
  const roh = mm === null || mm === undefined;
  txt("fabstandwert", abstandText(mm));
  const warn = status && status.kollision && status.kollision.warnung_mm || 300;
  const stopp = status && status.kollision && status.kollision.stopp_mm || 150;
  const gelb = !roh && mm < warn && mm >= stopp, rot = !roh && mm < stopp;
  kl($("fabstand"), "warn", gelb);
  kl($("fabstand"), "gefahr", rot);
  // Skala 0 bis 2 m, die Zonen folgen den Grenzen des Kollisionsschutzes
  stil($("fskala"), "--gstopp", stopp / 20 + "%");
  stil($("fskala"), "--gwarn", warn / 20 + "%");
  zeig("fzeiger", !roh);
  if (!roh) stil($("fzeiger"), "transform", "translateX(" + Math.min(100, Math.round(mm / 2) / 10) + "%)");
}

function kollisionAnzeigen(k) {
  let text = "", rot = false;
  if (k.zustand === "inaktiv") text = "Kollisionsschutz inaktiv";
  else if (k.zustand === "hindernismodus") text = "Hindernismodus, Schutz aus, noch " + k.rest_s + " s";
  // Gesperrte Richtungen: vorne und hinten immer melden, beim Drehen erst, wenn es jemand versucht
  const zu = k.rundum && k.zustand !== "hindernismodus" ? k.rundum.gesperrt : k.zustand === "gesperrt" ? ["vor"] : [];
  const vor = zu.includes("vor"), zurueck = zu.includes("zurueck"), drehen = (k.rundum && k.rundum.greift || []).find(r => r === "links" || r === "rechts");
  if (!text && (vor || zurueck || drehen)) {
    rot = true;
    text = vor && zurueck ? "Hindernis vorne und hinten, vor und zurück gesperrt" : vor ? "Hindernis, vorwärts gesperrt" : zurueck ? "Hindernis hinten, rückwärts gesperrt"
      : "Hindernis, Drehen nach " + drehen + " gesperrt";
  }
  sperrenMalen(zu, zurueck && !vor ? "zurueck" : !vor && drehen || "");
  txt("fbanner", text);
  kl($("fbanner"), "rot", rot);
  if (zeig("fbanner", !!text)) { kl(document.body, "banner", !!text); hinweisLage(); }
  if (rot && !$("fbildbereich").classList.contains("gefahr")) ruetteln(40);
  kl($("fbildbereich"), "gefahr", rot);
  const an = k.zustand === "hindernismodus";
  knopfStand("fhindernis", an ? "warn" : "", an, an ? "Hindernismodus beenden" : "Hindernismodus");
  let [wort, stufeK] = KOLLISION_TEXT[k.zustand] || ["–", ""];
  if (zurueck || vor && k.zustand !== "gesperrt") [wort, stufeK] = [vor ? zurueck ? "Vor und zurück gesperrt" : "Vorwärts gesperrt" : "Rückwärts gesperrt", "bad"];
  txt("fabstandtext", wort);
  setz($("fabstandtext"), "className", "state " + stufeK);
  txt("sikollisionstand", wort);
  setz($("sikollisionstand"), "className", "etikett " + (stufeK === "bad" ? "fehler" : stufeK === "warn" ? "warnung" : "ok"));
  txt("sihindernis", an ? "noch " + k.rest_s + " s" : "aus");
  setz($("sihindernis"), "className", "etikett" + (an ? " warnung" : ""));
}
// Rote Marken am Joystick und am Steuerkreuz, roter Rand am Bild auf der Seite des Hindernisses
function sperrenMalen(zu, rand) {
  for (const r of ["vor", "zurueck", "links", "rechts"]) kl($("joy"), "zu-" + r, zu.includes(r));
  RICHTUNGEN.forEach(b => kl(b, "zu", zu.includes(b.dataset.r)));
  attr($("fbildbereich"), "data-rand", rand);
}
// Zustand eines Funktionsknopfs: Farbe, Ansage und bei Bedarf ein anderer Name im Blatt «Mehr»
function knopfStand(id, klasse, gedrueckt, name, lang) {
  const b = $(id);
  for (const n of ["an", "warn", "rot"]) kl(b, n, n === klasse);
  attr(b, "aria-pressed", !!gedrueckt);
  if (name) { attr(b, "aria-label", name); setz(b, "title", name); }
  if (lang) txt(b.querySelector(".lang"), lang);
}
const KOLLISION_TEXT = {frei: ["Freie Fahrt", ""], warnung: ["Hindernis nah", "warn"], gesperrt: ["Vorwärts gesperrt", "bad"],
                        hindernismodus: ["Hindernismodus, Schutz aus", "warn"], inaktiv: ["Kollisionsschutz inaktiv", "warn"]};
function ptzZeigen() {
  const text = "S " + $("schwenken").value + "° · N " + $("neigen").value + "°";
  txt("fptz", text); txt("kptz", text);
  kl($("fhudrechts"), "mitte", $("schwenken").value === "0" && $("neigen").value === "0");
}

function schieberAnzeigen(s) {
  const frei = s.freigegeben && !s.anderes_geraet;
  const fahrt = s.zustand && s.zustand !== "Stillstand";
  const etikett = faehrtSelbst(s) ? s.zustand : s.signalverlust ? "Signalverlust" : fahrt ? "fährt" : "freigegeben";
  for (const el of SCHIEBER) {
    setz(el, "hidden", !!frei);
    kl(el, "gesperrt", s.anderes_geraet);
    const text = s.anderes_geraet ? "Anderes Gerät steuert" : "Zum Freigeben schieben";
    txt(el.firstElementChild, text);
    attr(el, "aria-label", text);
  }
  for (const el of FREIDATEN) {
    setz(el, "hidden", !frei);
    txt(el.querySelector(".freietikett"), etikett);
  }
  kl(document.body, "frei", frei);
  aus("fhindernis", !frei);
}
const SCHIEBER = document.querySelectorAll(".schieber"), FREIDATEN = document.querySelectorAll(".freidaten");

function statusleiste(s) {
  const w = s.wlan_dbm;
  stufe("st-wlan", "WLAN", w === null ? "nicht messbar" : w + " dBm", w === null ? "leise" : w < -80 ? "fehl" : w < -67 ? "warn" : "");
  attr(WLANBILD, "data-n", w === null ? 0 : w >= -55 ? 4 : w >= -67 ? 3 : w >= -75 ? 2 : 1);
  stufe("st-cpu", "CPU", s.cpu === "" ? "–" : Math.round(s.cpu) + " °C", s.cpu >= 80 ? "fehl" : s.cpu >= 70 ? "warn" : "");
  if (s.speicher_frei_gb !== null) {
    stufe("st-sp", "Speicher", komma(s.speicher_frei_gb) + " GB", s.speicher_knapp ? "fehl" : s.speicher_frei_gb < 5 ? "warn" : "");
  }
  const auf = s.video.laeuft ? "● Video " + uhr(s.video.sekunden) : s.lidar_aufzeichnung ? "● LiDAR Aufzeichnung" : "";
  stufe("st-auf", "Aufnahme", auf || "Keine Aufnahme", auf ? "rot" : "leise");
  akkuZeigen(s.akku);
  if (!$("statusblatt").hidden) statusblattMalen();
}
const WLANBILD = document.querySelector(".wlanbild"), AKKUBILD = document.querySelector(".akkubild");
// Alle Werte untereinander, das Handy öffnet das Blatt mit einem Tipp auf den Zustand
function statusblattMalen() {
  const s = status || {}, ziel = $("statuswerte");
  const zeilen = [["Verbindung", $("verbindung").textContent, $("punkt").classList.contains("ok") ? "gut" : "fehl"],
                  ...["st-lat", "st-wlan", "st-akku", "st-cpu", "st-sp", "st-auf"].map(i => statusWerte[i]).filter(Boolean),
                  ["Programm", s.version ? "Version " + s.version + (s.simulation ? ", Simulation" : "") : "–", ""]];
  zeilen.forEach(([name, wert, klasse], i) => {
    let z = ziel.children[i];
    if (!z) {
      z = document.createElement("div"); z.className = "statuszeile";
      z.append(document.createElement("span"), document.createElement("b")); ziel.append(z);
    }
    txt(z.firstChild, name); txt(z.lastChild, wert);
    setz(z.lastChild, "className", klasse === "rot" ? "fehl" : klasse === "leise" ? "" : klasse);
  });
}

// ---------- Akku-Schätzung ----------
// Kein Messwert: Der Pi rechnet den Verbrauch aus Grundlast und Gas hoch (System > Akku).
const dauer = min => min >= 60 ? Math.floor(min / 60) + " h " + String(min % 60).padStart(2, "0") + " min" : min + " min";
let akkuStufe = null;
function akkuZeigen(a) {
  if (!a) { stufe("st-akku", "Akku", "nicht verfügbar", "leise"); return; }
  const klasse = a.prozent <= 10 ? "fehl" : a.prozent <= 20 ? "warn" : "";
  stufe("st-akku", "Akku", "~" + a.prozent + " %", klasse, " · " + dauer(a.rest_min));
  stil(AKKUBILD, "--voll", a.prozent / 100);
  setz($("st-akku"), "title", "Geschätzt aus dem Verbrauch seit «Akku geladen», kein Messwert");
  txt("akku", "~" + a.prozent + " % · " + dauer(a.rest_min));
  if ($("akkuinfo")) akkuInfo(a);
  const neu = a.prozent <= 10 ? 10 : a.prozent <= 20 ? 20 : 100;
  if (akkuStufe !== null && neu < akkuStufe)
    hinweis(neu === 10 ? "Akku fast leer (geschätzt ~" + a.prozent + " %). Jetzt zurückfahren und laden."
                       : "Akku geschätzt ~" + a.prozent + " %. Bald zurückfahren.");
  akkuStufe = neu;
}
function akkuInfo(a) {
  const geladen = a.geladen_am ? new Date(a.geladen_am).toLocaleString("de-CH", {dateStyle: "short", timeStyle: "short"}) : "noch nie gedrückt";
  txt("akkuinfo", "Geschätzt ~" + a.prozent + " % (" + komma(a.verbraucht_wh) + " von " + komma(a.nutzbar_wh) + " Wh verbraucht). "
    + "Restzeit bei der Fahrweise der letzten Minuten " + dauer(a.rest_min) + " (" + komma(a.leistung_w) + " W), "
    + "nur stehen " + dauer(a.rest_stand_min) + ", Dauerfahrt mit dem aktuellen Tempo " + dauer(a.rest_fahrt_min) + ". "
    + "Zuletzt geladen: " + geladen + "." + (a.fehler ? " " + a.fehler : ""));
}
function akkuKarte(karte) {
  const p = document.createElement("p"); p.className = "klein"; p.id = "akkuinfo";
  p.textContent = "Kein Messwert: Geschätzt aus Grundlast und Gas der Regler seit «Akku geladen».";
  const pillen = document.createElement("div"); pillen.className = "pillen";
  const b = document.createElement("button"); b.className = "pille"; b.id = "akkugeladen"; b.textContent = "Akku geladen (100 %)";
  b.onclick = async () => {
    if (!await bestaetigen("Akku geladen?", "Nur drücken, wenn der Akku eben voll geladen wurde. Die Schätzung beginnt wieder bei 100 %.", "Auf 100 % setzen")) return;
    const j = await senden("/api/akku", {aktion: "geladen"});
    if (j && j.akku) { akkuStufe = null; akkuZeigen(j.akku); hinweis("Akku auf 100 % gesetzt."); }
  };
  pillen.append(b);
  karte.append(p, pillen);
  if (status && status.akku) akkuInfo(status.akku);
}

// Diese Meldungen zeigt schon ein Banner, ein Etikett oder die Aufnahmeanzeige
const DOPPELT = /^(Hindernismodus|Signalverlust|Verbindung wieder|Kollisionsschutz|Fahren freigegeben|Freigabe aufgehoben|Videoaufnahme)/;

function anzeigen(n) {
  if (n.kamera_typ) kameraTypZeigen(n.kamera_typ);
  if ("steuergeraet" in n) uebernahmeZeigen(n);
  // Die kurze Antwort beim Fahren kennt nur einen Teil des Kollisionsschutzes, der Rest bleibt stehen
  const kollision = n.kollision && {...(status && status.kollision), ...n.kollision};
  status = Object.assign(status || {}, n, kollision ? {kollision} : {});
  const s = status;
  if (!s.freigegeben && gehalten) allesLoesen();    // nach Not-Stopp nie von selbst weiterfahren
  txt("warnzeile", s.fehler || "");
  zeig("warnzeile", !!s.fehler);
  kl($("warnzeile"), "fehler", !!s.fehler);
  // Meldungen erscheinen als Hinweis, der Untertitel zeigt nur den Zustand
  if (s.meldung !== undefined && s.meldung !== letzteMeldung) {
    if (letzteMeldung !== null && !DOPPELT.test(s.meldung) && (s.meldung !== "Markierung gesetzt." || $("markdialog").hidden)) hinweis(s.meldung);
    letzteMeldung = s.meldung;
  }
  txt("zustandtext", zustandText(s));
  setz($("zustandpunkt"), "className", "dot " + (s.anderes_geraet || s.signalverlust && !faehrtSelbst(s) ? "warn" : s.freigegeben ? "ok" : ""));
  txt("a1", s.links_us + " µs");
  txt("a2", s.rechts_us + " µs");
  balken("a1b", s.links_prozent); balken("a2b", s.rechts_prozent);
  schieberAnzeigen(s);
  kollisionAnzeigen(s.kollision);
  abstandAnzeigen(s.abstand_vorne_mm);
  sperrenAnzeigen();
  if (n.fahrzeit === undefined) return;      // kurze Antwort auf einen Fahrbefehl

  if (wiederDa) { wiederDa = false; hinweis(faehrtSelbst(s) ? "Verbindung wieder da. Das Fahrzeug fährt noch selbst." : s.meldung); }
  const fehlerText = s.fehler || (!s.signalverlust ? "" : faehrtSelbst(s) ? "Steuergerät weg. Joystick oder Stopp übernimmt." : s.meldung);
  zeig("fmeldung", !!fehlerText);
  txt("fmeldung", fehlerText);
  if ($("fahrzeit").childNodes.length !== 2) $("fahrzeit").replaceChildren("", document.createElement("span"));
  const min = Math.floor(s.fahrzeit / 60) + "";
  if ($("fahrzeit").firstChild.data !== min) $("fahrzeit").firstChild.data = min;
  txt($("fahrzeit").lastChild, ":" + String(s.fahrzeit % 60).padStart(2, "0"));
  txt("betrieb", zeit(s.betriebszeit));
  txt("ftempo", s.tempo + " %");
  aus("ftempominus", s.tempo <= s.tempo_min || s.anderes_geraet);
  aus("ftempoplus", s.tempo >= s.tempo_max || s.anderes_geraet);
  txt("cpu", s.cpu === "" ? "–" : s.cpu + " °C");
  rueckkehrAnzeigen(s);
  if (!kameraAktiv) {
    [["schwenken", s.schwenken_grenzen], ["neigen", s.neigen_grenzen]].forEach(([id, [u, o]]) => {
      setz($(id), "min", String(u)); setz($(id), "max", String(o)); setz($(id), "value", String(s[id]));
    });
  }
  txt("schwenkenwert", $("schwenken").value + "°");
  txt("neigenwert", $("neigen").value + "°");
  ptzZeigen();
  txt("simzeile", "Version " + s.version + (s.simulation ? " · Simulation" : ""));
  txt("sikollision", "Warnung unter " + Math.round(s.kollision.warnung_mm / 10) + " cm, Sperre unter " + Math.round(s.kollision.stopp_mm / 10) + " cm");
  txt("sifreigabe", s.freigegeben ? "freigegeben" : "gesperrt");
  setz($("sifreigabe"), "className", "etikett" + (s.freigegeben ? " ok" : ""));
  aus("foto", !s.kamera); aus("ffoto", !s.kamera);
  const nacht = s.kamera_einstellungen.nacht;
  knopfStand("fnacht", nacht ? "an" : "", nacht);
  const laeuft = s.video.laeuft, ohneVideo = !s.kamera || (s.speicher_knapp && !laeuft);
  aus("video", ohneVideo); aus("fvideo", ohneVideo);
  txt($("video").lastElementChild, laeuft ? "Video stoppen" : "Video");
  setz($("video"), "className", "pille" + (laeuft ? " rot" : ""));
  kl($("fvideo"), "rot", laeuft);
  txt($("fvideo").querySelector(".kurz"), laeuft ? "Stopp" : "Video");
  zeig("rec", laeuft); zeig("frec", laeuft);
  if (laeuft) {
    const t = "● " + uhr(s.video.sekunden) + (s.video.teil > 1 ? ", Datei " + s.video.teil : "");
    txt("rec", t); txt("frec", t);
  }
  // Auf dem Handy liegen diese Funktionen im Blatt: Der Knopf «Mehr» zeigt, dass eine läuft
  kl($("fmehr"), "warn", s.kollision.zustand === "hindernismodus" || s.zustand === "Rückkehr" || s.zustand === "Erkundung");
  // Fährt das Fahrzeug selbst, ist das Anhalten immer einen Tipp entfernt
  const selbst = {"Rückkehr": "Fährt zum Startpunkt zurück", "Erkundung": "Erfasst den Raum", "Automation": s.automation ? s.automation.name : "Automation"}[s.zustand];
  if (selbst) txt("lauftext", selbst);
  if (zeig("laufleiste", !!selbst && tab === "fahren" && !s.anderes_geraet)) hinweisLage();
  // Beim ersten Status: Startcheck, ausser das Fahrzeug ist schon freigegeben
  if (!startcheckGeprueft) {
    startcheckGeprueft = true;
    if (s.freigegeben) startcheckOk = true; else startcheckOeffnen();
  }
  geradeAnzeigen();
  einsatzAnzeigen(s);
  gesamtAnzeigen(s);
  erkundungAnzeigen(s);
  automationAnzeigen(s);
  glasAnzeigen(s);
  statusleiste(s);
  speicherAnzeigen(s);
  lidarAnzeigen(s);
  kameraAnzeigen(s);
  livebildSteuern();
}

function speicherAnzeigen(s) {
  if (s.speicher_frei_gb === null) return;
  txt("speicherfrei", komma(s.speicher_frei_gb) + " GB");
  stil($("speicherbalken"), "width", Math.round(100 * (1 - s.speicher_frei_gb / s.speicher_gesamt_gb)) + "%");
  kl($("speicherbalken"), "knapp", s.speicher_knapp);
  txt("speicherinfo", "frei von " + komma(s.speicher_gesamt_gb) + " GB");
}

// ---------- Fahren: nur solange eine Eingabe aktiv ist ----------
function markieren(r) {
  RICHTUNGEN.forEach(b => kl(b, "an", b.dataset.r === r));
}
function druecken(r) {
  gehalten = r;
  neuOffen = true; druckNr++;
  markieren(r);
  fahrbefehl(r);
}
function joyZuruecksetzen() {
  joyX = joyY = 0;
  $("knauf").style.transform = "";
  $("joy").classList.remove("an");
}
function allesLoesen() {
  gehalten = null;
  neuOffen = false;
  markieren(null);
  joyZuruecksetzen();
}
function loslassen() {
  if (!gehalten) return;
  allesLoesen();
  fahrbefehl("stopp");
}
function stoppen() { allesLoesen(); senden("/api/fahren", {richtung: "stopp", sofort: true, seq: ++seq}); }   // ohne Bremsrampe

document.querySelectorAll("[data-r]").forEach(b => {
  b.addEventListener("pointerdown", e => { e.preventDefault(); b.setPointerCapture(e.pointerId); druecken(b.dataset.r); });
  b.addEventListener("pointerup", loslassen);
  b.addEventListener("pointercancel", loslassen);
  b.addEventListener("lostpointercapture", loslassen);
  b.addEventListener("contextmenu", e => e.preventDefault());
});
$("stopp").addEventListener("pointerdown", e => { e.preventDefault(); stoppen(); });
window.addEventListener("blur", loslassen);
// Handy gedreht: Joystick und Knöpfe liegen danach an anderer Stelle, darum anhalten
window.matchMedia("(orientation:portrait)").addEventListener("change", loslassen);
document.addEventListener("visibilitychange", () => { if (document.hidden) loslassen(); livebildSteuern(); stromStart(); });

// Joystick, eigener Finger: Kamera und Joystick lassen sich gleichzeitig bedienen
const joy = $("joy");
let joyFinger = null, joyMass = null;
// Mitte und Weg des Knaufs. Einmal beim Aufsetzen gemessen, denn jede Messung unterwegs kostet ein Bild.
function stickMass(feld, knauf) {
  const r = feld.getBoundingClientRect();
  return {x: r.left + r.width / 2, y: r.top + r.height / 2, weg: (r.width - knauf.offsetWidth) / 2};
}
function stickLage(m, e) {
  let dx = (e.clientX - m.x) / m.weg, dy = (e.clientY - m.y) / m.weg;
  const l = Math.hypot(dx, dy);
  if (l > 1) { dx /= l; dy /= l; }
  return [dx, dy];
}
const knauf = $("knauf");
function joyBewegen(e) {
  const [dx, dy] = stickLage(joyMass, e);
  joyX = dx; joyY = -dy;
  knauf.style.transform = `translate(${dx * joyMass.weg}px, ${dy * joyMass.weg}px)`;
}
joy.addEventListener("pointerdown", e => {
  e.preventDefault(); e.stopPropagation();
  if (!status || !status.freigegeben || status.anderes_geraet || joyFinger !== null) return;
  joyFinger = e.pointerId;
  joy.setPointerCapture(e.pointerId);
  joyMass = stickMass(joy, knauf);
  joy.classList.add("an");
  joyBewegen(e);
  gehalten = "joy"; neuOffen = true; druckNr++;
  fahrbefehl("joy");
});
joy.addEventListener("pointermove", e => { if (e.pointerId === joyFinger && gehalten === "joy") joyBewegen(e); });
function joyEnde(e) {
  if (e.pointerId !== joyFinger) return;
  joyFinger = null;
  if (gehalten === "joy") loslassen(); else joyZuruecksetzen();
}
["pointerup", "pointercancel", "lostpointercapture"].forEach(n => joy.addEventListener(n, joyEnde));

const TASTEN = {ArrowUp:"vor", w:"vor", W:"vor", ArrowDown:"zurueck", s:"zurueck", S:"zurueck",
                ArrowLeft:"links", a:"links", A:"links", ArrowRight:"rechts", d:"rechts", D:"rechts"};
const TEMPOSTUFEN = {"1": 0.2, "2": 0.4, "3": 0.6};
document.addEventListener("keydown", e => {
  if (e.key === "Escape") { e.preventDefault(); notStopp(); return; }
  if (e.key === "F1" || (e.key === "?" && e.target.tagName !== "INPUT" && e.target.tagName !== "TEXTAREA")) { e.preventDefault(); $("hilfedialog").hidden = !$("hilfedialog").hidden; return; }
  if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA" || (tab !== "steuerung" && tab !== "fahren")) return;
  if (e.key === " ") { e.preventDefault(); stoppen(); return; }
  if (TEMPOSTUFEN[e.key]) { senden("/api/tempo", {tempo: TEMPOSTUFEN[e.key]}); return; }
  const r = TASTEN[e.key];
  if (!r || !status || !status.freigegeben || status.anderes_geraet) return;
  e.preventDefault();
  if (gehalten !== r) druecken(r);
});
document.addEventListener("keyup", e => { if (TASTEN[e.key] === gehalten) loslassen(); });

// ---------- Not-Stopp: wiederholen, bis der Pi bestätigt ----------
let notstoppLaeuft = false;
async function notStopp() {
  allesLoesen();
  if (notstoppLaeuft) return;
  notstoppLaeuft = true;
  ruetteln([60, 40, 60]);
  $("notstopp").classList.add("laeuft");
  for (;;) {
    const j = await senden("/api/notstopp", {});
    if (j && !j.freigegeben) { if (!pinOk) $("pinfehler").textContent = "Not-Stopp ausgelöst."; break; }
    await pause(150);
  }
  notstoppLaeuft = false;
  $("notstopp").classList.remove("laeuft");
}
$("notstopp").addEventListener("pointerdown", e => { e.preventDefault(); notStopp(); });
$("notstopp").addEventListener("click", notStopp);

// ---------- Hinweise ----------
let hinweisZeit = null, letzteMeldung = null, wischStart = null;
// Ein Hinweis darf Sicherheitsbanner und Leisten nie verdecken, er rückt darunter.
// Bei offenem Dialog und ausserhalb des Fahrmodus liegt er unten: Dialogkopf und Seitentitel bleiben frei.
// Gemessen wird nur, wenn sich daran etwas ändert, nicht bei jedem Status.
const SCHLEIER = [...document.querySelectorAll(".schleier")];
const dialogOffen = () => SCHLEIER.some(d => !d.hidden);
function hinweisLage() {
  const h = $("hinweis");
  if (h.hidden) return;
  // Über einem Blatt von unten, wenn dort Platz ist, sonst am unteren Rand
  const d = SCHLEIER.find(x => !x.hidden), blatt = d && HOCH.matches && d.querySelector(".dialog");
  const unten = blatt ? blatt.offsetTop - kopfAlt < 80 : tab !== "fahren" || !!d;
  kl(h, "unten", unten);
  let y = 0;
  if (!unten && !d) for (const e of [$("fbanner"), ...$("stapel").children])
    if (!e.hidden) y = Math.max(y, e.getBoundingClientRect().bottom);
  h.style.top = y ? y + 8 + "px" : "";
}
function hinweis(text) {
  $("hinweis").textContent = text; $("hinweis").hidden = false;
  hinweisLage();
  clearTimeout(hinweisZeit);
  hinweisZeit = setTimeout(() => $("hinweis").hidden = true, 4000);
}
// Wegwischen oder Antippen schliesst den Hinweis
$("hinweis").addEventListener("pointerdown", e => { wischStart = e.clientX; });
// Nur die Dialoge beobachten, nicht die ganze Seite
const dialogWache = new MutationObserver(() => { kl(document.body, "dialogoffen", dialogOffen()); hinweisLage(); });
const dialogBeobachten = d => dialogWache.observe(d, {attributes: true, attributeFilter: ["hidden"]});
SCHLEIER.forEach(dialogBeobachten);
$("hinweis").addEventListener("pointerup", () => { wischStart = null; $("hinweis").hidden = true; clearTimeout(hinweisZeit); });

// ---------- Freigabe, Tempo, Aufnahmen ----------
async function freigeben() {
  if (!status || (status.freigegeben && !status.anderes_geraet) || status.anderes_geraet) return;
  if (!startcheckOk) { startcheckOeffnen(); return; }
  allesLoesen();
  const daten = {};
  if (status.kollision.zustand === "inaktiv") {     // einmal bewusst bestätigen
    if (!await bestaetigen("Kollisionsschutz inaktiv",
        "Der LiDAR fehlt oder seine Daten sind älter als 0,5 s. Das Fahrzeug stoppt nicht von selbst vor Hindernissen. Fahren ist trotzdem möglich.",
        "Trotzdem freigeben")) return;
    daten.ohne_schutz = true;
  }
  const j = await senden("/api/freigabe", daten);
  if (j && j.freigegeben) ruetteln(25);
  if (j && !j.freigegeben && j.kollision.zustand === "inaktiv" && !daten.ohne_schutz) freigeben();
}
function bestaetigen(titel, text, ja) {
  return new Promise(fertig => {
    $("besttitel").textContent = titel; $("besttext").textContent = text; $("bestja").textContent = ja;
    $("bestaetigung").hidden = false;
    const ende = w => { $("bestaetigung").hidden = true; fertig(w); };
    $("bestja").onclick = () => ende(true);
    $("bestnein").onclick = () => ende(false);
  });
}
// Freigabe durch Schieben, damit sie nicht aus Versehen passiert
document.querySelectorAll(".schieber").forEach(el => {
  const griff = el.querySelector(".griff");
  let start = null, x = 0, weite = 1;
  const messen = () => { weite = Math.max(1, el.clientWidth - griff.offsetWidth - 6); };
  const setzen = wert => {
    x = Math.max(0, Math.min(weite, wert));
    griff.style.transform = x ? `translateX(${x}px)` : "";
    attr(el, "aria-valuenow", Math.round(100 * x / weite));
  };
  griff.addEventListener("pointerdown", e => {
    if (el.classList.contains("gesperrt")) return;
    e.preventDefault(); e.stopPropagation();
    griff.setPointerCapture(e.pointerId);
    griff.classList.add("zieht");
    messen();
    start = e.clientX;
  });
  griff.addEventListener("pointermove", e => { if (start !== null) setzen(e.clientX - start); });
  const ende = () => {
    if (start === null) return;
    start = null;
    griff.classList.remove("zieht");
    const genug = x >= weite * 0.9;
    setzen(0);
    if (genug) freigeben();
  };
  griff.addEventListener("pointerup", ende);
  griff.addEventListener("pointercancel", () => { start = null; griff.classList.remove("zieht"); setzen(0); });
  // Tastatur: Pfeil rechts schiebt in Schritten
  el.addEventListener("keydown", e => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    e.preventDefault(); e.stopPropagation();
    if (el.classList.contains("gesperrt")) return;
    messen();
    setzen(x + (e.key === "ArrowRight" ? 1 : -1) * weite / 4);
    if (x >= weite) { setzen(0); freigeben(); }
  });
});
document.querySelectorAll(".sperren").forEach(b => b.onclick = () => { allesLoesen(); senden("/api/sperren", {}); });
// ---------- Blätter, Menü und Platz der Knöpfe ----------
// Antippen des Zustands öffnet alle Werte. Die Kopfzeile zeigt nur die wichtigsten.
function statusblattOeffnen() {
  statusblattMalen();
  $("statusblatt").hidden = false;
}
for (const id of ["statusleiste", "chipzustand"]) $(id).addEventListener("click", statusblattOeffnen);
$("statusleiste").addEventListener("keydown", e => { if (e.key === "Enter") statusblattOeffnen(); });
$("statuszu").onclick = () => $("statusblatt").hidden = true;
$("fmehr").onclick = () => $("mehrdialog").hidden = false;
$("mehrzu").onclick = () => $("mehrdialog").hidden = true;
// Nach diesen Funktionen will man das Bild sehen, nicht das Blatt
$("mehrraster").addEventListener("click", e => { if (e.target.closest("button:not(#fnacht)")) $("mehrdialog").hidden = true; });
// Quer liegt die Navigation neben dem Bild und kommt auf Knopfdruck
function menue(offen) {
  kl(document.body, "menue", offen);
  attr($("menuknopf"), "aria-expanded", !!offen);
}
$("menuknopf").onclick = () => menue(!document.body.classList.contains("menue"));
document.addEventListener("pointerdown", e => {
  if (document.body.classList.contains("menue") && !e.target.closest("nav, #menuknopf")) menue(false);
});
// Seltene Funktionen und Einblendungen liegen überall im Blatt «Mehr». Der Antrieb steht neben dem Bild, wo Platz ist, sonst im Status.
$("mehrraster").append($("fnacht"), $("fhindernis"), $("fart"), $("fstart"), $("fzurueck"), $("ferkunden"));
$("mehreinbl").append($("einblmenu"));
$("einblmenu").hidden = false;
function platzieren() {
  menue(false);
  if (HANDY.matches) $("statusknoepfe").prepend($("hilfe"), $("fvoll"));
  else $("notstopp").before($("fvoll"), $("hilfe"));
  $(ANTRIEB_SICHTBAR.matches ? "fseite" : "statusantrieb").append($("fantrieb"));
  hinweisLage();
}
HANDY.addEventListener("change", platzieren);
ANTRIEB_SICHTBAR.addEventListener("change", platzieren);
platzieren();
$("fhindernis").onclick = () => senden("/api/hindernismodus", {an: status.kollision.zustand !== "hindernismodus"});
// Rückkehr zum Startpunkt (F02)
function rueckkehrAnzeigen(s) {
  const weg = s.rueckweg_m === undefined ? null : s.rueckweg_m;
  const laeuft = s.zustand === "Rückkehr";
  const frei = s.freigegeben && !s.anderes_geraet;
  txt("rueckkehr", (weg === null ? "–" : "Weg " + komma(weg) + " m gespeichert") +
    " · bei Signalverlust " + (s.rueckkehr_aktiv ? "an" : "aus"));
  aus("fzurueck", !frei || (!laeuft && !(weg > 0)));
  knopfStand("fzurueck", laeuft ? "warn" : "", laeuft, laeuft ? "Rückkehr stoppen" : "Zurück zum Startpunkt" + (weg ? " (" + komma(weg) + " m)" : ""),
             laeuft ? "Rückkehr stoppen" : "Zurück zum Start");
  aus("fstart", s.anderes_geraet || laeuft);
  aus("ausgangsort", s.anderes_geraet || laeuft);
}
// Ein Knopf hält jede selbständige Fahrt an, egal welche
$("laufstopp").onclick = () => {
  const z = status && status.zustand;
  if (z === "Rückkehr") senden("/api/rueckkehr", {aktion: "stopp"});
  else if (z === "Erkundung") senden("/api/erkunden", {aktion: "stopp"});
  else senden("/api/automation", {aktion: "stopp"});
};
async function startpunktSetzen() {
  if (status && status.rueckweg_m > 0.2 &&
      !await bestaetigen("Neuer Startpunkt", "Das Fahrzeug steht jetzt am Startpunkt. Der bisher gespeicherte Weg (" +
                         komma(status.rueckweg_m) + " m) wird gelöscht.", "Startpunkt setzen")) return;
  await senden("/api/ausgangsort", {});
}
$("ausgangsort").onclick = $("fstart").onclick = startpunktSetzen;
$("fzurueck").onclick = async () => {
  if (!status) return;
  if (status.zustand === "Rückkehr") { senden("/api/rueckkehr", {aktion: "stopp"}); return; }
  if (!await bestaetigen("Zurück zum Startpunkt",
      "Das Fahrzeug fährt den gespeicherten Weg (" + komma(status.rueckweg_m || 0) + " m) selbst zurück und weicht " +
      "Hindernissen aus. Joystick, Not-Stopp oder dieser Knopf brechen sofort ab. " + OHNE_APP, "Losfahren")) return;
  await senden("/api/rueckkehr", {aktion: "start"});
};
function tempoAendern(d) { if (status) senden("/api/tempo", {tempo: (status.tempo + d) / 100}); }
$("ftempominus").onclick = () => tempoAendern(-5);
$("ftempoplus").onclick = () => tempoAendern(5);
async function fotoAufnehmen() {
  const s = await senden("/api/foto", {});
  if (s && s.foto) hinweis("Foto gespeichert: " + s.foto);
  else hinweis("Foto nicht möglich.");
  ereignisseHolen();
}
async function videoUmschalten() {
  await senden("/api/video", {aktion: status && status.video.laeuft ? "stopp" : "start"});
  ereignisseHolen();
}
$("foto").onclick = $("ffoto").onclick = fotoAufnehmen;
$("video").onclick = $("fvideo").onclick = videoUmschalten;
// Sofort festhalten, die Notiz folgt danach und ist freiwillig
let markNummer = null;
$("fmark").onclick = async () => {
  const s = await senden("/api/markierung", {});
  if (!s) { hinweis("Markierung nicht möglich."); return; }
  ereignisseHolen();
  markNummer = s.nummer;
  if (markNummer === null || markNummer === undefined) {
    hinweis("Markierung im Protokoll. Für Notizen zuerst einen Einsatz starten.");
    return;
  }
  const a = s.abstand_mm === null ? "Abstand nicht gemessen" : "Abstand vorne " + komma(s.abstand_mm / 1000, 2) + " m";
  $("markinfo").textContent = "Nr. " + markNummer + ", " + a + (s.foto ? ", mit Foto." : ".");
  $("marknotiz").value = "";
  $("hinweis").hidden = true;            // «Markierung gesetzt» steht schon im Titel des Blatts
  $("markdialog").hidden = false;
};
$("marknein").onclick = () => $("markdialog").hidden = true;
$("markja").onclick = async () => {
  if (await apiFehler("/api/markierung", {nummer: markNummer, notiz: $("marknotiz").value})) $("markdialog").hidden = true;
};
$("fnacht").onclick = () => senden("/api/kamera_einstellungen", {nacht: !(status && status.kamera_einstellungen.nacht)});

function umschalten(schalter, element, name) {
  schalter.checked = localStorage.getItem(name) === "1";
  element.hidden = !schalter.checked;
  schalter.onchange = () => {
    element.hidden = !schalter.checked;
    localStorage.setItem(name, schalter.checked ? "1" : "0");
  };
}
// Langes Drücken zeigt die Beschriftung, auf dem Laptop zeigt der Tooltip sie
let langZeit = null, langAktiv = false;
document.querySelectorAll(".akt, #hilfe, #fvoll, #menuknopf").forEach(b => {
  b.addEventListener("pointerdown", () => {
    langAktiv = false;
    langZeit = setTimeout(() => {
      langAktiv = true;
      const r = b.getBoundingClientRect(), f = $("etikettfeld");
      f.textContent = b.getAttribute("aria-label"); f.hidden = false;
      f.style.left = Math.max(8, r.left - f.offsetWidth - 8) + "px";
      f.style.top = (r.top + r.height / 2 - f.offsetHeight / 2) + "px";
    }, 500);
  });
  const ende = () => { clearTimeout(langZeit); setTimeout(() => $("etikettfeld").hidden = true, 800); };
  ["pointerup", "pointercancel", "pointerleave"].forEach(n => b.addEventListener(n, ende));
  b.addEventListener("contextmenu", e => e.preventDefault());
  // Nach langem Drücken löst das Loslassen keine Aktion aus
  b.addEventListener("click", e => { if (langAktiv) { e.stopImmediatePropagation(); e.preventDefault(); langAktiv = false; } }, true);
});

// Hilfe
$("hilfe").onclick = e => { e.stopPropagation(); $("statusblatt").hidden = true; $("hilfedialog").hidden = false; };
$("hilfezu").onclick = () => $("hilfedialog").hidden = true;
// Antippen neben dem Dialog schliesst ihn. Die Assistenten nicht: Dort liefe sonst eine Messung ins Leere.
const danebenSchliesst = d => d.addEventListener("click", e => { if (e.target === d && d.dataset.zu && d.id !== "assist") $(d.dataset.zu).click(); });
SCHLEIER.forEach(danebenSchliesst);
umschalten($("fgitter"), $("gitter"), "gitter");
umschalten($("fkreuz"), $("fadenkreuz"), "fadenkreuz");
// Der Fokusrahmen ist ohne Auswahl eingeschaltet
$("ffokus").checked = localStorage.getItem("fokus") !== "0";
$("fokus").hidden = !$("ffokus").checked;
$("ffokus").onchange = () => { $("fokus").hidden = !$("ffokus").checked; localStorage.setItem("fokus", $("ffokus").checked ? "1" : "0"); };
$("fbogenein").checked = localStorage.getItem("bogen") !== "0";
$("fradarein").checked = localStorage.getItem("radarimbild") !== "0";
$("fradarein").onchange = () => {
  localStorage.setItem("radarimbild", $("fradarein").checked ? "1" : "0");
  kl(document.body, "ohneradar", !$("fradarein").checked); radarZeichnen();
};
kl(document.body, "ohneradar", !$("fradarein").checked);
$("fbogenein").onchange = () => { localStorage.setItem("bogen", $("fbogenein").checked ? "1" : "0"); bogenMalen(); };
$("fvoll").onclick = () => {
  const d = document, el = d.documentElement;
  const aktiv = d.fullscreenElement || d.webkitFullscreenElement;
  const anfrage = el.requestFullscreen || el.webkitRequestFullscreen;
  if (aktiv) (d.exitFullscreen || d.webkitExitFullscreen).call(d);
  else if (anfrage) Promise.resolve(anfrage.call(el)).catch(() => hinweis("Vollbild wird hier nicht unterstützt."));
  else hinweis("Auf dem iPhone: Teilen, dann «Zum Home-Bildschirm». Als App läuft die Seite bildschirmfüllend.");
};

// ---------- Kamera ausrichten ----------
let kameraAktiv = false, kameraZeit = 0;
function kamera(ende) {
  kameraAktiv = !ende;
  txt("schwenkenwert", $("schwenken").value + "°");
  txt("neigenwert", $("neigen").value + "°");
  ptzZeigen();
  const jetzt = Date.now();
  if (!ende && jetzt - kameraZeit < 80) return;
  kameraZeit = jetzt;
  senden("/api/kamera", {schwenken: +$("schwenken").value, neigen: +$("neigen").value, ende: ende});
}
["schwenken", "neigen"].forEach(id => {
  $(id).addEventListener("input", () => kamera(false));
  $(id).addEventListener("change", () => kamera(true));
});
function kameraMitte() { $("schwenken").value = 0; $("neigen").value = 0; kamera(true); }
$("mitte").onclick = kameraMitte;
document.querySelectorAll("[data-kam]").forEach(b => b.onclick = kameraMitte);
// Kamera-Joystick im Dock: gedrückt halten und ziehen = gleichmässig schwenken und neigen,
// je weiter der Ausschlag, desto schneller. Loslassen = Kamera bleibt stehen.
// Das Fahrzeug fährt die Servos selbst gleichmässig (50 Hz), die App schickt nur den Ausschlag.
const kjoy = $("kjoy");
let kjoyFinger = null, kjoyX = 0, kjoyY = 0, kjoyTimer = null, kjoyS = 0, kjoyN = 0, kjoyMass = null;
function kjoyBewegen(e) {
  const [dx, dy] = stickLage(kjoyMass, e);
  kjoyX = dx; kjoyY = -dy;
  $("kknauf").style.transform = `translate(${dx * kjoyMass.weg}px, ${dy * kjoyMass.weg}px)`;
}
function kjoySenden() {
  if (status && status.kamera_tempo) { senden("/api/kamera", {schwenken_tempo: kjoyX, neigen_tempo: kjoyY}); return; }
  // Älteres fahrzeug.py ohne Geschwindigkeit: Winkel hier hochzählen und senden
  const kennlinie = w => { const b = Math.abs(w); return b <= 0.08 ? 0 : Math.sign(w) * ((b - 0.08) / 0.92) ** 2 * 9; };
  const s = $("schwenken"), n = $("neigen");
  kjoyS = Math.max(+s.min, Math.min(+s.max, kjoyS + kennlinie(kjoyX)));
  kjoyN = Math.max(+n.min, Math.min(+n.max, kjoyN + kennlinie(kjoyY)));
  s.value = kjoyS; n.value = kjoyN;
  kameraAktiv = true;
  senden("/api/kamera", {schwenken: Math.round(kjoyS), neigen: Math.round(kjoyN), ende: false});
}
kjoy.addEventListener("pointerdown", e => {
  e.preventDefault(); e.stopPropagation();
  if (kjoyFinger !== null) return;
  kjoyFinger = e.pointerId;
  kjoy.setPointerCapture(e.pointerId);
  kjoyMass = stickMass(kjoy, $("kknauf"));
  kjoy.classList.add("an");
  kjoyS = +$("schwenken").value; kjoyN = +$("neigen").value;
  kjoyBewegen(e);
  kjoySenden();
  kjoyTimer = setInterval(kjoySenden, 100);
});
kjoy.addEventListener("pointermove", e => { if (e.pointerId === kjoyFinger) kjoyBewegen(e); });
function kjoyLoslassen(e) {
  if (e && e.pointerId !== kjoyFinger) return;
  if (kjoyFinger === null) return;
  kjoyFinger = null;
  clearInterval(kjoyTimer);
  kjoyX = kjoyY = 0;
  kjoy.classList.remove("an");
  $("kknauf").style.transform = "";
  kameraAktiv = false;
  senden("/api/kamera", {schwenken_tempo: 0, neigen_tempo: 0, ende: true});
}
["pointerup", "pointercancel", "lostpointercapture"].forEach(n => kjoy.addEventListener(n, kjoyLoslassen));
window.addEventListener("blur", () => kjoyLoslassen());
// Dock: Joystick oder Steuerkreuz. Der Wechsel hält das Fahrzeug an.
function fahrartSetzen(tasten) {
  loslassen();
  document.body.classList.toggle("tasten", tasten);
  const text = tasten ? "Joystick statt Steuerkreuz" : "Steuerkreuz statt Joystick";
  knopfStand("fart", tasten ? "an" : "", tasten, text);
  localStorage.setItem("fahrart", tasten ? "tasten" : "joystick");
}
$("fart").onclick = () => fahrartSetzen(!document.body.classList.contains("tasten"));
fahrartSetzen(localStorage.getItem("fahrart") === "tasten");

// Im Bild: ein Finger richtet aus, zwei Finger zoomen digital, Doppeltippen zentriert
let zoom = 1;
function zoomSetzen(z) {
  zoom = Math.max(1, Math.min(4, z));
  const t = zoom > 1 ? `scale(${zoom})` : "";
  $("fbild").style.transform = $("kbild").style.transform = t;
  $("fzoom").hidden = zoom <= 1;
  $("fzoom").textContent = komma(zoom) + " ×";
}
function bildGesten(flaeche) {
  const finger = new Map();
  let zoomStart = 1, abstandStart = 0, startPan = 0, startTilt = 0, letztesTippen = 0, bewegt = 0, breite = 1;
  flaeche.addEventListener("pointerdown", e => {
    e.preventDefault();
    flaeche.setPointerCapture(e.pointerId);
    finger.set(e.pointerId, {x: e.clientX, y: e.clientY, x0: e.clientX, y0: e.clientY});
    if (finger.size === 1) {
      bewegt = 0;
      breite = flaeche.clientWidth || 1;
      startPan = +$("schwenken").value; startTilt = +$("neigen").value;
    } else if (finger.size === 2) {
      const [a, b] = [...finger.values()];
      abstandStart = Math.hypot(a.x - b.x, a.y - b.y) || 1;
      zoomStart = zoom;
    }
  });
  flaeche.addEventListener("pointermove", e => {
    const f = finger.get(e.pointerId);
    if (!f) return;
    f.x = e.clientX; f.y = e.clientY;
    if (finger.size === 2) {
      const [a, b] = [...finger.values()];
      zoomSetzen(zoomStart * Math.hypot(a.x - b.x, a.y - b.y) / abstandStart);
      return;
    }
    if (finger.size !== 1) return;
    const dx = f.x - f.x0, dy = f.y - f.y0;
    bewegt = Math.max(bewegt, Math.hypot(dx, dy));
    if (bewegt < 8) return;
    // Bildbreite entspricht 120 Grad, gezoomt entsprechend feiner
    const grad = 120 / breite / zoom;
    $("schwenken").value = Math.round(startPan + dx * grad);
    $("neigen").value = Math.round(startTilt - dy * grad);
    kamera(false);
  });
  const ende = e => {
    if (!finger.has(e.pointerId)) return;
    const einzeln = finger.size === 1;
    finger.delete(e.pointerId);
    if (!einzeln) { bewegt = 99; return; }
    if (bewegt >= 8) { kamera(true); return; }
    const jetzt = Date.now();
    if (jetzt - letztesTippen < 350) { kameraMitte(); zoomSetzen(1); letztesTippen = 0; }
    else letztesTippen = jetzt;
  };
  ["pointerup", "pointercancel"].forEach(n => flaeche.addEventListener(n, ende));
  flaeche.addEventListener("wheel", e => { e.preventDefault(); zoomSetzen(zoom * (e.deltaY < 0 ? 1.15 : 0.87)); }, {passive: false});
}
bildGesten($("fflaeche"));
bildGesten($("kflaeche"));

// ---------- Reiter Kamera ----------
const KAMERA_REGLER = {khell: ["helligkeit", 2, ""], kkontrast: ["kontrast", 1, ""], kbel: ["belichtung", 2, " EV"], kqual: ["qualitaet", 0, " %"]};
let reglerAktiv = false, reglerBereit = false;
function kameraAnzeigen(s) {
  const e = s.kamera_einstellungen;
  zeig("ksim", s.simulation);
  txt("ktag", e.aufloesung.replace("x", " × ") + " · " + (e.bildrate || 30) + " FPS · Qualität " + e.qualitaet + " %");
  if (!reglerBereit) {
    reglerBereit = true;
    s.kamera_aufloesungen.forEach(a => {
      const b = document.createElement("button");
      b.textContent = a.replace("x", " × "); b.dataset.a = a;
      b.onclick = () => senden("/api/kamera_einstellungen", {aufloesung: a});
      $("kaufl").append(b);
    });
    (s.kamera_bildraten || []).forEach(r => {
      const b = document.createElement("button");
      b.textContent = r + " FPS"; b.dataset.r = r;
      b.onclick = () => senden("/api/kamera_einstellungen", {bildrate: r});
      $("kfps").append(b);
    });
    // Markierung beim Standardwert
    for (const [id, [name]] of Object.entries(KAMERA_REGLER)) {
      const el = $(id), anteil = (s.kamera_standard[name] - el.min) / (el.max - el.min);
      el.parentElement.querySelector(".marke").style.left = `calc(13px + (100% - 26px) * ${anteil})`;
    }
  }
  $("kaufl").querySelectorAll("button").forEach(b => {
    kl(b, "aktiv", b.dataset.a === e.aufloesung);
    setz(b, "disabled", s.video.laeuft);
  });
  $("kfps").querySelectorAll("button").forEach(b => {
    kl(b, "aktiv", +b.dataset.r === e.bildrate);
    setz(b, "disabled", s.video.laeuft);
  });
  aus("kqual", s.video.laeuft);
  if (reglerAktiv) return;
  for (const [id, [name, stellen, einheit]] of Object.entries(KAMERA_REGLER)) {
    if (+$(id).value !== +e[name]) $(id).value = e[name];
    txt(id + "w", komma(+e[name], stellen) + einheit);
  }
  setz($("knacht"), "checked", e.nacht);
}
for (const [id, [name, stellen, einheit]] of Object.entries(KAMERA_REGLER)) {
  $(id).addEventListener("input", () => { reglerAktiv = true; $(id + "w").textContent = komma(+$(id).value, stellen) + einheit; });
  $(id).addEventListener("change", async () => { await senden("/api/kamera_einstellungen", {[name]: +$(id).value}); reglerAktiv = false; });
  // Doppeltippen stellt den Standardwert ein
  let zuletzt = 0;
  $(id).addEventListener("pointerup", () => {
    const jetzt = Date.now();
    if (jetzt - zuletzt < 350 && status) { zuletzt = 0; setTimeout(async () => { await senden("/api/kamera_einstellungen", {[name]: status.kamera_standard[name]}); reglerAktiv = false; }, 80); }
    else zuletzt = jetzt;
  });
}
$("knacht").addEventListener("change", () => senden("/api/kamera_einstellungen", {nacht: $("knacht").checked}));

// ---------- Startcheck ----------
let startcheckOk = false, startcheckGeprueft = false, checkTimer = null;
const CHECK_SYMBOL = {ok: "i-ok", warnung: "i-warn", fehler: "i-fehler"};
// Gleicher Inhalt wie zuletzt: Liste stehen lassen, dann springt beim Blättern nichts
const listenStand = new WeakMap();
function gleich(ziel, daten) {
  const j = JSON.stringify(daten);
  if (listenStand.get(ziel) === j) return true;
  listenStand.set(ziel, j);
  return false;
}
async function checkHolen() {
  const punkte = [{name: "Verbindung", stufe: "ok", wert: "verbunden", tun: ""}];
  try {
    punkte.push(...await (await fetch("/api/startcheck", {cache: "no-store"})).json());
  } catch (e) {
    punkte[0] = {name: "Verbindung", stufe: "fehler", wert: "keine", tun: "WLAN oder Hotspot prüfen."};
  }
  checkMalen($("checkliste"), punkte);
  if (tab === "einstellungen") checkMalen($("checkinline"), punkte);
}
const CHECK_RANG = {fehler: 0, warnung: 1, ok: 2};
function checkMalen(ziel, punkte) {
  if (gleich(ziel, punkte)) return;
  ziel.textContent = "";
  for (const p of punkte.slice().sort((a, b) => CHECK_RANG[a.stufe] - CHECK_RANG[b.stufe])) {
    const z = document.createElement("div"); z.className = "checkzeile " + p.stufe;
    z.innerHTML = '<svg class="s"><use href="#' + CHECK_SYMBOL[p.stufe] + '"/></svg>';
    const n = document.createElement("b"); n.textContent = p.name;
    const w = document.createElement("span"); w.textContent = p.wert;
    z.append(n, w);
    if (p.tun) { const t = document.createElement("div"); t.className = "tun"; t.textContent = p.tun; z.append(t); }
    ziel.append(z);
  }
}
function startcheckOeffnen() {
  startcheckGeprueft = true;
  $("checkregler").checked = false;
  $("checkfertig").disabled = true;
  $("startcheck").hidden = false;
  checkHolen();
  clearInterval(checkTimer);
  checkTimer = setInterval(checkHolen, 2000);
}
function startcheckZu() { $("startcheck").hidden = true; clearInterval(checkTimer); }
$("checkregler").onchange = () => $("checkfertig").disabled = !$("checkregler").checked;
$("checkzu").onclick = startcheckZu;
$("checkfertig").onclick = () => { startcheckOk = true; startcheckZu(); hinweis("Startcheck abgeschlossen. Jetzt zum Freigeben schieben."); };

// ---------- Einstellungen ----------
async function konfigSenden(daten) {
  try {
    const a = await fetch("/api/konfig", {method: "POST", headers: {"Content-Type": "application/json"},
                                          body: JSON.stringify(Object.assign({client: CLIENT}, daten))});
    const j = await a.json();
    if (!a.ok) { hinweis(j.fehler || "Nicht gespeichert."); return false; }
    anzeigen(j);
    return true;
  } catch (e) { hinweis("Keine Verbindung, nicht gespeichert."); return false; }
}
const ANZEIGE = {"%": w => Math.round(w * (Math.abs(w) <= 1 ? 100 : 1)) + " %", "mm": w => Math.round(w / 10) + " cm", "°": w => w + "°", "pro s": w => komma(+w) + " pro s"};
let konfigDaten = null;
const PAARE = {schwenken_min: ["schwenken_max", "Schwenken links bis rechts"], neigen_min: ["neigen_max", "Neigen unten bis oben"]};
const IN_PAAR = ["schwenken_max", "neigen_max"];
async function feldSenden(name, wert, zurueck) {
  if (await konfigSenden({werte: {[name]: wert}})) { konfigDaten.werte[name] = wert; return true; }
  zurueck();
  return false;
}
// Antippen eines Wertes erlaubt die Eingabe per Tastatur
function wertKnopf(f, zeigen, uebernehmen) {
  const k = document.createElement("button");
  k.className = "wertknopf"; k.dataset.wert = f.name;
  k.setAttribute("aria-label", f.titel + " eingeben");
  const neu = () => { k.textContent = zeigen(); };
  neu();
  k.onclick = () => {
    const prozent = f.einheit === "%" && f.max <= 1, cm = f.einheit === "mm";
    const faktor = prozent ? 100 : cm ? 0.1 : 1;
    const i = document.createElement("input");
    i.type = "number"; i.className = "werteingabe"; i.inputMode = "decimal"; i.dataset.eingabe = f.name;
    i.min = f.min * faktor; i.max = f.max * faktor; i.step = "any";
    i.value = Math.round(konfigDaten.werte[f.name] * faktor * 100) / 100;
    let fertig = false;
    const ende = async speichern => {
      if (fertig) return;
      fertig = true;
      const w = +i.value / faktor;
      if (speichern && i.value !== "" && Number.isFinite(w)) await uebernehmen(w);
      i.replaceWith(k); neu();
    };
    i.onkeydown = e => { e.stopPropagation(); if (e.key === "Enter") ende(true); if (e.key === "Escape") ende(false); };
    i.onblur = () => ende(true);
    k.replaceWith(i); i.focus(); i.select();
  };
  k.neu = neu;
  return k;
}
function feldEinfach(f, ziel) {
  const fmt = ANZEIGE[f.einheit] || (w => String(+w).replace(".", ",") + " " + f.einheit);
  const zeile = document.createElement("div"); zeile.className = "feldkopf";
  const t = document.createElement("label"); t.htmlFor = "kf-" + f.name; t.textContent = f.titel;
  const h = document.createElement("div"); h.className = "regler";
  const m = document.createElement("i"); m.className = "marke";
  m.style.left = `calc(13px + (100% - 26px) * ${(f.standard - f.min) / (f.max - f.min)})`;
  const i = document.createElement("input");
  Object.assign(i, {type: "range", id: "kf-" + f.name, min: f.min, max: f.max, step: f.schritt, value: konfigDaten.werte[f.name]});
  i.dataset.name = f.name;
  const zurueck = () => { i.value = konfigDaten.werte[f.name]; };
  // Der eingetippte Wert geht unverändert zum Server, der Regler würde ihn stillschweigend kürzen
  const wert = wertKnopf(f, () => fmt(+i.value), async w => { if (await feldSenden(f.name, w, zurueck)) i.value = w; });
  i.oninput = () => wert.neu();
  i.onchange = async () => { await feldSenden(f.name, +i.value, zurueck); wert.neu(); };
  let zuletzt = 0;
  i.addEventListener("pointerup", () => {
    const jetzt = Date.now();
    // kurz warten: Der Browser übernimmt den Reglerwert erst nach dem Loslassen
    if (jetzt - zuletzt < 350) { zuletzt = 0; setTimeout(async () => { i.value = f.standard; await feldSenden(f.name, f.standard, zurueck); wert.neu(); }, 80); }
    else zuletzt = jetzt;
  });
  zeile.append(t, wert); h.append(m, i); ziel.append(zeile, h);
}
// Bereichsregler mit zwei Griffen für die Kameragrenzen
function feldDoppelt(fU, fO, titel, ziel) {
  const unten = fU.min, oben = fO.max, anteil = w => (w - unten) / (oben - unten);
  const kopf = document.createElement("div"); kopf.className = "feldkopf";
  const t = document.createElement("span"); t.textContent = titel;
  const werte = document.createElement("div"); werte.style.display = "flex";
  const d = document.createElement("div"); d.className = "doppel";
  const spur = document.createElement("div"); spur.className = "spur";
  const band = document.createElement("div"); band.className = "bereich";
  d.append(spur, band);
  for (const f of [fU, fO]) {
    const m = document.createElement("i"); m.className = "marke2";
    m.style.left = `calc(14px + (100% - 28px) * ${anteil(f.standard)})`;
    d.append(m);
  }
  const griffe = [];
  const malen = () => {
    const [a, b] = [fU, fO].map(f => anteil(konfigDaten.werte[f.name]));
    griffe.forEach((g, n) => {
      g.style.left = `calc(14px + (100% - 28px) * ${n ? b : a})`;
      g.setAttribute("aria-valuenow", konfigDaten.werte[[fU, fO][n].name]);
    });
    band.style.left = `calc(14px + (100% - 28px) * ${a})`;
    band.style.width = `calc((100% - 28px) * ${b - a})`;
    knoepfe.forEach(k => k.neu());
  };
  const knoepfe = [fU, fO].map(f => wertKnopf(f, () => konfigDaten.werte[f.name] + "°", async w => {
    await feldSenden(f.name, Math.round(w), () => {}); malen();
  }));
  werte.append(knoepfe[0], knoepfe[1]);
  [fU, fO].forEach(f => {
    const g = document.createElement("div");
    g.className = "griff2"; g.tabIndex = 0; g.dataset.name = f.name;
    g.setAttribute("role", "slider"); g.setAttribute("aria-label", f.titel);
    g.setAttribute("aria-valuemin", f.min); g.setAttribute("aria-valuemax", f.max);
    const begrenzt = w => Math.max(f.min, Math.min(f.max, Math.round(w)));
    let aktiv = false;
    let r = null;
    g.addEventListener("pointerdown", e => { e.preventDefault(); g.setPointerCapture(e.pointerId); r = d.getBoundingClientRect(); aktiv = true; });
    g.addEventListener("pointermove", e => {
      if (!aktiv) return;
      konfigDaten.werte[f.name] = begrenzt(unten + (e.clientX - r.left - 14) / (r.width - 28) * (oben - unten));
      malen();
    });
    const senden2 = async () => { await feldSenden(f.name, konfigDaten.werte[f.name], () => {}); malen(); };
    g.addEventListener("pointerup", () => { if (aktiv) { aktiv = false; senden2(); } });
    g.addEventListener("keydown", e => {
      const d2 = {ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1}[e.key];
      if (!d2) return;
      e.preventDefault(); e.stopPropagation();
      konfigDaten.werte[f.name] = begrenzt(konfigDaten.werte[f.name] + d2); malen(); senden2();
    });
    griffe.push(g); d.append(g);
  });
  kopf.append(t, werte); ziel.append(kopf, d);
  malen();
}
async function konfigFelder() {
  try { konfigDaten = await (await fetch("/api/konfig", {cache: "no-store"})).json(); } catch (e) { return; }
  if (gleich($("konfigfelder"), konfigDaten)) return;
  $("konfigwarnung").hidden = !konfigDaten.warnung;
  $("konfigwarnung").textContent = konfigDaten.warnung || "";
  const ziel = $("konfigfelder"), offen = new Set([...ziel.querySelectorAll(".karte.offen h2")].map(h => h.textContent));
  ziel.textContent = "";
  const karten = {};
  const nach = Object.fromEntries(konfigDaten.schema.map(f => [f.name, f]));
  for (const f of konfigDaten.schema) {
    if (!karten[f.gruppe]) {
      const k = document.createElement("div"); k.className = "karte" + (offen.has(f.gruppe) ? " offen" : "");
      const h = document.createElement("div"); h.className = "kopf";
      const t = document.createElement("h2"); t.textContent = f.gruppe;
      h.append(t); k.append(h); ziel.append(k);
      karten[f.gruppe] = k;
    }
    const karte = karten[f.gruppe];
    if (IN_PAAR.includes(f.name)) continue;
    if (PAARE[f.name]) { feldDoppelt(f, nach[PAARE[f.name][0]], PAARE[f.name][1], karte); continue; }
    if (typeof f.standard === "boolean") {
      const l = document.createElement("label"); l.className = "umschalter";
      const t = document.createElement("span"); t.textContent = f.titel;
      const i = document.createElement("input"); i.type = "checkbox"; i.className = "schalter"; i.checked = konfigDaten.werte[f.name]; i.dataset.name = f.name;
      i.onchange = async () => { if (!await konfigSenden({werte: {[f.name]: i.checked}})) i.checked = !i.checked; };
      l.append(t, i); karte.append(l);
      continue;
    }
    feldEinfach(f, karte);
  }
  if (karten.Akku) akkuKarte(karten.Akku);
  Object.values(karten).forEach(klappbar);
}
// Karte im Bereich System auf dem Handy zuklappbar: Titel antippen. Tablet und Laptop zeigen alles offen (app.css).
// Für später eingesetzte Karten einfach klappbar(karte) aufrufen, der Titel muss in .kopf h2 stehen.
function klappbar(karte) {
  const kopf = karte.querySelector(":scope > .kopf");
  if (!kopf || karte.classList.contains("klappbar")) return;
  const klappe = document.createElement("div"), inhalt = document.createElement("div");
  klappe.className = "klappe"; inhalt.className = "klappinhalt";
  inhalt.append(...[...karte.childNodes].filter(n => n !== kopf));
  klappe.append(inhalt); karte.append(klappe);
  karte.classList.add("klappbar");
  kopf.insertAdjacentHTML("beforeend", '<svg class="s pfeil" aria-hidden="true"><use href="#i-runter"/></svg>');
  const titel = kopf.querySelector("h2");
  titel.setAttribute("role", "button"); titel.tabIndex = HANDY.matches ? 0 : -1;
  attr(titel, "aria-expanded", karte.classList.contains("offen"));
  const um = () => { if (HANDY.matches) attr(titel, "aria-expanded", karte.classList.toggle("offen")); };
  kopf.addEventListener("click", e => { if (!e.target.closest("button:not(h2), a, input")) um(); });
  titel.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); um(); } });
}
document.querySelectorAll("#v-einstellungen > .tile").forEach(klappbar);
$("konfigreset").onclick = async () => {
  if (await bestaetigen("Einstellungen zurücksetzen", "Alle Werte, auch Trimm, Kameragrenzen und LiDAR Ausrichtung, gehen auf den Standard zurück.", "Zurücksetzen")) {
    await konfigSenden({zuruecksetzen: true});
    konfigFelder();
  }
};
$("checkoeffnen").onclick = startcheckOeffnen;
$("einsatzmehr").onclick = () => attr($("einsatzmehr"), "aria-expanded", $("einsatzmehr").getAttribute("aria-expanded") !== "true");

// ---------- Kalibrierassistenten ----------
let assistArt = null;
function assistOeffnen(art, titel) {
  assistArt = art;
  $("assisttitel").textContent = titel;
  ["lidar", "kamera", "gerade"].forEach(n => $("as-" + n).hidden = n !== art);
  $("assist").hidden = false;
  stromStart();
  radarZeichnen();
}
function assistZu() {
  if (assistArt === "kamera") { senden("/api/kamera_kalibrieren", {achse: "neigen", winkel: 0}); senden("/api/kamera_kalibrieren", {achse: "schwenken", winkel: 0}); }
  if (testfahrtTimer) testfahrtEnde(true);
  assistArt = null;
  $("assist").hidden = true;
  stromStart();
  konfigFelder();
}
$("assistzu").onclick = assistZu;

// a) LiDAR Ausrichtung: Der angetippte Punkt soll künftig genau vorne liegen
const ASSIST_BEREICH = 3000;
let neuerOffset = null;
$("kal-lidar").onclick = () => {
  neuerOffset = null;
  $("aslok").disabled = true;
  $("aslergebnis").textContent = status && status.lidar ? "Noch nichts angetippt." : "Kein LiDAR verbunden.";
  assistOeffnen("lidar", "LiDAR Ausrichtung");
};
$("assistradar").addEventListener("click", e => {
  const c = $("assistradar"), r = c.getBoundingClientRect(), m = r.width / 2;
  const s = (m * (c.width / 2 - 8) / (c.width / 2)) / ASSIST_BEREICH;
  const x = (e.clientX - r.left - m) / s, y = (m - (e.clientY - r.top)) / s;
  let beste = null, abst = 300;
  for (const [w10, d] of lidarPunkte) {
    const w = w10 / 10 * Math.PI / 180, ab = Math.hypot(Math.sin(w) * d - x, Math.cos(w) * d - y);
    if (ab < abst) { abst = ab; beste = w10 / 10; }
  }
  if (beste === null) { $("aslergebnis").textContent = "Dort ist kein Messpunkt. Direkt auf den Gegenstand tippen."; return; }
  neuerOffset = Math.round(((status.lidar_offset - beste + 540) % 360) - 180);
  $("aslergebnis").textContent = "Gegenstand liegt bei " + komma(beste) + "°. Neue Ausrichtung " + neuerOffset + "°.";
  $("aslok").disabled = false;
  $("aslok").scrollIntoView({block: "nearest"});
});
$("aslok").onclick = async () => {
  if (await konfigSenden({werte: {lidar_offset: neuerOffset}})) {
    $("aslergebnis").textContent = "Gespeichert. Der Gegenstand sollte nun oben im Radar liegen.";
    $("aslok").disabled = true;
  }
};

// b) Kameragrenzen: vier Endpunkte der Reihe nach
const KAM_SCHRITTE = [
  {achse: "schwenken", name: "schwenken_min", titel: "Schwenken ganz nach links"},
  {achse: "schwenken", name: "schwenken_max", titel: "Schwenken ganz nach rechts"},
  {achse: "neigen", name: "neigen_min", titel: "Neigen ganz nach unten"},
  {achse: "neigen", name: "neigen_max", titel: "Neigen ganz nach oben"},
];
const KAM_HART = {schwenken_min: [-90, -10], schwenken_max: [10, 90], neigen_min: [-45, -10], neigen_max: [10, 45]};
let kamIndex = 0, kamWert = 0, kamNeu = {};
function kamZeigen() {
  const k = KAM_SCHRITTE[kamIndex];
  $("askziel").textContent = (kamIndex + 1) + " von 4: " + k.titel;
  $("askwert").textContent = kamWert + "°";
  $("askok").textContent = kamIndex === 3 ? "Grenzen speichern" : "Grenze bestätigen";
}
function kamFahren() {
  const k = KAM_SCHRITTE[kamIndex], [u, o] = KAM_HART[k.name];
  kamWert = Math.max(u, Math.min(o, kamWert));
  senden("/api/kamera_kalibrieren", {achse: k.achse, winkel: kamWert});
  kamZeigen();
}
$("kal-kamera").onclick = async () => {
  if (!konfigDaten) await konfigFelder();
  kamIndex = 0; kamNeu = {};
  kamWert = konfigDaten.werte[KAM_SCHRITTE[0].name];
  assistOeffnen("kamera", "Kameragrenzen");
  kamFahren();
};
document.querySelectorAll(".schritte button").forEach(b => b.onclick = () => { kamWert += +b.dataset.d; kamFahren(); });
$("askok").onclick = async () => {
  kamNeu[KAM_SCHRITTE[kamIndex].name] = kamWert;
  if (kamIndex < 3) {
    kamIndex++;
    kamWert = konfigDaten.werte[KAM_SCHRITTE[kamIndex].name];
    kamFahren();
    return;
  }
  if (await konfigSenden({werte: kamNeu})) { hinweis("Kameragrenzen gespeichert."); assistZu(); }
};

// c) Geradeauslauf: Testfahrt nur nach Bestätigung, mit Herzschlag alle 100 ms
let testfahrtTimer = null, trimmNeu = null;
function geradeAnzeigen() {
  if (assistArt !== "gerade" || !status) return;
  aus("asgstart", !status.freigegeben || status.anderes_geraet || !!testfahrtTimer);
}
function testfahrtEnde(abbrechen) {
  clearInterval(testfahrtTimer);
  testfahrtTimer = null;
  if (abbrechen) senden("/api/testfahrt", {aktion: "stopp"});
  $("asgstand").textContent = abbrechen ? "Testfahrt abgebrochen." : "Testfahrt beendet. Abweichung und Strecke messen.";
  $("asgform").hidden = false;
  geradeAnzeigen();
}
$("kal-gerade").onclick = () => {
  $("asgform").hidden = true; $("asgstand").textContent = ""; $("asgkarte").hidden = true;
  assistOeffnen("gerade", "Geradeauslauf");
  geradeAnzeigen();
};
$("asgstart").onclick = async () => {
  if (!await bestaetigen("Testfahrt", "Fahrzeug am Boden, 2 m freie Fläche vor dem Fahrzeug", "Bestätigt")) return;
  await senden("/api/testfahrt", {aktion: "start", bestaetigt: true});
  if (!status.testfahrt) { hinweis("Testfahrt nicht gestartet."); return; }
  $("asgstand").textContent = "Testfahrt läuft, höchstens 3 s.";
  testfahrtTimer = setInterval(async () => {
    const j = await senden("/api/testfahrt", {aktion: "halten"});
    if (j && !j.testfahrt) testfahrtEnde(false);
  }, 100);
  geradeAnzeigen();
};
function abwText() {
  const a = +$("asgabw").value;
  $("asgabww").textContent = a === 0 ? "keine" : Math.abs(a) + " cm nach " + (a > 0 ? "rechts" : "links");
  $("asgwegw").textContent = $("asgweg").value + " cm";
}
$("asgabw").oninput = abwText; $("asgweg").oninput = abwText; abwText();
$("asgvor").onclick = async () => {
  const a = await fetch("/api/trimm_vorschlag", {method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({client: CLIENT, abweichung_cm: +$("asgabw").value, strecke_cm: +$("asgweg").value})});
  trimmNeu = await a.json();
  if (!a.ok) { hinweis(trimmNeu.fehler || "Nicht berechnet."); return; }
  $("asgl").textContent = Math.round(trimmNeu.trimm_links * 100) + " %";
  $("asgr").textContent = Math.round(trimmNeu.trimm_rechts * 100) + " %";
  $("asgerkl").textContent = "Die schnellere Seite wird gesenkt. Die Rechnung nimmt 21 cm Spurbreite an, darum danach nochmals testen.";
  $("asgkarte").hidden = false;
  $("asgok").disabled = false;
  $("asgkarte").scrollIntoView({block: "nearest"});
};
$("asgok").onclick = async () => {
  if (await konfigSenden({werte: trimmNeu})) { hinweis("Trimm gespeichert."); $("asgok").disabled = true; }
};

// ---------- Ansichten ----------
let kopfAlt = 0;
function kopfhoehe() {
  const h = $("kopfzeile").offsetHeight;
  if (h !== kopfAlt) { kopfAlt = h; document.documentElement.style.setProperty("--kopf", h + "px"); }
}
const TABS = ["fahren", "kamera", "lidar", "automation", "daten", "einstellungen"];
const REITER = document.querySelectorAll("nav button");
function tabWechseln(name) {
  if (!TABS.includes(name)) name = "fahren";
  loslassen();
  menue(false);
  // Der neue Bereich kommt aus der Richtung, in der sein Reiter liegt
  const von = TABS.indexOf(tab), nach = TABS.indexOf(name);
  document.querySelector("main").dataset.von = nach === von ? "" : nach > von ? "rechts" : "links";
  tab = name;
  REITER.forEach(x => {
    const an = x.dataset.tab === tab;
    kl(x, "aktiv", an);
    if (an) x.setAttribute("aria-current", "page"); else x.removeAttribute("aria-current");
  });
  $("reiter").style.setProperty("--n", nach);
  kl(document.body, "fahren", tab === "fahren");
  TABS.forEach(n => setz($("v-" + n), "hidden", n !== tab));
  $("v-" + tab).scrollTop = 0;       // Fahren zeigt immer zuerst Bild und Bedienung
  kopfhoehe();
  $("hinweis").hidden = true;
  if (tab !== "fahren") $("laufleiste").hidden = true;
  livebildSteuern();
  if (l3d) l3d.zeigen(tab === "lidar" && darst3d);
  radarZeichnen();
  stromStart();
  if (tab === "lidar") {
    requestAnimationFrame(fpsTakt);
    naechstesZeigen();
    if (status && status.gesamtkarte) { gesamtAnzeigen(status); lidarAnzeigen(status); }
  }
  if (tab === "daten") dateienHolen();
  if (tab === "automation") auHolen();
  if (tab === "einstellungen") { konfigHolen(); konfigFelder(); checkHolen(); ereignisseZeigen(); cpuZeichnen(); }
}
REITER.forEach(b => b.onclick = () => tabWechseln(b.dataset.tab));

// ---------- Automation: antippen, was das Fahrzeug tun soll, und losfahren ----------
// Muss zu ARTEN in automation.py passen. Felder: [Name, Beschriftung, Einheit, Minimum, Maximum, Standard, Schritt]
const AU_ARTEN = {
  fahren: ["Fahren", [["cm", "Strecke", "cm", -500, 500, 50, 10]], "i-hoch"],
  drehen: ["Drehen", [["grad", "Winkel", "°", -360, 360, 90, 15]], "i-dreh"],
  bis_hindernis: ["Fahren bis Hindernis", [["abstand_cm", "Abstand", "cm", 15, 200, 40, 5]], "i-bis"],
  wand: ["Der Wand entlang", [["seite", "Seite", "wahl", () => [["links", "links"], ["rechts", "rechts"]]], ["abstand_cm", "Abstand", "cm", 20, 100, 30, 5], ["cm", "Strecke", "cm", 50, 2000, 300, 50]], "i-wand"],
  strecke: ["Strecke abfahren", [["strecke", "Strecke", "wahl", () => (auDaten && auDaten.strecken || []).map(s => [s.id, s.name])]], "i-auto"],
  foto: ["Foto", [], "i-foto"], video_start: ["Video starten", [], "i-video"], video_stopp: ["Video stoppen", [], "i-stopp"],
  karte: ["LiDAR-Karte messen", [], "i-lidar"], markierung: ["Markierung", [], "i-mark"],
  kamera: ["Kamera ausrichten", [["schwenken", "Schwenken", "°", -90, 90, 0, 5], ["neigen", "Neigen", "°", -45, 45, 0, 5]], "i-auge"],
  warten: ["Warten", [["s", "Dauer", "s", 1, 300, 3, 1]], "i-uhr"],
  wache: ["Wache halten", [["minuten", "Dauer", "min", 1, 30, 5, 1]], "i-auge"],
  rueckkehr: ["Zurück zum Startpunkt", [], "i-heim"], erkunden: ["Raum selbst erfassen", [], "i-raum"],
};
const AU_PALETTE = [["Fahren", ["fahren", "drehen", "bis_hindernis", "wand", "strecke"]], ["Aufnehmen", ["foto", "video_start", "video_stopp", "karte", "kamera", "markierung"]],
                    ["Warten", ["warten", "wache"]], ["Am Schluss", ["rueckkehr", "erkunden"]]];
const AU_SCHLUSS = ["rueckkehr", "erkunden"], AU_BEWEGT = ["fahren", "bis_hindernis", "wand", "strecke", "drehen", "rueckkehr", "erkunden"];
const AU_TEMPO = [[15, "langsam"], [25, "normal"], [40, "schnell"]];
const AU_HINDERNIS = [["warten", "10 s warten"], ["weiter", "Nächster Schritt"], ["stopp", "Stoppen"]];
const auS = (art, w) => Object.assign({art}, w);
const auFeld = (nr, feld) => ({lesen: a => a.schritte[nr][feld], setzen: (a, w) => { a.schritte[nr][feld] = w; }});
// Fertige Aufgaben. werte: was man vor dem Losfahren einstellen kann, mehr geht über «Anpassen»
const AU_VORLAGEN = {
  hohlraum: {name: "Hohlraum prüfen", info: "Fährt bis zum nächsten Hindernis, filmt und fotografiert, misst die Karte und kommt zurück.", tempo: 25, wiederholen: 1, hindernis: "warten",
    schritte: [auS("video_start"), auS("bis_hindernis", {abstand_cm: 40}), auS("video_stopp"), auS("foto"), auS("karte"), auS("rueckkehr")],
    werte: [Object.assign({text: "Abstand zum Hindernis", einheit: "cm", min: 20, max: 200, schritt: 10}, auFeld(1, "abstand_cm"))]},
  gang: {name: "Gang abfahren", info: "Folgt einer Wand, fotografiert am Ende, misst die Karte und kommt zurück.", tempo: 25, wiederholen: 1, hindernis: "warten",
    schritte: [auS("wand", {seite: "rechts", abstand_cm: 30, cm: 300}), auS("foto"), auS("karte"), auS("rueckkehr")],
    werte: [Object.assign({text: "Wand", wahl: [["links", "links"], ["rechts", "rechts"]]}, auFeld(0, "seite")),
            Object.assign({text: "Strecke", einheit: "cm", min: 50, max: 2000, schritt: 50}, auFeld(0, "cm"))]},
  rundum: {name: "Rundumfoto", info: "Dreht sich am Ort einmal im Kreis und macht dabei Fotos.", tempo: 25, wiederholen: 6, hindernis: "warten",
    schritte: [auS("foto"), auS("drehen", {grad: 60})],
    werte: [{text: "Fotos", wahl: [[4, "4"], [6, "6"], [8, "8"]], lesen: a => a.wiederholen, setzen: (a, w) => { a.wiederholen = w; a.schritte[1].grad = 360 / w; }}]},
  patrouille: {name: "Patrouille", info: "Fährt hin und her und schaut an beiden Enden um sich.", tempo: 25, wiederholen: 3, hindernis: "warten",
    schritte: [auS("fahren", {cm: 100}), auS("kamera", {schwenken: -45, neigen: 0}), auS("foto"), auS("kamera", {schwenken: 45, neigen: 0}), auS("foto"),
               auS("kamera", {schwenken: 0, neigen: 0}), auS("drehen", {grad: 180}), auS("fahren", {cm: 100}), auS("drehen", {grad: 180})],
    werte: [{text: "Strecke", einheit: "cm", min: 50, max: 500, schritt: 50, lesen: a => a.schritte[0].cm, setzen: (a, w) => { a.schritte[0].cm = a.schritte[7].cm = w; }},
            {text: "Runden", einheit: "", min: 1, max: 20, schritt: 1, lesen: a => a.wiederholen, setzen: (a, w) => { a.wiederholen = w; }}]},
  wache: {name: "Wache", info: "Steht still. Bewegt sich etwas in der Nähe, dreht die Kamera hin und macht ein Foto.", tempo: 25, wiederholen: 1, hindernis: "warten",
    schritte: [auS("kamera", {schwenken: 0, neigen: 0}), auS("wache", {minuten: 5})],
    werte: [Object.assign({text: "Dauer", einheit: "min", min: 1, max: 30, schritt: 1}, auFeld(1, "minuten"))]},
};
// Auswahl auf der Seite: [Gruppe, [[Symbol, Titel, Kurztext, Antippen]]]
const AU_AUSWAHL = [
  ["Erkunden", [["i-raum", "Raum erfassen", "Fährt selbst durch den Raum und zeichnet den Plan", () => auRaum()],
                ["i-bis", "Hohlraum prüfen", "Bis zum Hindernis, Film, Foto, Karte, zurück", () => auVorlage("hohlraum")],
                ["i-wand", "Gang abfahren", "Der Wand entlang und wieder zurück", () => auVorlage("gang")]]],
  ["Beobachten", [["i-dreh", "Rundumfoto", "Fotos in alle Richtungen", () => auVorlage("rundum")],
                  ["i-pendel", "Patrouille", "Hin und her, mit Fotos an beiden Enden", () => auVorlage("patrouille")],
                  ["i-auge", "Wache", "Steht still und fotografiert, was sich bewegt", () => auVorlage("wache")]]],
  ["Hinfahren", [["i-mark", "Zu einem Punkt", "Ort in der Karte antippen", () => { tabWechseln("lidar"); hinSetzen(true); $("grossradar").scrollIntoView({block: "nearest"}); }],
                 ["i-auto", "Strecke nachfahren", "Einmal vorfahren, dann fährt es allein", () => { $("austreckenblatt").hidden = false; }],
                 ["i-heim", "Zurück zum Startpunkt", "Den gefahrenen Weg zurück", () => auHeim()]]],
];
let auDaten = null, auEntwurf = null;
function auEl(tag, klasse, text) {
  const e = document.createElement(tag);
  if (klasse) e.className = klasse;
  if (text !== undefined) e.textContent = text;
  return e;
}
function auSymbol(name) {
  const h = auEl("span", "ausymbol"); h.innerHTML = '<svg class="s" aria-hidden="true"><use href="#' + name + '"/></svg>';
  return h;
}
const auStreckenname = id => { const s = (auDaten && auDaten.strecken || []).find(x => x.id === id); return s ? s.name : "fehlt"; };
function auSchrittText(s) {
  const [titel, felder] = AU_ARTEN[s.art] || [s.art, []];
  if (s.art === "fahren") return Math.abs(s.cm) + " cm " + (s.cm < 0 ? "zurück" : "vor");
  if (s.art === "drehen") return Math.abs(s.grad) + "° " + (s.grad < 0 ? "links" : "rechts");
  if (s.art === "wand") return "Wand " + s.seite + " " + komma(s.cm / 100) + " m";
  if (s.art === "strecke") return "Strecke " + auStreckenname(s.strecke);
  return titel + (felder.length === 1 ? " " + s[felder[0][0]] + " " + felder[0][2] : "");
}
// Ein Schritt als Satz, für den Ablauf vor und während der Fahrt
function auSatz(s) {
  switch (s.art) {
    case "fahren": return Math.abs(s.cm) + " cm " + (s.cm < 0 ? "rückwärts" : "vorwärts") + " fahren";
    case "drehen": return Math.abs(s.grad) + "° nach " + (s.grad < 0 ? "links" : "rechts") + " drehen";
    case "bis_hindernis": return "Geradeaus fahren bis " + s.abstand_cm + " cm vor ein Hindernis";
    case "wand": return komma(s.cm / 100) + " m der Wand " + s.seite + " entlangfahren, Abstand " + s.abstand_cm + " cm";
    case "strecke": return "Strecke «" + auStreckenname(s.strecke) + "» abfahren";
    case "ziel": return "Zum angetippten Punkt fahren";
    case "foto": return "Foto machen";
    case "karte": return "LiDAR-Karte messen, dabei stillstehen";
    case "markierung": return "Markierung setzen";
    case "kamera": return s.schwenken || s.neigen ? "Kamera nach " + [s.schwenken ? Math.abs(s.schwenken) + "° " + (s.schwenken < 0 ? "links" : "rechts") : "", s.neigen ? Math.abs(s.neigen) + "° " + (s.neigen < 0 ? "unten" : "oben") : ""].filter(Boolean).join(" und ") : "Kamera geradeaus richten";
    case "warten": return s.s + " s warten";
    case "wache": return s.minuten + " min Wache halten";
    case "rueckkehr": return "Zurück zum Startpunkt fahren";
  }
  return (AU_ARTEN[s.art] || [s.art])[0];
}
function auKurz(a) {
  return a.schritte.map(auSchrittText).join(" · ") + (a.wiederholen > 1 ? " · " + a.wiederholen + " Durchgänge" : "");
}
function auFolge(ziel, schritte) {
  ziel.textContent = "";
  for (const s of schritte) {
    const li = auEl("li");
    li.append(auSymbol(s.symbol || (AU_ARTEN[s.art] || [])[2] || (s.art === "fahren" && s.cm < 0 ? "i-runter" : "i-mark")), auEl("span", "", s.satz || auSatz(s)));
    ziel.append(li);
  }
}
// Bausteine zum Einstellen: Auswahl nebeneinander und Zahl mit Minus und Plus
function auAuswahl(text, moeglich, wert, tun) {
  const z = auEl("div", "austell"), w = auEl("div", "wahl");
  w.setAttribute("role", "group"); w.setAttribute("aria-label", text);
  for (const [v, name] of moeglich) {
    const b = auEl("button", v === wert ? "aktiv" : "", name);
    b.type = "button"; b.setAttribute("aria-pressed", v === wert);
    b.onclick = () => {
      [...w.children].forEach(x => { kl(x, "aktiv", x === b); x.setAttribute("aria-pressed", x === b); });
      tun(v);
    };
    w.append(b);
  }
  if (text) z.append(auEl("span", "autext", text));
  z.append(w); return z;
}
function auZahl(text, einheit, min, max, schritt, wert, tun) {
  const z = auEl("div", "austell"), k = auEl("div", "auzahl"), e = auEl("input"), w = auEl("i", "", einheit);
  e.type = "number"; e.inputMode = min < 0 ? "text" : "numeric"; e.min = min; e.max = max; e.step = schritt; e.value = wert; e.setAttribute("aria-label", text);
  const knopf = (symbol, name, d) => auSymbolKnopf(symbol, text + " " + name, () => {
    // auf ganze Schritte springen, auch wenn jemand 47 eingetippt hat
    const jetzt = Number(e.value) || 0, neu = d > 0 ? Math.floor(jetzt / schritt + 1e-9) * schritt + schritt : Math.ceil(jetzt / schritt - 1e-9) * schritt - schritt;
    e.value = Math.max(min, Math.min(max, neu)); tun(Number(e.value));
  });
  e.oninput = () => tun(e.value === "" ? null : Number(e.value));
  e.onchange = () => { const n = Math.max(min, Math.min(max, Math.round(Number(e.value) || 0))); e.value = n; tun(n); };
  k.append(knopf("i-minus", "kleiner", -1), e, w, knopf("i-plus", "grösser", 1));
  z.append(auEl("span", "autext", text), k); return z;
}
const auTempoWahl = (a, tun) => auAuswahl("Tempo", AU_TEMPO.some(t => t[0] === a.tempo) ? AU_TEMPO : AU_TEMPO.concat([[a.tempo, a.tempo + " %"]]).sort((x, y) => x[0] - y[0]), a.tempo, w => { a.tempo = w; if (tun) tun(); });

async function auHolen() {
  try {
    const a = await fetch("/api/automation?client=" + CLIENT, {cache: "no-store"});
    auDaten = a.ok ? await a.json() : null;
  } catch (e) { auDaten = null; }
  auMalen();
}
for (const [gruppe, eintraege] of AU_AUSWAHL) {
  const g = auEl("div", "augruppe"), k = auEl("div", "aukacheln");
  for (const [symbol, titel, info, tun] of eintraege) {
    const b = auEl("button", "aukachel"), t = auEl("span", "autitel");
    b.type = "button"; b.onclick = tun;
    t.append(auEl("b", "", titel), auEl("span", "klein", info)); b.append(auSymbol(symbol), t); k.append(b);
  }
  g.append(auEl("div", "label", gruppe), k); $("auwahl").append(g);
}
let auAlleBerichte = false;
$("auberichtmehr").onclick = () => { auAlleBerichte = true; auMalen(); };
function auMalen() {
  // Nur neu aufbauen, wenn sich etwas geändert hat, sonst springt die Seite beim Blättern
  if (gleich($("auliste"), [auDaten, !status || status.automation === undefined, auAlleBerichte])) { if (status) automationAnzeigen(status); return; }
  const alt = status && status.automation === undefined;      // Fahrzeug noch ohne Automation
  const messen = !alt && auDaten && !auDaten.fehler && !auDaten.front_gemessen;
  $("auhinweistext").textContent = alt ? "Auf dem Fahrzeug fehlt die Automation noch. Zuerst die neue Software einspielen." :
    !auDaten ? "Automationen nicht geladen: keine Verbindung." : auDaten.fehler ? auDaten.fehler :
    messen ? "Abstand von der LiDAR-Mitte bis zur Front und zum Heck fehlt noch. Gerechnet wird mit 25 cm." : "";
  $("auhinweis").hidden = !$("auhinweistext").textContent; $("auhinweisknopf").hidden = !messen; kl($("auhinweis"), "spaeter", !!messen);
  $("auneu").disabled = !auDaten;
  const ziel = $("aueigene"); ziel.textContent = "";
  const liste = auDaten ? auDaten.automationen : [];
  if (!liste.length) ziel.append(auEl("p", "klein", "Noch keine. «Neuer Ablauf» stellt eigene Schritte zusammen, oder oben eine Aufgabe öffnen und «Anpassen» wählen."));
  for (const a of liste) {
    const b = auEl("button", "aukachel"), t = auEl("span", "autitel"), k = auEl("span", "klein", auKurz(a));
    b.type = "button"; b.onclick = () => auEigene(a);
    t.append(auEl("b", "", a.name), k); b.append(auSymbol("i-start"), t); ziel.append(b);
  }
  const berichte = auDaten && auDaten.berichte || [], bz = $("auberichte"); bz.textContent = "";
  $("auberichtleer").hidden = berichte.length > 0;
  for (const r of auAlleBerichte ? berichte : berichte.slice(0, 4)) {
    const z = auEl("div", "aubericht mitkarte"), t = auEl("div", "autitel"), pdf = auEl("a", "pille", "PDF"), csv = auEl("a", "pille", "CSV");
    pdf.href = r.pdf + "?ansicht=1"; pdf.target = "_blank"; pdf.rel = "noopener"; pdf.setAttribute("aria-label", "Bericht " + r.name + " öffnen");
    csv.href = r.csv; csv.download = ""; csv.setAttribute("aria-label", "Messwerte " + r.name + " laden");
    t.append(auEl("b", "", r.name), auEl("span", "klein", auZeit(r.zeit) + " · " + uhr(r.dauer_s) + " min · " + komma(r.weg_m) + " m" + (r.ok ? "" : " · nicht vollständig")));
    z.append(t, planKnopf(r.pdf, r.name + ", " + auZeit(r.zeit)), pdf, csv); bz.append(z);
  }
  $("auberichtmehr").hidden = auAlleBerichte || berichte.length <= 4;
  const st = $("austrecken"); st.textContent = "";
  for (const s of auDaten && auDaten.strecken || []) {
    const z = auEl("div", "aubericht"), t = auEl("div", "autitel"), los = auEl("button", "pille weiss", "Fahren"), weg = auSymbolKnopf("i-zu", "Strecke " + s.name + " löschen", async () => {
      if (await bestaetigen("Strecke löschen", "«" + s.name + "» wird gelöscht.", "Löschen") && await apiFehler("/api/automation", {aktion: "strecke_loeschen", id: s.id})) auHolen();
    });
    los.onclick = () => auStrecke(s);
    t.append(auEl("b", "", s.name), auEl("span", "klein", komma(s.laenge_m) + " m")); z.append(t, los, weg); st.append(z);
  }
  const heim = auDaten && auDaten.heim;
  for (const i of ["auheimakku", "auheimwlan", "auheimprozent", "auheimdbm"]) $(i).disabled = !heim;
  if (heim) {
    $("auheimakku").checked = heim.heim_akku; $("auheimwlan").checked = heim.heim_wlan;
    for (const [i, n] of [["auheimprozent", "heim_akku_prozent"], ["auheimdbm", "heim_wlan_dbm"]])
      if (document.activeElement !== $(i)) $(i).value = heim[n];      // nicht überschreiben, während jemand tippt
  }
  if (status) automationAnzeigen(status);
}
function auZeit(iso) { const [d, t] = iso.split("T"), [j, m, tag] = d.split("-"); return tag + "." + m + "." + j + " " + t.slice(0, 5); }
$("auhinweisknopf").onclick = () => tabWechseln("einstellungen");

// Blatt vor dem Losfahren. b: {titel, info, schritte, werte: Elemente oder Funktion, achtung, knoepfe: [[Text, Funktion]], grund(s), los()}
let auBlatt = null;
function auBlattOeffnen(b) {
  auBlatt = b;
  $("austarttitel").textContent = b.titel; $("austartinfo").textContent = b.info || ""; $("austartinfo").hidden = !b.info;
  const w = $("austartwerte"); w.textContent = ""; w.append(...(b.werte || []));
  const m = $("austartmehr"); m.textContent = "";
  for (const [text, tun] of b.knoepfe || []) { const k = auEl("button", "pille", text); k.onclick = tun; m.append(k); }
  m.hidden = !m.childNodes.length;
  $("austartachtung").textContent = [b.achtung, status && status.weiter_ohne_app ? "Stoppen: Stopp, Joystick oder Not-Stopp. " + OHNE_APP : "App offen lassen. Stoppen: Stopp, Joystick oder Not-Stopp.",
    "Danach liegt hier der Bericht."].filter(Boolean).join(" ");
  $("austartlos").textContent = b.knopf || "Losfahren";
  auBlattFolge();
  $("austreckenblatt").hidden = true; $("austartblatt").hidden = false; $("austartblatt").querySelector(".dialog").scrollTop = 0;
  if (status) automationAnzeigen(status);
}
function auBlattFolge() {
  const s = auBlatt.schritte(), mal = auBlatt.mal ? auBlatt.mal() : 1;
  $("austartmal").textContent = mal > 1 ? "So läuft es ab, " + mal + "-mal" : "So läuft es ab";
  auFolge($("austartfolge"), s);
}
const auBlattZu = () => { $("austartblatt").hidden = true; };
$("austartzu").onclick = auBlattZu;
$("austreckenzu").onclick = () => { $("austreckenblatt").hidden = true; };
$("austartlos").onclick = async () => {
  const b = auBlatt;
  $("austartlos").disabled = true;
  if (await b.los()) { auBlattZu(); $("v-automation").scrollTop = 0; } else if (status) automationAnzeigen(status);
};
// Warum es jetzt nicht losfahren kann, "" wenn alles bereit ist
function auGrund(s) {
  if (s.automation === undefined) return "Auf dem Fahrzeug fehlt die Automation noch.";
  if (s.anderes_geraet) return "Ein anderes Gerät steuert das Fahrzeug.";
  if (s.automation || s.erkundung || s.zustand === "Rückkehr") return "Das Fahrzeug fährt schon selbst. Zuerst dort stoppen.";
  if (s.kollision.zustand === "inaktiv") return "Der LiDAR liefert keine Daten. Ohne ihn fährt es nicht selbst.";
  return auBlatt && auBlatt.grund ? auBlatt.grund(s) : "";
}
function auAblaufBlatt(a, mehr) {
  const wert = (w) => w.wahl ? auAuswahl(w.text, w.wahl, w.lesen(a), v => { w.setzen(a, v); auBlattFolge(); })
    : auZahl(w.text, w.einheit, w.min, w.max, w.schritt, w.lesen(a), v => { if (v !== null) { w.setzen(a, v); auBlattFolge(); } });
  const bewegt = a.schritte.some(s => AU_BEWEGT.includes(s.art)), letzter = a.schritte[a.schritte.length - 1].art;
  auBlattOeffnen(Object.assign({titel: a.name, schritte: () => a.schritte, mal: () => a.wiederholen, knopf: bewegt ? "Losfahren" : "Starten",
    achtung: letzter === "rueckkehr" ? "Der Startpunkt für die Rückkehr wird hier neu gesetzt." : letzter === "erkunden" ? "Die bisherige Gesamtkarte wird ersetzt, gespeicherte Dateien bleiben." : "",
    los: () => auLos(a)}, mehr, {werte: (mehr.werte || []).map(wert).concat(bewegt ? [auTempoWahl(a)] : [])}));
}
const auKopie = a => JSON.parse(JSON.stringify({id: a.id || null, name: a.name, tempo: a.tempo, wiederholen: a.wiederholen, hindernis: a.hindernis, schritte: a.schritte}));
async function auLos(a) {
  if (auDaten && auDaten.direkt) return apiFehler("/api/automation", {aktion: "start", automation: a});
  if (!a.id) {                             // ältere Software auf dem Fahrzeug startet nur gespeicherte Abläufe
    if (!await apiFehler("/api/automation", {aktion: "speichern", automation: a})) return null;
    await auHolen();
    a = auDaten && auDaten.automationen.filter(x => x.name === a.name).pop();
    if (!a) return null;
  }
  return apiFehler("/api/automation", {aktion: "start", id: a.id});
}
function auVorlage(name) {
  const v = AU_VORLAGEN[name], a = auKopie(v);
  auAblaufBlatt(a, {info: v.info, werte: v.werte, knoepfe: [["Anpassen", () => { auBlattZu(); auOeffnen(a); }]]});
}
function auEigene(original) {
  const a = auKopie(original), schluss = AU_SCHLUSS.includes(a.schritte[a.schritte.length - 1].art);
  auAblaufBlatt(a, {werte: schluss ? [] : [{text: "Durchgänge", einheit: "", min: 1, max: 20, schritt: 1, lesen: x => x.wiederholen, setzen: (x, w) => { x.wiederholen = w; }}],
    knoepfe: [["Ändern", () => { auBlattZu(); auOeffnen(original); }], ["Löschen", async () => {
      if (await bestaetigen("Ablauf löschen", "«" + a.name + "» wird gelöscht. Die Berichte bleiben.", "Löschen") && await apiFehler("/api/automation", {aktion: "loeschen", id: a.id})) { auBlattZu(); auHolen(); }
    }]]});
}
function auStrecke(s) {
  const a = {tempo: 25};
  auBlattOeffnen({titel: s.name, info: "Das Fahrzeug muss am Anfang der Strecke stehen, in der gleichen Richtung wie bei der Aufnahme.", werte: [auTempoWahl(a)],
    schritte: () => [{symbol: "i-auto", satz: komma(s.laenge_m) + " m der aufgenommenen Strecke nachfahren"}, {symbol: "i-huerde", satz: "Neue Hindernisse umfahren"}],
    los: () => apiFehler("/api/automation", {aktion: "strecke_start", id: s.id, tempo: a.tempo})});
}
function auRaum() {
  const g = status && status.gesamtkarte;
  auBlattOeffnen({titel: "Raum erfassen", info: "Das Fahrzeug fährt selbst durch den Raum, bis alles gemessen ist.",
    schritte: () => [{symbol: "i-lidar", satz: "LiDAR einmessen, dabei kurz vor und zurück fahren"}, {symbol: "i-raum", satz: status && status.weiter_ohne_app ? "Durch den Raum fahren und dabei laufend messen" : "An mehreren Standorten messen und zur Gesamtkarte zusammensetzen"},
                     {symbol: "i-heim", satz: "Zurück zum Startpunkt fahren"}],
    achtung: g && g.standorte ? "Die bisherige Gesamtkarte wird ersetzt, gespeicherte Dateien bleiben." : "",
    knoepfe: status && status.glas ? [["Glasscheibe markieren", () => { auBlattZu(); glasOeffnen(); }]] : [],
    los: () => apiFehler("/api/erkunden", {aktion: "start"})});
}
function auHeim() {
  const weg = status && status.rueckweg_m || 0;
  auBlattOeffnen({titel: "Zurück zum Startpunkt", info: "Fährt den gespeicherten Weg (" + komma(weg) + " m) selbst zurück.",
    schritte: () => [{symbol: "i-heim", satz: "Zum Startpunkt fahren"}, {symbol: "i-huerde", satz: "Hindernissen ausweichen"}],
    grund: s => s.rueckweg_m > 0 ? "" : "Noch kein Weg gespeichert, das Fahrzeug steht am Startpunkt.",
    los: () => senden("/api/rueckkehr", {aktion: "start"})});
}

// Läuft bei jedem Status
let auLief = "", auBerichtAlt = null, auBerichtZu = null;
function automationAnzeigen(s) {
  const l = s.automation, frei = s.freigegeben && !s.anderes_geraet, belegt = !!l || s.zustand === "Rückkehr" || !!s.erkundung;
  if (!$("austartblatt").hidden) {
    const grund = auGrund(s);
    txt("austartgrund", grund); zeig("austartgrund", !!grund);
    aus("austartlos", !frei || !!grund);
  }
  const neben = s.automation_neben || {}, auf = neben.aufnahme, h = neben.heim;
  aus("auaufnahme", !frei || belegt || !!auf || !s.automation_neben);
  if (auf) txt("aufnahmetext", "Aufnahme " + komma(auf.laenge_m) + " m" + (auf.unsicher ? ", Ort unsicher" : ""));
  if (h) txt("heimtext", h.text + ". Fährt in " + h.rest_s + " s zurück");
  if (zeig("aufnahmeleiste", !!auf && !h) | zeig("heimleiste", !!h)) hinweisLage();
  aus("aufnahmestopp", s.anderes_geraet); aus("aufnahmeweg", s.anderes_geraet);
  aus("heimnein", s.anderes_geraet);
  aus("hinfahren", !s.automation_neben);
  auErgebnis(belegt ? null : neben.bericht || null, neben.bericht || null);
  zeig("aulauf", belegt); kl($("v-automation"), "faehrt", belegt);
  const lief = l ? l.name + l.von : "";
  if (lief !== auLief) { auLief = lief; if (l) auHolen(); }     // die Schritte dazu holen
  if (!belegt) return;
  const e = s.erkundung;
  txt("aulaufname", l ? l.name : e ? "Raum erfassen" : "Zurück zum Startpunkt");
  txt("aulaufschritt", l ? "Schritt " + l.schritt + " von " + l.von + (l.runden > 1 ? ", Durchgang " + l.runde + " von " + l.runden : "") : e ? uhr(e.dauer_s) : "fährt");
  txt("aulauftext", l ? l.text : e ? e.text : "Fährt den gespeicherten Weg zurück");
  zeig("aulaufspur", !!l);
  if (l) stil($("aulaufbalken"), "transform", "scaleX(" + ((l.runde - 1) * l.von + l.schritt - 1) / (l.runden * l.von) + ")");
  const schritte = l && auDaten && auDaten.laufend && auDaten.laufend.name === l.name && auDaten.laufend.schritte.length === l.von ? auDaten.laufend.schritte : [];
  if (!gleich($("aulaufliste"), schritte)) auFolge($("aulaufliste"), schritte);
  zeig("aulaufliste", schritte.length > 1);
  if (l) [...$("aulaufliste").children].forEach((li, i) => { kl(li, "fertig", i < l.schritt - 1); kl(li, "jetzt", i === l.schritt - 1); });
  aus("aulaufstopp", s.anderes_geraet);
}
// Bericht der letzten Fahrt: erscheint von selbst, sobald das Fahrzeug steht
function auErgebnis(b, neu) {
  if (neu && neu.stand === "fertig" && auBerichtAlt === neu.id + "schreibt") {
    auHolen();
    if (tab !== "automation") hinweis("Bericht bereit: Bereich Automation");
  }
  auBerichtAlt = neu ? neu.id + neu.stand : null;
  const da = !!b && b.id !== auBerichtZu;
  zeig("auergebnis", da);
  if (!da) return;
  const fertig = b.stand === "fertig";
  txt("auergname", b.name || "Bericht");
  txt("auergstand", b.stand === "fehler" ? "Bericht fehlt" : b.ok ? "Abgeschlossen" : "Nicht vollständig");
  setz($("auergstand"), "className", "etikett " + (b.stand === "fehler" ? "fehler" : b.ok ? "ok" : "warnung"));
  txt("auergtext", b.text);
  txt("auergwerte", b.id ? [uhr(b.dauer_s) + " min", komma(b.weg_m) + " m gefahren", b.fotos === 1 ? "1 Foto" : b.fotos + " Fotos"].join("  ·  ") : "");
  zeig("auergpdf", b.stand !== "fehler"); zeig("auergcsv", fertig);
  txt("auergpdf", fertig ? "Bericht öffnen (PDF)" : "Bericht wird geschrieben");
  kl($("auergpdf"), "wartet", !fertig);
  if (fertig) { attr($("auergpdf"), "href", b.pdf + "?ansicht=1"); attr($("auergcsv"), "href", b.csv); } else $("auergpdf").removeAttribute("href");
  zeig("auergkarte", fertig); $("auergkarte").onclick = () => planOeffnen(b.pdf, b.name + ", " + auZeit(b.zeit));
}
$("auergzu").onclick = () => { const b = status && status.automation_neben && status.automation_neben.bericht; auBerichtZu = b ? b.id : null; $("auergebnis").hidden = true; };
$("aulaufstopp").onclick = () => $("laufstopp").onclick();
$("auaufnahme").onclick = async () => {
  const name = $("austreckenname").value;
  if (await apiFehler("/api/automation", {aktion: "aufnahme_start", name})) { $("austreckenname").value = ""; $("austreckenblatt").hidden = true; tabWechseln("fahren"); hinweis("Aufnahme läuft. Jetzt die Strecke fahren."); }
};
$("aufnahmestopp").onclick = async () => { if (await apiFehler("/api/automation", {aktion: "aufnahme_stopp"})) auHolen(); };
$("aufnahmeweg").onclick = async () => {
  if (await bestaetigen("Aufnahme verwerfen", "Die Strecke wird nicht gespeichert.", "Verwerfen")) apiFehler("/api/automation", {aktion: "aufnahme_verwerfen"});
};
$("heimnein").onclick = () => apiFehler("/api/automation", {aktion: "heim_nein"});
for (const [id, name] of [["auheimakku", "heim_akku"], ["auheimwlan", "heim_wlan"], ["auheimprozent", "heim_akku_prozent"], ["auheimdbm", "heim_wlan_dbm"]]) {
  $(id).onchange = async () => {
    const e = $(id), wert = e.type === "checkbox" ? e.checked : Number(e.value);
    if (await konfigSenden({werte: {[name]: wert}}) && konfigDaten) konfigDaten.werte[name] = wert;
    auHolen();
  };
}

// Hinfahren: Punkt in der LiDAR-Karte antippen
let hinAn = false, hinZiel = null;          // hinZiel: [x, y] mm in der sichtbaren Karte
function hinSetzen(an) {
  hinAn = an; hinZiel = null;
  if (an && mess.an) $("messen").click();
  if (an && glasAn) glasSetzen(false);
  if (an && darst3d) darstellungSetzen(false);
  $("hinfahren").classList.toggle("weiss", an); $("hinfahren").setAttribute("aria-pressed", an);
  $("hinhilfe").hidden = !an; $("grossradar").classList.toggle("messen", an);
  radarZeichnen();
}
$("hinfahren").onclick = () => hinSetzen(!hinAn);
async function hinPunkt([cx, cy]) {
  if (!wandler) return;
  const x = Math.round((cx - wandler.ox) / wandler.s), y = Math.round((wandler.oy - cy) / wandler.s), karte = kartenmodus;
  hinZiel = [x, y]; radarZeichnen();
  const weit = karte === "live" ? " Der Punkt ist " + komma(Math.hypot(x, y) / 1000) + " m entfernt." : "";
  const ja = await bestaetigen("Hierhin fahren", "Das Fahrzeug fährt selbst zum markierten Punkt und weicht Hindernissen aus." + weit +
    " App offen lassen. Stoppen: Joystick oder Not-Stopp.", "Losfahren");
  const ok = ja && await apiFehler("/api/automation", {aktion: "ziel", x, y, karte});
  if (ok) hinSetzen(false); else { hinZiel = null; radarZeichnen(); }
}
// Geplanter Weg, Ziel und in der Gesamtkarte auch das Fahrzeug
function wegMalen(c, t) {
  const rc = c.getContext("2d"), f = c.width / 600;
  const ort = p => [t.ox + p[0] * t.s, t.oy - p[1] * t.s];
  const kreis = p => { const [x, y] = ort(p); rc.lineWidth = 3 * f; rc.strokeStyle = "#F5B400"; rc.beginPath(); rc.arc(x, y, 9 * f, 0, 2 * Math.PI); rc.stroke(); };
  if (hinZiel) kreis(hinZiel);
  const w = status && status.automation && status.automation.weg;
  if (!w || (kartenmodus === "gesamt" && w.rahmen !== "gesamt")) return;
  const [px, py, grad] = w.lage, a = grad * Math.PI / 180, co = Math.cos(a), si = Math.sin(a);
  let punkte = w.punkte;
  if (kartenmodus === "live") punkte = punkte.map(([x, y]) => [(x - px) * co - (y - py) * si, (x - px) * si + (y - py) * co]);
  else {
    const [x, y] = ort([px, py]), k = 10 * f;
    rc.save(); rc.translate(x, y); rc.rotate(a); rc.fillStyle = "#fff"; rc.beginPath();
    rc.moveTo(0, -k * 1.3); rc.lineTo(k * 0.8, k); rc.lineTo(0, k * 0.5); rc.lineTo(-k * 0.8, k); rc.closePath(); rc.fill(); rc.restore();
  }
  if (!punkte.length) return;
  rc.strokeStyle = "#F5B400"; rc.lineWidth = 3 * f; rc.setLineDash([8 * f, 6 * f]); rc.beginPath();
  punkte.forEach((p, i) => { const [x, y] = ort(p); if (i) rc.lineTo(x, y); else rc.moveTo(x, y); });
  rc.stroke(); rc.setLineDash([]);
  kreis(punkte[punkte.length - 1]);
}
// ---------- Glasscheiben ----------
// Der LiDAR schaut durch Glas hindurch. Der Bediener zeigt dem Fahrzeug, wo eine Scheibe steht, oder es erkennt sie selbst.
let glasAn = false, glasPunkt1 = null;       // einzeichnen: erster angetippter Punkt [x, y] in der sichtbaren Karte
let glasVersion = null, glasNr = 0, glasNeu = null;                                 // eben dazugekommen: {nummern, bis, text}
const glasListe = () => status && status.glas ? status.glas.scheiben : [];         // [Nummer, x1, y1, x2, y2, von] in der Gesamtkarte
function glasAnzeigen(s) {
  const g = s.glas, faehrt = !!s.erkundung || s.zustand === "Rückkehr", nur = s.anderes_geraet;
  zeig("glaszeile", !!g); zeig("glasfeld", !!g && glasAn);
  zeig("laufglas", !!g && faehrt); zeig("aulaufglas", !!g && faehrt);
  if (!g) { zeig("glasleiste", false); return; }
  for (const id of ["laufglas", "aulaufglas", "glasvorne", "glasnein", "glasja"]) aus(id, nur);
  aus("glasalle", nur || !g.scheiben.length);
  zeig("glaswartet", g.wartet);
  if (g.version !== glasVersion) {
    if (g.version < glasVersion) glasNr = 0;                                        // das Programm hat neu begonnen
    const neu = g.scheiben.filter(x => x[0] > glasNr), l = neu[neu.length - 1];
    if (glasVersion !== null && l) {
      const breit = komma(Math.hypot(l[3] - l[1], l[4] - l[2]) / 1000) + " m breit";
      glasNeu = {nummern: neu.map(x => x[0]), bis: Date.now() + 9000, text: (l[5] === "selbst" ? "Glas erkannt, " : "Glasscheibe gemerkt, ") + breit};
    }
    glasNr = Math.max(glasNr, ...g.scheiben.map(x => x[0])); glasVersion = g.version;
    radarPlanen();
  }
  if (glasNeu && (Date.now() > glasNeu.bis || !g.scheiben.some(x => glasNeu.nummern.includes(x[0])))) glasNeu = null;
  const frage = g.frage && !nur && $("glasblatt").hidden;
  txt("glastext", frage ? "Steht hier eine Glasscheibe?" : glasNeu ? glasNeu.text : "–");
  txt("glasnein", frage ? "Nein" : "Rückgängig"); zeig("glasja", frage);
  if (zeig("glasleiste", frage || !!glasNeu)) hinweisLage();
}
// Fährt es gerade selbst, hält es an und wartet, bis der Abstand gewählt oder das Blatt geschlossen ist
function glasOeffnen() {
  $("glasblatt").hidden = false;
  if (status && (status.erkundung || status.zustand === "Rückkehr")) senden("/api/glas", {aktion: "halt"});
}
function glasZu() {
  $("glasblatt").hidden = true;
  if (status && status.glas && status.glas.wartet) senden("/api/glas", {aktion: "weiter"});
}
$("laufglas").onclick = $("aulaufglas").onclick = $("glasvorne").onclick = glasOeffnen;
$("glaszu").onclick = glasZu;
document.querySelectorAll("#glaswahl button").forEach(b => b.onclick = async () => {
  if (await apiFehler("/api/glas", {aktion: "vorne", abstand: Number(b.dataset.mm)})) $("glasblatt").hidden = true;
});
$("glaskarte").onclick = () => {
  $("glasblatt").hidden = true;
  if (gesamtDaten && gesamtDaten.standorte.length && kartenmodus !== "gesamt") document.querySelector('#kartenmodus [data-k="gesamt"]').click();
  tabWechseln("lidar"); glasSetzen(true); $("grossradar").scrollIntoView({block: "nearest"});
};
$("glasja").onclick = () => apiFehler("/api/glas", {aktion: "ja"});
$("glasnein").onclick = async () => {
  if (!glasNeu || status.glas.frage) { apiFehler("/api/glas", {aktion: "nein"}); return; }
  for (const nr of glasNeu.nummern) await apiFehler("/api/glas", {aktion: "loeschen", nr});
};
$("glasalle").onclick = async () => {
  if (await bestaetigen("Glasscheiben löschen", "Alle markierten Glasscheiben werden gelöscht.", "Löschen")) apiFehler("/api/glas", {aktion: "loeschen"});
};
function glasSetzen(an) {
  glasAn = an; glasPunkt1 = null;
  if (an && mess.an) $("messen").click();
  if (an && hinAn) hinSetzen(false);
  if (an && darst3d) darstellungSetzen(false);
  $("glasknopf").classList.toggle("weiss", an); $("glasknopf").setAttribute("aria-pressed", an);
  $("glasfeld").hidden = !an; $("grossradar").classList.toggle("messen", an);
  glasHilfe(); radarZeichnen();
  if (an) hinweis("Das eine Ende der Scheibe antippen, dann das andere.");
}
const glasHilfe = () => txt("glashilfe", glasPunkt1 ? "Jetzt das andere Ende der Scheibe antippen."
  : "In der Karte das eine Ende der Scheibe antippen, dann das andere. Eine hellblaue Linie antippen löscht sie.");
$("glasknopf").onclick = () => glasSetzen(!glasAn);
// Scheiben in der sichtbaren Karte. Die Live-Ansicht zeigt alles vom Fahrzeug aus
function glasLinien(modus = kartenmodus) {
  const liste = glasListe();
  if (modus === "gesamt" || !liste.length) return liste;
  const [px, py, grad] = status.glas.lage, a = grad * Math.PI / 180, co = Math.cos(a), si = Math.sin(a);
  const live = (x, y) => [(x - px) * co - (y - py) * si, (x - px) * si + (y - py) * co];
  return liste.map(([nr, x1, y1, x2, y2, von]) => [nr, ...live(x1, y1), ...live(x2, y2), von]);
}
function glasMalen(c, t, linien, klein) {
  const rc = c.getContext("2d"), f = c.width / 600;
  if (!t || (!linien.length && !glasPunkt1)) return;
  rc.strokeStyle = rc.fillStyle = "#5bc0f2"; rc.lineWidth = (klein ? 9 : 5) * f; rc.lineCap = "round";
  for (const [, x1, y1, x2, y2] of linien) {
    const [a, b, d, e] = [t.ox + x1 * t.s, t.oy - y1 * t.s, t.ox + x2 * t.s, t.oy - y2 * t.s];
    rc.beginPath(); rc.moveTo(a, b); rc.lineTo(d, e); rc.stroke();
    if (klein) continue;
    const l = Math.hypot(d - a, e - b) || 1, mx = (a + d) / 2, my = (b + e) / 2;   // Schrift auf der Seite, wo das Fahrzeug nicht ist
    let nx = (e - b) / l, ny = -(d - a) / l;
    if ((t.ox - mx) * nx + (t.oy - my) * ny > 0) { nx = -nx; ny = -ny; }
    rc.font = "600 " + 13 * f + "px system-ui"; rc.textAlign = "center"; rc.textBaseline = "middle";
    rc.fillText("Glas", mx + nx * (12 + 10 * Math.abs(nx)) * f, my + ny * 14 * f);
  }
  rc.lineCap = "butt"; rc.textAlign = "left"; rc.textBaseline = "alphabetic";
  if (glasPunkt1 && !klein) { rc.beginPath(); rc.arc(t.ox + glasPunkt1[0] * t.s, t.oy - glasPunkt1[1] * t.s, 7 * f, 0, 2 * Math.PI); rc.fill(); }
}
// Welche Scheibe liegt unter dem Finger? Gibt ihre Nummer zurück
function glasTreffer([cx, cy]) {
  const t = wandler, weit = 18 * $("grossradar").width / 600;
  let beste = weit, nr = null;
  if (t && !darst3d) for (const [n, x1, y1, x2, y2] of glasLinien()) {
    const a = t.ox + x1 * t.s, b = t.oy - y1 * t.s, dx = (x2 - x1) * t.s, dy = -(y2 - y1) * t.s;
    const u = Math.max(0, Math.min(1, ((cx - a) * dx + (cy - b) * dy) / (dx * dx + dy * dy || 1))), d = Math.hypot(cx - a - u * dx, cy - b - u * dy);
    if (d < beste) { beste = d; nr = n; }
  }
  return nr;
}
async function glasLoeschen(nr) {
  if (await bestaetigen("Glasscheibe löschen", "An dieser Stelle steht kein Glas. Das Fahrzeug darf dort wieder durchfahren.", "Löschen")) apiFehler("/api/glas", {aktion: "loeschen", nr});
}
async function glasTippen(ort) {
  const nr = glasPunkt1 ? null : glasTreffer(ort), p = kartenPunkt(ort);
  if (nr !== null) { glasLoeschen(nr); return; }
  if (!p) return;
  if (!glasPunkt1) { glasPunkt1 = p; glasHilfe(); radarZeichnen(); hinweis("Jetzt das andere Ende antippen."); return; }
  const a = glasPunkt1;
  glasPunkt1 = null; glasHilfe(); radarZeichnen();
  if (await apiFehler("/api/glas", {aktion: "linie", a, b: p, karte: kartenmodus})) glasSetzen(false);
}
// Eigene Abläufe zusammenstellen
$("auneu").onclick = () => auOeffnen({id: null, name: "", tempo: 25, wiederholen: 1, hindernis: "warten", schritte: []});
function auOeffnen(a) {
  auEntwurf = auKopie(a);
  $("autitel").textContent = a.id ? "Ablauf ändern" : "Neuer Ablauf";
  $("auname").value = a.name;
  $("auhaupt").hidden = true; $("aueditor").hidden = false; $("v-automation").scrollTop = 0;
  auSchritteMalen();
}
function auSchliessen() { auEntwurf = null; $("auhaupt").hidden = false; $("aueditor").hidden = true; }
$("auzu").onclick = auSchliessen;
function auSymbolKnopf(symbol, text, tun, aus) {
  const b = auEl("button"); b.innerHTML = '<svg class="s"><use href="#' + symbol + '"/></svg>'; b.type = "button";
  b.setAttribute("aria-label", text); b.title = text; b.disabled = !!aus; b.onclick = tun;
  return b;
}
// Felder eines Schritts. Fahren und Drehen zeigen eine Richtung statt eines Vorzeichens.
function auSchrittFelder(s) {
  const aus = [];
  for (const [feld, text, einheit, min, max, , schritt] of AU_ARTEN[s.art][1]) {
    if (einheit === "wahl") {
      const moeglich = min();
      if (moeglich.length <= 3) { aus.push(auAuswahl(text, moeglich, s[feld], w => { s[feld] = w; })); continue; }
      const z = auEl("label", "austell"), w = auEl("select", "eingabe");
      for (const [wert, name] of moeglich) { const o = auEl("option", "", name); o.value = wert; w.append(o); }
      w.value = s[feld]; w.onchange = () => { s[feld] = w.value; };
      z.append(auEl("span", "autext", text), w); aus.push(z);
    } else if (s.art === "fahren" || s.art === "drehen") {
      let sinn = s[feld] < 0 ? -1 : 1, betrag = Math.abs(s[feld]);
      const setzen = () => { s[feld] = betrag === null ? null : sinn * betrag; };
      aus.push(auAuswahl("Richtung", s.art === "fahren" ? [[1, "vorwärts"], [-1, "rückwärts"]] : [[-1, "links"], [1, "rechts"]], sinn, w => { sinn = w; setzen(); }));
      aus.push(auZahl(text, einheit, s.art === "fahren" ? 1 : 5, max, schritt, betrag, w => { betrag = w; setzen(); }));
    } else aus.push(auZahl(text, einheit, min, max, schritt, s[feld], w => { s[feld] = w; }));
  }
  return aus;
}
function auSchritteMalen() {
  const ol = $("auschritte"), a = auEntwurf, ss = a.schritte, schluss = ss.some(s => AU_SCHLUSS.includes(s.art)); ol.textContent = "";
  if (schluss) a.wiederholen = 1;
  const e = $("aueinstellungen"); e.textContent = "";
  e.append(auTempoWahl(a), auAuswahl("Bei Hindernis", AU_HINDERNIS, a.hindernis, w => { a.hindernis = w; }));
  if (!schluss) e.append(auZahl("Durchgänge", "", 1, 20, 1, a.wiederholen, w => { a.wiederholen = w; }));
  ss.forEach((s, i) => {
    const li = auEl("li"), kopf = auEl("div", "schrittkopf"), nr = i + 1, fest = AU_SCHLUSS.includes(s.art);
    const tausch = d => { [ss[i], ss[i + d]] = [ss[i + d], ss[i]]; auSchritteMalen(); };
    kopf.append(auSymbol(AU_ARTEN[s.art][2]), auEl("b", "", nr + ". " + AU_ARTEN[s.art][0]),
      auSymbolKnopf("i-hoch", "Schritt " + nr + " nach oben", () => tausch(-1), i === 0 || fest),
      auSymbolKnopf("i-runter", "Schritt " + nr + " nach unten", () => tausch(1), i === ss.length - 1 || AU_SCHLUSS.includes(ss[i + 1].art)),
      auSymbolKnopf("i-zu", "Schritt " + nr + " entfernen", () => { ss.splice(i, 1); auSchritteMalen(); }));
    li.append(kopf, ...auSchrittFelder(s)); ol.append(li);
  });
  $("auanzahl").textContent = ss.length ? ss.length + " von höchstens 30" : "";
  if (!ss.length) ol.append(auEl("p", "klein", "Unten antippen, was das Fahrzeug der Reihe nach tun soll."));
  const p = $("aupalette"); p.textContent = "";
  for (const [gruppe, arten] of AU_PALETTE) {
    const z = auEl("div", "pillen");
    for (const art of arten) {
      const [titel, felder, symbol] = AU_ARTEN[art], b = auEl("button", "pille");
      b.type = "button"; b.innerHTML = '<svg class="s" aria-hidden="true"><use href="#' + symbol + '"/></svg>'; b.append(titel);
      b.disabled = ss.length >= 30 || (art === "strecke" && !felder[0][3]().length) || (AU_SCHLUSS.includes(art) && schluss);
      b.onclick = () => {
        const neu = auS(art, Object.fromEntries(felder.map(f => [f[0], f[2] === "wahl" ? f[3]()[0][0] : f[5]])));
        if (schluss) ss.splice(ss.length - 1, 0, neu); else ss.push(neu);   // Rückkehr und Erkundung bleiben am Schluss
        auSchritteMalen();
      };
      z.append(b);
    }
    p.append(auEl("div", "label", gruppe), z);
  }
}
async function auSichern() {
  const a = Object.assign({}, auEntwurf, {name: $("auname").value});
  if (!a.name.trim()) { hinweis("Bitte einen Namen eingeben."); $("auname").focus(); return null; }
  if (!await apiFehler("/api/automation", {aktion: "speichern", automation: a})) return null;
  auSchliessen(); await auHolen();
  const name = a.name.trim().replace(/\s+/g, " ");
  return auDaten && (auDaten.automationen.find(x => x.id === a.id) || auDaten.automationen.filter(x => x.name === name).pop()) || null;
}
$("auspeichern").onclick = async () => { const a = await auSichern(); if (a) hinweis("Gespeichert: " + a.name); };
$("auspeichernstart").onclick = async () => { const a = await auSichern(); if (a) auEigene(a); };

// ---------- LiDAR Radar (F07) ----------
let lidarNr = -1, lidarPunkte = [], kartePunkte = [], bereich = 5000;

// Mini Radar in der Seitenleiste: Antippen öffnet den Bereich LiDAR
$("miniradar").addEventListener("click", () => tabWechseln("lidar"));
$("miniradar").addEventListener("keydown", e => { if (e.key === "Enter") tabWechseln("lidar"); });

// Nah hell, fern dunkel
const NAH_FERN = ["#ffffff", "#d0d0d0", "#a0a0a0", "#707070"];
let kartenmodus = "live", gesamtDaten = null, gesamtVersion = -1;
let ansicht = {zoom: 1, x: 0, y: 0};         // Zoom und Verschieben im Reiter LiDAR
let wandler = null;                          // Umrechnung Canvas <-> mm der letzten Zeichnung
let mess = {an: false, punkte: []};

// Grenze um das Fahrzeug in einer Richtung (Grad, 0 = vorne), ab LiDAR-Mitte: Umriss als Ellipse plus Abstand.
// Ohne die Masse vom Fahrzeug (älterer Stand auf dem Pi) bleibt es ein Kreis ab der Front.
function zoneMm(grad, grenze) {
  const k = status && status.kollision || {}, front = k.front_mm || 0;
  if (!k.rundum || !front) return grenze + front;
  const w = grad * Math.PI / 180, laenge = Math.cos(w) > 0 ? front : k.rundum.heck_mm;
  return grenze + 1 / Math.hypot(Math.sin(w) / k.rundum.halb_mm, Math.cos(w) / laenge);
}
const SEKTOR_VORNE = 15;      // Grad, wie LIDAR_SEKTOR_VORNE im Fahrzeug: Bereich für «Abstand vorne»
const RUHIG = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
// Suchstrahl: reine Zierde, zeigt nicht den Messwinkel des Sensors. Er dreht als eigene Ebene (app.css)
// und muss hier nur wissen, ob Messpunkte da sind und wo das Fahrzeug im Bild steht.
function strahlSetzen(c, an, t) {
  const feld = c.parentElement;
  kl(feld, "an", an && !RUHIG);
  if (an && t) {
    const g = c.width, m = g / 2;
    stil(feld.firstElementChild, "transform", `translate(${((t.ox - m) / g * 100).toFixed(1)}%, ${((t.oy - m) / g * 100).toFixed(1)}%)`);
  }
}
let lidarKontur = [];         // Punkte nach Winkel sortiert, für die Wandkonturen
// Farben nach Distanz: «standard» wie bisher, «regenbogen» wie bei LiDAR Höhenkarten (nah rot, fern blau)
let farbmodus = localStorage.getItem("lidarfarben") === "regenbogen" ? "regenbogen" : "standard";
function regenbogen(t) { return "hsl(" + Math.round(Math.max(0, Math.min(1, t)) * 240) + ",100%,50%)"; }
function radarMalen(c, reichweite, mini, a) {
  const rc = c.getContext("2d"), g = c.width, m = g / 2, f = g / 600;
  const v = a || {zoom: 1, x: 0, y: 0};
  const s = (m - 8) / reichweite * v.zoom;
  const ox = m + v.x * f, oy = m + v.y * f;
  const e = mini ? g / 240 : f;                 // eine Linienbreite
  const k0 = status && status.kollision || {};
  const warn = k0.warnung_mm || 300, stopp = k0.stopp_mm || 150;
  rc.clearRect(0, 0, g, g);
  rc.strokeStyle = "#222"; rc.lineWidth = Math.max(1, e);
  rc.fillStyle = "#8a8a8a"; rc.font = (14 * f) + "px system-ui";
  const sicht = reichweite / v.zoom;
  const ring = sicht <= 500 ? 100 : sicht <= 1000 ? 250 : sicht <= 2000 ? 500 : sicht <= 5000 ? 1000 : 3000;
  for (let r = ring; r <= reichweite * 1.5; r += ring) {
    rc.beginPath(); rc.arc(ox, oy, r * s, 0, 2 * Math.PI); rc.stroke();
    if (!mini) rc.fillText((r >= 1000 ? r / 1000 + " m" : r / 10 + " cm"), ox + 4 * f, oy - r * s + 16 * f);
  }
  rc.strokeStyle = "#1c1c1c";
  rc.beginPath(); rc.moveTo(ox, 0); rc.lineTo(ox, g); rc.moveTo(0, oy); rc.lineTo(g, oy); rc.stroke();
  // Sektor vorne und die Zonen des Kollisionsschutzes
  const halb = SEKTOR_VORNE * Math.PI / 180, weit = g * 1.5;
  rc.fillStyle = "rgba(255,255,255,.05)";
  rc.beginPath(); rc.moveTo(ox, oy); rc.arc(ox, oy, weit, -Math.PI / 2 - halb, -Math.PI / 2 + halb); rc.fill();
  rc.setLineDash([4 * e, 4 * e]);
  const ort = (w10, d) => { const w = w10 / 10 * Math.PI / 180; return [ox + Math.sin(w) * d * s, oy - Math.cos(w) * d * s]; };
  for (const [grenze, farbe] of [[warn, "rgba(245,180,0,.8)"], [stopp, "rgba(225,6,0,.9)"]]) {
    rc.strokeStyle = farbe; rc.beginPath();
    for (let w = 0; w < 360; w += 5) rc.lineTo(...ort(w * 10, zoneMm(w, grenze)));
    rc.closePath(); rc.stroke();
  }
  rc.setLineDash([]);
  // Wandkonturen: benachbarte Messpunkte verbinden, wenn sie zur gleichen Fläche gehören
  const bunt = !mini && farbmodus === "regenbogen";
  rc.strokeStyle = "rgba(255,255,255,.3)"; rc.lineWidth = Math.max(1, bunt ? 2 * e : e);
  rc.beginPath();
  for (let i = 0; i < lidarKontur.length; i++) {
    const p = lidarKontur[i], q = lidarKontur[(i + 1) % lidarKontur.length];
    const dw = (q[0] - p[0] + 3600) % 3600;
    if (dw > 30 || Math.abs(p[1] - q[1]) > Math.max(60, p[1] * 0.05) || p[1] > reichweite * 1.5 || q[1] > reichweite * 1.5) continue;
    const [x1, y1] = ort(p[0], p[1]), [x2, y2] = ort(q[0], q[1]);
    if (bunt) { rc.stroke(); rc.strokeStyle = regenbogen(p[1] / reichweite); rc.beginPath(); }
    rc.moveTo(x1, y1); rc.lineTo(x2, y2);
  }
  rc.stroke();
  // Punkte: nah hell, fern dunkel, innerhalb der Grenzen gelb und rot
  const gr = mini ? 2.5 * e : 2.5 * f;
  for (const [w10, d] of lidarPunkte) {
    if (d > reichweite * 1.5) continue;
    rc.fillStyle = bunt ? regenbogen(d / reichweite) : d < zoneMm(w10 / 10, stopp) ? "#E10600" : d < zoneMm(w10 / 10, warn) ? "#F5B400" : mini ? "#fff" : NAH_FERN[Math.min(3, Math.floor(d / reichweite * 4))];
    const [x, y] = ort(w10, d);
    if (!mini && nahAn && d < nahGrenze) {        // Hindernis: gross und blinkend rot
      if (blinkAn()) { rc.fillStyle = "#E10600"; rc.fillRect(x - gr * 1.5, y - gr * 1.5, gr * 3, gr * 3); }
      continue;
    }
    rc.fillRect(x - gr / 2, y - gr / 2, gr, gr);
  }
  if (!mini) {
    rc.fillStyle = "#fff";
    const q = 4 * f;
    for (const [w10, d] of kartePunkte) {
      const [x, y] = ort(w10, d);
      rc.fillRect(x - q / 2, y - q / 2, q, q);
    }
  }
  if (!mini) spurMalen(rc, q => [ox + q[0] * s, oy - q[1] * s], f);
  rc.fillStyle = "#fff";
  if (mini) {        // Massstab: Länge eines Rings
    const schrift = Math.round(g / 14), strich = ring * s;
    rc.font = schrift + "px system-ui"; rc.textAlign = "right";
    rc.fillText((ring / 1000) + " m", g - schrift * 0.4, g - schrift * 0.8);
    rc.fillRect(g - schrift * 0.4 - strich, g - schrift * 0.5, strich, Math.max(2, g / 144));
    rc.textAlign = "left";
  }
  // Fahrzeug, Fahrtrichtung oben
  const k = mini ? 8 * e : 10 * f;
  rc.beginPath(); rc.moveTo(ox, oy - k * 1.3); rc.lineTo(ox + k * 0.8, oy + k); rc.lineTo(ox, oy + k * 0.5); rc.lineTo(ox - k * 0.8, oy + k); rc.closePath(); rc.fill();
  return {ox, oy, s};
}
// Weitester Punkt der Gesamtkarte vom Ausgangsort, für die Farbskala
function gesamtWeite() {
  let m = 1000;
  if (gesamtDaten) for (const p of gesamtDaten.punkte) m = Math.max(m, Math.hypot(p[0], p[1]));
  return m;
}
function gesamtMalen(c, a) {
  const rc = c.getContext("2d"), g = c.width, f = g / 600;
  rc.clearRect(0, 0, g, g);
  const d = gesamtDaten;
  const alle = d ? d.punkte.concat(d.vorschlag.map(p => [p[0], p[1]])) : [];
  if (!alle.length) {
    rc.fillStyle = "#8a8a8a"; rc.font = (16 * f) + "px system-ui"; rc.textAlign = "center";
    rc.fillText("Noch keine Gesamtkarte", g / 2, g / 2); rc.textAlign = "left";
    return {ox: g / 2, oy: g / 2, s: 1};
  }
  const xs = alle.map(p => p[0]).concat(0), ys = alle.map(p => p[1]).concat(0);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const s = (g - 48 * f) / Math.max(x1 - x0, y1 - y0, 1000) * a.zoom;
  const ox = g / 2 - (x0 + x1) / 2 * s + a.x * f, oy = g / 2 + (y0 + y1) / 2 * s + a.y * f;
  // Raster 1 m
  rc.strokeStyle = "#222"; rc.lineWidth = Math.max(1, f); rc.beginPath();
  for (let m = Math.floor((-ox) / s / 1000); m * 1000 * s + ox < g; m++) { rc.moveTo(ox + m * 1000 * s, 0); rc.lineTo(ox + m * 1000 * s, g); }
  for (let m = Math.floor((oy - g) / s / 1000); oy - m * 1000 * s > 0; m++) { rc.moveTo(0, oy - m * 1000 * s); rc.lineTo(g, oy - m * 1000 * s); }
  rc.stroke();
  const q = 3 * f, weitest = gesamtWeite();
  rc.fillStyle = "#fff";
  for (const p of d.punkte) {
    if (farbmodus === "regenbogen") rc.fillStyle = regenbogen(Math.hypot(p[0], p[1]) / weitest);
    rc.fillRect(ox + p[0] * s - q / 2, oy - p[1] * s - q / 2, q, q);
  }
  spurMalen(rc, q => [ox + q[0] * s, oy - q[1] * s], f);
  rc.fillStyle = "#8a8a8a";
  for (const p of d.vorschlag) rc.fillRect(ox + p[0] * s - q / 2, oy - p[1] * s - q / 2, q, q);
  d.standorte.forEach((st, n) => {
    rc.strokeStyle = "#fff"; rc.lineWidth = 2 * f;
    rc.beginPath(); rc.arc(ox + st.x * s, oy - st.y * s, 6 * f, 0, 2 * Math.PI); rc.stroke();
    rc.fillStyle = "#c8c8c8"; rc.font = (12 * f) + "px system-ui";
    rc.fillText(n ? "Standort " + (n + 1) : "Ausgangsort", ox + st.x * s + 10 * f, oy - st.y * s - 8 * f);
  });
  rc.fillStyle = "#fff"; rc.fillRect(16 * f, g - 24 * f, 1000 * s, 3 * f);
  rc.font = (12 * f) + "px system-ui"; rc.fillText("1 m", 16 * f, g - 30 * f);
  return {ox, oy, s};
}
// Abstandsbogen im Kamerabild: Sektor des Blickwinkels, nah kräftig, gelb und rot nach Grenze
function bogenMalen() {
  const c = $("fbogen"), rc = c.getContext("2d"), b = c.width, h = c.height;
  rc.clearRect(0, 0, b, h);
  if (!status || !$("fbogenein").checked) return;
  const fov = status.kamera_blickwinkel, faecher = 27;
  const nah = new Array(faecher).fill(Infinity), mitte = status.schwenken || 0;
  for (const [w10, d] of lidarPunkte) {
    const w = ((w10 / 10 - mitte + 540) % 360) - 180;
    if (Math.abs(w) > fov / 2) continue;
    const n = Math.min(faecher - 1, Math.floor((w + fov / 2) / fov * faecher));
    if (d < nah[n]) nah[n] = d;
  }
  // Kreisbogen über die ganze Bildbreite, Scheitel in der Mitte
  const hub = h - 14, radius = (b * b / 4 + hub * hub) / (2 * hub), mx = b / 2, my = h - 6 + radius - hub;
  const halb = Math.asin(b / 2 / radius), k = status.kollision, front = k.front_mm || 0;
  nah.forEach((d, n) => {
    const a0 = -Math.PI / 2 - halb + (n + 0.04) / faecher * 2 * halb, a1 = -Math.PI / 2 - halb + (n + 0.96) / faecher * 2 * halb;
    rc.beginPath(); rc.arc(mx, my, radius, a0, a1);
    const frei = !isFinite(d) || d > 3000;
    rc.lineWidth = frei ? 2 : d < k.warnung_mm + front ? 10 : 4 + 4 * (1 - d / 3000);
    rc.strokeStyle = frei ? "rgba(255,255,255,.25)" : d < k.stopp_mm + front ? "#E10600" : d < k.warnung_mm + front ? "#F5B400" : "rgba(255,255,255,.85)";
    rc.stroke();
  });
}
function messMalen(c, t) {
  if (!mess.an || !mess.punkte.length) return;
  const rc = c.getContext("2d"), f = c.width / 600;
  const pos = p => [t.ox + p[0] * t.s, t.oy - p[1] * t.s];
  rc.strokeStyle = "#fff"; rc.fillStyle = "#fff"; rc.lineWidth = 2 * f;
  if (mess.punkte.length === 2) {
    const [a, b] = mess.punkte.map(pos);
    rc.beginPath(); rc.moveTo(a[0], a[1]); rc.lineTo(b[0], b[1]); rc.stroke();
  }
  for (const p of mess.punkte) {
    const [x, y] = pos(p);
    rc.beginPath(); rc.arc(x, y, 6 * f, 0, 2 * Math.PI); rc.fill();
  }
}
// Beim Ziehen und Zoomen höchstens einmal pro Bild zeichnen
let radarGeplant = false;
function radarPlanen() {
  if (radarGeplant) return;
  radarGeplant = true;
  requestAnimationFrame(() => { radarGeplant = false; radarZeichnen(); });
}
function radarZeichnen() {
  if (tab === "lidar") {
    legendeSetzen();
    if (darst3d) { strahlSetzen($("grossradar"), false); lidar3dZeichnen(); return; }
    const c = $("grossradar");
    wandler = kartenmodus === "gesamt" ? gesamtMalen(c, ansicht) : radarMalen(c, bereich, false, ansicht);
    strahlSetzen(c, kartenmodus === "live" && lidarPunkte.length > 0, wandler);
    messMalen(c, wandler);
    wegMalen(c, wandler);
    glasMalen(c, wandler, glasLinien());
  }
  if (tab === "fahren") {
    const c = $("miniradar");
    if ($("fradarein").checked) { const t = radarMalen(c, 3000, true); strahlSetzen(c, lidarPunkte.length > 0); glasMalen(c, t, glasLinien("live"), true); }
    bogenMalen();
  }
  if (assistArt === "lidar") radarMalen($("assistradar"), ASSIST_BEREICH);
}
// Reiter LiDAR: ein Finger verschiebt, zwei Finger oder Mausrad zoomen, doppelt tippen stellt zurück
{
  const c = $("grossradar"), finger2 = new Map();
  let startAbstand = 0, startZoom = 1, gezogen = 0, letzterTipp = 0, breite = 600;
  const canvasPos = e => {
    const r = c.getBoundingClientRect();
    return [(e.clientX - r.left) * c.width / r.width, (e.clientY - r.top) * c.height / r.height];
  };
  c.addEventListener("pointerdown", e => {
    e.preventDefault(); c.setPointerCapture(e.pointerId);
    finger2.set(e.pointerId, [e.clientX, e.clientY]);
    gezogen = 0; breite = c.clientWidth || 600;
    if (finger2.size === 2) { const [a, b] = [...finger2.values()]; startAbstand = Math.hypot(a[0] - b[0], a[1] - b[1]) || 1; startZoom = ansicht.zoom; }
  });
  c.addEventListener("pointermove", e => {
    const alt = finger2.get(e.pointerId);
    if (!alt) return;
    const neu = [e.clientX, e.clientY];
    finger2.set(e.pointerId, neu);
    if (finger2.size === 2) {
      const [a, b] = [...finger2.values()];
      ansicht.zoom = Math.max(0.5, Math.min(12, startZoom * Math.hypot(a[0] - b[0], a[1] - b[1]) / startAbstand));
      gezogen = 99; radarPlanen();
    } else if (finger2.size === 1) {
      const dx = neu[0] - alt[0], dy = neu[1] - alt[1];
      gezogen += Math.hypot(dx, dy);
      if (gezogen > 6 && !mess.an) {
        const f = 600 / breite;
        ansicht.x += dx * f; ansicht.y += dy * f; radarPlanen();
      }
    }
  });
  const ende = e => {
    if (!finger2.delete(e.pointerId) || gezogen > 6) return;
    if (hinAn) { hinPunkt(canvasPos(e)); return; }
    if (mess.an) { messPunkt(canvasPos(e)); return; }
    if (glasAn) { glasTippen(canvasPos(e)); return; }
    const scheibe = glasTreffer(canvasPos(e));
    if (scheibe !== null && !status.anderes_geraet) { glasLoeschen(scheibe); return; }
    const jetzt = Date.now();
    if (jetzt - letzterTipp < 350) { ansicht = {zoom: 1, x: 0, y: 0}; radarZeichnen(); }
    letzterTipp = jetzt;
  };
  c.addEventListener("pointerup", ende);
  c.addEventListener("pointercancel", e => finger2.delete(e.pointerId));
  c.addEventListener("wheel", e => { e.preventDefault(); ansicht.zoom = Math.max(0.5, Math.min(12, ansicht.zoom * (e.deltaY < 0 ? 1.15 : 0.87))); radarPlanen(); }, {passive: false});
}
// Angetippte Stelle in mm, rastet auf den nächsten Messpunkt ein
function kartenPunkt([cx, cy]) {
  const t = wandler;
  if (!t) return null;
  let x = (cx - t.ox) / t.s, y = (t.oy - cy) / t.s, beste = 24 * $("grossradar").width / 600;
  const quelle = kartenmodus === "gesamt" && gesamtDaten ? gesamtDaten.punkte.map(p => [p[0], p[1]])
    : lidarPunkte.map(([w10, d]) => { const w = w10 / 10 * Math.PI / 180; return [Math.sin(w) * d, Math.cos(w) * d]; });
  for (const p of quelle) {
    const ab = Math.hypot(t.ox + p[0] * t.s - cx, t.oy - p[1] * t.s - cy);
    if (ab < beste) { beste = ab; x = p[0]; y = p[1]; }
  }
  return [x, y];
}
function messPunkt(ort) { const p = kartenPunkt(ort); if (p) messPunktSetzen(...p); }
function messPunktSetzen(x, y) {
  if (mess.punkte.length >= 2) mess.punkte = [];
  mess.punkte.push([x, y]);
  messStand();
  radarZeichnen();
}
// 3D: angetippte Stelle am Boden in mm, rastet auf den nächsten Messpunkt innerhalb 15 cm ein
function messPunkt3d(x, y) {
  if (!mess.an) return;
  const quelle = kartenmodus === "gesamt" && gesamtDaten ? gesamtDaten.punkte.map(p => [p[0], p[1]])
    : lidarPunkte.map(([w10, d]) => { const w = w10 / 10 * Math.PI / 180; return [Math.sin(w) * d, Math.cos(w) * d]; });
  let beste = 150, bx = x, by = y;
  for (const p of quelle) { const ab = Math.hypot(p[0] - x, p[1] - y); if (ab < beste) { beste = ab; bx = p[0]; by = p[1]; } }
  messPunktSetzen(bx, by);
}
function messStand() {
  const p = mess.punkte;
  const fertig = p.length === 2;
  $("messwert").textContent = fertig ? komma(Math.hypot(p[0][0] - p[1][0], p[0][1] - p[1][1]) / 10, 1) + " cm" : "–";
  $("messhilfe").textContent = fertig ? "Ein weiterer Punkt beginnt neu." : p.length ? "Zweiten Punkt antippen." : "Zwei Punkte in der Karte antippen.";
  $("messanzeige").hidden = !fertig;
  $("messtag").textContent = "Abstand " + $("messwert").textContent;
  $("messspeichern").disabled = !fertig;
}
$("messen").onclick = () => {
  if (hinAn) hinSetzen(false);
  if (glasAn) glasSetzen(false);
  mess.an = !mess.an; mess.punkte = [];
  $("messen").classList.toggle("weiss", mess.an);
  $("messen").setAttribute("aria-pressed", mess.an);
  $("grossradar").classList.toggle("messen", mess.an);
  $("messfeld").hidden = !mess.an;
  messStand(); radarZeichnen();
};
$("messspeichern").onclick = async () => {
  const [a, b] = mess.punkte;
  if (await apiFehler("/api/messung", {ax: a[0], ay: a[1], bx: b[0], by: b[1]})) hinweis("Messung im Einsatz gespeichert.");
};
// Gesamtkarte
document.querySelectorAll("#kartenmodus button").forEach(b => b.onclick = () => {
  kartenmodus = b.dataset.k;
  document.querySelectorAll("#kartenmodus button").forEach(x => x.classList.toggle("aktiv", x === b));
  ansicht = {zoom: 1, x: 0, y: 0};
  mess.punkte = []; messStand();
  glasPunkt1 = null; glasHilfe();
  gesamtHolen();
  radarZeichnen();
});
async function gesamtHolen() {
  try { gesamtDaten = await (await fetch("/api/gesamtkarte", {cache: "no-store"})).json(); radarZeichnen(); } catch (e) {}
}
function gesamtAnzeigen(s) {
  const g = s.gesamtkarte;
  if (g.version !== gesamtVersion) { gesamtVersion = g.version; gesamtHolen(); }
  if (tab !== "lidar") return;
  txt("gkstandorte", g.standorte);
  aus("gkhinzu", !s.lidar_karte || g.laeuft || !!g.vorschlag || !!s.erkundung);
  aus("gkneu", (g.standorte === 0 && !g.vorschlag) || !!s.erkundung);
  txt("gkhinzu", g.laeuft ? "Abgleich läuft" : g.standorte ? "Standort hinzufügen" : "Als Ausgangsort setzen");
  txt("gkhilfe", g.standorte
    ? "Fahrzeug umstellen, stehen bleiben, Karte messen und hinzufügen. Die Karten müssen sich überlappen."
    : "Der erste Standort wird zum Ausgangsort, dem Ursprung der Karte.");
  zeig("gkfehler", !!g.fehler);
  txt("gkfehler", g.fehler ? "Abgleich abgelehnt, nichts gespeichert. " + g.fehler : "");
  const v = g.vorschlag;
  zeig("gkvorschlag", !!v);
  if (v) {
    txt("gkueber", Math.round(v.ueberlappung) + " %");
    txt("gkrest", komma(v.rest_mm / 10) + " cm");
  }
}
$("gkhinzu").onclick = () => apiFehler("/api/karte", {aktion: "hinzufuegen"});
// Raum selbst erfassen (Erkundung)
function erkundungAnzeigen(s) {
  const e = s.erkundung, frei = s.freigegeben && !s.anderes_geraet;
  const gesperrt = !frei || (!e && s.zustand === "Rückkehr"), titel = e ? "Erkundung stoppen" : "Raum selbst erfassen";
  aus("ekstart", gesperrt); aus("ferkunden", gesperrt);
  knopfStand("ferkunden", e ? "warn" : "", !!e, titel, e ? "Erkundung stoppen" : "Raum erfassen");
  txt("ekstart", titel);
  kl($("ekstart"), "warn", !!e);
  kl($("ekstart"), "weiss", !e);
  txt("ekstand", e ? e.text + " · " + e.eingefuegt + " eingefügt" :
    s.zustand === "Rückkehr" ? "fährt zurück" : frei ? "bereit" : "nur mit Freigabe");
}
$("ekstart").onclick = $("ferkunden").onclick = async () => {
  if (!status) return;
  if (status.erkundung) { senden("/api/erkunden", {aktion: "stopp"}); return; }
  const g = status.gesamtkarte;
  if (!await bestaetigen("Raum selbst erfassen",
      "Das Fahrzeug fährt selbst durch den Raum, misst ihn aus und kommt danach hierher zurück. " +
      "Die Karte erscheint in der LiDAR-Ansicht." +
      (g && g.standorte ? " Die bisherige Gesamtkarte wird ersetzt, gespeicherte Dateien bleiben." : "") +
      " Stoppen: diesen Knopf, den Joystick oder Not-Stopp." + (status.weiter_ohne_app ? " " + OHNE_APP : ""), "Losfahren")) return;
  apiFehler("/api/erkunden", {aktion: "start"});
};
$("gkok").onclick = () => apiFehler("/api/karte", {aktion: "uebernehmen"});
$("gkverwerfen").onclick = () => apiFehler("/api/karte", {aktion: "verwerfen"});
$("gkneu").onclick = async () => {
  if (await bestaetigen("Gesamtkarte neu beginnen", "Die laufende Gesamtkarte wird verworfen. Bereits gespeicherte Dateien bleiben erhalten.", "Neu beginnen")) apiFehler("/api/karte", {aktion: "neu"});
};
// Darstellung 2D oder 3D (Pseudo 3D: Punkte als Wände hochgezogen, Höhe angenommen)
// three.min.js und lidar3d.js liegen lokal in static/ und werden erst beim ersten Umschalten geladen.
let darst3d = false, l3d = null, l3dLaedt = null;
async function darstellungSetzen(d3) {
  if (d3 && !l3d) {
    try {
      l3dLaedt = l3dLaedt || import("/static/lidar3d.js");
      const modul = await l3dLaedt;
      if (!modul.starten($("lidar3d"), messPunkt3d)) throw new Error("kein WebGL");
      l3d = modul;
    } catch (e) {
      l3dLaedt = null;
      hinweis("3D Ansicht ist auf diesem Gerät nicht verfügbar.");
      d3 = false;
    }
  }
  darst3d = d3;
  localStorage.setItem("lidar3d", d3 ? "1" : "0");
  document.querySelectorAll("#darstellung button").forEach(x => x.classList.toggle("aktiv", (x.dataset.d === "3d") === d3));
  $("lidar3d").hidden = !d3;
  if (!d3) $("leer3d").hidden = true;
  $("hinweis3d").hidden = !d3;
  $("grossradar").style.visibility = d3 ? "hidden" : "";   // bleibt als Platzhalter für die Grösse
  if (l3d) l3d.zeigen(d3 && tab === "lidar");
  radarZeichnen();
}
function lidar3dZeichnen() {
  if (!l3d) return;
  const k0 = status && status.kollision || {};
  const daten = {modus: kartenmodus, reichweite: bereich, warn: (k0.warnung_mm || 300) + (k0.front_mm || 0), stopp: (k0.stopp_mm || 150) + (k0.front_mm || 0), punkte: [], standorte: [], farben: farbmodus,
    spur: spurPunkte(), mess: mess.an ? mess.punkte : [], messAn: mess.an, nah: nahAn && kartenmodus === "live" ? nahGrenze : 0, blink: blinkAn()};
  if (kartenmodus === "gesamt") {
    if (gesamtDaten) {
      daten.punkte = gesamtDaten.punkte.map(p => [p[0], p[1], Math.hypot(p[0], p[1]), 0]);
      daten.standorte = gesamtDaten.standorte;
      daten.reichweite = gesamtWeite();
    }
  } else {
    for (const [w10, d] of lidarKontur) {
      if (d > bereich * 1.5) continue;
      const w = w10 / 10 * Math.PI / 180;
      daten.punkte.push([Math.sin(w) * d, Math.cos(w) * d, d, w10]);
    }
  }
  l3d.zeichnen(daten);
  // Ohne Punkte sagen, warum die Ansicht leer ist (wie im 2D Radar)
  const leer = !daten.punkte.length;
  zeig("leer3d", leer);
  if (leer) txt("leer3d", kartenmodus === "gesamt" ? "Noch keine Gesamtkarte. Im Live Bild «Karte messen» und «Als Ausgangsort setzen»."
    : status && !status.lidar ? "LiDAR nicht verbunden. USB Adapter des LiDAR prüfen." : "Keine Messpunkte.");
}
document.querySelectorAll("#darstellung button").forEach(b => b.onclick = () => darstellungSetzen(b.dataset.d === "3d"));
// Farben Standard oder Regenbogen, mit Legende (nah rot, fern blau)
function legendeSetzen() {
  const an = farbmodus === "regenbogen";
  zeig("farblegende", an);
  if (!an) return;
  const weit = kartenmodus === "gesamt" ? gesamtWeite() : bereich;
  txt("legendebis", komma(weit / 1000, weit < 10000 ? 1 : 0) + " m");
  txt("legendetitel", kartenmodus === "gesamt" ? "Abstand zum Ausgangsort" : "Abstand zum Fahrzeug");
}
function farbenSetzen(m) {
  farbmodus = m;
  localStorage.setItem("lidarfarben", m);
  $("farbenein").checked = m === "regenbogen";
  radarZeichnen();
}
$("farbenein").onchange = () => farbenSetzen($("farbenein").checked ? "regenbogen" : "standard");

// Fahrspur: gefahrener Weg, geschätzt im Fahrzeug aus den Reglersignalen (Koppelnavigation)
let spurAn = localStorage.getItem("lidarspur") === "1", spurDaten = null, spurGeholt = 0, spurStand = "";
async function spurHolen(sofort) {
  if (!spurAn || (tab !== "lidar" && !sofort)) return;
  const f = status && status.fahrspur;
  const stand = f ? f.version + "/" + f.pose.join(",") : "";
  if (!sofort && (stand === spurStand || Date.now() - spurGeholt < 400)) return;
  spurGeholt = Date.now(); spurStand = stand;
  try { spurDaten = await (await fetch("/api/fahrspur", {cache: "no-store"})).json(); radarZeichnen(); } catch (e) {}
}
// Spur in Millimetern im Bezug der Ansicht: Live relativ zum Fahrzeug (Fahrtrichtung +y), Gesamtkarte ab Ausgangsort
function spurPunkte() {
  if (!spurAn || !spurDaten) return [];
  if (kartenmodus === "gesamt") return spurDaten.punkte.concat([spurDaten.pose.slice(0, 2)]);
  const [px, py, grad] = spurDaten.pose, w = grad * Math.PI / 180, c = Math.cos(w), sn = Math.sin(w);
  return spurDaten.punkte.concat([[px, py]]).map(([x, y]) => { const dx = x - px, dy = y - py; return [dx * c - dy * sn, dx * sn + dy * c]; });
}
function spurMalen(rc, ort, f) {
  const p = spurPunkte();
  if (p.length < 2) return;
  rc.strokeStyle = farbmodus === "regenbogen" ? "#fff" : "#3DDC84"; rc.lineWidth = 3 * f; rc.lineJoin = "round";
  rc.beginPath();
  p.forEach((q, i) => { const [x, y] = ort(q); if (i) rc.lineTo(x, y); else rc.moveTo(x, y); });
  rc.stroke();
}
$("spurein").checked = spurAn; $("spurfeld").hidden = !spurAn;
$("spurein").onchange = () => {
  spurAn = $("spurein").checked; $("spurfeld").hidden = !spurAn;
  localStorage.setItem("lidarspur", spurAn ? "1" : "0");
  spurHolen(true); radarZeichnen();
};
$("spurloeschen").onclick = async () => { if (await apiFehler("/api/fahrspur", {aktion: "loeschen"})) spurHolen(true); };

// Hindernisse blinken: Punkte näher als die Grenze blinken im Live Bild rot
let nahAn = localStorage.getItem("lidarnah") === "1", nahGrenze = +(localStorage.getItem("lidarnahgrenze") || 200);
const blinkAn = () => RUHIG || Math.floor(performance.now() / 250) % 2 === 0;
// Das Blinken braucht nur viermal pro Sekunde ein neues Bild, und nur solange etwas nah ist
let blinkTimer = null;
function blinkSteuern(an) {
  if (an && !blinkTimer && !RUHIG) blinkTimer = setInterval(radarPlanen, 250);
  else if (!an && blinkTimer) { clearInterval(blinkTimer); blinkTimer = null; }
}
function nahStand() {
  let nah = null;
  if (nahAn && kartenmodus === "live") for (const p of lidarPunkte) if (p[1] < nahGrenze && (!nah || p[1] < nah[1])) nah = p;
  zeig("nahanzeige", !!nah && tab === "lidar");
  if (nah) txt("nahtag", "Hindernis " + Math.round(nah[1] / 10) + " cm");
  blinkSteuern(!!nah && tab === "lidar");
}
function nahSetzen() {
  $("nahein").checked = nahAn; $("nahfeld").hidden = !nahAn;
  document.querySelectorAll("#nahgrenze button").forEach(x => x.classList.toggle("aktiv", +x.dataset.n === nahGrenze));
  localStorage.setItem("lidarnah", nahAn ? "1" : "0"); localStorage.setItem("lidarnahgrenze", nahGrenze);
  nahStand(); radarZeichnen();
}
$("nahein").onchange = () => { nahAn = $("nahein").checked; nahSetzen(); };
document.querySelectorAll("#nahgrenze button").forEach(b => b.onclick = () => { nahGrenze = +b.dataset.n; nahSetzen(); });
nahSetzen();
farbenSetzen(farbmodus);
if (localStorage.getItem("lidar3d") === "1") darstellungSetzen(true);

document.querySelectorAll(".bereich button").forEach(b => b.onclick = () => {
  bereich = +b.dataset.m;
  document.querySelectorAll(".bereich button").forEach(x => x.classList.toggle("aktiv", +x.dataset.m === bereich));
  radarZeichnen();
});

// Zeichnen höchstens alle 60 ms, auch wenn der Sensor schneller liefert (er misst rund alle 100 ms)
let lidarGezeichnet = 0;
function lidarDaten(j) {
  lidarNr = j.nr; lidarPunkte = j.p;
  lidarKontur = j.p.slice().sort((a, b) => a[0] - b[0]);
  txt("punktzahl", j.p.length + " gültig");
  const jetzt = Date.now();
  if (jetzt - lidarGezeichnet >= 60) { lidarGezeichnet = jetzt; naechstesZeigen(); nahStand(); radarZeichnen(); }
}
// Nächstes Hindernis rundum, aus den Messpunkten der letzten Umdrehung
function naechstesZeigen() {
  let nah = null;
  for (const p of lidarPunkte) if (!nah || p[1] < nah[1]) nah = p;
  const k0 = status && status.kollision || {};
  const warn = nah ? zoneMm(nah[0] / 10, k0.warnung_mm || 300) : 0, stopp = nah ? zoneMm(nah[0] / 10, k0.stopp_mm || 150) : 0;
  if (tab !== "lidar") return;
  txt("nahwert", !nah ? "–" : nah[1] >= 1000 ? komma(nah[1] / 1000, 2) + " m" : Math.round(nah[1] / 10) + " cm");
  const grad = nah ? Math.round(((nah[0] / 10 + 540) % 360) - 180) : 0;
  txt("nahtext", !nah ? "Keine Messpunkte" : Math.abs(grad) < 8 ? "Direkt vorne" : Math.abs(grad) > 172 ? "Direkt hinten" : Math.abs(grad) + "° " + (grad > 0 ? "rechts" : "links"));
  setz($("nahtext"), "className", "state " + (nah && nah[1] < stopp ? "bad" : nah && nah[1] < warn ? "warn" : ""));
}
// Anzeige der Bildrate im Bereich LiDAR (gemessen, nicht geschätzt). Läuft nur, solange der Bereich offen ist.
let fpsBilder = 0, fpsStart = 0;
function fpsTakt(t) {
  if (tab !== "lidar") { fpsStart = 0; fpsBilder = 0; return; }
  requestAnimationFrame(fpsTakt);
  if (!fpsStart || t - fpsStart > 3000) { fpsStart = t; fpsBilder = 0; return; }
  fpsBilder++;
  if (t - fpsStart >= 1000) {
    txt("fpstag", Math.round(fpsBilder * 1000 / (t - fpsStart)) + " FPS");
    fpsBilder = 0; fpsStart = t;
  }
}

function lidarAnzeigen(s) {
  spurHolen();
  document.querySelectorAll(".lidarinfo").forEach(e => {
    txt(e, s.lidar ? String(s.lidar_hz).replace(".", ",") + " Hz" + (s.lidar_aufzeichnung ? ", Aufzeichnung" : "") : "nicht verbunden");
  });
  if (!s.lidar && lidarPunkte.length) { lidarPunkte = []; lidarKontur = []; naechstesZeigen(); nahStand(); radarZeichnen(); }
  if (tab !== "lidar") return;
  txt("aufnahme", s.lidar_aufzeichnung ? "Aufzeichnung stoppen" : "Aufzeichnung starten");
  setz($("aufnahme"), "className", "pille" + (s.lidar_aufzeichnung ? " rot" : ""));
  aus("scan", !s.lidar);
  aus("aufnahme", !s.lidar || (s.speicher_knapp && !s.lidar_aufzeichnung));
  const m = s.lidar_mittel;
  aus("mitteln", !s.lidar);
  txt("mitteln", m ? "Messung stoppen (" + m.scans + "/" + m.von + ")" : "Karte messen");
  if (s.lidar_karte) {
    txt("kartezeit", s.lidar_karte.zeit + ", " + s.lidar_karte.punkte + " Punkte");
    txt("kartestreuung", String(s.lidar_karte.streuung_mm).replace(".", ",") + " mm");
  }
}
$("scan").onclick = () => senden("/api/lidar", {aktion: "speichern"});
$("aufnahme").onclick = () => senden("/api/lidar", {aktion: status && status.lidar_aufzeichnung ? "stopp" : "start"});
$("mitteln").onclick = () => senden("/api/lidar", {aktion: status && status.lidar_mittel ? "mittel_stopp" : "mitteln"});

// ---------- Karte einer gespeicherten PDF: zwei Punkte antippen, Abstand ablesen ----------
// Messbericht und Grundriss zeichnet das Fahrzeug selbst, als Linien im Massstab. Die App liest diese Linien aus der Datei,
// darum geht das mit jeder gespeicherten PDF, auch mit alten. Koordinaten sind PDF-Punkte ab unten links auf dem Blatt.
const PT = 72 / 25.4;                        // PDF-Punkte pro mm auf dem Blatt
const plan = {karten: [], nr: 0, skala: 1, x: 0, y: 0, ganz: 1, punkte: [], zieht: -1, lauf: 0};

// Inhalt aller Seiten als Text: Querverweistabelle, Seitenbaum, gepackte Zeichenbefehle
async function pdfSeiten(puffer) {
  const b = new Uint8Array(puffer), leser = new TextDecoder("latin1"), text = (ab, n) => leser.decode(b.subarray(ab, ab + n));
  if (!text(0, 1024).includes("%PDF-")) throw new Error("Das ist keine PDF.");
  const wo = new Map(), ende = /startxref\s+(\d+)/.exec(text(Math.max(0, b.length - 1024), 1024));
  if (ende) for (const t of text(+ende[1], 2e6).matchAll(/(\d+) (\d+)\s*[\r\n]\s*((?:\d{10} \d{5} [nf]\s*)+)/g)) {
    t[3].match(/\d{10} \d{5} [nf]/g).forEach((z, i) => { if (z.endsWith("n")) wo.set(+t[1] + i, parseInt(z, 10)); });
  }
  if (!wo.size) for (const t of text(0, b.length).matchAll(/(?:^|[\r\n])(\d+) \d+ obj\b/g)) wo.set(+t[1], t.index);
  const objekt = nr => {                     // Angaben vor den Daten und wo die Daten beginnen
    const ab = wo.get(+nr), t = ab === undefined ? "" : text(ab, 40000), m = /\bstream\r?\n|\bendobj\b/.exec(t);
    return {kopf: m ? t.slice(0, m.index) : t, daten: m ? ab + m.index + m[0].length : 0};
  };
  const eins = (muster, t) => (muster.exec(t) || [])[1];
  const seiten = [];
  const sammeln = (nr, tiefe) => {
    const k = objekt(nr).kopf, kinder = eins(/\/Kids\s*\[([^\]]*)\]/, k);
    if (kinder !== undefined && tiefe < 9) for (const m of kinder.matchAll(/(\d+)\s+\d+\s+R/g)) sammeln(m[1], tiefe + 1);
    else if (/\/Contents\b/.test(k)) seiten.push(k);
  };
  let wurzel = ende && eins(/\/Root\s+(\d+)/, text(+ende[1], 2e6));
  if (!wurzel) for (const nr of wo.keys()) if (/\/Type\s*\/Catalog\b/.test(objekt(nr).kopf)) wurzel = nr;
  sammeln(eins(/\/Pages\s+(\d+)/, objekt(wurzel).kopf), 0);
  const inhalt = async nr => {
    const o = objekt(nr), l = /\/Length\s+(\d+)(\s+\d+\s+R)?/.exec(o.kopf);
    const n = l[2] ? +eins(/obj\s*(\d+)/, objekt(l[1]).kopf) : +l[1], roh = b.subarray(o.daten, o.daten + n);
    if (!/FlateDecode/.test(o.kopf)) return leser.decode(roh);
    if (!window.DecompressionStream) throw new Error("Dieser Browser ist zu alt, um die PDF zu lesen.");
    return leser.decode(await new Response(new Blob([roh]).stream().pipeThrough(new DecompressionStream("deflate"))).arrayBuffer());
  };
  const aus = [];
  for (const k of seiten) {
    const c = /\/Contents\s*(?:\[([^\]]*)\]|(\d+)\s+\d+\s+R)/.exec(k), mass = eins(/\/MediaBox\s*\[([^\]]*)\]/, k);
    const nrn = c[2] ? [c[2]] : [...c[1].matchAll(/(\d+)\s+\d+\s+R/g)].map(m => m[1]), teile = [];
    for (const nr of nrn) teile.push(await inhalt(nr));
    const [x0, y0, x1, y1] = (mass || "0 0 595.28 841.89").trim().split(/\s+/).map(Number);
    aus.push({breite: x1 - x0, hoehe: y1 - y0, inhalt: teile.join("\n")});
  }
  return aus;
}
// Zeichenbefehle einer Seite ausführen und die Karten herausholen. Eine Karte ist, was im Ausschnitt vor «Massstab 1:…» liegt,
// beim Grundriss das ganze Blatt zwischen Kopf und Fuss.
function pdfKarten(seite) {
  if (!seite.inhalt.includes("Massstab 1:")) return [];
  const karten = [], werte = [], stapel = [];
  let z = {f: "0 0 0", s: "0 0 0", w: 1, strich: [], m: [1, 0, 0, 1, 0, 0], eng: false};
  let wege = [], weg = null, ausschnitt = false, tm = [1, 0, 0, 1, 0, 0], gross = 0, schrift = "";
  const blatt = {formen: [], mass: 0};
  const ort = (x, y) => [z.m[0] * x + z.m[2] * y + z.m[4], z.m[1] * x + z.m[3] * y + z.m[5]];
  const form = (art, mehr) => {              // nach dem Massstab kommen Achsen, Legende und Text, die gehören nicht mehr dazu
    const k = karten.length ? karten[karten.length - 1] : blatt;
    if (!k.mass) k.formen.push(Object.assign({art, eng: z.eng}, mehr));
  };
  const fertig = (fuellen, ziehen) => {
    if (fuellen && wege.length) form("flaeche", {wege, farbe: z.f});
    if (ziehen && wege.length) form("linie", {wege, farbe: z.s, w: z.w, strich: z.strich});
    wege = []; weg = null; ausschnitt = false;
  };
  for (const t of seite.inhalt.match(/\((?:\\[\s\S]|[^\\()])*\)|\[[^\]]*\]|[^\s()[\]]+/g) || []) {
    if (/^[-+.\d(/[]/.test(t)) { werte.push(t); continue; }
    const v = werte.map(Number);
    switch (t) {
      case "q": stapel.push(Object.assign({}, z)); break;
      case "Q": if (stapel.length) z = stapel.pop(); break;
      case "cm": { const [a, b, c, d, e, f] = v, m = z.m; z.m = [m[0] * a + m[2] * b, m[1] * a + m[3] * b, m[0] * c + m[2] * d, m[1] * c + m[3] * d, m[0] * e + m[2] * f + m[4], m[1] * e + m[3] * f + m[5]]; break; }
      case "rg": z.f = werte.join(" "); break;
      case "RG": z.s = werte.join(" "); break;
      case "w": z.w = v[0]; break;
      case "d": z.strich = (werte[0] || "").replace(/[[\]]/g, " ").trim().split(/\s+/).filter(Boolean).map(Number); break;
      case "m": weg = [ort(v[0], v[1])]; wege.push(weg); break;
      case "l": if (weg) weg.push(ort(v[0], v[1])); break;
      case "c": if (weg) {                    // Bogen als kurze Geraden
        const a = weg[weg.length - 1], p = [ort(v[0], v[1]), ort(v[2], v[3]), ort(v[4], v[5])];
        for (let i = 1; i <= 6; i++) { const u = i / 6, n = 1 - u; weg.push([0, 1].map(k => n * n * n * a[k] + 3 * n * n * u * p[0][k] + 3 * n * u * u * p[1][k] + u * u * u * p[2][k])); }
      } break;
      case "h": if (weg) weg.push(weg[0]); break;
      case "re": { const [x, y, b, h] = v; weg = [ort(x, y), ort(x + b, y), ort(x + b, y + h), ort(x, y + h), ort(x, y)]; weg.eck = true; wege.push(weg); break; }
      case "W": case "W*": ausschnitt = true; break;
      case "n":
        if (ausschnitt && wege.length === 1 && wege[0].eck && wege[0][1][0] - wege[0][0][0] > 40 * PT) {
          karten.push({kasten: [wege[0][0][0], wege[0][0][1], wege[0][2][0], wege[0][2][1]], formen: [], mass: 0, name: ""});
          z.eng = true;
        }
        fertig(false, false); break;
      case "f": case "F": case "f*": fertig(true, false); break;
      case "S": fertig(false, true); break;
      case "s": if (weg) weg.push(weg[0]); fertig(false, true); break;
      case "B": case "B*": fertig(true, true); break;
      case "KARTE": blatt.zurueck = v; break;                 // Bemerkung in der Datei: so rechnet man vom Blatt in die Karte
      case "BT": tm = [1, 0, 0, 1, 0, 0]; break;
      case "Tf": schrift = werte[0]; gross = v[1]; break;
      case "Tm": tm = v.slice(-6); break;
      case "Tj": {
        const text = (werte[werte.length - 1] || "").slice(1, -1).replace(/\\(\d{1,3}|[\s\S])/g, (_, c) => /\d/.test(c) ? String.fromCharCode(parseInt(c, 8)) : c);
        const m = /Massstab 1:(\d+)/.exec(text), k = karten[karten.length - 1], name = /Karte ([A-Z]),/.exec(text);
        if (m && k && !k.mass) k.mass = +m[1]; else if (m && !k) blatt.mass = +m[1];
        if (name && k && k.mass && !k.name) k.name = "Karte " + name[1];
        if (k && k.mass && !k.name && text.startsWith("Grundriss mit Massen")) k.name = "Mit Massen";
        const [x, y] = ort(tm[4], tm[5]);
        form("text", {text, x, y, winkel: Math.atan2(tm[1], tm[0]), gross, fett: schrift === "/F2", farbe: z.f});
      }
    }
    werte.length = 0;
  }
  if (blatt.mass) karten.push(Object.assign(blatt, {kasten: [12 * PT, 22 * PT, seite.breite - 12 * PT, seite.hoehe - 16 * PT], name: "Grundriss"}));
  return karten.filter(k => k.mass).map(planKarte).filter(k => k.waende.length || k.messpunkte.length);
}
// Formen einer Karte sortieren: Boden, Messpunkte, Linien, Zeichen fester Grösse, Beschriftung
function planKarte({kasten, formen, mass, name, zurueck}) {
  const k = {kasten, mm: mass / PT, name, zurueck, boden: [], messpunkte: [], linien: [], zeichen: [], texte: [], waende: [], ecken: []};
  const drin = (x, y) => x > kasten[0] - PT && x < kasten[2] + PT && y > kasten[1] - PT && y < kasten[3] + PT;
  const farbe = f => "rgb(" + f.split(" ").map(w => Math.round(w * 255)).join(",") + ")";
  const dunkel = f => f.split(" ").every(w => w < 0.15);
  let letztes = null;
  const zeichen = (x, y) => {                // was um dieselbe Stelle gezeichnet ist, gehört zusammen (Kreis mit Nummer)
    if (!letztes || Math.hypot(letztes.x - x, letztes.y - y) > 2 * PT) k.zeichen.push(letztes = {x, y, teile: []});
    return letztes;
  };
  for (const f of formen) {
    if (f.art === "text") {
      if (!drin(f.x, f.y) || !f.text.trim()) continue;
      const t = Object.assign({}, f, {farbe: farbe(f.farbe)}), c = Math.cos(f.winkel), q = Math.sin(f.winkel);
      // Mitte der Schrift: Auf dem Bildschirm ist sie anders gross als auf dem Papier
      const b = [...f.text].reduce((a, z) => a + (/[ ,.:]/.test(z) ? 0.28 : z === "m" ? 0.83 : /[A-Z]/.test(z) ? 0.67 : 0.55), 0) * f.gross / 2, h = 0.35 * f.gross;
      t.x += b * c - h * q; t.y += b * q + h * c;
      if (f.text.length < 3 && letztes && Math.hypot(letztes.x - t.x, letztes.y - t.y) < 1.8 * PT) letztes.teile.push(t); else k.texte.push(t);
      continue;
    }
    if (f.art === "flaeche" && f.farbe === "1 1 1" && f.wege.every(w => w.length < 6)) continue;             // weisser Grund einer Beschriftung
    const xs = f.wege.flat().map(p => p[0]), ys = f.wege.flat().map(p => p[1]);
    const x0 = xs.reduce((a, b) => Math.min(a, b)), x1 = xs.reduce((a, b) => Math.max(a, b)), y0 = ys.reduce((a, b) => Math.min(a, b)), y1 = ys.reduce((a, b) => Math.max(a, b));
    const klein = Math.max(x1 - x0, y1 - y0) < 8 * PT, g = {wege: f.wege, farbe: farbe(f.farbe), w: f.w, strich: f.strich, eng: f.eng, flaeche: f.art === "flaeche"};
    if (g.flaeche && f.wege.every(w => w.eck && w[2][0] - w[0][0] < 0.7 * PT)) {
      for (const w of f.wege) { const x = (w[0][0] + w[2][0]) / 2, y = (w[0][1] + w[2][1]) / 2; if (drin(x, y)) k.messpunkte.push([x, y]); }
    } else if (!drin((x0 + x1) / 2, (y0 + y1) / 2) && !f.eng) continue;
    else if (klein && (g.flaeche || f.wege.some(w => w.length > 9))) zeichen((x0 + x1) / 2, (y0 + y1) / 2).teile.push(g);
    else if (g.flaeche) k.boden.push(g);
    else {
      g.wand = dunkel(f.farbe) && f.w > 0.55 * PT && f.wege.every(w => w.length === 2);
      k.linien.push(g);
      if (g.wand) for (const [a, b] of f.wege) if (drin(...a) || drin(...b)) k.waende.push([a, b]);
    }
  }
  // Raumecken: wo sich zwei Wände treffen oder verlängert höchstens 30 cm daneben treffen würden
  const nah = 300 / k.mm;
  k.waende.forEach(([a, b], i) => k.waende.slice(i + 1).forEach(([c, d]) => {
    const r = [b[0] - a[0], b[1] - a[1]], s = [d[0] - c[0], d[1] - c[1]], n = r[0] * s[1] - r[1] * s[0];
    if (Math.abs(n) < 0.25 * Math.hypot(...r) * Math.hypot(...s)) return;
    const u = ((c[0] - a[0]) * s[1] - (c[1] - a[1]) * s[0]) / n, p = [a[0] + u * r[0], a[1] + u * r[1]];
    if (planLot(p, [a, b]).weit <= nah && planLot(p, [c, d]).weit <= nah) k.ecken.push(p);
  }));
  const alle = k.waende.flat().concat(k.messpunkte, k.zeichen.map(q => [q.x, q.y]), k.linien.filter(g => !g.wand).flatMap(g => g.wege.flat())).filter(p => drin(...p));
  k.rahmen = [0, 1].map(i => alle.reduce((a, p) => Math.min(a, p[i]), 1e9)).concat([0, 1].map(i => alle.reduce((a, p) => Math.max(a, p[i]), -1e9)));
  // Raummasse stehen an ihrer Masslinie: Daran dürfen sie ausweichen, wo es eng ist
  for (const t of k.texte) if (t.fett) for (const g of k.linien) if (!g.wand && g.farbe === t.farbe) for (const w of g.wege) {
    const x = w[w.length - 1][0] - w[0][0], y = w[w.length - 1][1] - w[0][1], l = Math.hypot(x, y);
    if (w.length === 2 && Math.abs(x * Math.sin(t.winkel) - y * Math.cos(t.winkel)) < 0.05 * l && planLot([t.x, t.y], w).weit < 5 * PT) t.lang = Math.max(t.lang || 0, l);
  }
  const eigen = t => /^M\d/.test(t.text);     // wo es eng wird, gewinnt das Wichtigere: eigene Masse, Raummasse, von Wand zu Wand, Wandlängen
  k.texte.sort((a, b) => (eigen(b) - eigen(a)) || (b.fett - a.fett) || (b.gross - a.gross));
  return k;
}
// Nächster Punkt auf der Strecke a–b, dazu der Fusspunkt auf der ganzen Geraden
function planLot(p, [a, b]) {
  const r = [b[0] - a[0], b[1] - a[1]], l = r[0] * r[0] + r[1] * r[1] || 1, u = ((p[0] - a[0]) * r[0] + (p[1] - a[1]) * r[1]) / l;
  const auf = t => [a[0] + t * r[0], a[1] + t * r[1]], q = auf(Math.max(0, Math.min(1, u)));
  return {punkt: q, weit: Math.hypot(p[0] - q[0], p[1] - q[1]), u};
}

const planBild = () => $("plankarte").getContext("2d");
const planAuf = ([x, y]) => [(x - plan.x) * plan.skala, (plan.y - y) * plan.skala];             // Blatt -> Bildschirm
const planZu = (x, y) => [plan.x + x / plan.skala, plan.y - y / plan.skala];
function planGanz() {
  const k = plan.karten[plan.nr], c = $("plankarte"), b = c.clientWidth, h = c.clientHeight;
  if (!k || !b || !h) return;
  const [x0, y0, x1, y1] = k.rahmen, rand = Math.min(28, Math.min(b, h) * 0.07), unten = Math.max(rand, 40);      // unten steht der Massstab
  plan.ganz = plan.skala = Math.min((b - 2 * rand) / Math.max(1, x1 - x0), (h - rand - unten) / Math.max(1, y1 - y0));
  plan.x = (x0 + x1) / 2 - b / 2 / plan.skala; plan.y = (y0 + y1) / 2 + (h + rand - unten) / 2 / plan.skala;
  planPlanen();
}
// Zoomen um eine Stelle auf dem Bildschirm, bis 1 mm in Wirklichkeit 1 Pixel ist
function planZoom(faktor, x, y) {
  const fest = planZu(x, y), k = plan.karten[plan.nr];
  plan.skala = Math.max(plan.ganz * 0.7, Math.min(Math.max(plan.ganz * 4, k.mm), plan.skala * faktor));
  plan.x = fest[0] - x / plan.skala; plan.y = fest[1] + y / plan.skala;
}
let planGeplant = false;
function planPlanen() {
  if (planGeplant) return;
  planGeplant = true;
  requestAnimationFrame(() => { planGeplant = false; planMalen(); });
}
// Linien, Punkte und Zeichen werden beim Zoomen nur wenig dicker, sonst verdecken sie, was man messen will
function planInhalt(rc, k, s, ox, oy) {
  const X = x => (x - ox) * s, Y = y => (oy - y) * s, dick = plan.ganz * Math.min(1.8, Math.pow(Math.max(1, s / plan.ganz), 0.3)), mm = PT * dick;
  const zug = wege => { rc.beginPath(); for (const w of wege) w.forEach((p, i) => i ? rc.lineTo(X(p[0]), Y(p[1])) : rc.moveTo(X(p[0]), Y(p[1]))); };
  rc.save();
  rc.beginPath(); rc.rect(X(k.kasten[0]), Y(k.kasten[3]), (k.kasten[2] - k.kasten[0]) * s, (k.kasten[3] - k.kasten[1]) * s); rc.clip();
  for (const g of k.boden) { zug(g.wege); rc.fillStyle = g.farbe; rc.fill(); }
  rc.restore();
  const p = Math.max(2, 0.34 * mm);
  rc.fillStyle = "#8d939b";
  for (const [x, y] of k.messpunkte) rc.fillRect(X(x) - p / 2, Y(y) - p / 2, p, p);
  rc.lineCap = rc.lineJoin = "round";
  for (const g of k.linien) {
    zug(g.wege);
    rc.strokeStyle = g.farbe; rc.lineWidth = Math.max(g.wand ? 2.5 : g.w > 0.5 * PT ? 2 : 1, g.w * dick); rc.setLineDash((g.strich || []).map(w => w * dick)); rc.stroke();
  }
  rc.setLineDash([]);
  const belegt = [], zeichen = k.zeichen.map(q => [X(q.x) - 6, Y(q.y) - 6, X(q.x) + 6, Y(q.y) + 6]);
  const text = (t, x, y) => {                // nur wo Platz ist: beim Heranzoomen kommen mehr Masse dazu, zuletzt die Länge jeder Wand
    if (!t.fett && t.gross * s < 5 * (plan.ganz > 1.2 ? 1.4 : 1)) return;
    const eigen = /^M\d/.test(t.text), g = Math.max(11, Math.min(20, t.gross * dick)), c = Math.abs(Math.cos(t.winkel)), q = Math.abs(Math.sin(t.winkel));
    rc.font = (t.fett ? "600 " : "") + g + "px system-ui, sans-serif";
    const b = rc.measureText(t.text).width / 2 + 2, u = b * c + 0.6 * g * q, v = b * q + 0.6 * g * c, zu = eigen ? belegt : belegt.concat(zeichen);
    let r = null;
    for (let n = 0; !r && n * 6 <= Math.max(0, eigen ? 0 : (t.lang || 0) * s / 2 - b); n++) {          // 0, 12, -12, 24 ... Pixel der Masslinie entlang
      const a = (n % 2 ? 12 : -12) * Math.ceil(n / 2), px = x + a * Math.cos(t.winkel), py = y - a * Math.sin(t.winkel), e = [px - u, py - v, px + u, py + v];
      if (!zu.some(w => e[0] < w[2] && e[2] > w[0] && e[1] < w[3] && e[3] > w[1])) { r = e; x = px; y = py; }
    }
    if (!r) return;
    belegt.push(r);
    rc.save(); rc.translate(x, y); rc.rotate(-t.winkel); rc.textAlign = "center"; rc.textBaseline = "middle";
    rc.strokeStyle = "rgba(255,255,255,.9)"; rc.lineWidth = 4; rc.strokeText(t.text, 0, 0); rc.fillStyle = t.farbe; rc.fillText(t.text, 0, 0); rc.restore();
  };
  for (const q of k.zeichen) {
    const m = Math.max(dick, 5.5 / (2 * PT)), px = X(q.x), py = Y(q.y);
    for (const t of q.teile) {
      if (t.art === "text") {
        rc.font = "600 " + t.gross * m + "px system-ui, sans-serif"; rc.fillStyle = t.farbe; rc.textAlign = "center"; rc.textBaseline = "middle";
        rc.fillText(t.text, px, py); rc.textAlign = "start"; rc.textBaseline = "alphabetic"; continue;
      }
      rc.beginPath(); for (const w of t.wege) w.forEach((e, i) => { const x = px + (e[0] - q.x) * m, y = py - (e[1] - q.y) * m; i ? rc.lineTo(x, y) : rc.moveTo(x, y); });
      if (t.flaeche) { rc.fillStyle = t.farbe; rc.fill(); } else { rc.strokeStyle = t.farbe; rc.lineWidth = Math.max(1.5, t.w * m); rc.stroke(); }
    }
  }
  for (const t of k.texte) text(t, X(t.x), Y(t.y));
}
const PLANFARBE = "#087f45";
function planMessung(rc, auf) {
  const p = plan.punkte.map(q => auf(q.p));
  rc.lineCap = "round";
  if (p.length === 2) for (const [farbe, w] of [["#fff", 7], [PLANFARBE, 3]]) {
    rc.strokeStyle = farbe; rc.lineWidth = w; rc.beginPath(); rc.moveTo(...p[0]); rc.lineTo(...p[1]); rc.stroke();
  }
  for (const [x, y] of p) {
    for (const [farbe, w] of [["#fff", 7], [PLANFARBE, 3]]) { rc.strokeStyle = farbe; rc.lineWidth = w; rc.beginPath(); rc.arc(x, y, 9, 0, 2 * Math.PI); rc.stroke(); }
    rc.fillStyle = PLANFARBE; rc.beginPath(); rc.arc(x, y, 2.5, 0, 2 * Math.PI); rc.fill();
  }
  return p;
}
function planMalen() {
  const c = $("plankarte"), rc = planBild(), d = Math.min(3, window.devicePixelRatio || 1), b = c.clientWidth, h = c.clientHeight, k = plan.karten[plan.nr];
  if (!b || !h) return;
  if (c.width !== Math.round(b * d) || c.height !== Math.round(h * d)) { c.width = Math.round(b * d); c.height = Math.round(h * d); }
  rc.setTransform(d, 0, 0, d, 0, 0);
  rc.fillStyle = "#fff"; rc.fillRect(0, 0, b, h);
  if (!k) return;
  planInhalt(rc, k, plan.skala, plan.x, plan.y);
  const p = planMessung(rc, planAuf);
  // Massstab unten links
  const schritt = [0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50].find(m => m * 1000 / k.mm * plan.skala > 40) || 100, lang = schritt * 1000 / k.mm * plan.skala;
  rc.fillStyle = "rgba(255,255,255,.85)"; rc.fillRect(8, h - 38, lang + 16, 32);
  rc.strokeStyle = "#111"; rc.lineWidth = 2; rc.beginPath(); rc.moveTo(16, h - 18); rc.lineTo(16, h - 13); rc.lineTo(16 + lang, h - 13); rc.lineTo(16 + lang, h - 18); rc.stroke();
  rc.fillStyle = "#111"; rc.font = "600 12px system-ui, sans-serif"; rc.fillText(schritt < 1 ? Math.round(schritt * 100) + " cm" : schritt + " m", 16, h - 22);
  if (p.length === 2) {                      // Abstand neben die Linie schreiben, immer innerhalb des Bilds
    const text = planText(), lx = p[1][0] - p[0][0], ly = p[1][1] - p[0][1], l = Math.hypot(lx, ly) || 1;
    rc.font = "700 16px system-ui, sans-serif";
    const w = rc.measureText(text).width + 20, seite = lx * ly > 0 ? 1 : -1, weg = 24 + Math.abs(ly) / l * (w / 2 - 6);
    const x = Math.max(6 + w / 2, Math.min(b - 6 - w / 2, (p[0][0] + p[1][0]) / 2 + seite * ly / l * weg)), y = Math.max(20, Math.min(h - 20, (p[0][1] + p[1][1]) / 2 - seite * lx / l * weg));
    rc.fillStyle = "#111"; rc.beginPath(); if (rc.roundRect) rc.roundRect(x - w / 2, y - 14, w, 28, 14); else rc.rect(x - w / 2, y - 14, w, 28); rc.fill();
    rc.fillStyle = "#fff"; rc.textAlign = "center"; rc.textBaseline = "middle"; rc.fillText(text, x, y + 1); rc.textAlign = "start"; rc.textBaseline = "alphabetic";
  }
  if (plan.zieht >= 0 && plan.punkte[plan.zieht]) {         // Lupe über dem Finger
    const ziel = plan.punkte[plan.zieht].p, [x, y] = planAuf(ziel), r = Math.min(64, b / 5), mx = Math.max(r + 6, Math.min(b - r - 6, x)), my = y > 2 * r + 60 ? y - r - 48 : Math.min(h - r - 6, y + r + 56), s = plan.skala * 2.5;
    rc.save(); rc.beginPath(); rc.arc(mx, my, r, 0, 2 * Math.PI); rc.clip();
    rc.fillStyle = "#fff"; rc.fillRect(mx - r, my - r, 2 * r, 2 * r); rc.translate(mx, my);
    planInhalt(rc, k, s, ziel[0], ziel[1]);
    rc.strokeStyle = PLANFARBE; rc.lineWidth = 1.5; rc.beginPath(); for (const [a, e] of [[-r, -6], [6, r]]) { rc.moveTo(a, 0); rc.lineTo(e, 0); rc.moveTo(0, a); rc.lineTo(0, e); } rc.stroke();
    rc.restore(); rc.strokeStyle = "#111"; rc.lineWidth = 2; rc.beginPath(); rc.arc(mx, my, r, 0, 2 * Math.PI); rc.stroke();
  }
}
const planText = () => {
  const [a, b] = plan.punkte.map(q => q.p);
  return komma(Math.hypot(a[0] - b[0], a[1] - b[1]) * plan.karten[plan.nr].mm / 1000, 2) + " m";
};
// Einrasten: zuerst auf eine Ecke, dann auf eine Wand (beim zweiten Punkt rechtwinklig, wenn man ungefähr dort tippt), dann auf einen Messpunkt
function planRasten(x, y, r, erster) {
  const k = plan.karten[plan.nr], p = planZu(x, y), weit = r / plan.skala, fern = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
  const besetzt = q => erster && fern(q, erster) * plan.skala < 10;                  // dort liegt schon der andere Punkt
  const naechster = (liste, grenze) => { let beste = null, d = grenze; for (const q of liste) { const e = fern(q, p); if (e < d && !besetzt(q)) { d = e; beste = q; } } return beste; };
  const ecke = naechster(k.ecken, weit);
  if (ecke) return {p: ecke, art: "Ecke"};
  let wand = null, d = weit;
  for (const w of k.waende) { const l = planLot(p, w), e = l.weit + (besetzt(l.punkt) ? weit / 2 : 0); if (e < d) { d = e; wand = w; } }   // in engen Gängen lieber die Wand gegenüber
  if (wand) {
    if (erster) {
      const f = planLot(erster, wand);
      if (f.u >= 0 && f.u <= 1 && f.weit * k.mm > 50 && fern(f.punkt, p) < 1.6 * weit) return {p: f.punkt, art: "rechtwinklig zur Wand"};
    }
    return {p: naechster(wand, weit * 0.6) || planLot(p, wand).punkt, art: "Wand"};
  }
  const m = naechster(k.messpunkte, weit * 0.7);
  return m ? {p: m, art: "Messpunkt"} : {p, art: "frei"};
}
function planStand() {
  const n = plan.punkte.length, k = plan.karten[plan.nr], da = !!k;
  // Der Bericht zeichnet Messpunkte in einem Raster von 0,3 mm auf dem Blatt, Wände und Grundriss sind genau
  const grob = da && k.name !== "Grundriss" && plan.punkte.some(q => q.art === "Messpunkt") ? Math.round(0.15 * k.mm * PT / 10) : 0;
  txt("planwert", n === 2 ? planText() : "–");
  txt("planhilfe", !da ? "" : n === 0 ? "Ersten Punkt antippen. Er rastet an Wänden und Ecken ein." : n === 1 ? "Zweiten Punkt antippen." :
    (grob > 1 ? "Messpunkte sind in dieser Karte auf " + grob + " cm genau. " : plan.punkte[1].art.startsWith("recht") ? "Rechtwinklig zur Wand. " : "Nochmals tippen beginnt neu. ") + "Punkte lassen sich verschieben.");
  aus("planneu", n === 0); aus("planganz", !da); aus("planmerken", n !== 2 || plan.speichert);
  planPlanen();
}
function planWaehlen(nr) {
  plan.nr = nr; plan.punkte = []; plan.zieht = -1;
  [...$("planwahl").children].forEach((b, i) => { b.classList.toggle("aktiv", i === nr); b.setAttribute("aria-pressed", i === nr); });
  planGanz(); planStand();
}
async function planHolen(quelle) {
  const a = await fetch(quelle, {cache: "no-store", warten: 180000}).catch(() => null);     // warten gilt im Fernmodus
  if (!a || !a.ok) throw new Error(a && a.status === 404 ? "Diese PDF gibt es auf dem Fahrzeug nicht mehr." : "PDF nicht geladen. Verbindung zum Fahrzeug prüfen.");
  return a.arrayBuffer();
}
// quelle: Adresse auf dem Fahrzeug oder eine Datei von diesem Gerät. ziel: Karte eines Einsatzes, dort lassen sich Masse speichern
async function planOeffnen(quelle, name, ziel) {
  const lauf = ++plan.lauf, vomPi = typeof quelle === "string", leer = text => { txt("planleer", text); zeig("planleer", !!text); };
  plan.karten = []; plan.punkte = []; plan.zieht = -1; plan.ziel = ziel || null; plan.quelle = quelle; plan.speichert = false;
  zeig("planmerken", !!ziel); planMasseZeigen();
  txt("planname", name); $("planwahl").textContent = ""; zeig("planwahl", false);
  zeig("planpdf", vomPi); if (vomPi) $("planpdf").href = quelle + "?ansicht=1";
  leer("Karte wird geladen …"); $("planblatt").hidden = false; planStand();
  try {
    const daten = vomPi ? await planHolen(quelle) : await quelle.arrayBuffer();
    const karten = (await pdfSeiten(daten)).flatMap(pdfKarten);
    if (lauf !== plan.lauf) return;
    if (!karten.length) throw new Error("In dieser PDF ist keine Karte mit Massstab. Messen geht in den Messberichten und Grundrissen des Fahrzeugs.");
    plan.karten = karten;
    if (karten.length > 1) {
      $("planwahl").append(...karten.map((k, i) => { const b = document.createElement("button"); b.textContent = k.name || (i ? "Karte " + (i + 1) : "Ganze Fahrt"); b.onclick = () => planWaehlen(i); return b; }));
      zeig("planwahl", true);
    }
    leer(""); planWaehlen(0);
  } catch (e) {
    if (lauf === plan.lauf) { leer(e instanceof TypeError || e instanceof RangeError ? "Diese PDF lässt sich nicht lesen. Bitte die Originaldatei vom Fahrzeug nehmen." : e.message); planStand(); }
  }
}
// Gespeicherte Masse einer Karte: M1 2,31 m. Antippen und nochmals antippen löscht eines
function planMasseZeigen() {
  const ziel = $("planmasse"), liste = plan.ziel ? plan.ziel.masse : [];
  ziel.textContent = "";
  for (const m of liste) {
    const b = document.createElement("button"), text = "M" + m.nr + "  " + komma(m.mm / 1000, 2) + " m"; b.type = "button"; b.className = "pille"; b.textContent = text;
    b.setAttribute("aria-label", "Mass " + m.nr + " löschen");
    b.onclick = () => {
      if (b.dataset.sicher) { planSpeichern({aktion: "mass_loeschen", nummer: m.nr}, "M" + m.nr + " gelöscht."); return; }
      b.dataset.sicher = "1"; b.textContent = "M" + m.nr + " löschen?"; b.classList.add("rot");
      setTimeout(() => { delete b.dataset.sicher; b.textContent = text; b.classList.remove("rot"); }, 3000);
    };
    ziel.append(b);
  }
  zeig("planmasse", liste.length > 0);
}
async function planSpeichern(daten, meldung) {
  const ziel = plan.ziel, lauf = plan.lauf;
  plan.speichert = true; planStand();
  const ok = await apiFehler("/api/einsatz", Object.assign({id: ziel.einsatz, karte: ziel.karte}, daten));
  plan.speichert = false;
  if (ok) {
    if (daten.aktion === "mass") plan.punkte = [];
    try {                                                         // Karte neu holen, das Mass ist jetzt eingezeichnet. Ausschnitt und Zoom bleiben
      const e = await (await fetch("/api/einsatz?id=" + encodeURIComponent(ziel.einsatz), {cache: "no-store"})).json();
      const karte = e.kartenliste.find(k => k.id === ziel.karte);
      ziel.masse = karte ? karte.masse : [];
      const neu = (await pdfSeiten(await planHolen(plan.quelle))).flatMap(pdfKarten);
      if (lauf !== plan.lauf) return;
      if (neu.length) plan.karten = neu;
      if (offenerEinsatz && offenerEinsatz.id === e.id) { offenerEinsatz = e; einsatzKartenZeigen(e); }
    } catch (e) {}
    planMasseZeigen(); txt("planhilfe", meldung);
  }
  aus("planmerken", plan.punkte.length !== 2); aus("planneu", plan.punkte.length === 0);
  if (!plan.punkte.length) txt("planwert", "–");
  planPlanen();
}
$("planmerken").onclick = () => {
  const k = plan.karten[plan.nr], z = k && k.zurueck;
  if (!z || plan.punkte.length !== 2) return;
  const [a, b] = plan.punkte.map(q => [z[0] * q.p[0] + z[1] * q.p[1] + z[4], z[2] * q.p[0] + z[3] * q.p[1] + z[5]]);
  planSpeichern({aktion: "mass", x1: a[0], y1: a[1], x2: b[0], y2: b[1]}, "Gespeichert. Das Mass steht jetzt im Einsatzbericht.");
};
$("planzu").onclick = () => { $("planblatt").hidden = true; plan.lauf++; };
$("planneu").onclick = () => { plan.punkte = []; planStand(); };
$("planganz").onclick = planGanz;
$("plandatei").onchange = e => { const d = e.target.files[0]; e.target.value = ""; if (d) planOeffnen(d, d.name.replace(/\.pdf$/i, "")); };
function planKnopf(url, name, ziel) {
  const b = document.createElement("button"); b.type = "button"; b.className = "pille"; b.textContent = "Messen";
  b.setAttribute("aria-label", "In der Karte von " + name + " messen"); b.onclick = () => planOeffnen(url, name, ziel);
  return b;
}
{ // Antippen setzt einen Punkt, ein Punkt lässt sich ziehen, ein Finger verschiebt die Karte, zwei Finger oder das Mausrad zoomen
  const c = $("plankarte"), finger = new Map();
  let bewegt = 0, zwei = false;
  const stelle = e => { const r = c.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  const griff = e => e.pointerType === "mouse" ? 14 : 26;                // Pixel, so weit rastet ein Tipp ein
  const setzen = (i, [x, y], weit) => { plan.punkte[i] = planRasten(x, y, weit, i === 1 ? plan.punkte[0].p : plan.punkte[1] && plan.punkte[1].p); planStand(); };
  c.addEventListener("pointerdown", e => {
    if (!plan.karten.length || e.button > 0) return;
    e.preventDefault(); c.setPointerCapture(e.pointerId);
    const p = stelle(e); finger.set(e.pointerId, p);
    if (finger.size > 1) { zwei = true; plan.zieht = -1; planPlanen(); return; }
    bewegt = 0; zwei = false;
    plan.zieht = -1; let nah = griff(e) + 6;
    plan.punkte.forEach((q, i) => { const [x, y] = planAuf(q.p), d = Math.hypot(x - p[0], y - p[1]); if (d < nah) { nah = d; plan.zieht = i; } });
  });
  c.addEventListener("pointermove", e => {
    const alt = finger.get(e.pointerId);
    if (!alt) return;
    const neu = stelle(e);
    if (finger.size === 2) {
      const andere = [...finger].find(([id]) => id !== e.pointerId)[1];
      const vor = Math.hypot(alt[0] - andere[0], alt[1] - andere[1]) || 1, nach = Math.hypot(neu[0] - andere[0], neu[1] - andere[1]) || 1;
      plan.x -= (neu[0] - alt[0]) / 2 / plan.skala; plan.y += (neu[1] - alt[1]) / 2 / plan.skala;
      planZoom(nach / vor, (neu[0] + andere[0]) / 2, (neu[1] + andere[1]) / 2); planPlanen();
    } else if (finger.size === 1 && !zwei) {
      bewegt += Math.hypot(neu[0] - alt[0], neu[1] - alt[1]);
      if (bewegt > 6 && plan.zieht >= 0) setzen(plan.zieht, neu, griff(e) / 2);      // die Lupe hilft beim Zielen
      else if (bewegt > 6) { plan.x -= (neu[0] - alt[0]) / plan.skala; plan.y += (neu[1] - alt[1]) / plan.skala; planPlanen(); }
    }
    finger.set(e.pointerId, neu);
  });
  const ende = e => {
    if (!finger.delete(e.pointerId) || finger.size) return;
    const zog = plan.zieht, p = stelle(e), einer = plan.punkte.length === 1 && planAuf(plan.punkte[0].p); plan.zieht = -1;
    if (e.type === "pointerup" && !zwei && bewegt <= 6 && (zog < 0 || (einer && Math.hypot(einer[0] - p[0], einer[1] - p[1]) > 6))) {      // auch dicht neben dem ersten Punkt
      if (plan.punkte.length === 2) plan.punkte = [];
      setzen(plan.punkte.length, p, griff(e));
    }
    planPlanen();
  };
  c.addEventListener("pointerup", ende); c.addEventListener("pointercancel", ende);
  c.addEventListener("wheel", e => { if (!plan.karten.length) return; e.preventDefault(); planZoom(Math.exp(-Math.max(-120, Math.min(120, e.deltaY)) * 0.0022), ...stelle(e)); planPlanen(); }, {passive: false});
  // Neue Grösse (Handy gedreht): Bildmitte und Zoom behalten, vorher ganz sichtbar bleibt ganz sichtbar
  let b0 = 0, h0 = 0;
  new ResizeObserver(() => {
    const b = c.clientWidth, h = c.clientHeight, war = Math.abs(plan.skala / plan.ganz - 1) < 0.01;
    if (!b || !h || (b === b0 && h === h0)) return;
    const mitte = planZu(b0 / 2, h0 / 2), alt = plan.skala; b0 = b; h0 = h;
    planGanz();
    if (!war && plan.karten.length) { plan.skala = alt; plan.x = mitte[0] - b / 2 / alt; plan.y = mitte[1] + h / 2 / alt; }
    planPlanen();
  }).observe(c);
}

// ---------- Letzte Ereignisse ----------
let letzteEreignisse = [];
function ereignisseZeigen() {
  if (tab !== "einstellungen") return;
  const ziel = $("ereignisse");
  if (gleich(ziel, letzteEreignisse)) return;
  ziel.textContent = "";
  for (const e of letzteEreignisse) {
    const z = document.createElement("div"); z.className = "ereignis";
    const t = document.createElement("time"); t.textContent = e.zeit;
    const x = document.createElement("div"); x.textContent = e.text; x.title = e.text;
    const l = document.createElement("span"); l.className = "etikett " + e.stufe; l.textContent = e.art;
    z.append(t, x, l); ziel.append(z);
  }
}
const ereignisseHolen = () => {};      // kommt über den Ereignisstrom

// ---------- CPU Verlauf ----------
let cpuWerte = [];
const SVGNS = "http://www.w3.org/2000/svg";
function cpuZeichnen() {
  const svg = $("cpusvg"); svg.textContent = "";
  if (!cpuWerte.length) { $("cpubereich").textContent = "keine Daten"; return; }
  const lo = Math.floor(Math.min(...cpuWerte) - 2), hi = Math.ceil(Math.max(...cpuWerte) + 2);
  const X = i => 300 - (cpuWerte.length - 1 - i) * 300 / 59, Y = v => 104 - (v - lo) / (hi - lo) * 96;
  const pfad = cpuWerte.map((v, i) => X(i).toFixed(1) + "," + Y(v).toFixed(1)).join(" ");
  const flaecheCpu = document.createElementNS(SVGNS, "polygon");
  flaecheCpu.setAttribute("points", X(0).toFixed(1) + ",112 " + pfad + " 300,112");
  flaecheCpu.setAttribute("fill", "#222");
  const linie = document.createElementNS(SVGNS, "polyline");
  linie.setAttribute("points", pfad);
  linie.setAttribute("fill", "none"); linie.setAttribute("stroke", "#fff");
  linie.setAttribute("stroke-width", "2"); linie.setAttribute("vector-effect", "non-scaling-stroke");
  svg.append(flaecheCpu, linie);
  $("cpubereich").textContent = lo + " bis " + hi + " °C";
}
$("verlauf").addEventListener("pointermove", e => {
  if (!cpuWerte.length) return;
  const r = $("verlauf").getBoundingClientRect(), x = e.clientX - r.left;
  const zurueck = Math.round((r.width - x) / r.width * 59), i = cpuWerte.length - 1 - zurueck;
  if (i < 0) { $("cpuzeiger").hidden = true; return; }
  $("cpuzeiger").hidden = false;
  $("cpuzeiger").textContent = cpuWerte[i] + " °C, vor " + (zurueck * 5) + " s";
  $("cpuzeiger").style.left = Math.min(x, r.width - 130) + "px";
});
$("verlauf").addEventListener("pointerleave", () => $("cpuzeiger").hidden = true);

// ---------- Daten und Einstellungen ----------
async function dateienHolen() {
  try {
    const liste = await (await fetch("/api/daten", {cache: "no-store"})).json();
    const ziel = $("dateien");
    if (gleich(ziel, liste)) { einsaetzeHolen(); return; }
    ziel.textContent = "";
    const zeilen = dateiZeilen(liste, "/daten/", "/daten/vorschau/");
    $("dateianzahl").textContent = mehrzahl(zeilen.length, "Eintrag", "Einträge");
    ziel.append(...zeilen);
  } catch (e) {}
  einsaetzeHolen();
}
// Lange Namen: Auslassung in der Mitte, damit Anfang und Endung lesbar bleiben
function nameKurz(name, platz = 26) {
  if (name.length <= platz) return name;
  const hinten = 8, vorne = platz - hinten - 1;
  return name.slice(0, vorne) + "…" + name.slice(-hinten);
}
function groesseText(kb) {
  if (kb < 1) return "< 1 kB";
  return kb < 1024 ? kb + " kB" : komma(kb / 1024) + " MB";
}
// Voller Name beim langen Drücken, auf dem Laptop als Tooltip
function langDruck(el, text) {
  el.title = text;
  let t = null;
  el.addEventListener("pointerdown", () => {
    t = setTimeout(() => {
      const r = el.getBoundingClientRect(), f = $("etikettfeld");
      f.textContent = text; f.hidden = false;
      f.style.left = Math.max(8, Math.min(innerWidth - f.offsetWidth - 8, r.left)) + "px";
      f.style.top = Math.max(8, r.top - f.offsetHeight - 8) + "px";
      setTimeout(() => f.hidden = true, 2500);
    }, 500);
  });
  ["pointerup", "pointercancel", "pointerleave"].forEach(n => el.addEventListener(n, () => clearTimeout(t)));
}
// Was zusammengehört (Karte als Bild, CAD und Tabelle, Messbericht mit Werten), steht in einer Zeile
const DATEI_ARTEN = [[/^raumkarte_/, () => "Karte, Raum selbst erfasst"], [/^bericht_\d+_\d+_/, n => "Messbericht, " + n.replace(/^bericht_\d+_\d+_/, "").replace(/-/g, " ")],
                     [/^lidar_gesamtkarte/, () => "Gesamtkarte, letzter Stand"], [/^lidar_karte_/, () => "LiDAR-Karte"], [/^lidar_scan_/, () => "LiDAR-Scan"]];
const DATEI_FOLGE = ["pdf", "png", "svg", "dxf", "csv", "json"];
function dateiGruppe(stamm, dateien, titel, basis, vorschau) {
  const nach = Object.fromEntries(dateien.map(d => [d.name.slice(stamm.length + 1), d])), z = document.createElement("div"); z.className = "datei gruppe"; z.dataset.name = stamm;
  if (nach.png) { const i = document.createElement("img"); i.loading = "lazy"; i.alt = ""; i.src = vorschau + encodeURIComponent(nach.png.name); z.append(i); z.classList.add("mitbild"); }
  const n = document.createElement("div"), t = document.createElement("div"), k = document.createElement("div"); t.className = "dateiname"; t.textContent = titel; langDruck(t, stamm);
  const m = /(\d{4})(\d\d)(\d\d)_(\d\d)(\d\d)/.exec(stamm);
  k.className = "klein"; k.textContent = (m ? m[3] + "." + m[2] + "." + m[1] + ", " + m[4] + ":" + m[5] : dateien[0].zeit || "") + ", " + groesseText(dateien.reduce((a, d) => a + d.kb, 0));
  n.append(t, k);
  const links = document.createElement("div"); links.className = "dateilinks";
  if (nach.pdf) links.append(planKnopf(basis + encodeURIComponent(nach.pdf.name), titel));
  else if (/^raumkarte_/.test(stamm) && nach.csv) links.append(planKnopf(basis + "plan/" + encodeURIComponent(stamm) + ".pdf", titel));
  for (const endung of DATEI_FOLGE) if (nach[endung]) {
    const a = document.createElement("a"); a.className = "pille"; a.href = basis + encodeURIComponent(nach[endung].name) + (endung === "pdf" ? "?ansicht=1" : ""); a.textContent = endung.toUpperCase();
    if (endung === "pdf") { a.target = "_blank"; a.rel = "noopener"; }
    a.setAttribute("aria-label", nach[endung].name + (endung === "pdf" ? " öffnen" : " laden")); links.append(a);
  }
  z.append(n, links);
  return z;
}
// Ein Eintrag pro Foto: Original als zweiter Download, nicht als eigene Zeile
function dateiZeilen(liste, basis, vorschau) {
  const namen = new Set(liste.map(d => d.name));
  const zeilen = [], gruppen = new Map();
  for (const d of liste) {
    const m = /^(.+)\.(pdf|png|svg|dxf|csv|json)$/.exec(d.name);
    if (m && DATEI_ARTEN.some(([muster]) => muster.test(d.name))) gruppen.set(m[1], (gruppen.get(m[1]) || []).concat(d));
  }
  for (const d of liste) {
    if (d.name.endsWith("_original.jpg") && namen.has(d.name.replace("_original.jpg", ".jpg"))) continue;
    const stamm = d.name.replace(/\.[a-z0-9]+$/, ""), gruppe = gruppen.get(stamm);
    if (gruppe && gruppe.length > 1 && gruppe.includes(d)) {
      if (gruppe[0] === d) zeilen.push(dateiGruppe(stamm, gruppe, DATEI_ARTEN.find(([muster]) => muster.test(d.name))[1](stamm), basis, vorschau));
      continue;
    }
    const istFoto = /^foto_.*\.jpg$/.test(d.name);
    const z = document.createElement("div"); z.className = "datei" + (istFoto ? " mitbild" : ""); z.dataset.name = d.name;
    if (istFoto) {
      const i = document.createElement("img"); i.loading = "lazy"; i.alt = ""; i.src = vorschau + encodeURIComponent(d.name);
      z.append(i);
    }
    const n = document.createElement("div");
    const t = document.createElement("div"); t.className = "dateiname"; t.textContent = nameKurz(d.name);
    langDruck(t, d.name);
    const k = document.createElement("div"); k.className = "klein"; k.textContent = (d.zeit ? d.zeit + ", " : "") + groesseText(d.kb);
    n.append(t, k);
    const links = document.createElement("div"); links.className = "dateilinks";
    const a = document.createElement("a"); a.className = "pille"; a.href = basis + encodeURIComponent(d.name); a.textContent = "Laden";
    a.setAttribute("aria-label", d.name + " laden");
    if (/\.pdf$/i.test(d.name)) { z.classList.add("mitkarte"); links.append(planKnopf(a.getAttribute("href"), nameKurz(d.name))); }
    links.append(a);
    const original = d.name.replace(".jpg", "_original.jpg");
    if (istFoto && namen.has(original)) {
      const o = document.createElement("a"); o.className = "pille original"; o.href = basis + encodeURIComponent(original); o.textContent = "Original";
      o.setAttribute("aria-label", "Original von " + d.name + " laden");
      links.append(o);
    }
    z.append(n, links);
    zeilen.push(z);
  }
  return zeilen;
}
// ---------- Einsätze ----------
function datumText(iso) {
  const d = new Date(iso);
  return isNaN(d) ? "" : d.toLocaleDateString("de-CH") + ", " + d.toLocaleTimeString("de-CH", {hour: "2-digit", minute: "2-digit"});
}
const mehrzahl = (n, eins, viele) => n + " " + (n === 1 ? eins : viele);
let einsatzListe = [];
function einsatzListeZeigen() {
  const such = $("suche").value.trim().toLowerCase();
  const ziel = $("einsatzliste");
  const treffer = einsatzListe.filter(e => (e.name + " " + e.notiz).toLowerCase().includes(such));
  if (gleich(ziel, [treffer, einsatzListe.length])) return;
  ziel.textContent = "";
  $("einsatzleer").hidden = treffer.length > 0;
  $("einsatzleer").textContent = einsatzListe.length ? "Kein Einsatz passt zur Suche." : "Noch kein Einsatz gespeichert.";
  for (const e of treffer) {
    const k = document.createElement("button"); k.className = "einsatzkarte"; k.dataset.id = e.id;
    const bild = document.createElement("div"); bild.className = "bild";
    if (e.vorschau) {
      const i = document.createElement("img"); i.loading = "lazy"; i.alt = "";
      i.src = "/einsatz/" + encodeURIComponent(e.id) + "/vorschau/" + encodeURIComponent(e.vorschau);
      bild.append(i);
    } else bild.textContent = "Kein Foto";
    const t = document.createElement("div"); t.className = "text";
    const n = document.createElement("b"); n.textContent = e.name;
    const d = document.createElement("div"); d.className = "klein"; d.textContent = datumText(e.start) + ", " + zeit(e.dauer_s);
    const z = document.createElement("div"); z.className = "klein";
    z.textContent = [mehrzahl(e.fotos, "Foto", "Fotos"), mehrzahl(e.videos, "Video", "Videos"), mehrzahl(e.karten, "Karte", "Karten"), mehrzahl(e.scans, "Scan", "Scans"), mehrzahl(e.markierungen, "Markierung", "Markierungen")].join(", ");
    t.append(n, d, z);
    if (e.aktiv) { const l = document.createElement("span"); l.className = "laeuft"; l.textContent = "läuft"; t.append(l); }
    k.append(bild, t);
    k.onclick = () => einsatzOeffnen(e.id);
    ziel.append(k);
  }
}
async function einsaetzeHolen() {
  try {
    einsatzListe = await (await fetch("/api/einsaetze", {cache: "no-store"})).json();
    einsatzListeZeigen();
    papierkorbZeigen(await (await fetch("/api/papierkorb", {cache: "no-store"})).json());
  } catch (e) {}
}
$("suche").oninput = einsatzListeZeigen;
async function apiFehler(pfad, daten) {
  // Wie senden, aber mit der Meldung des Servers bei einer Abweisung
  try {
    const a = await fetch(pfad, {method: "POST", headers: {"Content-Type": "application/json"},
                                 body: JSON.stringify(Object.assign({client: CLIENT}, daten))});
    const j = await a.json();
    if (!a.ok) { hinweis(j.fehler || "Nicht möglich."); return null; }
    anzeigen(j);
    return j;
  } catch (e) { hinweis("Keine Verbindung."); return null; }
}
$("einsatzstart").onclick = async () => {
  const j = await apiFehler("/api/einsatz", {aktion: "start", name: $("einsatzname").value, notiz: $("einsatznotiz").value,
                                             objekt: $("einsatzobjekt").value, bediener: $("einsatzbediener").value});
  if (j) { ["einsatzname", "einsatznotiz", "einsatzobjekt"].forEach(i => $(i).value = ""); einsaetzeHolen(); }
};
$("einsatzende").onclick = async () => {
  if (await apiFehler("/api/einsatz", {aktion: "ende"})) { hinweis("Einsatz beendet. In der Liste antippen, um alles zu exportieren."); einsaetzeHolen(); }
};
function einsatzAnzeigen(s) {
  const e = s.einsatz;
  zeig("einsatzneu", !e);
  zeig("einsatzlauf", !!e);
  if (e) {
    txt("einsatzlaufname", e.name);
    txt("einsatzlaufzeit", uhr(e.sekunden));
    txt("einsatzlaufinfo", mehrzahl(e.markierungen, "Markierung", "Markierungen"));
  }
  // Dezente Erinnerung im Fahrmodus, nichts wird erzwungen
  const chip = $("feinsatz"), titel = e ? "Einsatz " + e.name + " beenden" : "Einsatz starten";
  zeig(chip.id, !!e || s.freigegeben);
  txt("feinsatztext", e ? e.name : "Kein Einsatz");
  attr(chip, "aria-label", titel); setz(chip, "title", titel);
}
// Antippen beendet den laufenden Einsatz nach Rückfrage, ohne Einsatz führt es zum Start
$("feinsatz").onclick = async () => {
  const e = status && status.einsatz;
  if (!e) { tabWechseln("daten"); return; }
  if (await bestaetigen("Einsatz beenden", "«" + e.name + "» beenden? Eine laufende Aufnahme stoppt dabei.", "Beenden")) {
    if (await apiFehler("/api/einsatz", {aktion: "ende"})) hinweis("Einsatz beendet.");
  }
};
let offenerEinsatz = null;
function einsatzKartenZeigen(e) {
  const basis = "/einsatz/" + encodeURIComponent(e.id) + "/", ziel = $("edkarten"), liste = e.kartenliste || [];
  ziel.textContent = "";
  for (const k of liste) {
    const z = document.createElement("div"); z.className = "datei gruppe" + (k.bild ? " mitbild" : ""); z.dataset.id = k.id;
    if (k.bild) { const i = document.createElement("img"); i.loading = "lazy"; i.alt = ""; i.src = basis + "vorschau/" + encodeURIComponent(k.bild); z.append(i); }
    const n = document.createElement("div"), t = document.createElement("div"), u = document.createElement("div");
    t.className = "dateiname"; t.textContent = k.titel + ", " + k.zeit; u.className = "klein";
    u.textContent = k.text + (k.masse.length ? ", " + mehrzahl(k.masse.length, "eigenes Mass", "eigene Masse") : ""); n.append(t, u);
    const links = document.createElement("div"); links.className = "dateilinks";
    if (k.messbar) {
      const url = basis + "plan/" + encodeURIComponent(k.id) + ".pdf", b = planKnopf(url, k.titel + ", " + k.zeit, {einsatz: e.id, karte: k.id, masse: k.masse});
      b.classList.add("weiss");
      const a = document.createElement("a"); a.className = "pille"; a.href = url; a.target = "_blank"; a.rel = "noopener"; a.textContent = "Grundriss als PDF";
      links.append(b, a);
    }
    z.append(n, links); ziel.append(z);
  }
  zeig("edkartenteil", liste.length > 0);
}
// Der Messbericht über den ganzen Einsatz entsteht nach dem Ende. Solange nur die Messwerte da sind, wird er noch geschrieben.
function einsatzMessbericht(e, basis, mal) {
  const datei = endung => (e.dateien.find(d => /^bericht_\d+_\d+_Einsatz/.test(d.name) && d.name.endsWith(endung)) || {}).name;
  const pdf = datei(".pdf"), csv = datei(".csv"), schreibt = !!(e.ende && csv && !pdf && mal > 0);
  for (const [id, name, mehr] of [["edmess", pdf, "?ansicht=1"], ["edwerte", csv, ""]]) {
    $(id).hidden = !name;
    if (name) $(id).href = basis + encodeURIComponent(name) + mehr; else $(id).removeAttribute("href");
  }
  $("edzipinfo").textContent = (pdf || csv ? "Eine ZIP-Datei mit Messbericht, allen Messwerten samt Temperatur, Fotos, Videos, Karten und Fahrprotokoll."
      : "Eine ZIP-Datei mit Fotos, Videos, Karten, Einsatzbericht und Fahrprotokoll samt Temperatur. Einen Messbericht gibt es zu diesem Einsatz nicht.")
    + (e.aktiv ? " Der Einsatz läuft noch, der Messbericht darin ist ein Zwischenstand." : schreibt ? " Der Messbericht wird gerade geschrieben." : "");
  if (schreibt) setTimeout(async () => {
    const offen = () => offenerEinsatz && offenerEinsatz.id === e.id && !$("einsatzdialog").hidden;
    if (!offen()) return;
    let neu = e;
    try { neu = await (await fetch("/api/einsatz?id=" + encodeURIComponent(e.id), {cache: "no-store"})).json(); } catch (f) {}
    if (!offen() || !neu.dateien) return;
    $("eddateien").replaceChildren(...dateiZeilen(neu.dateien, basis, basis + "vorschau/"));
    einsatzMessbericht(neu, basis, mal - 1);
  }, 2000);
}
$("edzip").onclick = () => hinweis("Wird zusammengestellt. Das kann bis zu einer Minute dauern.");
async function einsatzOeffnen(id) {
  const e = await (await fetch("/api/einsatz?id=" + encodeURIComponent(id), {cache: "no-store"})).json();
  offenerEinsatz = e;
  const basis = "/einsatz/" + encodeURIComponent(e.id) + "/";
  $("edname").textContent = e.name;
  $("edinfo").textContent = [e.objekt, e.bediener, datumText(e.start), "Dauer " + zeit(e.dauer_s)].filter(Boolean).join(", ") + (e.ende ? "" : e.aktiv ? ", läuft" : ", nicht abgeschlossen");
  $("ednotiz").hidden = !e.notiz; $("ednotiz").textContent = e.notiz;
  $("edbericht").href = basis + "bericht.html";
  $("edzip").href = "/einsatz/" + encodeURIComponent(e.id) + ".zip";
  $("edlatex").href = basis + "latex.zip";
  einsatzMessbericht(e, basis, 25);
  $("edloeschen").disabled = e.aktiv;
  einsatzKartenZeigen(e);
  const marken = $("edmark"); marken.textContent = "";
  $("edmarkt").textContent = "Markierungen (" + e.markierungen.length + ")";
  for (const m of e.markierungen) {
    const z = document.createElement("div"); z.className = "markzeile";
    if (m.foto) { const i = document.createElement("img"); i.loading = "lazy"; i.alt = ""; i.src = basis + "vorschau/" + encodeURIComponent(m.foto); z.append(i); }
    else z.append(document.createElement("span"));
    const t = document.createElement("div");
    const a = m.abstand_mm === null ? "Abstand nicht gemessen" : "Abstand " + komma(m.abstand_mm / 1000, 2) + " m";
    t.textContent = datumText(m.zeit) + ", " + a + (m.notiz ? ": " + m.notiz : "");
    z.append(t); marken.append(z);
  }
  const fotos = $("edfotos"); fotos.textContent = "";
  for (const d of e.dateien) {
    if (!/^foto_.*\.jpg$/.test(d.name) || d.name.endsWith("_original.jpg")) continue;
    const a = document.createElement("a"); a.href = basis + encodeURIComponent(d.name) + "?ansicht=1"; a.target = "_blank"; a.rel = "noopener";
    const i = document.createElement("img"); i.loading = "lazy"; i.alt = d.name; i.src = basis + "vorschau/" + encodeURIComponent(d.name);
    a.append(i); fotos.append(a);
  }
  const dat = $("eddateien"); dat.textContent = "";
  dat.append(...dateiZeilen(e.dateien, basis, basis + "vorschau/"));
  $("einsatzdialog").hidden = false;
}
$("edzu").onclick = () => $("einsatzdialog").hidden = true;
function nameBestaetigen(titel, text, name, knopf) {
  return new Promise(fertig => {
    $("nametitel").textContent = titel; $("nametext").textContent = text; $("nameja").textContent = knopf;
    $("nameeingabe").value = ""; $("nameja").disabled = true;
    $("nameeingabe").oninput = () => $("nameja").disabled = $("nameeingabe").value !== name;
    $("namedialog").hidden = false;
    const ende = w => { $("namedialog").hidden = true; fertig(w); };
    $("nameja").onclick = () => ende(true);
    $("namenein").onclick = () => ende(false);
  });
}
$("edloeschen").onclick = async () => {
  const e = offenerEinsatz;
  if (!await nameBestaetigen("Einsatz löschen", "«" + e.name + "» kommt in den Papierkorb und bleibt 7 Tage wiederherstellbar.", e.name, "In den Papierkorb")) return;
  if (await apiFehler("/api/einsatz", {aktion: "loeschen", id: e.id, bestaetigung: e.name})) {
    $("einsatzdialog").hidden = true;
    einsaetzeHolen();
  }
};
function papierkorbZeigen(liste) {
  $("papierkorbkarte").hidden = liste.length === 0;
  const ziel = $("papierkorb");
  if (gleich(ziel, liste)) return;
  ziel.textContent = "";
  for (const e of liste) {
    const z = document.createElement("div"); z.className = "pkzeile"; z.dataset.id = e.id;
    const n = document.createElement("b"); n.textContent = e.name;
    const r = document.createElement("span"); r.className = "klein"; r.textContent = "noch " + e.rest_tage + (e.rest_tage === 1 ? " Tag" : " Tage");
    const w = document.createElement("button"); w.className = "pille pkzurueck"; w.textContent = "Wiederherstellen";
    w.onclick = async () => { if (await apiFehler("/api/papierkorb", {aktion: "wiederherstellen", id: e.id})) einsaetzeHolen(); };
    const l = document.createElement("button"); l.className = "pille pkweg"; l.textContent = "Endgültig löschen";
    l.onclick = async () => {
      if (!await nameBestaetigen("Endgültig löschen", "«" + e.name + "» wird unwiderruflich gelöscht.", e.name, "Endgültig löschen")) return;
      if (await apiFehler("/api/papierkorb", {aktion: "endgueltig", id: e.id, bestaetigung: e.name})) einsaetzeHolen();
    };
    z.append(n, r, w, l); ziel.append(z);
  }
}
async function konfigHolen() {
  try {
    const k = await (await fetch("/api/einstellungen", {cache: "no-store"})).json();
    const ziel = $("konfig");
    if (gleich(ziel, k)) return;
    ziel.textContent = "";
    for (const [name, wert] of Object.entries(k)) {
      const z = document.createElement("div"); z.className = "zeile";
      const a = document.createElement("span"); a.textContent = name;
      const b = document.createElement("span"); b.textContent = wert;
      z.append(a, b); ziel.append(z);
    }
  } catch (e) {}
}

// ---------- Bildschirm wach halten ----------
// Die Wake Lock API braucht eine sichere Verbindung. Über http bleibt nur der Rückfall:
// ein unsichtbares Video, das nach der ersten Berührung läuft.
let wachSperre = null, wachVideo = null;
async function wachHalten() {
  if (document.hidden) return;
  try {
    if (navigator.wakeLock) { wachSperre = await navigator.wakeLock.request("screen"); return; }
  } catch (e) {}
  if (wachVideo) { wachVideo.play().catch(() => {}); return; }
  try {
    const c = document.createElement("canvas"); c.width = c.height = 2;
    const g = c.getContext("2d");
    if (!c.captureStream) return;
    wachVideo = document.createElement("video");
    wachVideo.muted = true; wachVideo.playsInline = true; wachVideo.setAttribute("playsinline", "");
    wachVideo.style.cssText = "position:fixed;width:1px;height:1px;opacity:0;pointer-events:none";
    wachVideo.srcObject = c.captureStream(1);
    document.body.append(wachVideo);
    setInterval(() => { g.fillStyle = Date.now() % 2000 < 1000 ? "#000" : "#010101"; g.fillRect(0, 0, 2, 2); }, 1000);
    wachVideo.play().catch(() => {});
  } catch (e) {}
}
document.addEventListener("pointerdown", wachHalten, {once: true});
document.addEventListener("visibilitychange", () => { if (!document.hidden && (wachSperre || wachVideo)) wachHalten(); });

// ---------- Karten lückenlos stapeln ----------
// System und Automation haben verschieden hohe Karten. Jede belegt so viele 4-px-Zeilen, wie sie hoch ist,
// das Raster füllt damit immer die kürzeste Spalte. Auf dem Handy gilt nur eine Spalte (app.css).
{
  const messer = new ResizeObserver(liste => {
    for (const k of liste) {
      const h = k.borderBoxSize && k.borderBoxSize[0] ? k.borderBoxSize[0].blockSize : k.target.offsetHeight;
      if (h) stil(k.target, "--zeilen", Math.ceil((h + 16) / 4));
    }
  });
  const anmelden = ziel => ziel.querySelectorAll(".tile, .karte").forEach(k => messer.observe(k));
  for (const id of ["v-einstellungen", "auliste", "aueditor"]) {
    anmelden($(id));
    new MutationObserver(() => anmelden($(id))).observe($(id), {childList: true, subtree: true});
  }
}

// Bestätigungen liegen immer vor anderen Dialogen, der Not-Stopp bleibt darüber
document.body.append($("namedialog"), $("bestaetigung"));

// ---------- Uhr, Grösse, Start ----------
new ResizeObserver(kopfhoehe).observe($("kopfzeile"));
window.addEventListener("resize", () => { kopfhoehe(); hinweisLage(); });

// ---------- Blätter auf dem Handy: am Kopf nach unten ziehen schliesst ----------
const HOCH = window.matchMedia("(max-width:720px) and (min-height:521px), (max-width:520px)");
function blattZiehen(d) {
  const blatt = d.querySelector(".dialog"), kopf = blatt && blatt.querySelector(".kopf");
  if (!kopf || !d.dataset.zu) return;
  let finger = null, y0 = 0, y = 0, t0 = 0;
  kopf.addEventListener("pointerdown", e => {
    if (!HOCH.matches || finger !== null || e.target.closest("button")) return;
    finger = e.pointerId; y0 = e.clientY; y = 0; t0 = performance.now();
    kopf.setPointerCapture(finger);
    blatt.style.transition = "none";
  });
  kopf.addEventListener("pointermove", e => {
    if (e.pointerId !== finger) return;
    y = e.clientY - y0;
    blatt.style.transform = `translateY(${y > 0 ? y : y / 6}px)`;      // nach oben gibt es nur wenig nach
  });
  const ende = e => {
    if (e.pointerId !== finger) return;
    finger = null;
    const schnell = y / Math.max(1, performance.now() - t0) > 0.5;      // Pixel pro Millisekunde
    blatt.style.transition = "";
    if (e.type === "pointerup" && (y > 110 || (y > 24 && schnell))) $(d.dataset.zu).click();
    blatt.style.transform = "";
  };
  ["pointerup", "pointercancel"].forEach(n => kopf.addEventListener(n, ende));
}
SCHLEIER.forEach(blattZiehen);
// Für später eingesetzte Dialoge (.schleier > .dialog > .kopf, data-zu = id des Schliessen-Knopfs)
function dialogAnmelden(d) {
  SCHLEIER.push(d);
  dialogBeobachten(d); danebenSchliesst(d); blattZiehen(d);
}
// Die Bildschirmtastatur deckt feste Blätter auf dem iPhone zu: Blatt darüber anheben
if (window.visualViewport) {
  const v = window.visualViewport;
  const tastatur = () => {
    const h = Math.round(window.innerHeight - v.height - v.offsetTop);
    stil(document.documentElement, "--tastatur", (h > 80 && v.scale < 1.05 ? h : 0) + "px");
  };
  v.addEventListener("resize", tastatur); v.addEventListener("scroll", tastatur);
}
// iPhone: kein Zoomen der ganzen Seite mit zwei Fingern, das Bild hat seinen eigenen Zoom
document.addEventListener("gesturestart", e => e.preventDefault());

// Die App öffnet im Bereich Fahren
tabWechseln("fahren");
pinPruefen();

// ---------- Zugang: PIN und Steuergerät ----------
function pinZeigen() {
  pinOk = false;
  if (strom) strom.close();
  $("pinschleier").hidden = false;
  if (!$("pinname").value) $("pinname").value = /iPad/.test(navigator.userAgent) ? "iPad" : /iPhone/.test(navigator.userAgent) ? "iPhone" : /Android/.test(navigator.userAgent) ? "Android" : "Laptop";
  $("pinfeld").focus();
}
async function pinPruefen() {
  let j = null;
  try { j = await (await fetch("/api/pin", {cache: "no-store"})).json(); } catch (e) {}
  if (!j) { setTimeout(pinPruefen, 1000); return; }
  $("pinkarte").hidden = !j.pflicht;
  if (j.pflicht && !j.angemeldet) { pinZeigen(); return; }
  if (j.name) $("pingeraet").textContent = "Dieses Gerät: " + j.name;
  pinOk = true;
  stromStart(true);
  senden("/api/status");
}
async function pinPost(daten) {
  try {
    const a = await fetch("/api/pin", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(daten)});
    return Object.assign(await a.json(), {ok: a.ok});
  } catch (e) { return {ok: false, fehler: "Keine Verbindung."}; }
}
async function pinSenden() {
  const j = await pinPost({aktion: "anmelden", pin: $("pinfeld").value, name: $("pinname").value});
  if (j.ok) { location.reload(); return; }
  $("pinfehler").textContent = j.fehler || "PIN falsch.";
  $("pinfeld").value = ""; $("pinfeld").focus();
}
$("pinok").onclick = pinSenden;
$("pinfeld").addEventListener("keydown", e => { if (e.key === "Enter") pinSenden(); });
$("pinaendern").onclick = async () => {
  const j = await pinPost({aktion: "aendern", alt: $("pinalt").value, neu: $("pinneu").value});
  $("pinantwort").textContent = j.ok ? "PIN geändert. Andere Geräte müssen die neue PIN eingeben." : (j.fehler || "Nicht geändert.");
  $("pinalt").value = ""; $("pinneu").value = "";
};
$("pinabmelden").onclick = async () => {
  const j = await pinPost({aktion: "abmelden"});
  if (j.ok) location.reload(); else $("pinantwort").textContent = j.fehler || "Nicht abgemeldet.";
};
function uebernahmeZeigen(s) {
  const leiste = $("geraetleiste"), los = $("uebanfragen"), ja = $("uebja"), nein = $("uebnein");
  let text = "", frage = false, anfragen = false;
  if (s.uebernahme_anfrage) {
    text = s.uebernahme_anfrage + " möchte übernehmen. Übergeben stoppt das Fahrzeug.";
    frage = true;
  } else if (s.uebernahme_stand === "angenommen") {
    text = "Übernahme bestätigt. Jetzt zum Freigeben schieben.";
  } else if (s.anderes_geraet) {
    text = "Nur Ansicht. " + (s.steuergeraet || "Anderes Gerät") + " steuert.";
    if (s.uebernahme_stand === "wartet") text += " Anfrage gesendet.";
    else {
      if (s.uebernahme_stand === "abgelehnt") text += " Anfrage abgelehnt.";
      if (s.uebernahme_stand === "unbeantwortet") text += " Keine Antwort.";
      anfragen = !!s.freigegeben;
    }
  }
  setz(ja, "hidden", !frage); setz(nein, "hidden", !frage); setz(los, "hidden", !anfragen);
  txt("uebtext", text);
  setz(leiste, "hidden", !text);
}
$("uebanfragen").onclick = () => senden("/api/uebernahme", {aktion: "anfragen"});
$("uebja").onclick = () => senden("/api/uebernahme", {aktion: "antwort", ja: true});
$("uebnein").onclick = () => senden("/api/uebernahme", {aktion: "antwort", ja: false});

// ---------- Kameratyp ----------
function kameraTypZeigen(t) {
  $("kname").textContent = t.name + (t.autofokus ? ", Autofokus kontinuierlich" : "");
  $("kirhinweis").textContent = t.hinweis;
  $("hilfeir").textContent = t.hinweis;
  $("kfokus").hidden = !t.autofokus;
}
$("kfokus").onclick = () => senden("/api/kamera_fokus", {});

// ---------- Als App installieren ----------
// Nur im Browser am Fahrzeug: Die Fernmodus-Seite hat auf der Anmeldung eine eigene Anleitung, und in der installierten App braucht es keine
if (!window.FERN_LAEUFT && !navigator.standalone && !matchMedia("(display-mode: standalone)").matches) {
  const ua = navigator.userAgent;
  const geraet = /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1) ? "ios" : /Android/.test(ua) ? "android" : /Windows/.test(ua) ? "pc" : "";
  $("appkarte").querySelectorAll("details").forEach(d => { d.open = d.dataset.geraet === geraet; });
  $("appkarte").hidden = false;
}

// ---------- Wechsel zur Webseite, oben links neben dem Zustand ----------
// Gegenstück zu «Direkt im WLAN» auf der Fernmodus-Seite, darum dort nicht anzeigen
const WEBSEITE = "https://bsa-idpa-gruppe-1.github.io/idpa-bedieneinheit/";
if (!window.FERN_LAEUFT) {
  const a = document.createElement("a");
  a.id = "ueberinternet"; a.href = WEBSEITE; a.title = "Webseite öffnen, geht auch ausserhalb des WLAN. Braucht Internet und den Fahrzeugcode";
  a.setAttribute("aria-label", "Über Internet öffnen");
  a.innerHTML = '<span class="lang">Über Internet</span><span class="kurz">Internet</span>';
  a.onclick = async e => {
    const selbst = faehrtSelbst(status);
    if (!status || !(status.freigegeben || selbst)) return;
    e.preventDefault();
    const text = !selbst ? "Das Fahrzeug ist noch freigegeben. Beim Wechsel bricht diese Verbindung ab. Halte es am besten zuerst an."
      : "Das Fahrzeug fährt gerade selbst. Beim Wechsel bricht diese Verbindung ab." + (faehrtOhneApp(status) ? " " + OHNE_APP : "") + " Halte es am besten zuerst an.";
    if (await bestaetigen("Über Internet öffnen?", text, "Trotzdem wechseln")) location.href = WEBSEITE;
  };
  $("statusleiste").before(a);
}

// ---------- Abnahme: Tests aus dem Pflichtenheft, in eigenen Dateien ----------
// Per fetch statt im HTML, damit es im WLAN und im Fernmodus gleich geht. Fehlen die Dateien, läuft die App ohne sie.
(async () => {
  for (const [datei, art] of [["abnahme.css", "style"], ["abnahme.js", "script"]]) {
    for (let versuch = 0; versuch < 5; versuch++) {
      while (!pinOk) await pause(300);
      const a = await fetch("/static/" + datei).catch(() => null);
      if (a && a.ok) { const e = document.createElement(art); e.textContent = await a.text(); document.head.append(e); break; }
      if (a && a.status === 404) return;
      await pause(3000);
    }
  }
})();
