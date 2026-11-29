"use strict";
/* ClearAir UI. All dynamic text is inserted as text nodes, never as HTML strings. */
const $ = (id) => document.getElementById(id);
const state = { loc: null, plan: null };
const GROUPS = [["health", "Health and safety"], ["cooking_heating", "Cooking and heating"], ["routine", "Daily routine"],
  ["indoor", "Cleaner air at home"], ["mobility", "Getting around"], ["community", "Community actions"]];
const CAT = { good: "Good", moderate: "Moderate", usg: "Unhealthy for sensitive groups", unhealthy: "Unhealthy", very_unhealthy: "Very unhealthy", hazardous: "Hazardous" };
const SVG = "http://www.w3.org/2000/svg";

function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  return el;
}
const put = (el, ...kids) => el.append(...kids.filter((k) => k != null && k !== false));
const clear = (el) => { while (el.firstChild) el.removeChild(el.firstChild); };
const announce = (m) => { $("status").textContent = ""; setTimeout(() => { $("status").textContent = m; }, 30); };
const num = (n) => (Math.round(n * 10) / 10).toString();

async function api(path, body) {
  let res;
  try { res = await fetch(path, body === undefined ? { method: "GET" } : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }); }
  catch { throw new Error("Could not reach the server. Check your connection and try again."); }
  let data = null;
  try { data = path === "/api/brief" && res.ok ? await res.text() : await res.json(); } catch { /* ignore */ }
  if (!res.ok) {
    const issue = data && data.issues && data.issues[0];
    throw new Error(issue ? `${issue.field || "input"}: ${issue.problem}` : (data && data.detail) || "Something went wrong.");
  }
  return data;
}

/* ---------- step 1: location ---------- */
function setLoc(loc) {
  state.loc = loc;
  $("where-status").textContent = "Using: " + loc.label;
  announce("Location chosen: " + loc.label);
}
function locBody() {
  const l = state.loc;
  if (l.kind === "sample") return { sample: l.sample };
  if (l.kind === "manual") return { place: { lat: 0, lon: 0, name: l.name || "Your area" }, manual_aqi: l.aqi };
  return { place: { lat: l.lat, lon: l.lon, name: l.name } };
}
async function search() {
  const q = $("q").value.trim(), list = $("results");
  clear(list);
  if (q.length < 2) { $("where-status").textContent = "Type at least 2 letters."; return; }
  try {
    const found = await api("/api/geocode?q=" + encodeURIComponent(q));
    if (!found.length) { $("where-status").textContent = "No places found. Try another spelling or enter the AQI yourself."; return; }
    for (const r of found) list.append(h("li", {}, h("button", { type: "button", text: r.label, onclick: () => { clear(list); setLoc({ kind: "place", lat: r.lat, lon: r.lon, name: r.label.split(",")[0], label: r.label }); } })));
    $("where-status").textContent = `${found.length} place(s) found. Choose one.`;
  } catch (e) { $("where-status").textContent = e.message; }
}
$("search").addEventListener("click", search);
$("q").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); search(); } });
$("locate").addEventListener("click", () => {
  if (!navigator.geolocation) { $("where-status").textContent = "Your browser can't share location. Search for your city instead."; return; }
  navigator.geolocation.getCurrentPosition(
    (pos) => setLoc({ kind: "place", lat: Math.round(pos.coords.latitude * 100) / 100, lon: Math.round(pos.coords.longitude * 100) / 100, name: "Your location", label: "Your current location (rounded to about 1 km)" }),
    () => { $("where-status").textContent = "Location was not shared. Search for your city instead."; }, { timeout: 10000 });
});
document.querySelectorAll("[data-sample]").forEach((b) => b.addEventListener("click", () => setLoc({ kind: "sample", sample: b.dataset.sample, label: b.textContent + " (sample data, not live)" })));
$("use-manual").addEventListener("click", () => {
  const v = parseInt($("manual").value, 10);
  if (!(v >= 0 && v <= 999)) { $("where-status").textContent = "Enter an AQI between 0 and 999."; return; }
  setLoc({ kind: "manual", aqi: v, name: $("q").value.trim().slice(0, 60), label: `AQI ${v}, entered by you` });
});

