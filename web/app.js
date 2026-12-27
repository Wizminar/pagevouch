const $ = (s) => document.querySelector(s);

/** Build an element. Text always goes in as text, so nothing from a filing or the model can become markup. */
function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k in el && k !== "style") el[k] = v;
    else el.setAttribute(k, v);
  }
  el.append(...kids.flat().filter((x) => x !== null && x !== undefined && x !== ""));
  return el;
}

const EXAMPLES = [
  ["What was General Mills' free cash flow in FY2020?", "A sum from two printed figures"],
  ["Does American Water Works have positive working capital based on FY2022 data?", "A yes or no backed by figures"],
  ["What was Netflix's current ratio in FY2017?", "A ratio"],
  ["How much profit did PepsiCo make from Doritos in FY2022?", "Declining when the filing doesn't say"],
];
const AGENTS = { planner: "Plan", retriever: "Retrieve", analyst: "Answer", checker: "Check" };
const NEXT = { planner: ["Retrieve", "Searching the filings"], retriever: ["Answer", "Reading the pages"], analyst: ["Check", "Looking for each figure on its page"] };
const VIEWS = ["ask", "companies", "results", "method", "settings"];
let start, busy = false;

const td = (...kids) => h("td", {}, ...kids);
const num = (text, cls = "") => h("td", { className: `n ${cls}` }, String(text));
const th = (text, cls = "") => h("th", { className: cls, scope: "col" }, text);
const link = (text, onclick) => h("button", { type: "button", className: "link", onclick }, text);

function logo(c) {
  if (!c.logo) return h("span", { className: "logo" });
  const img = h("img", { src: `logos/${c.key}.svg`, alt: "", loading: "lazy" });
  img.addEventListener("load", () => img.classList.toggle("square", img.naturalWidth < img.naturalHeight * 1.9));
  return h("span", { className: "logo" }, img);
}

/** The filing page on the right, with the chosen figure marked. */
function viewer(empty) {
  const title = h("p"), number = h("span"), leaf = h("div", { className: "leaf" }), scroll = h("div", { className: "scroll", tabIndex: 0, "aria-label": "Filing page" }, leaf);
  if (empty) { title.textContent = "Source page"; leaf.append(h("p", { className: "note empty" }, empty)); }
  let open = "";
  return {
    el: h("section", { className: "sheet", "aria-label": "Source page" }, h("header", {}, title, number), scroll),
    show(f) {
      const key = `${f.doc}/${f.page}`;
      title.textContent = f.filing;
      number.textContent = `PDF page ${f.page + 1}`;
      const place = () => {
        leaf.querySelectorAll("i").forEach((x) => x.remove());
        f.boxes.forEach(([x, y, w, t]) => { const m = h("i"); Object.assign(m.style, { left: `${x * 100 - .3}%`, top: `${y * 100}%`, width: `${w * 100 + .6}%`, height: `${t * 100}%` }); leaf.append(m); });
        if (f.boxes.length) scroll.scrollTo({ top: f.boxes[0][1] * leaf.clientHeight - scroll.clientHeight / 2 });
      };
      if (open === key) return place();
      open = key;
      const img = h("img", { alt: `${f.filing}, page ${f.page + 1}`, onload: place, onerror: () => leaf.replaceChildren(h("p", { className: "note empty" }, "This page can't be shown. Run the setup step to download the filings.")) });
      leaf.replaceChildren(img);
      img.src = `api/page/${encodeURIComponent(f.doc)}/${f.page}.png?crop=text`;  // the query changes whenever the way pages are cropped does
    },
  };
}

/* ---------- Ask: start page ---------- */
const pair = () => ["baseline", "agent"].map((s) => start.results.find((r) => r.system === s));
const answerable = (r) => r.right + r.wrong + r.declined;
function drawScore() {
  const [rag, own] = pair();
  if (!rag || !own) return;
  const row = (name, k, cls) => h("tr", { className: cls ?? "" }, h("th", { scope: "row" }, name), num(rag[k]), num(own[k]));
  $("#score").replaceChildren(h("h2", {}, "How often it is right"),
    h("table", { className: "data" }, h("thead", {}, h("tr", {}, th(`${answerable(own)} test questions`), th("Plain RAG", "n"), th("PageVouch", "n"))),
      h("tbody", {}, row("Right", "right", "own"), row("Wrong", "wrong"), row("Declined to answer", "declined"))),
    h("p", { className: "note", style: "margin-top:8px" }, "Both used the same small local model, on questions kept back for testing. ", h("a", { href: "#results" }, "Full results")));
}

