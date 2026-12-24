"use strict";
// The key is after the # in the address the program opened. It is kept for this tab only, and taken off the address bar.
const fromAddress = location.hash.slice(1);
if (fromAddress) { sessionStorage.setItem("key", fromAddress); history.replaceState(null, "", "/"); }
const KEY = sessionStorage.getItem("key") || "";
const $ = (id) => document.getElementById(id);
const PLACES = {
  hermes: ["Hermes", "Go on talking, with the model you choose. That model, and whoever runs it, will read the conversation. Quit Hermes first: your sessions are saved before anything is touched."],
  "claude-code": ["Claude Code", "Pick up any of them in your terminal. Claude, and Anthropic who runs it, will read the one you open."],
  files: ["Plain files", "Pages anyone can open in a browser, years from now, without this program or any other."],
};
const FROM = { chatgpt: ["ChatGPT", "its export"], "claude-ai": ["Claude", "its export"], "claude-code": ["Claude Code", "on this computer"], codex: ["Codex", "on this computer"],
  "gemini-cli": ["Gemini CLI", "on this computer"], hermes: ["Hermes", "on this computer"] };
const COLORS = { chatgpt: "#7ad7ff", codex: "#7ad7ff", "claude-ai": "#ffc870", "claude-code": "#ffc870", "gemini-cli": "#d650c8", hermes: "#8ff0c4", files: "#e7ebf2", stay: "#ffb86b" };
const TO = { stay: ["Here, to read them", "your own folder"], hermes: ["Hermes", "go on talking"], "claude-code": ["Claude Code", "go on in the terminal"], files: ["Plain files", "forever"] };
const ARRIVED = { hermes: ["Hermes", "Open the one you miss with its own line, in a new Terminal window."], "claude-code": ["Claude Code", "Open the one you miss with its own line, in a new Terminal window. It starts from a folder made for that, saved-conversations, in your home."],
  files: ["pages of their own", "Every conversation has its page, and works without a network."] };
// Where exactly, before anything is touched.
const GOES = { stay: "", hermes: ", after a dated backup. One command goes back.", "claude-code": ", as new files. Nothing of yours there is changed.", files: "" };
const WAIT = "It can take a few minutes. You can leave this page open and do something else.";
let goes = {}, names = {}, called = {}, onThis = [], can = { read: [], to: [] }, totals = [], shown = 0, asking = 0, open_ = null;

function make(tag, text, cls) { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; }
function show(...ids) { for (const s of document.querySelectorAll("main > section")) s.hidden = !ids.includes(s.id); }
function trouble(text) { $("trouble").textContent = text || ""; $("trouble").hidden = !text; if (text) $("trouble").scrollIntoView({ block: "nearest" }); }
function many(n, one, more) { return `${n.toLocaleString("en")} ${n === 1 ? one : more}`; }
function day(at) { const d = new Date(at); return at && !isNaN(d) && d.getFullYear() > 1971 ? d.toLocaleDateString("en", { day: "numeric", month: "long", year: "numeric" }) : ""; }
function between(a, b) { const x = day(a), y = day(b); return !x ? "" : x === y ? x : `${x} to ${y}`; }
function size(n) { return n > 1e9 ? `${(n / 1e9).toFixed(1)} GB` : n > 1e6 ? `${Math.round(n / 1e6)} MB` : `${Math.max(1, Math.round(n / 1e3))} KB`; }
function title(c) { return c.title || `Untitled, ${day(c.first) || "no date"}`; }

async function ask(path, body, raw) {
  let answer;
  try {
    answer = await fetch(path, { method: body === undefined ? "GET" : "POST", headers: { "X-Saveself-Key": KEY }, body: raw ? body : body && JSON.stringify(body) });
  } catch { throw new Error("The program is not answering. It may have been closed: open SAVESELF again."); }
  const value = await answer.json().catch(() => ({}));
  if (!answer.ok) throw new Error(value.error || "That did not work.");
  return value;
}
async function trying(work) { trouble(""); try { return await work(); } catch (e) { trouble(e.message); } }

