/*
This file is part of RB.

Copyright (C) 2026 XIAPROJECTS SRL

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU Affero General Public License as published
by the Free Software Foundation, version 3.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
GNU Affero General Public License for more details.

You should have received a copy of the GNU Affero General Public License
along with this program. If not, see <https://www.gnu.org/licenses/>.
*/
"use strict";

// The server sends the state when it changes and one "second" after the other. A value is shown
// only while it is fresh: without a second for STALE_MS nothing is shown, whatever the reason.
const STALE_MS = 3000, HISTORY_S = 60;
const RAMP = [[2, "#b6d5f8"], [4, "#84b9f3"], [7, "#338ced"], [11, "#1b64be"], [16, "#0e3d7e"]];
const GREYS = [[2, "#dfe4e8"], [6, "#c2cad0"], [12, "#98a3ab"], [20, "#6b7780"], [30, "#3e4850"]];
const INK = "#14191d", QUIET = "#55606a", BLUE = "#1b64be";

let state = null, seconds = [], heard = 0, connected = false, hover = null, sound = null;

const $ = (id) => document.getElementById(id);
const text = (id, value) => { if ($(id).textContent !== value) $(id).textContent = value; };
function el(tag, props = {}, ...children) {     // text only, never HTML: names come from people
  const e = Object.assign(document.createElement(tag), props);
  e.append(...children);
  return e;
}
// Build a list again only when it changed: a button replaced under the finger loses the tap.
const drawn = {};
function list(id, of, build) {
  const key = JSON.stringify(of);
  if (drawn[id] !== key) { drawn[id] = key; $(id).replaceChildren(...build()); }
}
const db = (v) => (v < 0 ? "\u2212" : "+") + Math.abs(v).toFixed(1) + " dB";

let errorTimer = 0;
function showError(message) {
  text("error", message);
  $("error").hidden = !message;
  clearTimeout(errorTimer);
  if (message) errorTimer = setTimeout(() => { $("error").hidden = true; }, 12000);
}
async function command(name, body = {}) {
  try {
    const r = await fetch("/api/" + name, { method: "POST", body: JSON.stringify(body),
      headers: { "Content-Type": "application/json" } });
    if (!r.ok) showError((await r.json()).error); else showError("");
    return r.ok;
  } catch {
    showError("The scanner program does not answer.");
    return false;
  }
}

// -- what may be shown ----------------------------------------------------- //

const fresh = () => connected && state?.mode === "live" && performance.now() - heard < STALE_MS;
const last = () => seconds[seconds.length - 1];
const overloaded = () => state?.live.overloaded_mhz ?? null;

/** Why there is no increase to show: [title, text], or null when there is one. */
function trouble() {
  if (!connected) return ["No connection", "The scanner program does not answer. Is it still running?"];
  if (state.mode === "scanning") return ["Scanning", "The receiver is making a scan. See Measure."];
  if (state.mode === "idle") return ["Not receiving", state.message || "Choose a band to start."];
  if (state.live.status === "starting") return ["Starting", "The receiver starts. This takes a few seconds."];
  if (!fresh()) return ["No data", "Nothing came from the receiver for 3 seconds. No old value is shown."];
  if (last()?.lost) return ["Lost", "This second is not shown: " + last().lost + "."];
  if (overloaded() !== null) return ["Overloaded", "The receiver is overloaded near " + overloaded() +
    " MHz and makes false lines. Choose a lower gain, then take a new reference."];
  if (state.live.taking !== null && state.live.taking !== undefined)
    return ["Reference", "Keep everything off. " + state.live.taking + " of 10 seconds."];
  if (!state.reference) return ["No reference", "You see what is on the air, not what your devices add. Switch everything off, then take the reference."];
  if (!last().peaks) return ["Reference taken", "The first comparison comes in a second."];
  return null;
}

const about = (p) => p.shape === "wide" ? "Wide noise: often a switching supply"
  : "Single line: often a clock or a data cable, or a station on the air";
const where = (p) => p.shape === "wide" ? p.low_mhz.toFixed(1) + " to " + p.high_mhz.toFixed(1) + " MHz"
  : p.peak_mhz.toFixed(3) + " MHz";

// -- live ------------------------------------------------------------------- //

function drawBands() {
  const box = $("bands");
  if (!box.children.length) state.bands.forEach((b, i) => box.append(
    el("button", { onclick: () => command("open", { band: i }) }, b.name, el("span", { textContent: b.who }))));
  [...box.children].forEach((b, i) => {
    b.setAttribute("aria-pressed", i === state.band && state.mode === "live");
    b.disabled = state.mode === "scanning";
  });
}

