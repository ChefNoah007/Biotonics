// Herbarium PWA – vanilla JS, no build step.
const $ = (sel, el = document) => el.querySelector(sel);
const view = $("#view");
const state = { token: load("token"), photos: [], location: null, chat: null, poll: null, events: [] };

const TOOL_LABELS = {
  identify_plant: "🔎 Bestimme mit allen Erkennungsdiensten", compare_identifications: "⚖️ Vergleiche Vorschläge",
  find_similar_species: "👯 Suche Doppelgänger", get_species_profile: "📖 Lade Steckbrief",
  get_species_phenology: "🗓️ Prüfe Blütezeit", get_plant_stories: "📜 Suche Geschichten & Fun Facts",
  get_morphology_reference: "🔬 Vergleiche Merkmale", get_species_distribution: "🌍 Prüfe Verbreitung",
  start_determination: "🗝️ Starte Bestimmungsschlüssel", answer_determination_question: "✍️ Notiere Antwort",
  close_determination: "✅ Bestimmung abgeschlossen", save_to_herbarium: "💾 Speichere im Herbarium",
  herbarium_add_question: "💾 Speichere Frage", search_local_flora: "📍 Schaue, was hier wächst",
  lookup_place: "🗺️ Bestimme Ort", compare_species: "⚖️ Vergleiche Arten", search_species: "🔤 Suche Artnamen",
  herbarium_add_note: "💾 Speichere Notiz", herbarium_update_entry: "💾 Aktualisiere Eintrag", get_herbarium_entry: "📚 Lese Herbarium",
};
const ORGANS = [["auto", "Organ?"], ["flower", "Blüte"], ["leaf", "Blatt"], ["fruit", "Frucht"], ["habit", "Ganze Pflanze"], ["bark", "Rinde/Stängel"]];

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
function inboxUrl(name) { return `/api/upload/${encodeURIComponent(name)}?t=${encodeURIComponent(state.token || "")}`; }