/* ---------- step 2: profile ---------- */
function profile() {
  const v = (id) => $(id).value, c = (id) => $(id).checked;
  return {
    audience: document.querySelector("input[name=audience]:checked").value,
    has_young_children: c("kids-young"), has_school_age: c("kids-school"), has_elderly: c("elderly"), has_sensitive_health: c("sensitive"),
    home_tightness: v("tight"), ventilation_habit: v("vent"), cooking: v("cooking"), heating: v("heating"), commute: v("commute"),
    commute_km: Math.min(100, Math.max(0, parseFloat(v("km")) || 0)), can_wfh: c("wfh"), outdoor_routine: v("routine"),
    has_purifier: c("purifier"), budget: v("budget"),
  };
}

/* ---------- results ---------- */
function chart(cond) {
  const pts = cond.hours, W = 720, H = 230, top = 38, base = H - 26, bw = 24, step = 30;
  const max = Math.max(60, ...pts.map((p) => p.pm25)) * 1.05;
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.setAttribute("class", "chart"); svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", `Hourly PM2.5 for the next 24 hours. Now ${num(cond.now.pm25)} micrograms per cubic metre. Cleanest window ${cond.best.start_label} to ${cond.best.end_label}. Worst window ${cond.worst.start_label} to ${cond.worst.end_label}. A table with every hour follows.`);
  const add = (name, attrs, text) => { const e = document.createElementNS(SVG, name); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); if (text) e.textContent = text; svg.append(e); return e; };
  pts.forEach((p, i) => {
    const bh = Math.max(2, (p.pm25 / max) * (base - top));
    const t = add("rect", { x: i * step + 3, y: base - bh, width: bw, height: bh, class: "b-" + p.category, rx: 2 });
    t.append(Object.assign(document.createElementNS(SVG, "title"), { textContent: `${p.label}: ${num(p.pm25)} µg/m³, AQI ${p.aqi}, ${CAT[p.category]}` }));
    if (i % 3 === 0) add("text", { x: i * step + 3 + bw / 2, y: H - 8, "text-anchor": "middle" }, p.label.slice(0, 2));
  });
  for (const [w, cls, name] of [[cond.best, "win-best", "Cleanest"], [cond.worst, "win-worst", "Worst"]]) {
    const i = pts.findIndex((p) => p.hour === w.start_hour);
    if (i >= 0 && i < pts.length - 1) {
      add("rect", { x: i * step, y: top - 6, width: step * 2, height: base - top + 8, class: "win " + cls, rx: 4 });
      add("text", { x: i * step + step, y: top - 12, "text-anchor": "middle" }, name);
    }
  }
  add("line", { x1: 0, x2: W, y1: base, y2: base, stroke: "currentColor", "stroke-opacity": 0.4 });
  return svg;
}
function hourTable(cond) {
  return h("details", {}, h("summary", { text: "See every hour as a table" }),
    h("table", {}, h("caption", { class: "sr-only", text: "PM2.5 by hour" }),
      h("thead", {}, h("tr", {}, ["Time", "PM2.5 (µg/m³)", "AQI", "Level"].map((t) => h("th", { scope: "col", text: t })))),
      h("tbody", {}, cond.hours.map((p) => h("tr", {}, h("td", { text: p.label }), h("td", { text: num(p.pm25) }), h("td", { text: String(p.aqi) }), h("td", { text: CAT[p.category] }))))));
}
function heroCard(r) {
  const c = r.conditions;
  return h("section", { class: `card hero cat-${c.category}`, "aria-labelledby": "h-plan" },
    h("div", { class: "aqi" }, h("b", { text: String(c.now.aqi) }), h("span", { text: c.category_label })),
    h("div", {}, h("h2", { id: "h-plan", text: r.headline }), h("p", { text: r.summary }),
      h("ul", { class: "chips" }, h("li", { class: "chip", text: `PM2.5 ${num(c.now.pm25)} µg/m³` }), h("li", { class: "chip", text: `Today's average ${num(c.day_avg_pm25)} µg/m³` }),
        h("li", { class: "chip", text: `${num(c.who_multiple)}× WHO daily guideline` }), h("li", { class: "chip", text: r.mode === "ai+rules" ? "AI wording + checked advice" : "Built-in advice" }))));
}
function impactCard(r) {
  const i = r.impact, top = Math.max(i.baseline_avg, 1) * 1.05;
  return h("section", { class: "card", "aria-labelledby": "h-impact" },
    h("h2", { id: "h-impact", text: "What your choices change" }),
    i.levers.length ? [
      h("p", { text: `Estimated PM2.5 you breathe over a typical day: ${num(i.baseline_avg)} µg/m³ today's way, ${num(i.plan_avg)} µg/m³ with this plan. That is about ${num(i.reduction_pct)}% lower (range ${num(i.reduction_low)} to ${num(i.reduction_high)}%).` }),
      h("div", { class: "compare" },
        h("label", { for: "m-base" }, `Your day as it is: ${num(i.baseline_avg)} µg/m³`), h("meter", { id: "m-base", min: 0, max: top, value: i.baseline_avg }),
        h("label", { for: "m-plan" }, `With this plan: ${num(i.plan_avg)} µg/m³`), h("meter", { id: "m-plan", min: 0, max: top, value: i.plan_avg })),
      h("h3", { text: "Which changes matter most" }),
      h("ol", {}, i.levers.map((l) => h("li", {}, `${l.label}: about ${num(l.benefit_ugm3)} µg/m³ lower`, h("meter", { min: 0, max: 100, value: l.share_pct, "aria-label": `${l.share_pct}% of the improvement` })))),
      h("p", { class: "hint", text: "Shares overlap a little, so treat them as a ranking, not an exact split." })]
      : h("p", { text: "The air is in a healthy range, so no extra changes are needed. Keep up good habits." }),
    i.commute.length ? [h("h3", { text: `Sustainable swaps for your commute (${i.commute_current})` }),
      h("table", {}, h("thead", {}, h("tr", {}, ["Way to travel", "CO2 per month (kg)", "Saving (kg)"].map((t) => h("th", { scope: "col", text: t })))),
        h("tbody", {}, i.commute.map((o) => h("tr", {}, h("td", { text: o.label }), h("td", { text: num(o.co2_kg_month) }), h("td", { text: o.saving_kg_month ? num(o.saving_kg_month) : "-" }))))),
      h("p", { class: "hint", text: "Rough typical emission factors for a 22-day month, there and back. Fewer vehicles also means less tailpipe and road dust on your street." })] : null,
    h("details", {}, h("summary", { text: "How these numbers are worked out" }), h("ul", {}, i.assumptions.map((a) => h("li", { text: a })))));
}
function timelineCard(r) {
  return h("section", { class: "card", "aria-labelledby": "h-day" }, h("h2", { id: "h-day", text: "Your day" }),
    h("ol", { class: "timeline" }, r.schedule.map((s) => h("li", {}, h("b", { text: s.block }), s.activity, h("span", { class: "why", text: s.why })))));
}
function actionItem(a, open) {
  return h("article", { class: "act" }, h("h4", { text: a.title }),
    h("ul", { class: "chips" }, [`Cost: ${a.cost}`, `Effort: ${a.effort}`, `Impact: ${a.impact}`, `Evidence: ${a.evidence}`].map((t) => h("li", { class: "chip", text: t }))),
    a.benefit ? h("p", { class: "benefit", text: a.benefit }) : null,
    a.note ? h("p", { class: "note", text: a.note }) : null,
    h("p", { text: a.why }),
    h("details", { open }, h("summary", { text: "How to do it" }), h("ul", {}, a.how.map((s) => h("li", { text: s })))),
    a.caution ? h("p", { class: "caution" }, h("strong", { text: "Careful: " }), a.caution) : null);
}
function actionsCard(r) {
  let n = 0;
  return h("section", { class: "card", "aria-labelledby": "h-acts" }, h("h2", { id: "h-acts", text: "What to do" }),
    GROUPS.map(([k, title]) => { const list = r.actions.filter((a) => a.category === k); return list.length ? h("div", {}, h("h3", { text: title }), list.map((a) => actionItem(a, n++ < 2))) : null; }));
}
function renderPlan(r) {
  const out = $("plan"); clear(out);
  const c = r.conditions;
  put(out, ...r.warnings.map((w) => h("p", { class: "alert", text: w })),
    heroCard(r),
    h("section", { class: "card", "aria-labelledby": "h-chart" }, h("h2", { id: "h-chart", text: "Next 24 hours" }),
      h("p", { text: `Cleanest window ${c.best.start_label}–${c.best.end_label} (about ${num(c.best.avg_pm25)} µg/m³). Worst window ${c.worst.start_label}–${c.worst.end_label} (about ${num(c.worst.avg_pm25)} µg/m³).` }),
      chart(c), hourTable(c), h("p", { class: "hint", text: c.note })),
    impactCard(r), timelineCard(r), actionsCard(r),
    r.sensitive_note ? h("section", { class: "card" }, h("h2", { text: "For children, older adults and anyone with a heart or lung condition" }), h("p", { text: r.sensitive_note })) : null,
    h("section", { class: "card" }, h("h2", { text: "Explaining it to children" }), h("p", { text: r.kid_friendly })),
    h("p", { class: "alert", role: "note" }, h("strong", { text: "When to get help: " }), r.health_notice),
    h("div", { class: "actions-bar" }, h("button", { type: "button", class: "btn", text: "Download this plan", onclick: download }), h("button", { type: "button", class: "btn ghost", text: "Print", onclick: () => window.print() })),
    h("p", { class: "hint", text: r.disclaimer }));
  $("ask-card").hidden = false;
  $("h-plan").tabIndex = -1; $("h-plan").focus();
}
async function download() {
  try {
    const md = await api("/api/brief", state.plan);
    const url = URL.createObjectURL(new Blob([md], { type: "text/markdown" }));
    const a = h("a", { href: url, download: "clearair-plan.md" }); document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000); announce("Plan downloaded.");
  } catch (e) { announce(e.message); }
}
$("profile").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!state.loc) { $("where-status").textContent = "Please choose a location in step 1 first."; $("q").focus(); return; }
  const btn = $("build"); btn.disabled = true; btn.textContent = "Building your plan..."; announce("Building your plan.");
  try {
    state.plan = await api("/api/plan", { ...locBody(), profile: profile(), language: $("language").value, use_ai: $("use-ai").checked });
    renderPlan(state.plan); announce("Your plan is ready.");
  } catch (err) { clear($("plan")); $("plan").append(h("p", { class: "alert", role: "alert", text: err.message })); announce(err.message); }
  finally { btn.disabled = false; btn.textContent = "Build my plan"; }
});