function drawLiveText() {
  const wrong = trouble(), band = state.bands[state.band].name, peak = wrong ? null : last().peaks[0];
  if (wrong) { text("big", "\u2013"); text("head", wrong[0]); text("sub", wrong[1]); }
  else if (peak) {
    text("big", db(peak.increase_db));
    text("head", "added at " + where(peak) + " in " + band + (peak.emergency ? ", covers 121.5 emergency" : ""));
    text("sub", about(peak) + ". Compared with your reference from " + state.reference.taken + ".");
  } else {
    text("big", "Under " + state.reference.smallest_db + " dB");
    text("head", "No increase seen in " + band);
    text("sub", "This is not proof that there is none. Reference from " + state.reference.taken + ".");
  }
  text("pause", state.mode === "live" ? "Stop" : "Start");
  $("pause").disabled = state.mode === "scanning";
  $("reference").disabled = state.mode === "scanning" || !connected;
  $("reference").classList.toggle("primary", !state.reference);
  text("reference", state.reference ? "New reference" : "Everything is off: take the reference");
  $("k-ref").hidden = $("k-add").hidden = !state.reference || overloaded() !== null;
  $("peaks").replaceChildren(...(wrong ? [] : last().peaks).map((p) => {
    const row = el("div", { className: "peak" }, el("b", { textContent: where(p) }),
      el("b", { textContent: db(p.increase_db) }), el("span", { className: "quiet", textContent: about(p) }));
    return row;
  }));
  $("find").hidden = !peak;
  if (peak) {
    const p = last().peaks.find((q) => q.shape === "line") || peak;
    $("find").onclick = () => command("watch", { mhz: p.peak_mhz });
  }
  text("peaks-none", wrong ? "Nothing can be listed now." : peak ? "" :
    "Nothing here rises above the reference by " + state.reference.smallest_db + " dB or more.");
  const marks = state.devices.map((d) => d + " on");
  list("marks", marks, () => marks.map((m) => el("button", { textContent: m, onclick: () => command("mark", { text: m }) })));
  drawScale(state.reference && overloaded() === null);
}

let scaleOf = null;
function drawScale(added) {
  if (scaleOf === added) return;
  scaleOf = added;
  $("scale").replaceChildren(el("span", { textContent: "Last 60 seconds, newest on top. " +
    (added ? "Above the reference:" : "Above the quietest level, without a reference:") }),
    ...(added ? RAMP : GREYS).map(([v, c]) => {
      const key = el("i"); key.style.background = c;
      return el("span", {}, key, v + (v === (added ? 16 : 30) ? "+ dB" : ""));
    }));
}

function canvas(id) {
  const c = $(id), w = c.clientWidth, h = c.clientHeight, r = window.devicePixelRatio || 1;
  if (c.width !== Math.round(w * r) || c.height !== Math.round(h * r)) { c.width = Math.round(w * r); c.height = Math.round(h * r); }
  const g = c.getContext("2d");
  g.setTransform(r, 0, 0, r, 0, 0);
  g.clearRect(0, 0, w, h);
  g.font = "13px " + getComputedStyle(document.body).fontFamily;
  return [g, w, h];
}
const extreme = (rows, pick, start) => rows.reduce((a, row) => (row || []).reduce((b, v) => v === null ? b : pick(b, v), a), start);