/* ---------- Show what the question already makes clear ---------- */
let timer, turn = 0;
function readQuestion() {
  clearTimeout(timer);
  timer = setTimeout(async () => {
    const q = $("#q").value.trim(), mine = ++turn;
    if (q.length < 3) return $("#reads").replaceChildren(h("div", {}, "Name a company and a year. Companies lists what is covered."));
    const r = await fetch(`api/reads?q=${encodeURIComponent(q)}`).then((x) => x.json()).catch(() => null);
    if (!r || mine !== turn) return;
    const part = (name, value) => value && h("div", {}, h("dt", {}, name), h("dd", {}, value));
    $("#reads").replaceChildren(...[part("Company", r.companies.join(", ")), part("Period", r.periods.join(", ")), part("Measure", r.measure),
      r.problem ? h("div", {}, r.problem) : !r.companies.length && h("div", {}, "Which company?")].filter(Boolean));
  }, 180);
}
$("#q").addEventListener("input", readQuestion);
$("#q").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#composer").requestSubmit(); } });
$("#composer").addEventListener("submit", (e) => { e.preventDefault(); ask($("#q").value.trim()); });

/* ---------- Asking ---------- */
const stepRow = (s) => h("tr", {}, h("th", { scope: "row" }, AGENTS[s.agent]), td(s.text));