/* ---------- ask ---------- */
function renderAnswer(r) {
  const out = $("answer"); clear(out);
  put(out, ...r.warnings.map((w) => h("p", { class: "alert", text: w })),
    h("div", { class: r.emergency ? "alert" : "", role: r.emergency ? "alert" : null }, h("p", { text: r.answer })),
    ...r.actions.map((a) => actionItem(a, false)),
    r.follow_ups.length ? h("p", {}, "You could also ask: ", r.follow_ups.map((q) => h("button", { type: "button", class: "link", text: q, onclick: () => { $("question").value = q; $("ask").click(); } }))) : null,
    h("p", { class: "hint", text: r.disclaimer }));
  out.focus();
}
$("ask").addEventListener("click", async () => {
  const q = $("question").value.trim();
  if (q.length < 3) { $("answer").textContent = "Type a question first."; return; }
  const btn = $("ask"); btn.disabled = true; btn.textContent = "Thinking...";
  try { renderAnswer(await api("/api/ask", { ...locBody(), profile: profile(), language: $("language").value, use_ai: $("use-ai").checked, question: q })); announce("Answer ready."); }
  catch (e) { clear($("answer")); $("answer").append(h("p", { class: "alert", role: "alert", text: e.message })); }
  finally { btn.disabled = false; btn.textContent = "Ask"; }
});
$("question").addEventListener("keydown", (e) => { if (e.key === "Enter") $("ask").click(); });

/* ---------- boot ---------- */
api("/api/status").then((s) => { if (!s.ai_enabled) { $("use-ai").checked = false; $("use-ai").disabled = true; $("use-ai").parentElement.append(" (no AI key set; built-in advice is used)"); } }).catch(() => {});