function drawGraph() {
  const [g, w, h] = canvas("graph"), left = 44, right = w - 6, wide = right - left;
  const top = 22, bottom = Math.round(h * .4), fall = bottom + 34, rowH = (h - 4 - fall) / HISTORY_S;
  const live = state?.mode === "live" && connected, show = fresh() && !last()?.lost ? last() : null;
  const shown = live ? seconds : [], bad = overloaded() !== null, ref = bad ? null : state?.reference?.level;
  const zero = Math.floor(extreme([ref, ...(ref ? [] : shown.map((s) => s.now))], Math.min, Infinity) / 5) * 5;
  const most = extreme([ref, ...shown.map((s) => s.now)], Math.max, -Infinity) - zero;
  const range = Math.max(30, Math.ceil(most / 10) * 10) || 30, y = (v) => bottom - (v - zero) / range * (bottom - top);
  g.textBaseline = "middle"; g.lineWidth = 1;
  for (let v = 0; v <= range; v += range > 60 ? 20 : 10) {
    g.strokeStyle = "#e3e7ea"; g.beginPath(); g.moveTo(left, y(v + zero) || bottom - v / range * (bottom - top));
    g.lineTo(right, bottom - v / range * (bottom - top)); g.stroke();
    g.fillStyle = QUIET; g.textAlign = "right"; g.fillText(v, left - 8, bottom - v / range * (bottom - top));
  }
  g.textAlign = "left"; g.fillText("Relative level, dB", left + 4, 9);
  const [lo, hi] = state.view, fx = (mhz) => left + (mhz - lo) / (hi - lo) * wide;
  const [bl, bh] = state.limits;
  if (bl > lo) {                                // the neighbourhood of a very narrow band
    g.fillStyle = "#f3f6f8"; g.fillRect(left, top, fx(bl) - left, bottom - top); g.fillRect(fx(bh), top, right - fx(bh), bottom - top);
  }
  const ticks = w < 560 ? 3 : 5; g.fillStyle = QUIET; g.textAlign = "center";
  for (let i = 0; i < ticks; i++) {
    const at = lo + (hi - lo) * (i + .5) / ticks;
    g.fillText(at.toFixed(hi - lo < 5 ? 2 : 1) + (i === ticks - 1 ? " MHz" : ""), fx(at), bottom + 14);
  }
  const line = (values, color, width) => {
    g.strokeStyle = color; g.lineWidth = width; g.lineJoin = "round"; g.beginPath();
    let pen = false;
    values.forEach((v, i) => {
      if (v === null) { pen = false; return; }
      const px = left + (i + .5) / values.length * wide;
      if (pen) g.lineTo(px, y(v)); else g.moveTo(px, y(v));
      pen = true;
    });
    g.stroke();
  };
  if (show) {
    if (ref && show.added) {
      g.fillStyle = "#cce3fd"; const n = show.now.length, cw = wide / n;
      show.now.forEach((v, i) => { if (v !== null && ref[i] !== null && show.added[i] >= 2)
        g.fillRect(left + i * cw, y(v), cw + .5, y(ref[i]) - y(v)); });
    }
    if (ref) line(ref, "#8b959d", 1.5);
    line(show.now, bad ? "#8b959d" : BLUE, 2);
  } else {
    g.fillStyle = INK; g.textAlign = "center"; g.font = "700 18px " + getComputedStyle(document.body).fontFamily;
    g.fillText(trouble()?.[0] || "", left + wide / 2, (top + bottom) / 2);
    g.font = "13px " + getComputedStyle(document.body).fontFamily;
  }
  if (lo < 121.5 && hi > 121.5) {
    g.strokeStyle = INK; g.lineWidth = 1; g.setLineDash([4, 4]); g.beginPath(); g.moveTo(fx(121.5), top); g.lineTo(fx(121.5), bottom); g.stroke(); g.setLineDash([]);
    g.fillStyle = INK; g.textAlign = "left"; g.fillText("121.5 emergency", fx(121.5) + 6, top + 10);
  }
  // the last 60 seconds: a second that was lost, or never came, stays empty
  g.fillStyle = "#f3f6f8"; g.fillRect(left, fall, wide, rowH * HISTORY_S);
  const age = live && seconds.length ? last().t + (performance.now() - heard) / 1000 : 0;
  const floor = ref ? 0 : extreme(shown.map((s) => s.now), Math.min, Infinity);
  for (const s of shown) {
    const row = Math.round(age - s.t), values = ref ? s.added : s.now, ramp = ref ? RAMP : GREYS;
    if (row >= HISTORY_S || !values) continue;
    const n = values.length;
    for (let i = 0, from = 0, was = -1; i <= n; i++) {
      let k = -1;
      if (i < n && values[i] !== null) while (k + 1 < ramp.length && values[i] - floor >= ramp[k + 1][0]) k++;
      if (k !== was || i === n) {
        if (was >= 0) { g.fillStyle = ramp[was][1]; g.fillRect(left + from / n * wide, fall + row * rowH, Math.max(2, (i - from) / n * wide + .3), rowH + .3); }
        from = i; was = k;
      }
    }
  }
  g.fillStyle = QUIET; g.textAlign = "right";
  [["now", 0], ["30 s", 30], ["60 s", 60]].forEach(([t, s]) => g.fillText(t, left - 8, fall + 6 + s * rowH * .97));
  if (live) for (const m of state.marks) {
    const row = age - m.t; if (row >= HISTORY_S || row < 0) continue;
    const at = fall + row * rowH, tw = Math.min(g.measureText(m.text).width + 14, wide);
    g.fillStyle = INK; g.fillRect(left, at, wide, 1.5);
    const box = Math.min(at, fall + HISTORY_S * rowH - 20); g.fillRect(right - tw, box, tw, 20);
    g.fillStyle = "#fff"; g.textAlign = "left"; g.fillText(m.text, right - tw + 7, box + 10.5, tw - 12);
  }
  // reading a value
  if (hover !== null && hover >= left && hover <= right && show) {
    const i = Math.min(show.now.length - 1, Math.floor((hover - left) / wide * show.now.length));
    g.strokeStyle = INK; g.lineWidth = 1; g.beginPath(); g.moveTo(hover, top); g.lineTo(hover, fall + HISTORY_S * rowH); g.stroke();
    const mhz = (lo + (hi - lo) * (i + .5) / show.now.length).toFixed(2) + " MHz: ";
    text("tip", mhz + (show.added ? (show.added[i] === null ? "no data" : db(show.added[i]) + " against the reference") : show.now[i] === null ? "no data" : (show.now[i] - zero).toFixed(1) + " dB, relative"));
  } else text("tip", show ? "Point at the graph to read a value" : "");
}