async function ask(question) {
  if (busy || question.length < 3) return;
  busy = true;
  location.hash = "ask";
  $("#q").value = question;
  readQuestion();
  remember(question);
  $("#composer .go").disabled = true;
  $("#home").hidden = true;
  const stage = h("th", { scope: "row" }, "Plan"), doing = td("Reading your question"), now = h("tr", { className: "now" }, stage, doing), body = h("tbody", {}, now);
  $("#answer").hidden = false;
  $("#answer").replaceChildren(h("div", { className: "answer", role: "status" }, h("table", { className: "data progress" }, body)));
  scrollTo({ top: 0 });
  const steps = [];
  try {
    const res = await fetch("api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question }) });
    if (!res.ok) throw new Error();
    const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
    let rest = "", done, value, last = false;
    while (({ done, value } = await reader.read()), !done) {
      const lines = (rest + value).split("\n");
      rest = lines.pop();
      for (const m of lines.map((l) => JSON.parse(l))) {
        if (m.step) { steps.push(m.step); now.before(stepRow(m.step)); [stage.textContent, doing.textContent] = NEXT[m.step.agent] ?? (m.step.ok ? ["", "Finishing"] : ["Retrieve", "Looking again"]); }
        if (m.answer) { last = true; showAnswer(m.answer, steps); }
        if (m.error) { last = true; showNote("No answer", m.error); }
      }
    }
    if (!last) throw new Error();
  } catch {
    showNote("Lost the connection", "The server stopped responding. Check that it is still running, then ask again.");
  } finally {
    busy = false;
    $("#composer .go").disabled = false;
  }
}

const again = () => h("p", { className: "back" }, link("Start a new question", goHome));
const how = (steps, seconds) => h("details", {}, h("summary", {}, `How it was worked out (${seconds} seconds)`), h("table", { className: "data" }, h("tbody", {}, steps.map(stepRow))));
function showNote(title, text, ...more) {
  $("#answer").replaceChildren(h("div", { className: "answer" }, h("p", { className: "verdict" }, title), h("p", { className: "prose" }, text), ...more, again()));
}

function showAnswer(a, steps) {
  if (a.declined) return showNote("No answer given", a.declined, h("p", { className: "prose note" }, "PageVouch declines when it can't find the answer, or can't find its figures on the pages."), how(steps, a.seconds));
  // A plain chain such as "a − b" is set out like a statement. Anything else also gets its formula in words.
  const chain = a.formula.length > 2 && a.formula.every((p, i) => (i % 2 ? /^[−+÷×]$/.test(p.text ?? "") : "figure" in p)) && new Set(a.formula.map((p) => p.figure)).size === (a.formula.length + 1) / 2 + 1;
  const used = a.formula.filter((p) => "figure" in p).map((p) => p.figure);
  const order = [...new Set([...used, ...a.figures.keys()])];
  const page = viewer(), buttons = [];
  const pick = (i) => { buttons.forEach((b, j) => b?.setAttribute("aria-pressed", String(i === j))); page.show(a.figures[i]); };
  const rows = order.map((i) => {
    const f = a.figures[i], at = a.formula.findIndex((p) => p.figure === i);
    buttons[i] = h("button", { type: "button", "aria-pressed": "false" }, h("mark", {}, f.value));
    return h("tr", { onclick: () => pick(i) }, td(chain && at > 0 ? a.formula[at - 1].text : ""), td(f.name), h("td", { className: "src" }, `${f.filing}, p. ${f.page + 1}`), h("td", { className: "n" }, buttons[i]));
  });
  const words = !chain && a.formula.length > 1 && h("p", { className: "calc" }, "Calculation: ", a.formula.map((p) => ("figure" in p ? a.figures[p.figure].name : p.text)).join(" "));
  const logos = a.companies.map((k) => start.companies.find((c) => c.key === k)).filter((c) => c?.logo).slice(0, 2);
  const left = h("div", {}, logos.map(logo), h("p", { className: "verdict" }, a.headline ?? "Answer"), a.text && h("p", { className: "prose" }, a.text),
    rows.length ? h("table", { className: "statement" }, h("thead", {}, h("tr", {}, h("th"), th("Figure"), th("Source"), th("Amount", "n"))), h("tbody", {}, rows),
      a.formula.length > 1 && a.value ? h("tfoot", {}, h("tr", {}, h("td"), td("Result"), h("td", { className: "src" }), h("td", { className: "n" }, h("span", {}, a.value)))) : null) : null,
    words || null, how(steps, a.seconds), again());
  $("#answer").replaceChildren(h("div", { className: rows.length ? "answer split" : "answer" }, left, rows.length ? page.el : null));
  if (rows.length) pick(order[0]);
}

function goHome() {
  $("#answer").hidden = true;
  $("#home").hidden = false;
  $("#q").value = "";
  readQuestion();
  $("#q").focus();
}

/* ---------- Recent questions, kept in this browser only ---------- */
function recent() { try { return JSON.parse(localStorage.getItem("recent")) ?? []; } catch { return []; } }
function remember(q) { localStorage.setItem("recent", JSON.stringify([q, ...recent().filter((x) => x !== q)].slice(0, 6))); drawRecent(); }
function drawRecent() {
  document.querySelectorAll(".recent").forEach((el) => (el.hidden = !recent().length));
  $("#recent").replaceChildren(...recent().map((q) => h("tr", {}, td(link(q, () => ask(q))))));
  $(".recent.side ul").replaceChildren(...recent().map((q) => h("li", {}, link(q, () => ask(q)))));
}

/* ---------- Companies ---------- */
function drawCompanies() {
  const go = (c) => (location.hash = `companies/${c.key}`);
  const rows = start.companies.map((c) => {
    const annual = c.filings.filter((f) => f.form === "10-K").map((f) => f.period.replace("FY", "")), rest = c.filings.length - annual.length;
    return h("tr", { onclick: () => go(c), "data-name": c.name.toLowerCase() }, td(logo(c)), td(h("button", { type: "button", className: "link" }, c.name)),
      h("td", { className: "opt" }, annual.sort().join(", ") || "None"), h("td", { className: "n opt" }, rest ? String(rest) : ""),
      num(c.latest?.year ?? "", "opt"), num(c.latest?.revenue ?? ""), num(c.latest?.net_income ?? "", "opt"));
  });
  const none = h("p", { className: "lead", hidden: true }, "No company matches. PageVouch only knows the companies listed here.");
  const find = h("input", { type: "search", placeholder: "Find a company", "aria-label": "Find a company", oninput() {
    const q = find.value.trim().toLowerCase();
    rows.forEach((r) => (r.hidden = !r.dataset.name.includes(q)));
    none.hidden = rows.some((r) => !r.hidden);
  } });
  $("#view-companies").replaceChildren(h("div", { className: "bar" }, h("div", {}, h("h1", {}, "Companies"), h("p", { className: "lead" }, `${start.filings} filings from ${start.companies.length} US-listed companies. Amounts are in US$ millions, from the latest annual figures here.`)), find),
    h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, h("span", { className: "hidden" }, "Logo")), th("Company"), th("Annual reports (10-K)", "opt"), th("Other filings", "n opt"), th("Latest year", "n opt"), th("Revenue or net sales", "n"), th("Net income", "n opt"))), h("tbody", { id: "rows" }, rows)), none);
}