async function api(path, opts = {}) {
  const headers = opts.headers || {};
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  const res = await fetch(path, { ...opts, headers });
  if (res.status === 401) { store("token", null); state.token = null; renderLogin(); throw new Error("login"); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Fehler ${res.status}`);
  return data;
}

// ---------------------------------------------------------------- navigation
function setTab(tab) {
  document.querySelectorAll("#tabs button").forEach(b => b.classList.toggle("active", b.dataset.tab === tab));
  stopPolling();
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
  if (tab === "find" && arg) { markTab("finds"); return openChat(arg); }
  if (tab === "plant" && arg) { markTab("herbarium"); return renderEntry(decodeURIComponent(arg)); }
  setTab(tab || "home");
}
function markTab(t) { document.querySelectorAll("#tabs button").forEach(b => b.classList.toggle("active", b.dataset.tab === t)); stopPolling(); }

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
      <p class="muted">${n ? "Noch ein Detailfoto? Blüte, Blatt (oben/unten), Frucht helfen sehr." : "Tippe, fotografiere – ich erzähl dir den Rest."}</p>
      <button class="shutter" id="shoot">📷<small>${n ? "+ Foto" : "Foto"}</small></button>
      <div class="thumbs" id="thumbs"></div>
      ${n ? `<textarea id="note" rows="2" placeholder="Optional: Notiz oder z. B. „Flora Incognita sagt Wiesen-Salbei“"></textarea>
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
  const btn = $("#go"); btn.disabled = true; btn.textContent = "⏳ Lade hoch…";
  const fd = new FormData();
  state.photos.forEach((p, i) => fd.append("photos", p.blob, `foto${i + 1}.jpg`));
  fd.append("organs", state.photos.map(p => p.organ || "auto").join(","));
  if (state.location) { fd.append("latitude", state.location.latitude); fd.append("longitude", state.location.longitude); fd.append("accuracy_m", state.location.accuracy); }
  fd.append("note", $("#note")?.value || "");
  try {
    const chat = await api("/api/finds", { method: "POST", body: fd });
    state.photos = []; location.hash = `find/${chat.id}`;
  } catch (e) { btn.disabled = false; btn.textContent = "🔎 Nochmal versuchen"; alert(e.message); }
}

// ---------------------------------------------------------------- chat
function stopPolling() { if (state.poll) { clearTimeout(state.poll); state.poll = null; } }

async function openChat(id) {
  view.innerHTML = `<div class="chat" id="chat"></div><div class="composer"><div class="row">
      <button class="secondary" id="addPhoto" aria-label="Foto">📷</button>
      <input id="text" placeholder="Frage oder Antwort…" enterkeyhint="send">
      <button id="send" aria-label="Senden">➤</button></div></div>`;
  state.chat = { id, events: [], data: null };
  $("#send").onclick = () => send();
  $("#text").addEventListener("keydown", e => { if (e.key === "Enter") send(); });
  $("#addPhoto").onclick = () => pickPhoto(blob => send("", blob));
  await refresh(true);
}

async function refresh(first = false) {
  const c = state.chat; if (!c) return;
  try {
    const d = await api(`/api/finds/${c.id}?since=${c.events.length}`);
    c.data = d; c.events.push(...d.events);
    renderChat();
    if (d.status === "working") state.poll = setTimeout(refresh, 1500);
  } catch (e) { if (first) view.innerHTML = `<p class="error">${esc(e.message)}</p>`; }
}

function renderChat() {
  const c = state.chat, box = $("#chat"); if (!box) return;
  let html = c.data?.title ? `<h1>${esc(c.data.title)}</h1>` : "";
  const lastQ = c.events.map(e => e.kind).lastIndexOf("question");
  c.events.forEach((e, i) => {
    if (e.kind === "user") html += `<div class="msg user">${(e.photos || []).map(p => `<img src="${inboxUrl(p)}" alt="">`).join("")}${e.text ? md(e.text) : ""}</div>`;
    else if (e.kind === "assistant") html += `<div class="msg assistant">${md(e.text)}</div>`;
    else if (e.kind === "tool") html += `<div class="tool">${esc(TOOL_LABELS[e.name] || "⚙️ " + e.name)}</div>`;
    else if (e.kind === "question") {
      const active = i === lastQ && c.data?.pending_question;
      html += `<div class="msg assistant question"><div class="q">${md(e.question)}</div>
        ${e.hint ? `<p class="muted">💡 ${esc(e.hint)}</p>` : ""}
        ${e.request_photo ? `<p class="muted">📷 Hilfreich: ${esc(e.request_photo)}</p>` : ""}
        ${active ? `<div class="opts">${(e.options || []).map(o => `<button data-answer="${esc(o)}">${esc(o)}</button>`).join("")}
          ${e.request_photo ? `<button data-photo="1">📷 Foto machen</button>` : ""}</div>` : ""}</div>`;
    } else if (e.kind === "saved") {
      const slug = e.result?.slug;
      html += `<div class="msg assistant saved">💾 Im Herbarium gespeichert${e.result?.milestone ? ` – ${esc(e.result.milestone)}` : ""}
        ${slug ? `<p><a href="#plant/${encodeURIComponent(slug)}">Zur Pflanzenseite →</a></p>` : ""}</div>`;
    } else if (e.kind === "error") html += `<div class="msg assistant error">${esc(e.text)}</div>`;
  });
  if (c.data?.status === "working") html += `<div class="typing">Claude denkt nach</div>`;
  box.innerHTML = html;
  box.querySelectorAll("[data-answer]").forEach(b => b.onclick = () => send(b.dataset.answer));
  box.querySelectorAll("[data-photo]").forEach(b => b.onclick = () => pickPhoto(blob => send("", blob)));
  const busy = c.data?.status === "working";
  $("#send").disabled = busy; $("#addPhoto").disabled = busy;
  window.scrollTo({ top: document.body.scrollHeight, behavior: "smooth" });
}

async function send(text, blob) {
  const c = state.chat; if (!c || c.data?.status === "working") return;
  const input = $("#text"); text = text ?? input.value; if (!text.trim() && !blob) return;
  const fd = new FormData(); fd.append("text", text);
  if (blob) { fd.append("photos", blob, "detail.jpg"); fd.append("organs", "auto"); }
  input.value = "";
  try { await api(`/api/finds/${c.id}/messages`, { method: "POST", body: fd }); c.data.status = "working"; renderChat(); stopPolling(); state.poll = setTimeout(refresh, 800); }
  catch (e) { alert(e.message); }
}

// ---------------------------------------------------------------- finds list
async function renderFinds() {
  view.innerHTML = `<h1>💬 Meine Funde</h1><div id="list" class="muted">Lade…</div>`;
  const d = await api("/api/finds");
  $("#list").innerHTML = d.finds.length ? d.finds.map(f => `<a class="card row" style="text-decoration:none;color:inherit" href="#find/${f.id}">
      ${f.photos?.[0] ? `<img src="${inboxUrl(f.photos[0])}" style="width:56px;height:56px;object-fit:cover;border-radius:12px">` : "🌱"}
      <div><b>${esc(f.title || "Unbenannter Fund")}</b><div class="muted">${esc((f.updated_at || "").slice(0, 16).replace("T", " "))} · ${statusDe(f.status)}</div></div></a>`).join("")
    : `<p class="muted">Noch keine Funde – ab nach draußen! 🌼</p>`;
}
function statusDe(s) { return { working: "⏳ in Arbeit", waiting: "❓ wartet auf dich", idle: "✓", error: "⚠️ Fehler" }[s] || s; }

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

async function renderEntry(slug) {
  view.innerHTML = `<p class="muted">Lade…</p>`;
  const e = await api(`/api/herbarium/${encodeURIComponent(slug)}`);
  const common = (e.common_names.de || e.common_names.en || [])[0];
  const photos = e.sightings.flatMap(s => s.photos);
  const months = ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"];
  const st = e.story;
  const sec = (title, text) => text ? `<h2>${title}</h2><div>${md(text)}</div>` : "";
  view.innerHTML = `<p><a href="#herbarium">← Herbarium</a></p>
    <h1>${esc(common || e.accepted_name || e.scientific_name)}</h1>
    <p><i>${esc(e.accepted_name || e.scientific_name)}</i> · ${esc(e.family || "")}</p>
    <span class="badge">${esc({ confirmed: "✅ bestätigt", confident: "✅ sicher", probable: "🟢 wahrscheinlich", possible: "🟡 möglich", uncertain: "🟠 unsicher" }[e.status] || e.status)}</span>
    <span class="badge">${e.sightings.length} Fund${e.sightings.length === 1 ? "" : "e"}</span>
    ${photos.length ? `<div class="gallery">${photos.map(p => `<img src="${photoUrl(p)}" loading="lazy" alt="">`).join("")}</div>` : ""}
    ${e.flowering_months?.length ? `<h2>🗓️ Blütezeit</h2><div class="months">${months.map((m, i) => `<span class="${e.flowering_months.includes(i + 1) ? "on" : ""}">${m}</span>`).join("")}</div>` : ""}
    ${st.fun_facts?.length ? `<h2>🤓 Fun Facts</h2><ul>${st.fun_facts.map(f => `<li>${md(f).replace(/^<p>|<\/p>$/g, "")}</li>`).join("")}</ul>` : ""}
    ${sec("🔎 So erkennst du sie", st.description)}${sec("📜 Geschichte & Kultur", st.history)}${sec("🏷️ Name", st.etymology)}
    ${sec("🍵 Verwendung", st.uses)}${sec("⚠️ Essbar oder giftig?", st.edibility)}${sec("🐝 Ökologie", st.ecology)}
    ${e.native_range ? sec("🌍 Heimat", e.native_range) : ""}
    <h2>📍 Meine Funde</h2>${e.sightings.slice().reverse().map(s => `<div class="card"><b>${esc(s.date)}</b> ${esc(s.place || "")}
      ${s.latitude != null ? ` · <a target="_blank" rel="noopener" href="https://www.openstreetmap.org/?mlat=${s.latitude}&mlon=${s.longitude}#map=16/${s.latitude}/${s.longitude}">Karte</a>` : ""}
      ${s.habitat_note ? `<div class="muted">${esc(s.habitat_note)}</div>` : ""}${s.note ? `<div>${md(s.note)}</div>` : ""}</div>`).join("")}
    ${e.questions?.length ? `<h2>❓ Meine Fragen</h2>${e.questions.map(q => `<details class="card"><summary>${esc(q.question)}</summary>${md(q.answer)}</details>`).join("")}` : ""}
    ${e.sources?.length ? `<h2>📚 Quellen</h2><ul>${e.sources.map(s => `<li><a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.title)}</a></li>`).join("")}</ul>` : ""}
    <p class="muted">Automatische Bestimmungen können falsch sein. Nie allein auf Basis einer App essen.</p>`;
}

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
route();