// -- find the cable ---------------------------------------------------------- //

function drawHunt() {
  const wrong = trouble(), now = wrong ? null : last().watch ?? null, small = state.reference?.smallest_db;
  text("hunt-what", state.watch === null ? "Choose a frequency first: tap Find the cable on the Live page." : "Watching " + state.watch.toFixed(3) + " MHz, once a second");
  text("hunt-big", now === null ? "\u2013" : now < small ? "< " + small : "+" + now.toFixed(1));
  const all = seconds.filter((s) => s.watch !== undefined && s.watch !== null).map((s) => s.watch);
  text("hunt-sub", wrong ? wrong[0] + ". " + wrong[1] : now === null ? "" : "dB above the reference. Highest in this minute: " + (Math.max(...all) < small ? "under " + small : Math.max(...all).toFixed(1)));
  const [g, w, h] = canvas("hunt-graph"), base = h - 20, range = Math.max(30, ...(all.length ? all : [0]));
  g.strokeStyle = "#e3e7ea"; [0, .5, 1].forEach((q) => { g.beginPath(); g.moveTo(0, base - q * (base - 16)); g.lineTo(w, base - q * (base - 16)); g.stroke(); });
  g.fillStyle = QUIET; g.textBaseline = "alphabetic"; g.textAlign = "left"; g.fillText(range.toFixed(0) + " dB", 0, 12); g.fillText("60 s ago", 0, h - 3); g.textAlign = "right"; g.fillText("now", w, h - 3);
  if (connected && state.mode === "live" && seconds.length) {
    const age = last().t + (performance.now() - heard) / 1000;
    g.fillStyle = BLUE;
    for (const s of seconds) if (s.watch !== undefined && s.watch !== null && age - s.t < 60) {
      const v = Math.max(0, s.watch) / range * (base - 16);
      g.fillRect(w - (age - s.t + 1) / 60 * w, base - v, w / 60 - 1.5, v);
    }
  }
  $("spots").replaceChildren(...state.spots.map((s) => el("div", { className: "spot" }, el("span", { textContent: s.text }), el("b", { textContent: s.db < small ? "under " + small : "+" + s.db.toFixed(1) }))));
  $("spots-clear").hidden = !state.spots.length;
}
function beep(value) {                         // a higher tone for a higher number
  if (!sound || location.hash !== "#hunt") return;
  const t = sound.currentTime, tone = sound.createOscillator(), loud = sound.createGain();
  tone.frequency.value = 250 * 2 ** (Math.max(0, Math.min(40, value)) / 13);
  loud.gain.setValueAtTime(.15, t); loud.gain.exponentialRampToValueAtTime(.001, t + .18);
  tone.connect(loud).connect(sound.destination); tone.start(t); tone.stop(t + .2);
}

// -- measure ------------------------------------------------------------------ //