async function drawCompany(c) {
  const box = $("#view-companies"), data = await fetch(`api/company/${encodeURIComponent(c.key)}`).then((r) => r.json()).catch(() => null);
  if (location.hash !== `#companies/${c.key}`) return;
  const page = viewer("Choose a figure to see it on its filing page.");
  let chosen;
  const cell = (x) => h("td", { className: "n" }, x ? h("button", { type: "button", "aria-pressed": "false", async onclick(e) {
    chosen?.setAttribute("aria-pressed", "false");
    (chosen = e.currentTarget).setAttribute("aria-pressed", "true");
    const mine = chosen, f = await fetch(`api/figure/${encodeURIComponent(x.doc)}/${x.metric}/${x.year}`).then((r) => r.json()).catch(() => null);
    if (f && mine === chosen) { page.show(f); if (getComputedStyle(page.el).position === "static") page.el.scrollIntoView({ block: "start" }); }
  } }, x.text) : "");
  const figures = data?.sections.length ? [h("h2", {}, "Key figures"), h("p", { className: "note", style: "margin-bottom:8px" }, "US$ millions, read from the printed statements by code. A blank means it wasn't read reliably. Choose a figure to see its page."),
    h("div", { className: "scrollx" }, h("table", { className: "data years" }, h("thead", {}, h("tr", {}, th("Fiscal year"), data.years.map((y) => th(String(y), "n")))),
      h("tbody", {}, data.sections.flatMap((s) => [h("tr", { className: "group" }, h("th", { colSpan: data.years.length + 1 }, s.title)), ...s.rows.map((r) => h("tr", {}, h("th", { scope: "row" }, r.name), r.cells.map(cell)))]))))] : [];
  box.replaceChildren(h("p", {}, h("a", { href: "#companies" }, "All companies")), h("div", { className: "title" }, c.logo && logo(c), h("h1", {}, c.name)),
    h("div", { className: "split" }, h("div", {}, ...figures,
      h("h2", {}, "Questions to try"), c.questions.length ? h("ul", { className: "asks" }, c.questions.map((q) => h("li", {}, link(q, () => ask(q))))) : h("p", { className: "note" }, "There are no ready-made questions for this company. Ask about something in the filings below."),
      h("h2", {}, "Filings covered"), h("table", { className: "data" }, h("thead", {}, h("tr", {}, th("Period"), th("Form"))), h("tbody", {}, c.filings.map((f) => h("tr", {}, td(f.period), td(f.form)))))),
    figures.length ? page.el : null));
}

