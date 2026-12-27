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
  ["Free cash flow", "What was General Mills' free cash flow in FY2020?"],
  ["Working capital", "Does American Water Works have positive working capital based on FY2022 data?"],
  ["Current ratio", "What was Netflix's current ratio in FY2017?"],
  ["Something the filings don't say", "How much profit did PepsiCo make from Doritos in FY2022?"],
];
const AGENTS = { planner: "Planner", retriever: "Retriever", analyst: "Analyst", checker: "Checker" };
const NEXT = { planner: "Retriever is searching the filings", retriever: "Analyst is reading", analyst: "Checker is looking for each figure on its page" };
let start, busy = false;

function logo(c) {
  if (!c.logo) return h("span", { className: "logo" }, h("b", {}, c.name));
  const img = h("img", { src: `logos/${c.key}.svg`, alt: "", loading: "lazy" });
  img.addEventListener("load", () => img.classList.toggle("square", img.naturalWidth < img.naturalHeight * 1.9));
  return h("span", { className: "logo" }, img);
}

function bar(r) {
  const parts = [["right", r.right], ["wrong", r.wrong], ["declined", r.declined]];
  return h("div", { className: "stack", role: "img", "aria-label": `${r.right} right, ${r.wrong} wrong, ${r.declined} declined` },
    parts.map(([k, n]) => { const i = h("i", { className: k }, String(n)); i.style.flex = n; return i; }));
}
const legend = () => h("p", { className: "legend" }, [["right", "Right"], ["wrong", "Wrong"], ["declined", "Declined to answer"]].map(([k, t]) => h("span", {}, h("i", { className: k }), t)));

/* ---------- Home ---------- */
function drawScore() {
  const [rag, own] = ["baseline", "agent"].map((s) => start.results.find((r) => r.system === s));
  if (!rag || !own) return $("#panel").replaceChildren(h("h2", {}, "Pick a company"), h("p", { className: "muted" }, "You'll see which filings are here and what you can ask."));
  const total = own.right + own.wrong + own.declined;
  const row = (title, r) => { const b = bar(r); b.querySelectorAll("i").forEach((i) => (i.textContent = "")); return h("div", { className: "row" }, h("p", {}, title, h("b", {}, `${r.right} of ${total} right`)), b); };
  $("#panel").replaceChildren(h("h2", {}, "How often is it right?"), h("p", { className: "muted" }, "Both use the same small local model on questions kept back for testing."),
    row("CreditLens", own), row("Plain RAG", rag), legend(), h("p", { style: "margin-top:16px" }, h("a", { href: "#results" }, "See the test results")));
}

function drawCompany(c) {
  const none = "Only announcements or quarterly reports are here for this company, so ask about something in them.";
  $("#panel").replaceChildren(logo(c), h("h2", {}, c.name), h("h3", {}, "Filings"),
    h("div", { className: "periods" }, c.filings.map((f) => h("span", {}, `${f.period} ${f.form}`))),
    h("h3", {}, "Try asking"), c.questions.length ? h("ul", {}, c.questions.map((q) => h("li", {}, h("button", { type: "button", onclick: () => ask(q) }, q)))) : h("p", { className: "muted" }, none));
}

function drawGrid() {
  $("#grid").replaceChildren(...start.companies.map((c) => {
    const n = c.filings.length;
    return h("button", { type: "button", className: "tile", "aria-pressed": "false", "data-name": c.name.toLowerCase(), onclick(e) {
      const on = e.currentTarget.getAttribute("aria-pressed") === "true";
      document.querySelectorAll(".tile").forEach((t) => t.setAttribute("aria-pressed", "false"));
      if (on) return drawScore();
      e.currentTarget.setAttribute("aria-pressed", "true");
      drawCompany(c);
      if (innerWidth <= 1180) $("#panel").scrollIntoView({ block: "center" });
    } }, logo(c), c.name, h("small", {}, `${n} filing${n > 1 ? "s" : ""}`));
  }));
}
$("#find").addEventListener("input", (e) => {
  const q = e.target.value.trim().toLowerCase();
  let shown = 0;
  document.querySelectorAll(".tile").forEach((t) => { t.hidden = !t.dataset.name.includes(q); shown += !t.hidden; });
  $("#none").hidden = shown > 0;
});

/* ---------- Composer: show what the question already makes clear ---------- */
let timer, turn = 0;
function readQuestion() {
  clearTimeout(timer);
  timer = setTimeout(async () => {
    const q = $("#q").value.trim(), mine = ++turn;
    if (q.length < 3) return $("#reads").replaceChildren("Name a company and a year.");
    const r = await fetch(`api/reads?q=${encodeURIComponent(q)}`).then((x) => x.json()).catch(() => null);
    if (!r || mine !== turn) return;
    const found = [...r.companies, ...r.periods, r.measure].filter(Boolean);
    $("#reads").replaceChildren(...(found.length ? ["Reads", ...found.map((t) => h("mark", {}, t))] : []),
      ...(r.problem ? [r.problem] : r.companies.length ? [] : ["Which company?"]));
  }, 180);
}
$("#q").addEventListener("input", readQuestion);
$("#q").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#composer").requestSubmit(); } });
$("#composer").addEventListener("submit", (e) => { e.preventDefault(); ask($("#q").value.trim()); });