function drawMeasure() {
  const busy = state.mode === "scanning", next = state.steps.find((s) => !s.done), scan = state.scan;
  text("folder", "Session " + state.folder);
  list("steps", [state.steps, state.devices, busy, scan?.label], () => state.steps.map((s) => {
    const mine = busy && scan?.label === s.label, li = el("li");
    if (mine || (!busy && s === next)) li.setAttribute("aria-current", "step");
    li.append(el("div", { className: "t" }, el("b", { textContent: s.title }), el("span", { className: "quiet",
      textContent: mine ? "Scanning now" : s.done ? "Done " + s.done : "Not measured yet" })));
    if (s.done && !busy) li.append(el("button", { textContent: "Again", onclick: () => {
      if (confirm(s.ask + "\n\nScan again and replace the scan of " + s.done + "?")) command("scan", { label: s.label, again: true }); } }));
    const device = state.devices.find((d) => s.title === "Only " + d);
    if (device && !s.done && !busy) li.append(el("button", { textContent: "Remove", onclick: () => command("device/remove", { name: device }) }));
    return li;
  }));
  $("load").checked = state.load; $("load").disabled = busy;
  if (drawn.antenna !== state.antenna) $("antenna").value = drawn.antenna = state.antenna;    // never while typing
  const devices = state.devices.length;
  text("step-title", busy ? scan.title : !devices ? "Add the devices to test" : next ? next.title : "All scans are done");
  text("step-ask", busy ? "Switch nothing, and do not move the antenna, its cable or the laptop until the scan ends."
    : !devices ? "Everything that can be switched on alone: displays, chargers, lights, radios. Then the steps follow one by one."
    : next ? next.ask : "The report shows what each device added.");
  $("progress").hidden = !busy;
  if (busy) {
    text("part", scan.parts ? "Part " + scan.part + " of " + scan.parts + ": " + scan.low_mhz.toFixed(0) + " to " + scan.high_mhz.toFixed(0) + " MHz" : "The receiver starts");
    text("left", scan.parts ? Math.max(0, scan.parts - scan.part) + " parts left" : "");
    $("bar").max = scan.parts || 1; $("bar").value = Math.max(0, scan.part - 1);
  }
  $("notes").replaceChildren(...(busy ? scan.notes : state.message ? [state.message] : []).map((n) => el("li", { textContent: n })));
  $("step-go").hidden = busy || !next || !devices;
  if (next) { text("step-go", "Done, scan now"); $("step-go").onclick = () => command("scan", { label: next.label }); }
  $("step-stop").hidden = !busy;
  $("to-report").hidden = busy || !!next;
}

// -- report -------------------------------------------------------------------- //

let reportOf = "";
async function drawReport() {
  const key = JSON.stringify(state.steps) + (state.mode === "scanning");
  if (reportOf === key) return;
  reportOf = key;
  $("report-body").hidden = true; $("report-wait").hidden = false;
  text("report-wait", "Comparing the scans\u2026");
  let r;
  try {
    const answer = await fetch("/api/report");
    r = await answer.json();
    if (!answer.ok) { text("report-wait", "No report yet: " + r.error + "."); return; }
  } catch { text("report-wait", "The scanner program does not answer."); reportOf = ""; return; }
  $("report-wait").hidden = true; $("report-body").hidden = false;
  text("report-head", r.worst ? r.worst.device[0].toUpperCase() + r.worst.device.slice(1) + " adds " + r.worst.increase_db.toFixed(1) + " dB in the most serious band: " + r.worst.band
    : r.findings ? "No increase was found in the aircraft bands that were scanned" : r.nothing);
  const shade = (v) => "c" + [4, 7, 11, 16].filter((q) => v >= q).length;
  const cell = (c) => {
    const f = c.finding;
    if (f) return el("td", { className: shade(f.increase_db) }, el("b", { textContent: db(f.increase_db) }),
      el("small", { textContent: (f.shape === "line" ? "line at " + f.peak_mhz.toFixed(3) : f.shape) + (f.emergency ? ", covers 121.5" : "") + (c.findings > 1 ? ", and " + (c.findings - 1) + " more" : "") + (c.scanned === "partly" ? ", partly scanned" : "") }));
    if (c.scanned === "no") return el("td", { className: "no", textContent: "Not scanned" });
    return el("td", { className: c.scanned === "partly" ? "no" : "under", textContent: "under " + c.under_db.toFixed(1) + " dB" + (c.scanned === "partly" ? ", partly scanned" : "") });
  };
  $("table").replaceChildren(
    el("thead", {}, el("tr", {}, el("th", { scope: "col", textContent: "Band" }), ...r.devices.map((d) => el("th", { scope: "col", textContent: d })))),
    el("tbody", {}, ...r.rows.map((b) => el("tr", {}, el("th", { scope: "row" }, el("b", { textContent: b.band }), el("small", { className: "quiet", textContent: b.who })), ...b.cells.map(cell)))));
  const fill = (id, items) => $(id).replaceChildren(...items.map((t) => el("li", { textContent: t })));
  fill("warnings", r.warnings); $("warnings-card").hidden = !r.warnings.length;
  fill("gaps", r.gaps.length ? r.gaps : ["Nothing is missing."]);
  fill("advice", r.advice); $("advice-card").hidden = !r.advice.length;
}