/* ---------- Results ---------- */
function bar(r) {
  return h("div", { className: "stack", role: "img", "aria-label": `${r.right} right, ${r.wrong} wrong, ${r.declined} declined` }, ["right", "wrong", "declined"].map((k) => { const i = h("i", { className: k }); i.style.flex = r[k]; return i; }));
}
function drawResults() {
  const rows = start.results, [rag, own] = pair();
  if (!own || !rag) return $("#view-results").replaceChildren(h("h1", {}, "Test results"), h("p", { className: "lead" }, "The held-out test hasn't been run yet. The README shows how."));
  const total = answerable(own), key = (k, t) => [h("i", { className: `key ${k}` }), t];
  $("#view-results").replaceChildren(h("h1", {}, "Test results"),
    h("p", { className: "lead" }, `PageVouch got ${own.right} of ${total} held-out questions right. Plain RAG with the same local model got ${rag.right}. The questions were kept back until the code was finished, then run once.`),
    h("div", { className: "scrollx" }, h("table", { className: "data res" }, h("thead", {}, h("tr", {}, th("System"), h("th", { className: "n" }, key("right", "Right")), h("th", { className: "n" }, key("wrong", "Wrong")), h("th", { className: "n" }, key("declined", "Declined")), th("Share right", "n"), th("Right when it answers", "n"), th("", "opt"))),
      h("tbody", {}, rows.map((r) => h("tr", { className: r.system === "agent" ? "own" : "" }, h("th", { scope: "row" }, rows.length > 2 || r.system === "baseline" ? r.title : "PageVouch"), num(r.right), num(r.wrong), num(r.declined), num(`${Math.round(100 * r.right / total)}%`), num(`${Math.round(100 * r.right / (r.right + r.wrong))}%`), h("td", { className: "opt" }, bar(r))))))),
    h("h2", {}, "The cost of answering more"),
    h("p", { className: "lead" }, `PageVouch also gave ${own.wrong} wrong answers, against ${rag.wrong} for plain RAG, which declined ${rag.declined}. Most mistakes are a wrong formula or conclusion built on real figures, so check the calculation and the page.`),
    h("h2", {}, "Questions the filings can't answer"),
    h("p", { className: "lead" }, own.refused === rag.refused ? `There were 16 of these. Both systems correctly declined ${own.refused === 16 ? "all of them" : own.refused}.` : `There were 16 of these. PageVouch correctly declined ${own.refused}, and plain RAG ${rag.refused}.`),
    h("h2", {}, "Which model this covers"), h("p", { className: "lead" }, "These results are for Qwen 3.5 4B running locally. Other models you choose in Settings have not been tested, so their accuracy is unknown."));
}