/* ---------- Asking ---------- */
const stepItem = (s) => h("li", { className: s.ok ? "" : "back" }, h("span", {}, h("b", {}, `${AGENTS[s.agent]}. `), s.text));

async function ask(question) {
  if (busy || question.length < 3) return;
  busy = true;
  location.hash = "ask";
  $("#q").value = question;
  readQuestion();
  remember(question);
  $(".go").disabled = true;
  $("#home").hidden = $("#examples").hidden = true;
  const list = h("ol", { className: "steps" }), now = h("li", { className: "now" }, h("span", {}, "Planner is reading your question"));
  list.style.listStyle = "none";
  list.append(now);
  $("#answer").className = "answer alone";
  $("#answer").hidden = false;
  $("#answer").replaceChildren(h("div", { className: "card", role: "status" }, h("div", { className: "steps" }, h("h2", {}, "Working on it")), list));
  scrollTo({ top: 0 });
  const steps = [];
  try {
    const res = await fetch("api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question, model: $("#model").value || null }) });
    if (!res.ok) throw new Error();
    const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
    let rest = "", done, value, last = false;
    while (({ done, value } = await reader.read()), !done) {
      const lines = (rest + value).split("\n");
      rest = lines.pop();
      for (const m of lines.map((l) => JSON.parse(l))) {
        if (m.step) { steps.push(m.step); now.before(stepItem(m.step)); now.firstChild.textContent = NEXT[m.step.agent] ?? (m.step.ok ? "Finishing" : "Retriever is looking again"); }
        if (m.answer) { last = true; showAnswer(m.answer, steps); }
        if (m.error) { last = true; showNote("No answer", m.error); }
      }
    }
    if (!last) throw new Error();
  } catch {
    showNote("Lost the connection", "The server stopped responding. Check that it is still running, then ask again.");
  } finally {
    busy = false;
    $(".go").disabled = false;
  }
}

const again = () => h("p", { style: "margin-top:20px" }, h("button", { type: "button", className: "fig", onclick: goHome }, "Browse companies"));
const how = (steps, seconds) => h("details", {}, h("summary", {}, `How it got there, ${seconds} seconds`), h("ol", { className: "steps", style: "list-style:none" }, steps.map(stepItem)));
function showNote(title, text, ...more) {
  $("#answer").className = "answer alone";
  $("#answer").replaceChildren(h("div", { className: "card" }, h("p", { className: "headline" }, title), h("p", { className: "prose" }, text), ...more, again()));
}

function showAnswer(a, steps) {
  if (a.declined) return showNote("No answer given", a.declined, h("p", { className: "prose muted" }, "CreditLens declines when it can't find the answer, or can't find its figures on the pages."), how(steps, a.seconds));
  const buttons = a.figures.map((f, i) => h("button", { type: "button", className: "fig", "aria-pressed": "false", onclick: () => pick(i) }, h("small", {}, f.name), h("mark", {}, f.value)));
  const used = new Set(a.formula.filter((p) => "figure" in p).map((p) => p.figure));
  const seen = new Set();
  const sum = a.formula.map((p) => {
    if (!("figure" in p)) return h("span", {}, p.text);
    if (seen.has(p.figure)) return h("span", {}, a.figures[p.figure].value);  // a figure used twice gets one button
    seen.add(p.figure);
    return buttons[p.figure];
  });
  const others = buttons.filter((_, i) => !used.has(i));
  const logos = a.companies.map((k) => start.companies.find((c) => c.key === k)).filter(Boolean).slice(0, 2);
  const card = h("div", { className: "card" }, logos.map(logo), h("p", { className: "headline" }, a.headline ?? "Answer"), a.text && h("p", { className: "prose" }, a.text),
    sum.length ? h("div", { className: "sum" }, h("h2", {}, "The sum"), h("div", { className: "formula" }, sum, a.value && h("span", {}, "= ", h("b", {}, a.value)))) : null,
    others.length ? h("div", { className: "sum" }, h("h2", {}, sum.length ? "Other figures it read" : "Figures it used"), h("div", { className: "formula" }, others)) : null,
    how(steps, a.seconds), again());
  const title = h("p"), number = h("span"), leaf = h("div", { className: "leaf" }), scroll = h("div", { className: "scroll", tabIndex: 0, "aria-label": "Filing page" }, leaf);
  let open = "";
  function pick(i) {
    const f = a.figures[i], key = `${f.doc}/${f.page}`;
    buttons.forEach((b, j) => b.setAttribute("aria-pressed", String(i === j)));
    title.textContent = f.filing;
    number.textContent = `PDF page ${f.page + 1}`;
    const place = () => {
      leaf.querySelectorAll("i").forEach((x) => x.remove());
      f.boxes.forEach(([x, y, w, t]) => { const m = h("i"); Object.assign(m.style, { left: `${x * 100 - .3}%`, top: `${y * 100}%`, width: `${w * 100 + .6}%`, height: `${t * 100}%` }); leaf.append(m); });
      if (f.boxes.length) scroll.scrollTo({ top: f.boxes[0][1] * leaf.clientHeight - scroll.clientHeight / 2 });
    };
    if (open === key) return place();
    open = key;
    const img = h("img", { alt: `${f.filing}, page ${f.page + 1}`, onload: place, onerror: () => leaf.replaceChildren(h("p", { className: "muted", style: "padding:20px" }, "This page can't be shown. Run the setup step to download the filings.")) });
    leaf.replaceChildren(img);
    img.src = `api/page/${encodeURIComponent(f.doc)}/${f.page}.png`;
  }
  $("#answer").className = a.figures.length ? "answer" : "answer alone";
  $("#answer").replaceChildren(card, ...(a.figures.length ? [h("section", { className: "card sheet", "aria-label": "Source page" }, h("header", {}, title, number), scroll)] : []));
  if (a.figures.length) pick(0);
}

function goHome() {
  $("#answer").hidden = true;
  $("#home").hidden = $("#examples").hidden = false;
  $("#q").value = "";
  readQuestion();
  $("#q").focus();
}

/* ---------- Recent questions, kept in this browser only ---------- */
function recent() { try { return JSON.parse(localStorage.getItem("recent")) ?? []; } catch { return []; } }
function remember(q) { localStorage.setItem("recent", JSON.stringify([q, ...recent().filter((x) => x !== q)].slice(0, 6))); drawRecent(); }
function drawRecent() {
  const list = recent();
  $("#recent").hidden = !list.length;
  $("#recent ul").replaceChildren(...list.map((q) => h("li", {}, h("button", { type: "button", onclick: () => ask(q) }, q))));
}

/* ---------- Results ---------- */
function drawResults() {
  const rows = start.results;
  const own = rows.find((r) => r.system === "agent"), rag = rows.find((r) => r.system === "baseline");
  if (!own || !rag) return $("#view-results").replaceChildren(h("h1", {}, "Test results"), h("p", { className: "lead" }, "The held-out test hasn't been run yet. The README shows how."));
  const total = own.right + own.wrong + own.declined;
  $("#view-results").replaceChildren(h("h1", {}, "Test results"),
    h("p", { className: "lead" }, `CreditLens got ${own.right} of ${total} held-out questions right. Plain RAG with the same local model got ${rag.right}. The questions were kept back until the code was finished, then run once.`),
    h("div", { className: "card" }, rows.map((r) => h("div", { className: "row" }, h("p", {}, rows.length > 2 || r.system === "baseline" ? r.title : "CreditLens", h("b", {}, `${Math.round(100 * r.right / total)}% right`)), bar(r))), legend()),
    h("h2", { className: "gap" }, "The cost of answering more"),
    h("p", { className: "lead" }, `CreditLens also gave ${own.wrong} wrong answers, against ${rag.wrong} for plain RAG, which declined ${rag.declined}. Most mistakes are a wrong formula or conclusion built on real figures, so check the sum and the page.`),
    h("h2", { className: "gap" }, "Questions the filings can't answer"),
    h("p", { className: "lead" }, own.refused === rag.refused ? `There were 16 of these. Both systems correctly declined ${own.refused === 16 ? "all of them" : own.refused}.` : `There were 16 of these. CreditLens correctly declined ${own.refused}, and plain RAG ${rag.refused}.`));
}

/* ---------- Views ---------- */
function route() {
  const view = ["ask", "results", "how"].includes(location.hash.slice(1)) ? location.hash.slice(1) : "ask";
  for (const v of ["ask", "results", "how"]) $(`#view-${v}`).hidden = v !== view;
  document.querySelectorAll("nav a").forEach((a) => (a.dataset.view === view ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
}
addEventListener("hashchange", () => { route(); scrollTo({ top: 0 }); });
$(".brand").addEventListener("click", () => { if (!busy) goHome(); });

start = await fetch("api/start").then((r) => r.json());
$("#status").replaceChildren(h("span", {}, `${start.filings} filings from ${start.companies.length} companies`), h("span", {}, start.models[0]));
$("#model").replaceChildren(...start.models.map((m) => h("option", { value: m }, m)));
$("#model").hidden = start.models.length < 2;
$("#examples").replaceChildren(...EXAMPLES.map(([t, q]) => h("button", { type: "button", title: q, onclick: () => ask(q) }, t)));
drawGrid(); drawScore(); drawResults(); drawRecent(); route(); readQuestion();