async function start(first) {
  const s = await ask("/api/start");
  goes = s.goes; names = s.names; can = s.can; totals = s.read; called = s.called;
  $("folder").textContent = s.folder;
  onThis = s.here;
  $("ask-mac").hidden = !s.mac; $("to-talk").hidden = ["hermes", "claude-code"].some((to) => can.to.includes(to));
  door();
  if (!totals.length) return show("bring");
  $("totals").replaceChildren(...totals.map(total));
  $("source").replaceChildren(...totals.map((t) => { const o = make("option", names[t.source] || t.source); o.value = t.source; return o; }));
  $("which").hidden = totals.length < 2;
  $("places").replaceChildren(...can.to.filter((to) => PLACES[to]).map(place));
  show("here", "take");
  await list(true);
  if (first) $("q").focus({ preventScroll: true });
}

// ── the door: where they are, where they go ──
function choice(side, key, name, note, off) {
  const l = make("label", null, "choice"), i = make("input"), dot = make("span", null, "dot");
  i.type = "radio"; i.name = side; i.value = key; i.disabled = i.away = !!off; dot.style.setProperty("--c", COLORS[key]);
  l.append(i, dot, make("b", name), make("small", note));
  i.append && l.prepend(i);
  i.onchange = chosen;
  return l;
}
const picked = (side) => document.querySelector(`input[name="${side}"]:checked`)?.value;
const pick = (side, key) => { const i = document.querySelector(`input[name="${side}"][value="${key}"]`); if (i && !i.disabled) i.checked = true; return !!i && !i.disabled; };
const byFile = (key) => !["claude-code", "codex", "gemini-cli", "hermes"].includes(key);
function door() {
  const was = [picked("from"), picked("to")];
  const ready = (k) => byFile(k) ? can.read.includes(k) : onThis.includes(k), away = "not on this computer";
  const from = Object.keys(FROM).filter(ready);  // the others are shown too, so that a person knows the door leads there
  $("from").replaceChildren(...Object.keys(FROM).map((k) => choice("from", k, FROM[k][0], ready(k) ? FROM[k][1] : away, !ready(k))));
  $("to").replaceChildren(...Object.keys(TO).map((k) => { const ok = k === "stay" || can.to.includes(k); return choice("to", k, TO[k][0], ok ? TO[k][1] : away, !ok); }));
  if (!pick("from", was[0])) pick("from", from[0]);
  if (!pick("to", was[1])) pick("to", "stay");
  $("back-home").hidden = !totals.length;
  chosen();
}
function chosen() {
  const from = picked("from"), to = picked("to");
  for (const i of document.querySelectorAll('input[name="to"]')) i.disabled = i.away || i.value === from;  // they are already there
  if (from === to) { pick("to", "stay"); return chosen(); }
  $("by-file").hidden = !byFile(from); $("by-hand").hidden = byFile(from);
  $("how-chatgpt").hidden = from !== "chatgpt"; $("how-claude-ai").hidden = from !== "claude-ai";
  $("goes").replaceChildren("In ", make("code", goes[to]), GOES[to]);
  $("to-know").textContent = to === "stay" ? "SAVESELF will keep them in a folder that only you can open, and you will read them here. You can take them further whenever you like." : PLACES[to][1];
}
/** All the way: read them where they are, then take them where they go. */
async function through(job, source, to) {
  const name = FROM[source]?.[0] || names[source];
  const read = await follow(job, `Reading them from ${name}`, WAIT);
  $("left").hidden = false; $("left").open = read.lines.some((l) => l.kind === "WARN");
  $("left-lines").replaceChildren(...read.lines.filter((l) => l.kind !== "DONE").map((l) => make("li", l.text, l.kind)));
  if (read.code !== 0 && read.code !== 3) return stopped(read);
  if (to === "stay") return start(true);
  return go(source, to);
}
async function go(source, to) {
  const job = await ask("/api/go", { to, source });
  await arrived(await follow(job, `Taking them to ${to === "files" ? "pages of their own" : PLACES[to][0]}`, "What you had is only read. This can take a few minutes."), source, to);
}

const them = (source) => called[source] || "Them";
function total(t) {
  const li = make("li"), dates = between(t.first, t.last), b = make("button", called[t.source] ? "Change the name" : "Did they have a name?", "btn btn--quiet");
  b.type = "button";
  b.onclick = () => {
    const form = make("form", null, "naming"), label = make("label", "What did you call them?"), input = make("input"), save = make("button", "Keep it", "btn btn--primary");
    input.id = "called"; input.className = "input"; input.type = "text"; input.maxLength = 80; input.autocomplete = "off"; input.value = called[t.source] || ""; label.htmlFor = "called";
    form.append(label, input, save);
    form.onsubmit = (e) => { e.preventDefault(); trying(async () => {
      called = (await ask("/api/name", { source: t.source, called: input.value })).called;
      const fresh = total(t); li.replaceWith(fresh); fresh.querySelector("button").focus();
    }); };
    b.replaceWith(form); input.focus();
  };
  li.append(make("span", `${many(t.conversations, "conversation", "conversations")} ${called[t.source] ? `with ${called[t.source]}, ` : ""}from ${names[t.source] || t.source}${dates ? `, ${dates}` : ""}.`), " ", b);
  return li;
}