/* ---------- Settings ---------- */
const source = () => document.querySelector("[name=source]:checked").value;
const choice = () => ({ source: source(), provider: source() === "key" ? $("#provider").value : "", url: $("#url").value.trim(), key: source() === "local" ? "" : $("#key").value.trim(), model: $("#model").value });
function say(text, bad = false) { $("#said").textContent = text; $("#said").classList.toggle("bad", bad); }
async function post(path, body) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).catch(() => null);
  const data = await r?.json().catch(() => null);
  if (!r?.ok) throw new Error(typeof data?.detail === "string" ? data.detail : "The server didn't respond. Check that it is still running.");
  return data;
}
function drawUsing() {
  const m = start.model;
  $("#using").textContent = `Model: ${m.model}, ${m.place}`;
  $("#inuse").replaceChildren("In use: ", h("b", {}, m.model), ` on ${m.place}.`, m.tested ? " This is the model the test results are for." : " The test results are for a different model, so this one's accuracy is unknown.");
  $("#forget").hidden = !m.keys;
}
function drawFields() {
  const s = source(), p = start.model.providers.find((x) => x.id === $("#provider").value), other = s === "remote" || (s === "key" && $("#provider").value === "other");
  document.querySelector("[data-for=key]").hidden = s !== "key";
  document.querySelector("[data-for=url]").hidden = !other;
  document.querySelector("[data-for=secret]").hidden = $("#find").parentElement.hidden = s === "local";
  $("#url").placeholder = s === "remote" ? "http://192.168.1.20:11434" : "https://api.example.com/v1";
  $("#keynote").textContent = s === "remote" ? "Only if your server asks for one." : p?.saved ? "A key is saved until the server stops. Leave this empty to keep using it." : "Kept in memory until the server stops. It is never written to disk.";
  const to = s === "local" ? "" : p && s === "key" ? p.name : s === "remote" ? "that server" : "that provider";
  $("#sends").textContent = to ? `Your question and the filing pages it reads will be sent to ${to}.${s === "key" ? " You pay the provider for each question." : ""}` : "";
  $("#model").replaceChildren(h("option", { value: "" }, "Find models first"));
  $("#model").disabled = $("#save").disabled = true;
  $("#find").disabled = false;
  lookup++;
  say("");
}
let lookup = 0;  // a slow answer for an earlier choice must not fill in the current one
async function findModels() {
  const mine = ++lookup;
  $("#find").disabled = true;
  say("Looking for models");
  try {
    const { models } = await post("api/models", choice());
    if (mine !== lookup) return;
    if (!models.length) return say(source() === "local" ? "Ollama is running but has no models. Run: ollama pull qwen3.5:4b" : "It answered, but listed no models that can chat.", true);
    const best = [start.model.model, "qwen3.5:4b", "claude-opus-5-6"].find((m) => models.includes(m));
    $("#model").replaceChildren(...(best ? [] : [h("option", { value: "" }, "Choose a model")]), ...models.map((m) => h("option", { value: m, selected: m === best }, m)));
    $("#model").disabled = false;
    $("#save").disabled = !$("#model").value;
    say(`${models.length} ${models.length === 1 ? "model" : "models"} found.`);
  } catch (e) { if (mine === lookup) say(e.message, true); } finally { if (mine === lookup) $("#find").disabled = false; }
}
document.querySelectorAll("[name=source]").forEach((r) => r.addEventListener("change", () => { $("#key").value = ""; drawFields(); if (source() === "local") findModels(); }));
$("#provider").addEventListener("change", () => { $("#key").value = ""; drawFields(); });
for (const id of ["#url", "#key"]) $(id).addEventListener("input", () => { lookup++; $("#find").disabled = false; $("#model").disabled = $("#save").disabled = true; });
$("#model").addEventListener("change", () => ($("#save").disabled = !$("#model").value));
$("#find").addEventListener("click", findModels);
$("#settings").addEventListener("submit", async (e) => {
  e.preventDefault();
  if ($("#save").disabled) return findModels();  // Enter in a field looks up models first
  $("#save").disabled = true;
  try { start.model = await post("api/settings", choice()); $("#key").value = ""; drawUsing(); say(`Now using ${start.model.model}.`); } catch (err) { say(err.message, true); } finally { $("#save").disabled = false; }
});
$("#forget").addEventListener("click", async () => { try { start.model = await post("api/forget-keys", {}); drawUsing(); openSettings(); say("Saved keys removed."); } catch (e) { say(e.message, true); } });
function openSettings() {
  const m = start.model;
  document.querySelector(`[name=source][value=${m.source}]`).checked = true;
  $("#provider").value = m.source === "key" ? m.provider : "anthropic";
  $("#url").value = m.source === "remote" || m.provider === "other" ? m.url : "";
  drawFields();
  if (m.source === "local") findModels();
}

/* ---------- Menu position ---------- */
function setMenu(where) {
  document.documentElement.dataset.menu = where;
  localStorage.setItem("menu", where);
  $("#layout").textContent = where === "side" ? "Move menu to the top" : "Move menu to the side";
}
$("#layout").addEventListener("click", () => setMenu(document.documentElement.dataset.menu === "side" ? "top" : "side"));

/* ---------- Views ---------- */
function route() {
  const [name, key] = location.hash.slice(1).split("/"), view = VIEWS.includes(name) ? name : "ask";
  for (const v of VIEWS) $(`#view-${v}`).hidden = v !== view;
  document.querySelectorAll("nav a").forEach((a) => (a.hash === `#${view}` ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
  if (view === "companies") { const c = start.companies.find((x) => x.key === key); if (c) drawCompany(c); else drawCompanies(); }
  if (view === "settings") openSettings();
}
addEventListener("hashchange", () => { route(); scrollTo({ top: 0 }); });
$(".brand").addEventListener("click", () => { if (!busy) goHome(); });

start = await fetch("api/start").then((r) => r.json());
$("#provider").replaceChildren(...start.model.providers.map((p) => h("option", { value: p.id }, p.name)), h("option", { value: "other" }, "Other (OpenAI-compatible)"));
$("#examples").replaceChildren(...EXAMPLES.map(([q, why]) => h("tr", {}, td(link(q, () => ask(q))), td(why))));
setMenu(document.documentElement.dataset.menu); drawScore(); drawResults(); drawRecent(); drawUsing(); route(); readQuestion();