// -- the whole ----------------------------------------------------------------- //

const PAGES = ["live", "hunt", "measure", "report"];
const page = () => PAGES.includes(location.hash.slice(1)) ? location.hash.slice(1) : "live";
function draw() {
  if (!state) return;
  const at = page();
  PAGES.forEach((p) => { $("page-" + p).hidden = p !== at; });
  document.querySelectorAll("nav a").forEach((a) => {
    if (a.hash === "#" + (at === "hunt" ? "live" : at)) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  const r = state.receiver;
  text("status", !connected ? "No connection" : ({ idle: "Not receiving", live: "Receiving " + state.bands[state.band].name, scanning: "Scanning" })[state.mode] +
    (r ? " \u00b7 " + r.name + " \u00b7 gain fixed at " + r.gain_db + " dB" : ""));
  if (at === "live") { drawBands(); drawLiveText(); drawGraph(); }
  if (at === "hunt") drawHunt();
  if (at === "measure") drawMeasure();
  if (at === "report") drawReport();
}
function drawGain() {
  const gains = state.receiver?.gains_db || [state.gain_db], now = state.receiver?.gain_db ?? state.gain_db;
  list("gain", [gains, now], () => gains.map((v) => el("option", { value: v, textContent: v + " dB", selected: v === now })));
}

function connect() {
  const events = new EventSource("/api/events");
  events.addEventListener("state", (e) => { state = JSON.parse(e.data); connected = true; drawGain(); draw(); });
  events.addEventListener("history", (e) => { seconds = JSON.parse(e.data); heard = -Infinity; draw(); });
  events.addEventListener("second", (e) => {
    const s = JSON.parse(e.data);
    seconds.push(s); heard = performance.now();
    while (seconds.length > 1 && s.t - seconds[0].t > HISTORY_S) seconds.shift();
    if (!trouble() && s.watch !== undefined && s.watch !== null) beep(s.watch);
    draw();
  });
  events.onerror = () => {
    connected = false; draw();
    if (events.readyState === EventSource.CLOSED) setTimeout(connect, 2000);
  };
}

document.addEventListener("DOMContentLoaded", () => {
  const form = (id, input, send) => { $(id).onsubmit = async (e) => {
    e.preventDefault();
    const value = $(input).value.trim();
    if (value && await send(value) && input !== "antenna") $(input).value = "";
    $(input).blur();
  }; };
  form("mark-form", "mark-text", (t) => command("mark", { text: t }));
  form("spot-form", "spot-text", (t) => command("spot", { text: t }));
  form("device-form", "device-name", (t) => command("device/add", { name: t }));
  form("antenna-form", "antenna", (t) => command("antenna", { text: t }));
  $("pause").onclick = () => state.mode === "live" ? command("stop") : command("open", { band: state.band });
  $("reference").onclick = () => command("reference");
  $("gain").onchange = (e) => { command("gain", { gain_db: Number(e.target.value) }); e.target.blur(); };
  $("load").onchange = (e) => command("load", { load: e.target.checked });
  $("step-stop").onclick = () => command("stop");
  $("spots-clear").onclick = () => command("spots/clear");
  $("sound").onclick = () => {
    if (sound) { sound.close(); sound = null; } else sound = new AudioContext();
    $("sound").setAttribute("aria-pressed", !!sound); text("sound", sound ? "Sound on" : "Sound off");
  };
  const point = (e) => { hover = e.clientX - $("graph").getBoundingClientRect().left; drawGraph(); };
  $("graph").onpointermove = point; $("graph").onpointerdown = point; $("graph").onpointerleave = () => { hover = null; if (state) drawGraph(); };
  window.onhashchange = () => { draw(); scrollTo(0, 0); }; window.onresize = draw;
  setInterval(draw, 500);                       // so that a value goes away when nothing comes
  connect();
});
