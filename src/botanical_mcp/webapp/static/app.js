// Herbarium PWA – vanilla JS, no build step.
// Scan → result page built from the data sources (no AI). Claude only answers questions in the question field.
const $ = (sel, el = document) => el.querySelector(sel);
const view = $("#view");
const state = { token: load("token"), photos: [], location: null, find: null, cards: {} };

const ORGANS = [["auto", "Organ?"], ["flower", "Blüte"], ["leaf", "Blatt"], ["fruit", "Frucht"], ["habit", "Ganze Pflanze"], ["bark", "Rinde/Stängel"]];
const VERDICT = {
  confident: ["✅", "Sicher", "ok"], probable: ["🟢", "Wahrscheinlich", "ok"],
  possible: ["🟡", "Möglich", "warn"], uncertain: ["🟠", "Unsicher", "warn"], confirmed: ["✅", "Bestätigt", "ok"],
};
const ENGINE = { plantnet: "Pl@ntNet", plantid: "Plant.id", claude_visual: "Claude" };
const MONTHS = ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"];

function load(k) { try { return localStorage.getItem(k); } catch { return null; } }
function store(k, v) { try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch {} }
function esc(s) { return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
function md(text) {
  const lines = esc(text).split(/\n/);
  let html = "", list = false;
  for (let line of lines) {
    line = line.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/(^|[^*])\*([^*\s][^*]*?)\*/g, "$1<i>$2</i>")
      .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
    const m = line.match(/^\s*[-•*]\s+(.*)/);
    if (m) { if (!list) { html += "<ul>"; list = true; } html += `<li>${m[1]}</li>`; continue; }
    if (list) { html += "</ul>"; list = false; }
    const h = line.match(/^#{1,4}\s+(.*)/);
    html += h ? `<p><b>${h[1]}</b></p>` : (line.trim() ? `<p>${line}</p>` : "");
  }
  return html + (list ? "</ul>" : "");
}
function photoUrl(path) { return `/api/photo?path=${encodeURIComponent(path)}&t=${encodeURIComponent(state.token || "")}`; }
function uploadUrl(name) { return `/api/upload/${encodeURIComponent(name)}?t=${encodeURIComponent(state.token || "")}`; }
const IUCN = { LEAST_CONCERN: "nicht gefährdet", NEAR_THREATENED: "Vorwarnliste", VULNERABLE: "gefährdet", ENDANGERED: "stark gefährdet",
  CRITICALLY_ENDANGERED: "vom Aussterben bedroht", EXTINCT_IN_THE_WILD: "in der Natur ausgestorben", EXTINCT: "ausgestorben", DATA_DEFICIENT: "unzureichende Daten" };
let regionNames = null; try { regionNames = new Intl.DisplayNames(["de"], { type: "region" }); } catch {}
function country(code) { try { return (code && code.length === 2 && regionNames?.of(code)) || code; } catch { return code; } }
function uniq(list) { const seen = new Set(); return (list || []).filter(x => { const k = String(x).toLowerCase(); if (seen.has(k)) return false; seen.add(k); return true; }); }
document.addEventListener("error", e => { if (e.target.tagName === "IMG" && e.target.closest(".ref, .refbig, .look")) e.target.remove(); }, true);
function verdictBadge(v) { const [i, l, c] = VERDICT[v] || ["❔", v, "warn"]; return `<span class="verdict ${c}">${i} ${esc(l)}</span>`; }

async function api(path, opts = {}) {
  const headers = opts.headers || {};
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  if (opts.json) { headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(opts.json); }
  const res = await fetch(path, { ...opts, headers });
  if (res.status === 401) { store("token", null); state.token = null; renderLogin(); throw new Error("login"); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Fehler ${res.status}`);
  return data;
}

// ---------------------------------------------------------------- navigation
function setTab(tab) {
  document.querySelectorAll("#tabs button").forEach(b => b.classList.toggle("active", b.dataset.tab === tab));
  if (tab === "home") renderHome();
  if (tab === "finds") renderFinds();
  if (tab === "herbarium") renderHerbarium();
}
document.querySelectorAll("#tabs button").forEach(b => b.addEventListener("click", () => { location.hash = b.dataset.tab; }));
window.addEventListener("hashchange", route);
function route() {
  if (!state.token) return renderLogin();
  $("#tabs").hidden = false;
  const [tab, arg] = location.hash.slice(1).split("/");
  if (tab === "find" && arg) { markTab("finds"); return openFind(arg); }
  if (tab === "plant" && arg) { markTab("herbarium"); return renderEntry(decodeURIComponent(arg)); }
  setTab(tab || "home");
}
function markTab(t) { document.querySelectorAll("#tabs button").forEach(b => b.classList.toggle("active", b.dataset.tab === t)); }

// ---------------------------------------------------------------- login
function renderLogin() {
  $("#tabs").hidden = true;
  view.innerHTML = `<div class="hero"><div class="shutter">🌿</div><h1>Mein Herbarium</h1>
    <p class="muted">Bitte App-Passwort eingeben</p>
    <form id="login" class="card" style="width:100%"><input type="password" id="pw" autocomplete="current-password" placeholder="Passwort">
    <p><button style="width:100%">Anmelden</button></p><p class="error" id="err"></p></form></div>`;
  $("#login").addEventListener("submit", async e => {
    e.preventDefault();
    try {
      const r = await fetch("/api/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ password: $("#pw").value }) });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Falsches Passwort");
      state.token = d.token; store("token", d.token); location.hash = "home"; route();
    } catch (err) { $("#err").textContent = err.message; }
  });
}

// ---------------------------------------------------------------- home / camera
function locate() {
  if (!navigator.geolocation) return;
  navigator.geolocation.getCurrentPosition(
    p => { state.location = { latitude: p.coords.latitude, longitude: p.coords.longitude, accuracy: p.coords.accuracy }; const g = $("#gps"); if (g) g.textContent = `📍 Standort erfasst (±${Math.round(p.coords.accuracy)} m)`; },
    () => { const g = $("#gps"); if (g) g.textContent = "📍 Kein Standort – Bestimmung klappt trotzdem"; },
    { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 });
}

async function shrink(file, maxSide = 2400) {
  try {
    const bmp = await createImageBitmap(file, { imageOrientation: "from-image" });
    const scale = Math.min(1, maxSide / Math.max(bmp.width, bmp.height));
    const c = document.createElement("canvas");
    c.width = Math.round(bmp.width * scale); c.height = Math.round(bmp.height * scale);
    c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
    return await new Promise(r => c.toBlob(b => r(b || file), "image/jpeg", 0.88));
  } catch { return file; }
}

function pickPhoto(cb, gallery = false) {
  const input = gallery ? $("#gallery") : $("#camera");
  input.value = "";
  input.onchange = async () => { for (const f of input.files) cb(await shrink(f)); };
  input.click();
}

function renderHome() {
  const n = state.photos.length;
  const defaultOrgan = ["habit", "flower", "leaf", "fruit", "bark"];
  view.innerHTML = `<div class="hero">
      <h1>🌿 Was wächst da?</h1>
      <p class="muted">${n ? "Noch ein Detailfoto? Blüte, Blatt, Frucht machen die Bestimmung sicherer." : "Tippe, fotografiere – fertig."}</p>
      <button class="shutter" id="shoot">📷<small>${n ? "+ Foto" : "Foto"}</small></button>
      <div class="thumbs" id="thumbs"></div>
      ${n ? `<input id="note" placeholder="Optional: Notiz zum Fund">
      <div class="row center" style="margin-top:12px">
        <button class="secondary" id="fromGallery">🖼️ Galerie</button>
        <button id="go">🔎 Bestimmen (${n} Foto${n > 1 ? "s" : ""})</button></div>`
      : `<button class="secondary" id="fromGallery">🖼️ Aus Galerie wählen</button>`}
      <p class="gps" id="gps">📍 Suche Standort…</p></div>`;
  const thumbs = $("#thumbs");
  state.photos.forEach((p, i) => {
    if (!p.organ) p.organ = defaultOrgan[i] || "auto";
    const el = document.createElement("div"); el.className = "thumb";
    el.innerHTML = `<img src="${p.url}" alt=""><button class="x" aria-label="entfernen">✕</button>
      <select>${ORGANS.map(([v, l]) => `<option value="${v}" ${v === p.organ ? "selected" : ""}>${l}</option>`).join("")}</select>`;
    $("select", el).onchange = e => { p.organ = e.target.value; };
    $(".x", el).onclick = () => { state.photos.splice(i, 1); renderHome(); };
    thumbs.appendChild(el);
  });
  const add = blob => { if (state.photos.length < 5) state.photos.push({ blob, url: URL.createObjectURL(blob) }); renderHome(); };
  $("#shoot").onclick = () => pickPhoto(add);
  $("#fromGallery").onclick = () => pickPhoto(add, true);
  if ($("#go")) $("#go").onclick = submitFind;
  if (state.location) $("#gps").textContent = `📍 Standort erfasst (±${Math.round(state.location.accuracy)} m)`; else locate();
}

async function submitFind() {
  const btn = $("#go"); btn.disabled = true; btn.textContent = "🔎 Bestimme…";
  const fd = new FormData();
  state.photos.forEach((p, i) => fd.append("photos", p.blob, `foto${i + 1}.jpg`));
  fd.append("organs", state.photos.map(p => p.organ || "auto").join(","));
  if (state.location) { fd.append("latitude", state.location.latitude); fd.append("longitude", state.location.longitude); fd.append("accuracy_m", state.location.accuracy); }
  fd.append("note", $("#note")?.value || "");
  try {
    const find = await api("/api/finds", { method: "POST", body: fd });
    state.photos = []; state.find = find; location.hash = `find/${find.id}`;
  } catch (e) { btn.disabled = false; btn.textContent = "🔎 Nochmal versuchen"; alert(e.message); }
}

// ---------------------------------------------------------------- result page
function currentName(f) {
  const c = f.identification?.candidates || [];
  return f.chosen?.scientific_name || c[0]?.scientific_name;
}
function loc(f) { return f.location ? `&lat=${f.location.latitude}&lon=${f.location.longitude}` : ""; }
function card(part, name, f) {
  const key = `${part}|${name}|${loc(f)}`;
  if (!state.cards[key]) state.cards[key] = api(`/api/species/${part}?name=${encodeURIComponent(name)}${loc(f)}`).catch(e => { delete state.cards[key]; return { error: e.message }; });
  return state.cards[key];
}

async function openFind(id) {
  view.innerHTML = `<p class="muted">Lade…</p>`;
  try {
    const f = state.find?.id === id ? state.find : await api(`/api/finds/${id}`);
    state.find = f; renderFind();
  } catch (e) { view.innerHTML = `<p class="error">${esc(e.message)}</p>`; }
}

function renderFind() {
  const f = state.find, ident = f.identification || {}, cands = ident.candidates || [];
  const name = currentName(f);
  const top = cands.find(c => c.scientific_name === name) || cands[0];
  // only "possible"/"uncertain" warrant the big key box; "probable" is good enough with a single engine
  const doubtful = !top || ["possible", "uncertain"].includes(top.verdict);
  const engines = (ident.engines || []).map(e => `<span class="chip ${e.status === "ok" ? "" : "off"}">${esc(ENGINE[e.provider] || e.provider)}${e.status === "ok" ? "" : " ✕"}</span>`).join("");
  view.innerHTML = `
    <div class="strip">${f.photos.map(p => `<img src="${uploadUrl(p.name)}" alt="">`).join("")}</div>
    ${top ? `<div class="result card">
        ${verdictBadge(top.verdict)} ${f.chosen?.by_user ? `<span class="chip">von dir gewählt</span>` : ""}
        <h1 id="title">${esc(top.common_names?.[0] || top.scientific_name)}</h1>
        <p class="sci"><i>${esc(top.scientific_name)}</i>${top.family ? ` · ${esc(top.family)}` : ""}</p>
        <div class="meter"><span style="width:${Math.round(top.evidence_score * 100)}%"></span></div>
        <p class="muted">Evidenz ${Math.round(top.evidence_score * 100)} % · ${engines}</p>
      </div>` : `<div class="card"><h1>🤷 Keine Bestimmung</h1><p class="muted">${esc(ident.summary || "")}</p></div>`}
    ${ident.image_issues?.length ? `<p class="muted">⚠️ ${esc(ident.image_issues.join("; "))}</p>` : ""}
    ${top && (doubtful || cands.length > 1 || (f.missing_organs || []).length) ? keyBox(f, cands, name, doubtful) : ""}
    <div id="saveBox">${saveBox(f)}</div>
    ${name ? `<div id="sp"></div>` : ""}
    <div id="qa"></div>`;
  wireKey(f);
  $("#doSave")?.addEventListener("click", saveFind);
  if (name) renderSpecies(f, name);
  if (name) renderQA({ qa: f.qa, saved: !!f.saved, ask: async q => { state.find = await api(`/api/finds/${f.id}/ask`, { method: "POST", json: { question: q } }); return state.find.qa; } });
  window.scrollTo({ top: 0 });
}

function keyBox(f, cands, name, doubtful) {
  const miss = f.missing_organs || [];
  const inner = `<div class="cands">${cands.slice(0, 4).map(c => `<div class="cand ${c.scientific_name === name ? "sel" : ""}" data-name="${esc(c.scientific_name)}">
        <div class="ref" data-ref="${esc(c.scientific_name)}"><span>🌱</span></div>
        <b data-label="${esc(c.scientific_name)}">${esc(c.common_names?.[0] || c.scientific_name)}</b><i>${esc(c.scientific_name)}</i>
        <span class="muted">${(VERDICT[c.verdict] || [""])[0]} ${Math.round(c.evidence_score * 100)} %</span>
        ${c.scientific_name === name ? `<span class="chip">ausgewählt</span>` : `<button class="small" data-choose="${esc(c.scientific_name)}">Das ist sie</button>`}
      </div>`).join("")}</div>
    ${miss.length && !f.saved ? `<p><b>📷 Weiteres Foto hilft:</b></p><div class="opts">${miss.slice(0, 4).map(o => `<button class="secondary small" data-organ="${o.organ}">+ ${esc(o.label)}</button>`).join("")}</div>` : ""}
    <p id="keyStatus" class="muted"></p>`;
  if (!doubtful) return `<details class="card keymini"><summary>🔍 Andere Kandidaten & Detailfoto</summary>${inner}</details>`;
  return `<div class="card key"><h2>🗝️ Noch nicht ganz sicher</h2>
    <p class="muted">Vergleich die Bilder mit deiner Pflanze – oder mach ein weiteres Foto, dann bestimme ich neu.</p>${inner}</div>`;
}

function wireKey(f) {
  view.querySelectorAll("[data-ref]").forEach(async el => {
    const o = await card("overview", el.dataset.ref, f);
    if (o.photo) el.innerHTML = `<img src="${esc(o.photo.url || o.photo.square)}" alt="" loading="lazy">`;
    const label = el.parentElement.querySelector("[data-label]");
    if (label && o.common_names?.[0] && label.textContent === el.dataset.ref) label.textContent = o.common_names[0];
  });
  view.querySelectorAll("[data-choose]").forEach(b => b.onclick = async () => {
    try { state.find = await api(`/api/finds/${f.id}/choose`, { method: "POST", json: { scientific_name: b.dataset.choose } }); renderFind(); }
    catch (e) { alert(e.message); }
  });
  view.querySelectorAll("[data-organ]").forEach(b => b.onclick = () => pickPhoto(async blob => {
    $("#keyStatus").textContent = "🔎 Bestimme neu mit dem zusätzlichen Foto…";
    view.querySelectorAll("[data-organ]").forEach(x => x.disabled = true);
    const fd = new FormData(); fd.append("photos", blob, "detail.jpg"); fd.append("organs", b.dataset.organ);
    try { state.find = await api(`/api/finds/${f.id}/photos`, { method: "POST", body: fd }); renderFind(); }
    catch (e) { $("#keyStatus").textContent = "⚠️ " + e.message; view.querySelectorAll("[data-organ]").forEach(x => x.disabled = false); }
  }));
}

function saveBox(f) {
  if (f.saved) return `<a class="card saved row" href="#plant/${encodeURIComponent(f.saved.slug)}">✅ Im Herbarium${f.saved.milestone ? ` – ${esc(f.saved.milestone)}` : ""} <span style="margin-left:auto">Zur Seite →</span></a>`;
  if (!currentName(f)) return "";
  return `<button id="doSave" class="wide">💾 Ins Herbarium aufnehmen</button>`;
}

async function saveFind() {
  const b = $("#doSave"); b.disabled = true; b.textContent = "💾 Speichere…";
  try { state.find = await api(`/api/finds/${state.find.id}/save`, { method: "POST" }); $("#saveBox").innerHTML = saveBox(state.find); }
  catch (e) { b.disabled = false; b.textContent = "💾 Nochmal versuchen"; alert(e.message); }
}

// ---------------------------------------------------------------- species sections (filled as each source answers)
function section(id, title) { return `<section class="card" id="${id}"><h2>${title}</h2><div class="body"><p class="muted loading">Lade…</p></div></section>`; }
function fill(id, html) { const el = $(`#${id} .body`); if (el) el.innerHTML = html; }
function fail(d) { return `<p class="muted">⚠️ ${esc(d.error)}</p>`; }

function renderSpecies(f, name) {
  $("#sp").innerHTML = section("s-over", "🌿 Steckbrief") + section("s-phen", "🗓️ Blüte & Frucht") + section("s-story", "📖 Wissen")
    + section("s-dist", "🌍 Verbreitung") + section("s-looks", "👯 Verwechslungsgefahr");
  card("overview", name, f).then(o => {
    if (o.error) return fill("s-over", fail(o));
    if (o.common_names?.[0] && !f.chosen) { const t = $("#title"); if (t) t.textContent = o.common_names[0]; }
    fill("s-over", `${o.photo ? `<figure class="refbig"><img src="${esc(o.photo.url)}" alt=""><figcaption>Vergleichsbild: ${esc(o.photo.attribution || "iNaturalist")}</figcaption></figure>` : ""}
      <dl class="facts">
        ${o.common_names?.length ? `<dt>Namen</dt><dd>${esc(uniq(o.common_names).join(", "))}</dd>` : ""}
        <dt>Familie</dt><dd>${esc(o.family || "–")}${o.order ? ` <span class="muted">(${esc(o.order)})</span>` : ""}</dd>
        ${o.observations_worldwide ? `<dt>Beobachtungen</dt><dd>${o.observations_worldwide.toLocaleString("de-DE")} weltweit (iNaturalist)</dd>` : ""}
        ${o.iucn ? `<dt>Rote Liste</dt><dd>${esc(IUCN[o.iucn] || o.iucn)} <span class="muted">(IUCN global)</span></dd>` : ""}
        ${o.regional_statuses?.filter(r => r.place).length ? `<dt>Regional</dt><dd>${o.regional_statuses.filter(r => r.place).map(r => `${esc(r.status)} (${esc(r.place)})`).join(", ")}</dd>` : ""}
      </dl>
      <p class="muted">${o.inaturalist_url ? `<a href="${esc(o.inaturalist_url)}" target="_blank" rel="noopener">iNaturalist</a> · ` : ""}${o.gbif_url ? `<a href="${esc(o.gbif_url)}" target="_blank" rel="noopener">GBIF</a>` : ""}</p>`);
  });
  card("phenology", name, f).then(p => {
    if (p.error) return fill("s-phen", fail(p));
    if (!p.flowering && !p.fruiting) return fill("s-phen", `<p class="muted">Keine Daten zur Blütezeit gefunden.</p>`);
    fill("s-phen", `${bars("🌸 Blüte", p.flowering)}${bars("🍒 Frucht", p.fruiting)}
      <p class="muted">${esc(p.scope)} · ${p.url ? `<a href="${esc(p.url)}" target="_blank" rel="noopener">iNaturalist</a>` : "iNaturalist"}</p>`);
  });
  card("stories", name, f).then(s => {
    if (s.error) return fill("s-story", fail(s));
    const secs = s.sections || [];
    const tox = secs.find(x => x.category === "toxicity");
    fill("s-story", `${secs.filter(x => x.category !== "toxicity").map((x, i) => `<details ${i === 0 ? "open" : ""}><summary>${esc(x.title)}</summary>${md(x.text)}
        <p class="muted">Quelle: <a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.source)}</a> (CC BY-SA)</p></details>`).join("") || `<p class="muted">Kein Lexikon-Artikel gefunden.</p>`}
      <div class="warnbox"><b>⚠️ Essbar oder giftig?</b>${tox ? md(tox.text.slice(0, 900) + (tox.text.length > 900 ? "…" : "")) : `<p>${esc(s.toxicity_note)}</p>`}<p>${esc(s.warning)}</p></div>`);
  });
  card("distribution", name, f).then(d => {
    if (d.error) return fill("s-dist", fail(d));
    const max = Math.max(1, ...(d.top_countries || []).map(c => c.records || 0));
    fill("s-dist", `${d.records_within_25km != null ? `<p>📍 <b>${d.records_within_25km.toLocaleString("de-DE")}</b> Nachweise im Umkreis von 25 km um deinen Fund (GBIF)</p>` : ""}
      ${d.native?.length ? `<p><b>Heimisch:</b> ${d.native.map(r => `<span class="chip">${esc(r)}</span>`).join("")}</p>` : ""}
      ${d.introduced?.length ? `<p><b>Eingeführt:</b> ${d.introduced.map(r => `<span class="chip off">${esc(r)}</span>`).join("")}</p>` : ""}
      ${d.top_countries?.length ? `<p><b>Meiste Nachweise</b></p><div class="hbars">${d.top_countries.map(c => `<div><span>${esc(country(c.country))}</span><i style="width:${Math.max(2, (c.records || 0) / max * 100)}%"></i><small>${(c.records || 0).toLocaleString("de-DE")}</small></div>`).join("")}</div>` : ""}
      <p class="muted">${esc(d.note)}</p>`);
  });
  card("lookalikes", name, f).then(l => {
    if (l.error) return fill("s-looks", fail(l));
    if (!l.lookalikes?.length) return fill("s-looks", `<p class="muted">Keine bekannten Verwechslungen.</p>`);
    fill("s-looks", `<div class="scroller">${l.lookalikes.map(x => `<div class="look">
        ${x.photo ? `<img src="${esc(x.photo.url || x.photo.square)}" alt="" loading="lazy">` : `<div class="noimg">🌱</div>`}
        <b>${esc(x.common_name || x.scientific_name)}</b><i>${esc(x.scientific_name)}</i>
        <button class="small secondary" data-diff="${esc(x.common_name || x.scientific_name)}">Unterschied?</button></div>`).join("")}</div>
      <p class="muted">${esc(l.source)}</p>`);
    view.querySelectorAll("[data-diff]").forEach(b => b.onclick = () => askPrefill(`Wie unterscheide ich sie sicher von ${b.dataset.diff}?`));
  });
}

function bars(label, h) {
  if (!h) return "";
  const vals = h.histogram?.length === 12 ? h.histogram : MONTHS.map((_, i) => (h.months || []).includes(i + 1) ? 1 : 0);
  const max = Math.max(1, ...vals);
  return `<p><b>${label}</b>${h.peak ? ` <span class="muted">· Höhepunkt ${esc(h.peak)}</span>` : ""}</p>
    <div class="vbars">${vals.map((v, i) => `<div class="${(h.months || []).includes(i + 1) ? "on" : ""}"><i style="height:${Math.max(4, v / max * 100)}%"></i><small>${MONTHS[i]}</small></div>`).join("")}</div>`;
}

// ---------------------------------------------------------------- questions (the only AI part)
// ctx: { qa: [{question, answer}], saved: bool, ask: async question => updated qa list }
function renderQA(ctx) {
  const box = $("#qa"); if (!box) return;
  const sugg = ["Wie sicher ist die Bestimmung?", "Ist sie giftig oder essbar?", "Was ist das Besondere an ihr?"];
  box.innerHTML = `<section class="card"><h2>💬 Frag Claude</h2>
    ${(ctx.qa || []).map(q => `<div class="q">${esc(q.question)}</div><div class="a">${md(q.answer)}</div>`).join("")}
    <div class="opts">${sugg.map(s => `<button class="secondary small" data-sugg="${esc(s)}">${esc(s)}</button>`).join("")}</div>
    <div class="row ask"><input id="question" placeholder="Eigene Frage zu dieser Pflanze…" enterkeyhint="send"><button id="askBtn" aria-label="Fragen">➤</button></div>
    <p class="muted">Nur hier wird KI benutzt.${ctx.saved ? " Antworten landen auf der Herbarium-Seite." : ""}</p></section>`;
  box.querySelectorAll("[data-sugg]").forEach(b => b.onclick = () => askPrefill(b.dataset.sugg));
  const go = async () => {
    const i = $("#question"), b = $("#askBtn"), q = i.value.trim(); if (!q) return;
    b.disabled = true; i.disabled = true; b.textContent = "…";
    try { ctx.qa = await ctx.ask(q); renderQA(ctx); $("#qa").scrollIntoView({ block: "end" }); }
    catch (e) { alert(e.message); b.disabled = false; i.disabled = false; b.textContent = "➤"; }
  };
  $("#askBtn").onclick = go;
  $("#question").addEventListener("keydown", e => { if (e.key === "Enter") go(); });
}
function askPrefill(text) { const i = $("#question"); if (!i) return; i.value = text; i.scrollIntoView({ behavior: "smooth", block: "center" }); i.focus(); }

// ---------------------------------------------------------------- finds list
async function renderFinds() {
  view.innerHTML = `<h1>📷 Meine Funde</h1><div id="list" class="muted">Lade…</div>`;
  const d = await api("/api/finds");
  $("#list").innerHTML = d.finds.length ? d.finds.map(f => `<a class="card row" style="text-decoration:none;color:inherit" href="#find/${f.id}">
      ${f.photo ? `<img src="${uploadUrl(f.photo)}" style="width:56px;height:56px;object-fit:cover;border-radius:12px">` : "🌱"}
      <div><b>${esc(f.common_name || f.title || "Unbestimmt")}</b>${f.title ? `<br><i class="muted">${esc(f.title)}</i>` : ""}
      <div class="muted">${esc((f.created_at || "").slice(0, 16).replace("T", " "))} · ${(VERDICT[f.verdict] || ["❔"])[0]} ${f.saved ? "· 💾" : ""} ${f.questions ? `· 💬 ${f.questions}` : ""}</div></div></a>`).join("")
    : `<p class="muted">Noch keine Funde – ab nach draußen! 🌼</p>`;
}

// ---------------------------------------------------------------- herbarium
async function renderHerbarium() {
  view.innerHTML = `<h1>🌿 Mein Herbarium</h1><div id="h" class="muted">Lade…</div>`;
  const d = await api("/api/herbarium");
  const s = d.stats;
  $("#h").innerHTML = `<div class="card stats"><div><b>${s.species}</b>Arten</div><div><b>${d.families}</b>Familien</div><div><b>${s.sightings}</b>Funde</div></div>
    ${s.next_milestone?.species ? `<p class="muted">🏆 Noch ${s.next_milestone.to_go} bis ${s.next_milestone.species} Arten</p>` : ""}
    ${s.in_bloom_this_month?.length ? `<p>🌸 Blüht gerade: ${s.in_bloom_this_month.map(b => `<a href="#plant/${encodeURIComponent(b.slug)}">${esc(b.name)}</a>`).join(", ")}</p>` : ""}
    <div class="grid">${d.entries.map(e => `<div class="plant" data-slug="${esc(e.slug)}">
      ${e.thumb ? `<img src="${photoUrl(e.thumb)}" loading="lazy" alt="">` : `<div class="noimg">🌱</div>`}
      <div><b>${esc(e.common_name || e.scientific_name)}</b><br><i>${esc(e.scientific_name)}</i></div></div>`).join("") || `<p class="muted">Noch leer – dein erster Fund wartet draußen.</p>`}</div>`;
  view.querySelectorAll(".plant").forEach(p => p.onclick = () => { location.hash = `plant/${encodeURIComponent(p.dataset.slug)}`; });
}

// A herbarium page uses the same building blocks as a fresh scan, plus "my finds".
async function renderEntry(slug) {
  view.innerHTML = `<p class="muted">Lade…</p>`;
  let e;
  try { e = await api(`/api/herbarium/${encodeURIComponent(slug)}`); } catch (err) { view.innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
  const name = e.scientific_name;
  const sightings = e.sightings || [];
  const last = sightings[sightings.length - 1] || {};
  const ident = last.identification || {};
  const ctx = { location: last.latitude != null ? { latitude: last.latitude, longitude: last.longitude } : null };
  const photos = sightings.slice().reverse().flatMap(s => s.photos);
  const common = (e.common_names?.de || e.common_names?.en || [])[0];
  const score = typeof ident.evidence_score === "number" ? ident.evidence_score : null;
  const engines = (ident.engines || []).map(x => `<span class="chip">${esc(ENGINE[x] || x)}</span>`).join("");
  // Entries saved by the scan flow carry data-derived facts that the sections above already show;
  // older entries have hand-written fun facts worth keeping.
  const scanned = sightings.some(s => (s.identification?.summary || "").startsWith("Bestimmt per App"));
  const facts = scanned ? [] : e.story?.fun_facts || [];
  view.innerHTML = `
    ${photos.length ? `<div class="strip">${photos.map(p => `<img src="${photoUrl(p)}" alt="" loading="lazy">`).join("")}</div>` : ""}
    <div class="result card">
      ${verdictBadge(e.status)}
      <h1 id="title">${esc(common || name)}</h1>
      <p class="sci"><i>${esc(name)}</i>${e.family ? ` · ${esc(e.family)}` : ""}</p>
      ${score != null ? `<div class="meter"><span style="width:${Math.round(score * 100)}%"></span></div>
      <p class="muted">Evidenz ${Math.round(score * 100)} % · ${engines}</p>` : engines ? `<p class="muted">${engines}</p>` : ""}
    </div>
    <div class="card saved row">✅ Im Herbarium <span style="margin-left:auto" class="muted">${sightings.length} Fund${sightings.length === 1 ? "" : "e"}</span></div>
    <div id="sp"></div>
    <section class="card"><h2>📍 Meine Funde</h2>${sightings.slice().reverse().map(s => `<div class="sighting"><b>${esc(s.date)}</b> ${esc(s.place || s.country || "")}
      ${s.latitude != null ? ` · <a target="_blank" rel="noopener" href="https://www.openstreetmap.org/?mlat=${s.latitude}&mlon=${s.longitude}#map=16/${s.latitude}/${s.longitude}">Karte</a>` : ""}
      ${s.habitat_note ? `<div class="muted">${esc(s.habitat_note)}</div>` : ""}${s.note ? `<div>${md(s.note)}</div>` : ""}
      ${s.identification?.summary ? `<div class="muted">${esc(s.identification.summary)}</div>` : ""}</div>`).join("")}</section>
    ${facts.length ? `<section class="card"><h2>🤓 Fun Facts</h2><ul>${facts.map(f => `<li>${md(f).replace(/^<p>|<\/p>$/g, "")}</li>`).join("")}</ul></section>` : ""}
    <div id="qa"></div>`;
  renderSpecies(ctx, name);
  renderQA({ qa: e.questions, saved: true, ask: async q => (await api(`/api/herbarium/${encodeURIComponent(e.slug)}/ask`, { method: "POST", json: { question: q } })).questions });
  window.scrollTo({ top: 0 });
}

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
route();