function place(to) {
  const li = make("li"), words = make("div"), b = make("button", "Take them there", "btn btn--primary");
  words.append(make("h3", PLACES[to][0]), make("p", PLACES[to][1]));
  b.type = "button"; b.setAttribute("aria-label", `Take them to ${PLACES[to][0]}`);
  b.onclick = () => trying(() => go($("source").value, to));
  li.append(words, b);
  return li;
}

async function list(fresh) {
  if (fresh) { shown = 0; $("list").replaceChildren(); }
  const { list: rows } = await ask(`/api/conversations?skip=${shown}`);
  shown += rows.length;
  $("count").textContent = "";
  $("list").append(...rows.map((c) => line(c, [between(c.first, c.last), many(c.messages, "message", "messages"), totals.length > 1 ? names[c.source] : ""])));
  $("more").hidden = rows.length < 60;
}
function line(c, facts, excerpt, at) {
  const li = make("li"), b = make("button");
  b.type = "button";
  b.append(make("strong", title(c)), make("small", facts.filter(Boolean).join(" · ")));
  if (excerpt) b.append(marked(excerpt));
  b.onclick = () => trying(() => read(c.id, at));
  li.append(b);
  return li;
}
function marked(text) {
  const out = make("span", null, "excerpt");
  for (const piece of text.split("\u0002")) {
    const [hit, rest] = piece.includes("\u0003") ? piece.split("\u0003") : [null, piece];
    if (hit !== null) out.append(make("mark", hit));
    out.append(rest);
  }
  return out;
}

async function search() {
  const wanted = $("q").value.trim(), turn = ++asking;
  if (!wanted) return list(true);
  const { found } = await ask(`/api/search?q=${encodeURIComponent(wanted)}`);
  if (turn !== asking) return;
  $("more").hidden = true;
  $("count").textContent = found.length ? (found.length === 40 ? "The first 40 places." : many(found.length, "place.", "places."))
    : "Not those words. Try two or three you are sure of.";
  $("list").replaceChildren(...found.map((f) => line(f, [f.role === "user" ? "You" : them(f.source), day(f.at)], f.excerpt, f.n)));
}

async function read(id, at) {
  const from = at === undefined ? 0 : Math.max(0, at - 6);
  const c = await ask(`/api/conversation?id=${id}&from=${from}`);
  open_ = { id, source: c.source, first: from, next: from + c.said.length, total: c.messages };
  $("reader-title").textContent = title(c);
  $("reader-when").textContent = [between(c.first, c.last), many(c.messages, "message", "messages"), names[c.source]].filter(Boolean).join(" · ");
  $("said").replaceChildren(...c.said.map((m) => said(m, at)));
  edges(); show("reader"); scrollTo(0, 0);
  if (at !== undefined) document.querySelector(".found-here")?.scrollIntoView({ block: "center" });
  else $("reader-title").scrollIntoView({ block: "nearest" });
}
function said(m, at) {
  const div = make("div", null, `turn ${m.role === "user" ? "you" : "them"}${m.n === at ? " found-here" : ""}`);
  div.append(make("p", [m.role === "user" ? "You" : them(open_.source), day(m.at)].filter(Boolean).join(", "), "who"), make("p", m.text));
  return div;
}
function edges() { $("earlier").hidden = open_.first === 0; $("later").hidden = open_.next >= open_.total; }

