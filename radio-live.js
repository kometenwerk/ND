// OMNIVIA Radio im Nachrichten-Heft – rund um die Uhr, nach Sendeplan.
// Der Sendeplan (radio.py, Zweig radio-ton) sagt für jede Sekunde, was läuft. Der Player rechnet aus
// der Uhrzeit aus, wo er einsteigen muss – so hören alle dasselbe zur selben Zeit, wie bei einem echten Sender.
(function () {
  "use strict";
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const QUELLE = (() => {
    try { const q = new URLSearchParams(location.search).get("radio"); if (q && /^https?:\/\/(localhost|127\.0\.0\.1)[:/]/.test(q)) return q; } catch {}
    // Andere OMNIVIA-Apps (z. B. das Navi) können das Radio mit window.RADIO_REPO = "kometenwerk/ND" einbinden
    if (window.RADIO_REPO && /^[\w.-]+\/[\w.-]+$/.test(window.RADIO_REPO)) return `https://raw.githubusercontent.com/${window.RADIO_REPO}/radio-ton/sendeplan.json`;
    const h = location.hostname;
    const owner = h.endsWith(".github.io") ? h.split(".")[0] : "kometenwerk";
    const seg = location.pathname.split("/").filter(Boolean)[0];
    const repo = h.endsWith(".github.io") && seg && !seg.includes(".") ? seg : "ND";
    return `https://raw.githubusercontent.com/${owner}/${repo}/radio-ton/sendeplan.json`;
  })();
  const SYM = { nachrichten: "📰", wetter: "🌦️", verkehr: "🚗", musik: "🎵", wissen: "💡", raetsel: "🧩", fakt: "🤓", heute: "📅", ecke: "🚀", moderation: "🎙️", jingle: "📻", show: "🎶" };
  // Sendungen (wie in radio.py)
  function sendung(t) {
    const h = new Date(t * 1000).getHours();
    if (h >= 22 || h < 6) return "OMNIVIA Nachtmusik";
    if (h < 10) return "Der Morgen mit Mia und Jonas";
    if (h < 15) return "Jonas am Mittag";
    if (h < 19) return "Mia und Jonas am Nachmittag";
    return "Der Abend mit Mia";
  }
  const jetzt = () => Date.now() / 1000;
  const uhr = t => new Date(t * 1000).toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });
  const zeit = s => { s = Math.max(0, Math.round(s || 0)); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); };

  let plan = null, basis = {}, planGeholt = 0, an = false, seiteEl = null, notfall = null;
  const horcher = new Set();

  async function planHolen(zwingend) {
    if (!zwingend && plan && jetzt() - planGeholt < 600) return plan;
    try {
      const r = await fetch(QUELLE + (QUELLE.includes("?") ? "&" : "?") + "t=" + Math.floor(jetzt() / 300), { cache: "no-store" });
      const d = await r.json();
      plan = (d.plan || []).sort((a, b) => a.t - b.t); basis = d.basis || {}; planGeholt = jetzt();
    } catch (e) { if (!plan) plan = []; }
    melden();
    return plan;
  }
  const url = x => (basis[x.d.split("/")[0] === "m" ? "m" : "s"] || "") + x.d;
  // Was läuft gerade auf der Hauptspur (nicht die Stimme drüber)?
  function laeuft() {
    if (!plan) return null;
    const n = jetzt();
    let best = null;
    for (const x of plan) { if (x.t > n) break; if (!x.o && n < x.t + x.l) best = x; }
    return best;
  }
  const planEnde = () => plan && plan.length ? Math.max(...plan.map(x => x.t + x.l)) : 0;

  // ---------- Mischpult ----------
  // Mehrere Kanäle wie an einem echten Pult: das Nächste wird vorgeladen, Lieder werden überblendet,
  // und während eine Stimme über der Musik läuft, wird die Musik leiser („Ducking“).
  let ctx = null, kanaele = [], takt = null, summe = null;
  let leise = 1;   // < 1, während eine andere Stimme spricht (z. B. eine Navi-Ansage)
  const STILL = (() => { // winzige stille WAV-Datei zum Freischalten der Kanäle auf dem iPhone
    const n = 800, b = new ArrayBuffer(44 + n * 2), v = new DataView(b);
    const s = (o, t) => [...t].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
    s(0, "RIFF"); v.setUint32(4, 36 + n * 2, true); s(8, "WAVE"); s(12, "fmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
    v.setUint32(24, 8000, true); v.setUint32(28, 16000, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true); s(36, "data"); v.setUint32(40, n * 2, true);
    let bin = ""; new Uint8Array(b).forEach(c => bin += String.fromCharCode(c)); return "data:audio/wav;base64," + btoa(bin);
  })();

  function pultBauen() {
    if (kanaele.length) return;
    try { ctx = new (window.AudioContext || window.webkitAudioContext)(); } catch { ctx = null; }
    // Sendersound-Regler: wie der Klangprozessor eines echten Senders – etwas Bass und Glanz,
    // dann ein Kompressor, der alles gleich dicht macht, und ein Begrenzer gegen Übersteuern.
    if (ctx) {
      try {
        const bass = ctx.createBiquadFilter(); bass.type = "lowshelf"; bass.frequency.value = 110; bass.gain.value = 2.5;
        const glanz = ctx.createBiquadFilter(); glanz.type = "highshelf"; glanz.frequency.value = 8500; glanz.gain.value = 2;
        const komp = ctx.createDynamicsCompressor();
        komp.threshold.value = -22; komp.knee.value = 12; komp.ratio.value = 3.5; komp.attack.value = 0.008; komp.release.value = 0.25;
        const auf = ctx.createGain(); auf.gain.value = 1.45;
        const grenze = ctx.createDynamicsCompressor();
        grenze.threshold.value = -2; grenze.knee.value = 0; grenze.ratio.value = 20; grenze.attack.value = 0.002; grenze.release.value = 0.08;
        bass.connect(glanz).connect(komp).connect(auf).connect(grenze).connect(ctx.destination);
        summe = bass;
      } catch { summe = ctx.destination; }
    }
    for (let k = 0; k < 4; k++) {
      const el = new Audio();
      el.crossOrigin = "anonymous";
      el.preload = "auto";
      const kanal = { el, item: null, gestartet: false, gain: null };
      if (ctx) {
        try { const q = ctx.createMediaElementSource(el); kanal.gain = ctx.createGain(); q.connect(kanal.gain).connect(summe || ctx.destination); } catch { kanal.gain = null; }
      }
      el.addEventListener("error", () => { if (kanal.item) { kanal.item._kaputt = true; freigeben(kanal); if (jetzt() - planGeholt > 60) planHolen(true); } });
      // Freischalten (muss im Tipp passieren, sonst bleibt es auf dem iPhone stumm)
      el.src = STILL; el.play().then(() => el.pause()).catch(() => {});
      kanaele.push(kanal);
    }
  }
  // iPhone: Ton über das Mischpult (WebAudio) wäre bei Stummschalter „lautlos“ stumm.
  // Darum melden wir das Radio als Musik-Wiedergabe an (iOS 17+: audioSession) und spielen zusätzlich
  // eine stille Endlos-Datei als normales <audio> – dann zählt es für ältere iPhones auch als Musik.
  let stumm = null;
  function musikModus(an) {
    try { if (navigator.audioSession) navigator.audioSession.type = an ? "playback" : "auto"; } catch {}
    try {
      if (!stumm) { stumm = new Audio(STILL); stumm.loop = true; stumm.setAttribute("playsinline", ""); stumm.volume = 0.01; }
      if (an) stumm.play().catch(() => {}); else stumm.pause();
    } catch {}
  }
  function lautstaerke(kanal, g) {
    g = Math.max(0, Math.min(1, g));
    if (kanal.gain && ctx) kanal.gain.gain.setTargetAtTime(g, ctx.currentTime, 0.06);
    else kanal.el.volume = g;
  }
  function freigeben(kanal) {
    try { kanal.el.pause(); } catch {}
    kanal.item = null; kanal.gestartet = false;
  }

  function tick() {
    if (!an || !plan) return;
    const n = jetzt();
    // Plan regelmäßig neu holen (neue Stunden, dringende Verkehrsmeldungen, ersetzte Lieder)
    if ((planEnde() - n < 900 && n - planGeholt > 60) || n - planGeholt > 480) { planGeholt = n; planHolen(true); }
    if (!plan.length || n > planEnde() + 1) { if (!notfall) notfallMusik(); return; }
    if (notfall) { notfall = null; kanaele.forEach(k => { k.el.onended = null; freigeben(k); }); }
    // Aufräumen: Fertiges freigeben
    for (const k of kanaele) if (k.item && n > k.item.t + k.item.l + 0.3) freigeben(k);
    // Vorladen: alles, was in den nächsten 8 Sekunden beginnt oder gerade läuft
    for (const x of plan) {
      if (x.t > n + 8) break;
      if (n >= x.t + x.l || x._kaputt || kanaele.some(k => k.item === x)) continue;
      const frei = kanaele.find(k => !k.item);
      if (!frei) break;
      frei.item = x; frei.gestartet = false;
      frei.el.src = url(x); frei.el.load();
      lautstaerke(frei, 0);
    }
    const stimmeDrueber = plan.some(o => o.o && o.t <= n && n < o.t + o.l);
    for (const k of kanaele) {
      const x = k.item; if (!x) continue;
      const soll = n - x.t;
      if (!k.gestartet && soll >= -0.05) {
        k.gestartet = true;
        const los = () => {
          const s = jetzt() - x.t;
          if (s > 0.25) { try { k.el.currentTime = s; } catch {} }
          k.el.play().catch(() => {});
        };
        if (k.el.readyState >= 1) los(); else k.el.addEventListener("loadedmetadata", los, { once: true });
        if (!x.o) mediaSession(x);
        melden();
      }
      if (!k.gestartet) continue;
      // Hängt ein Lied (schlechtes Netz), wieder an die Uhrzeit angleichen
      if (!k.el.paused && x.l > 20 && Math.abs(k.el.currentTime - soll) > 2.5 && k.el.readyState >= 3) { try { k.el.currentTime = soll; } catch {} }
      let g = 1;
      if (x.fi && soll < x.fi) g = Math.max(0, soll / x.fi);
      if (x.fo && soll > x.l - x.fo) g = Math.min(g, Math.max(0, (x.l - soll) / x.fo));
      if (x.art === "musik" && stimmeDrueber) g *= 0.3;
      lautstaerke(k, g * leise);
    }
  }

  async function spielen() {
    pultBauen();
    if (ctx && ctx.state === "suspended") ctx.resume().catch(() => {});
    await planHolen(!plan || planEnde() - jetzt() < 900);
    clearInterval(takt);
    takt = setInterval(tick, 200);
    tick();
    melden();
  }

  // Ist der Sendeplan aus irgendeinem Grund zu Ende: einfach Musik aus der Bibliothek
  async function notfallMusik() {
    kanaele.forEach(freigeben);
    try {
      const b = basis.m || QUELLE.replace(/radio-ton\/sendeplan\.json.*$/, "radio-musik/");
      const d = await (await fetch(b + "musik.json", { cache: "no-store" })).json();
      notfall = { b, lieder: (d.lieder || []).sort(() => Math.random() - 0.5), k: -1 };
    } catch { notfall = { b: "", lieder: [], k: -1 }; }
    const weiter = () => {
      if (!an || !notfall || !notfall.lieder.length) return;
      notfall.k = (notfall.k + 1) % notfall.lieder.length;
      const m = notfall.lieder[notfall.k], k = kanaele[0];
      k.item = null; k.el.src = notfall.b + m.datei; lautstaerke(k, leise);
      k.el.onended = weiter;
      k.el.play().catch(() => {});
      mediaSession({ titel: m.titel, kuenstler: m.kuenstler, art: "musik" });
      melden();
    };
    weiter();
  }
  const spieltGerade = () => an && kanaele.some(k => k.gestartet && !k.el.paused) || (an && notfall);

  function mediaSession(x) {
    if (!("mediaSession" in navigator)) return;
    try {
      navigator.mediaSession.metadata = new MediaMetadata({ title: x.titel, artist: x.kuenstler || "OMNIVIA Radio", album: "OMNIVIA Radio · live",
        artwork: [{ src: "icon-512.png", sizes: "512x512", type: "image/png" }] });
      navigator.mediaSession.setActionHandler("play", () => R.ein());
      navigator.mediaSession.setActionHandler("pause", () => R.aus());
    } catch {}
  }

  // ---------- Anzeige ----------
  let mini = null, letztesMelden = 0;
  function melden(nurZeit) {
    if (nurZeit && Date.now() - letztesMelden < 900) return;
    letztesMelden = Date.now();
    miniZeichnen();
    if (seiteEl && document.body.contains(seiteEl)) {
      if (nurZeit) fortschritt(); else seiteZeichnen();
    }
    horcher.forEach(f => { try { f(); } catch {} });
  }
  function jetztLaeuft() {
    if (notfall && notfall.k >= 0) { const m = notfall.lieder[notfall.k]; return { art: "musik", titel: m.titel, kuenstler: m.kuenstler, t: null }; }
    return laeuft();
  }
  function wer(x) {
    if (!x) return "";
    if (x.art === "musik") return x.kuenstler || "";
    if (x.art === "jingle") return "OMNIVIA Radio · " + sendung(x.t);
    return x.wer || "OMNIVIA Radio";
  }

  function miniZeichnen() {
    if (window.RADIO_OHNE_MINI) return;
    if (!mini) {
      if (!an) return;
      mini = document.createElement("div");
      mini.className = "radio-mini";
      mini.innerHTML = `<button type="button" class="rm-knopf" aria-label="Radio an oder aus"></button><a class="rm-text" href="#/radio"><b></b><small></small></a><button type="button" class="rm-zu" aria-label="Radio ausschalten und Leiste schließen">✕</button>`;
      mini.querySelector(".rm-knopf").onclick = () => (an ? R.aus() : R.ein());
      mini.querySelector(".rm-zu").onclick = () => { R.aus(); mini.remove(); mini = null; document.body.classList.remove("radio-mini-an"); };
      document.body.appendChild(mini);
      document.body.classList.add("radio-mini-an");
    }
    const x = jetztLaeuft(), spielt = spieltGerade();
    mini.querySelector(".rm-knopf").textContent = spielt ? "❚❚" : "▶";
    mini.querySelector(".rm-knopf").setAttribute("aria-pressed", String(!!spielt));
    mini.querySelector("b").textContent = (spielt ? "🔴 LIVE · " : "📻 ") + (x ? x.titel : "OMNIVIA Radio");
    mini.querySelector("small").textContent = x ? wer(x) : "";
    mini.hidden = /^#\/radio/.test(location.hash);
  }
  addEventListener("hashchange", () => { if (mini) mini.hidden = /^#\/radio/.test(location.hash); });

  function fortschritt() {
    const x = laeuft(), b = seiteEl.querySelector(".rl-balken i"), z = seiteEl.querySelector(".rl-zeit");
    if (!x || !b) return;
    const s = Math.min(x.l, Math.max(0, jetzt() - x.t));
    b.style.width = (100 * s / x.l).toFixed(1) + "%";
    if (z) z.textContent = zeit(s) + " / " + zeit(x.l);
  }

  function seiteZeichnen() {
    const el = seiteEl, x = jetztLaeuft(), spielt = an;
    if (!plan) { el.innerHTML = `<section class="block"><h2>📻 OMNIVIA Radio</h2><p class="empty">Sendeplan wird geladen …</p></section>`; return; }
    const n = jetzt();
    const kommt = plan.filter(y => y.t > n && !y.o && !["jingle", "moderation"].includes(y.art));
    const highlights = kommt.filter(y => y.art !== "musik").slice(0, 8);
    const lieder = []; const schon = new Set();
    plan.forEach(y => { if (y.art === "musik" && !schon.has(y.d)) { schon.add(y.d); lieder.push(y); } });
    const stimme = plan.find(o => o.o && o.t <= n && n < o.t + o.l);
    const leer = !plan.length || plan[plan.length - 1].t + plan[plan.length - 1].l < n;
    el.innerHTML = `
      <section class="radio-live ${spielt ? "an" : ""}">
        <div class="rl-kopf"><span class="rl-live">${spielt ? "🔴 LIVE" : "📻 LIVE"}</span><span>OMNIVIA Radio · ${esc(sendung(jetzt()))}</span></div>
        <button type="button" class="rl-play" aria-pressed="${spielt}" aria-label="${spielt ? "Radio pausieren" : "Radio einschalten"}">${spielt ? "❚❚" : "▶"}</button>
        <div class="rl-jetzt">
          <small>${spielt ? "Läuft gerade" : leer ? "Gleich geht's los" : "Läuft gerade – tipp auf Play"}</small>
          <b>${x ? (SYM[x.art] || "🎙️") + " " + esc(x.titel) : "OMNIVIA Radio"}</b>
          <span>${esc(wer(x))}${x && x.art === "musik" && x.lizenz ? ` · <a href="${esc(x.quelle || x.lizenz_url || "#")}" target="_blank" rel="noopener">${esc(x.lizenz)}</a>` : ""}</span>
          ${x && x.t ? `<div class="rl-balken"><i></i></div><span class="rl-zeit"></span>` : ""}
        </div>
        ${stimme ? `<p class="rl-drueber">🎙️ <b>${esc(stimme.wer || "")}</b> ${esc((stimme.text || "").replace(/^(Mia|Jonas): /, ""))}</p>` : ""}
        ${x && x.text ? `<details class="rl-text"><summary>Zum Mitlesen</summary><p>${esc(x.text)}</p></details>` : ""}
      </section>
      ${leer ? `<p class="empty">Der Sendeplan ist gerade leer – dann läuft einfach Musik aus der Bibliothek.</p>` : ""}
      <section class="block"><h2>Gleich im Radio</h2>
        <ol class="rl-liste">${kommt.slice(0, 6).map(y => `<li><time>${uhr(y.t)}</time><span>${SYM[y.art] || "🎙️"}</span><span><b>${esc(y.titel)}</b>${y.art === "musik" ? `<small>${esc(y.kuenstler || "")}</small>` : ""}</span></li>`).join("") || `<li class="empty">Bald mehr.</li>`}</ol>
      </section>
      ${highlights.length ? `<section class="block"><h2>Die nächsten Stunden</h2><ol class="rl-liste">${highlights.map(y => `<li><time>${uhr(y.t)}</time><span>${SYM[y.art] || "🎙️"}</span><span><b>${esc(y.titel)}</b></span></li>`).join("")}</ol></section>` : ""}
      <section class="block"><h2>So funktioniert das Radio</h2>
        <ul class="rl-info">
          <li><b>📰 Nachrichten, Wetter und 🚗 Verkehr</b> pünktlich zur vollen Stunde, kurz zur halben – dieselben geprüften Meldungen wie hier im Heft, Staus von den Autobahnen im Südwesten. Dringende Meldungen (z. B. Falschfahrer) sofort.</li>
          <li><b>🎙️ Die Sendungen:</b> 6–10 Uhr Der Morgen mit Mia und Jonas · 10–15 Uhr Jonas am Mittag · 15–19 Uhr Mia und Jonas am Nachmittag · 19–22 Uhr Der Abend mit Mia · nachts OMNIVIA Nachtmusik – auch nachts Nachrichten, Wetter und Verkehr zur vollen und halben Stunde.</li>
          <li><b>🧩 Rätsel der Stunde</b>, <b>💡 Warum eigentlich?</b>, <b>📅 Heute vor … Jahren</b>, <b>🤓 Schon gewusst?</b> und die <b>🚀 OMNIVIA-Ecke</b>.</li>
          <li><b>🎵 Musik am Stück</b> um 13, 17 und 20 Uhr.</li>
          <li>Alle hören dasselbe zur selben Zeit, wie bei einem echten Sender. Läuft rund um die Uhr, solange die App offen ist.</li>
        </ul>
        <p class="meta">Mia, Jonas und die Nachrichtenstimme sind Computerstimmen (KI) – die Texte schreibt eine KI aus geprüften Infos. Musik mit freien Creative-Commons-Lizenzen (Openverse, ccMixter, Internet Archive, Jamendo), teils nur für nicht-kommerzielle Nutzung – OMNIVIA Radio ist kostenlos und ohne Werbung · Wetter: Open-Meteo · Verkehr: Autobahn GmbH des Bundes · Heute vor: Wikipedia.</p>
        ${lieder.length ? `<details class="rl-musik"><summary>Musik im Sendeplan (${lieder.length})</summary><ul>${lieder.map(y => `<li><b>${esc(y.titel)}</b> – ${esc(y.kuenstler || "")} · ${y.quelle ? `<a href="${esc(y.quelle)}" target="_blank" rel="noopener">Quelle</a>` : ""} ${y.lizenz_url ? `<a href="${esc(y.lizenz_url)}" target="_blank" rel="noopener">${esc(y.lizenz)}</a>` : esc(y.lizenz || "")}</li>`).join("")}</ul></details>` : ""}
      </section>`;
    el.querySelector(".rl-play").onclick = () => (spielt ? R.aus() : R.ein());
    fortschritt();
  }

  // Stil (passt sich den Farben des Hefts an)
  const st = document.createElement("style");
  st.textContent = `
  .radio-live{background:linear-gradient(135deg,#9f1239,#4c0519);color:#fff;border-radius:16px;padding:18px;margin:16px 0;display:grid;grid-template-columns:auto 1fr;gap:6px 16px;align-items:center}
  .radio-live .rl-kopf{grid-column:1/-1;display:flex;gap:10px;align-items:center;font-family:var(--head);font-size:.85rem;opacity:.9}
  .rl-live{background:rgba(255,255,255,.18);border-radius:999px;padding:2px 10px;font-weight:700}
  .radio-live.an .rl-live{background:#fff;color:#9f1239}
  .rl-play{width:72px;height:72px;border-radius:50%;border:0;background:#ff8a3c;color:#fff;font-size:1.7rem;font-weight:700;cursor:pointer;box-shadow:0 4px 14px rgba(0,0,0,.3)}
  .rl-play:focus-visible{outline:3px solid #fff;outline-offset:3px}
  .rl-jetzt{min-width:0}
  .rl-jetzt small{display:block;opacity:.8;font-family:var(--head);font-size:.8rem}
  .rl-jetzt b{display:block;font-family:var(--head);font-size:1.15rem;line-height:1.3}
  .rl-jetzt span{font-size:.9rem;opacity:.9}
  .rl-jetzt a{color:#fff}
  .rl-balken{height:5px;background:rgba(255,255,255,.25);border-radius:9px;margin:8px 0 2px;overflow:hidden}
  .rl-balken i{display:block;height:100%;width:0;background:#ff8a3c;transition:width .9s linear}
  .rl-zeit{font-size:.78rem!important;font-variant-numeric:tabular-nums}
  .rl-text{grid-column:1/-1;font-size:.92rem}
  .rl-drueber{grid-column:1/-1;margin:0;font-size:.9rem;background:rgba(255,255,255,.12);border-radius:10px;padding:6px 10px}
  .rl-text summary{cursor:pointer;opacity:.85}
  .rl-liste{list-style:none;padding:0;margin:0}
  .rl-liste li{display:grid;grid-template-columns:3.2em 1.6em 1fr;gap:8px;padding:9px 0;border-bottom:1px solid var(--line);align-items:baseline}
  .rl-liste time{font-family:var(--head);font-weight:700;color:var(--muted);font-variant-numeric:tabular-nums}
  .rl-liste small{display:block;color:var(--muted)}
  .rl-info{padding-left:1.1em}
  .rl-info li{margin-bottom:6px}
  .rl-musik{margin-top:10px;font-size:.9rem}
  .rl-musik summary{cursor:pointer;font-weight:600}
  .radio-mini{position:fixed;left:8px;right:8px;bottom:calc(70px + env(safe-area-inset-bottom));z-index:59;display:flex;align-items:center;gap:10px;background:#9f1239;color:#fff;border-radius:14px;padding:8px 10px;box-shadow:0 6px 20px rgba(0,0,0,.3);max-width:720px;margin:0 auto}
  .radio-mini[hidden]{display:none}
  .radio-mini .rm-knopf{flex:none;width:42px;height:42px;border-radius:50%;border:0;background:#ff8a3c;color:#fff;font-weight:700;font-size:1rem;cursor:pointer}
  .radio-mini .rm-text{flex:1;min-width:0;color:#fff;text-decoration:none;line-height:1.25}
  .radio-mini .rm-text b,.radio-mini .rm-text small{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .radio-mini .rm-text small{opacity:.85;font-size:.8rem}
  .radio-mini .rm-zu{flex:none;border:0;background:transparent;color:#fff;font-size:1.1rem;width:36px;height:36px;cursor:pointer}
  body.radio-mini-an{padding-bottom:calc(128px + env(safe-area-inset-bottom))}`;
  document.head.appendChild(st);

  const R = window.RADIO = {
    async seite(el) {
      seiteEl = el;
      seiteZeichnen();
      await planHolen();
      if (seiteEl === el) seiteZeichnen();
      clearInterval(R._uhr);
      let zuletztGezeichnet = null;
      R._uhr = setInterval(() => {
        if (!seiteEl || !document.body.contains(seiteEl)) return clearInterval(R._uhr);
        const x = laeuft(), o = plan && plan.find(y => y.o && y.t <= jetzt() && jetzt() < y.t + y.l);
        const key = (x && x.d) + "|" + (o && o.d) + "|" + an;
        if (key !== zuletztGezeichnet) { zuletztGezeichnet = key; seiteZeichnen(); } else fortschritt();
      }, 1000);
    },
    ein() { an = true; musikModus(true); spielen(); melden(); },
    aus() { an = false; clearInterval(takt); kanaele.forEach(freigeben); if (notfall) { notfall = null; } musikModus(false); melden(); },
    an: () => an,
    // Für Ansagen anderer Apps: Radio leiser (true) und wieder normal (false)
    ducken(ja) {
      leise = ja ? 0.2 : 1;
      if (notfall && kanaele[0]) lautstaerke(kanaele[0], leise); else tick();
    },
    _leise: () => leise,
    jetzt: () => jetztLaeuft(),
    beiAenderung: f => horcher.add(f),
    _quelle: QUELLE,
    _pult: () => kanaele.map(k => ({ art: k.item && k.item.art, o: k.item && k.item.o, an: k.gestartet && !k.el.paused, g: k.gain ? +k.gain.gain.value.toFixed(2) : +k.el.volume.toFixed(2), pos: +k.el.currentTime.toFixed(1) }))
  };
})();