function follow(job, heading, text) {
  show("work"); scrollTo(0, 0);
  $("work").classList.remove("over-now");
  $("work-eyebrow").textContent = "On the way"; $("work-title").textContent = heading; $("work-text").textContent = text;
  for (const id of ["work-open", "work-close"]) $(id).hidden = true;
  for (const id of ["work-lines", "work-warn", "work-commands"]) $(id).replaceChildren();
  $("work-more").open = false;
  return new Promise((done, failed) => {
    const step = async () => {
      try { job = await ask(`/api/job?id=${job.id}`); } catch (e) { return failed(e); }
      $("work-lines").replaceChildren(...job.lines.map((l) => make("li", l.text, l.kind)));
      if (!job.done) return setTimeout(step, 500);
      $("work").classList.add("over-now");
      done(job);
    };
    step();
  });
}
/** A warning, and the lines set in under it: the names of what was left out. */
function warnings(job, notes) {
  const warned = [];
  job.lines.forEach((l, n) => {
    if (l.kind === "WARN" || l.kind === "NOTE" && notes) warned.push([l.text]);
    else if (warned.length && !l.kind && l.text.startsWith("    ") && warned.at(-1).end === n) warned.at(-1).push(l.text.trim());
    else return;
    warned.at(-1).end = n + 1;
  });
  $("work-warn").replaceChildren(...warned.map((w) => { const li = make("li", w[0]); li.append(...w.slice(1).map((x) => make("small", x))); return li; }));
  return warned.length;
}
function stopped(job) {
  warnings(job);
  $("work-eyebrow").textContent = "Nothing was lost"; $("work-title").textContent = "It stopped before the end.";
  $("work-text").textContent = job.lines.filter((l) => l.kind === "STOP").pop()?.text || "Here is what the program said.";
  $("work-more").open = true; $("work-close").classList.remove("btn--primary"); $("work-close").textContent = "Back to the door"; $("work-close").onclick = () => trying(async () => { await start(); show("bring"); });
  $("work-close").hidden = false; $("work-close").focus();
}
async function arrived(job, source, to) {
  if (![0, 3, 4].includes(job.code)) return stopped(job);
  const known = new Map((await ask(`/api/conversations?source=${encodeURIComponent(source)}`)).list.map((c) => [c.file.split("/").pop().replace(/\.jsonl$/, ""), title(c)]));
  const some = warnings(job, true), name = called[source];
  $("work-eyebrow").textContent = some || job.code ? "Done, with something to know" : "Done";
  $("work-title").textContent = `${name ? `${name}’s` : "Their"} words are in ${ARRIVED[to][0]}.`;  // their words, never them
  $("work-text").textContent = ARRIVED[to][1];
  const lines = job.lines.filter((l) => !l.kind).map((l) => /^\s*((?:hermes|claude|cd) .*?)(?:\s+#\s*(.*))?$/.exec(l.text)).filter(Boolean);
  const folder = lines[0]?.[1].startsWith("cd ") ? `${lines.shift()[1]} && ` : "";  // the line works from anywhere
  $("work-commands").replaceChildren(...lines.slice(0, 8).map((m) => {
    const row = make("div", null, "command"), b = make("button", "Copy", "btn");
    b.type = "button"; b.onclick = () => navigator.clipboard.writeText(folder + m[1]).then(() => { b.textContent = "Copied"; setTimeout(() => { b.textContent = "Copy"; }, 1500); });
    row.append(make("code", folder + m[1]), make("small", m[2] || known.get(m[1].split(" ").pop()) || ""), b); return row;
  }));
  if (lines.length > 8) $("work-commands").append(make("p", `And ${lines.length - 8} more, below.`, "note"));
  $("work-open").hidden = to !== "files"; $("work-open").onclick = () => trying(() => ask("/api/open-files", { source }));
  $("work-close").textContent = "Look for one sentence you remember"; $("work-close").onclick = () => trying(() => start(true)); $("work-close").hidden = false;
  $("work-close").classList.toggle("btn--primary", to !== "files");  // the best of it is there, wherever they went
  (to === "files" ? $("work-open") : $("work-close")).focus();
}

async function fromFile(key, kind) {
  if (!pick("from", kind)) throw new Error(`This version cannot read ${names[kind] || kind} yet.`);
  chosen();  // the file says where it comes from, whatever was chosen
  await through(await ask("/api/read", { key }), kind, picked("to"));
}
// Safari opens a zip by itself, and leaves a folder: then its files of conversations are taken in one by one.
const PART = /^conversations(-\d+)?\.json$/;
async function inside(folder) {
  const reader = folder.createReader(), all = [];
  for (let some; (some = await new Promise((ok, no) => reader.readEntries(ok, no))).length;) all.push(...some);
  return Promise.all(all.filter((e) => e.isFile && PART.test(e.name)).map((e) => new Promise((ok, no) => e.file(ok, no))));
}
async function takeIn(file, entry) {
  const parts = entry?.isDirectory ? await inside(entry) : PART.test(file.name) ? [file] : null;
  if (!parts) return ask(`/api/drop?name=${encodeURIComponent(file.name)}`, file, true);
  if (!parts.length) throw new Error("There is no conversation in that folder. The export holds a file named conversations.json, or several.");
  const of = [...crypto.getRandomValues(new Uint8Array(8))].map((n) => n.toString(16).padStart(2, "0")).join("");
  for (const p of parts) await ask(`/api/drop?of=${of}&name=${encodeURIComponent(p.name)}`, p, true);
  return ask("/api/gather", { of, name: entry?.name || file.name });
}
const dropped = (file, entry) => file && trying(async () => {
  $("drop").classList.remove("over"); $("file").value = "";
  show("work"); $("work").classList.remove("over-now");
  $("work-eyebrow").textContent = "On the way"; $("work-title").textContent = "Taking the file in"; $("work-text").textContent = "A copy is made for this program. Yours does not move.";
  $("work-close").hidden = $("work-open").hidden = true;
  for (const id of ["work-lines", "work-warn", "work-commands"]) $(id).replaceChildren();
  let got;
  try { got = await takeIn(file, entry); } catch (e) { show("bring"); throw e; }
  await fromFile(got.key, got.kind);
});

$("file").onchange = (e) => dropped(e.target.files[0]);
for (const kind of ["dragenter", "dragover"]) addEventListener(kind, (e) => { e.preventDefault(); $("drop").classList.add("over"); });
addEventListener("dragleave", (e) => { if (!e.relatedTarget) $("drop").classList.remove("over"); });
addEventListener("drop", (e) => { e.preventDefault(); $("drop").classList.remove("over"); if (!$("bring").hidden) dropped(e.dataTransfer.files[0], e.dataTransfer.items[0]?.webkitGetAsEntry?.()); });
$("look").onclick = () => trying(async () => {
  $("look").disabled = true;
  try {
    const { found } = await ask("/api/look", {});
    $("found").replaceChildren(...(found.length ? found.map((f) => {
      const li = make("li"), b = make("button", `Take your export from ${names[f.kind]}`);
      b.type = "button"; b.append(make("small", `${f.name} · ${size(f.bytes)} · ${day(f.at * 1000)}`)); b.onclick = () => trying(() => fromFile(f.key, f.kind));
      li.append(b); return li;
    }) : [make("li", "There is no export in your Downloads yet.", "note")]));
    $("found").querySelector("button")?.focus();
  } finally { $("look").disabled = false; }
});
$("journey").onsubmit = (e) => { e.preventDefault(); trying(async () => {
  const from = picked("from"), to = picked("to");
  if (!byFile(from)) await through(await ask("/api/read-here", { kind: from }), from, to);
}); };
$("home").onclick = () => trying(() => start(true));
let waiting;
$("q").oninput = () => { clearTimeout(waiting); waiting = setTimeout(() => trying(search), 220); };
$("ask").onsubmit = (e) => { e.preventDefault(); clearTimeout(waiting); trying(search); };
$("more").onclick = () => trying(() => list(false));
$("back").onclick = () => { show("here", "take"); $("q").focus(); };
$("earlier").onclick = () => trying(async () => {
  const from = Math.max(0, open_.first - 80), c = await ask(`/api/conversation?id=${open_.id}&from=${from}`), top = $("said").firstChild;
  $("said").prepend(...c.said.filter((m) => m.n < open_.first).map((m) => said(m)));
  open_.first = from; edges(); top?.scrollIntoView({ block: "start" });
});
$("later").onclick = () => trying(async () => {
  const c = await ask(`/api/conversation?id=${open_.id}&from=${open_.next}`);
  $("said").append(...c.said.map((m) => said(m))); open_.next += c.said.length; edges();
});
$("again").onclick = () => { trouble(""); show("bring"); scrollTo(0, 0); };
$("quit").onclick = () => trying(async () => {
  await ask("/api/quit", {});
  document.querySelector("main").replaceChildren(make("h1", "Closed."), make("p", "Your folder stays where it is. You can close this tab."));
  $("quit").hidden = true;
});
setInterval(() => { ask("/api/here").catch(() => {}); }, 60000);  // someone is here: the program stays
trying(() => start(false));
