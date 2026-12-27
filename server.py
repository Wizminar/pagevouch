"""The demo: a small FastAPI server and a plain HTML page. Run `python server.py`, then open http://localhost:8000."""
import json
import re
import threading
import time
from collections import Counter
from functools import lru_cache
from pathlib import Path

import httpx
import pymupdf
import uvicorn
from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from creditlens import agents, kg, llm, store
from creditlens.catalog import CATALOG, find_companies, find_quarter, find_years, resolve
from creditlens.config import PDFS, RESULTS
from creditlens.ontology import RATIOS

WEB = Path(__file__).with_name("web")
NAMES = {
    "AES": "AES", "AMD": "AMD", "BESTBUY": "Best Buy", "COCACOLA": "Coca-Cola", "CVSHEALTH": "CVS Health", "JPMORGAN": "JPMorgan",
    "MGMRESORTS": "MGM Resorts", "PAYPAL": "PayPal", "PEPSICO": "PepsiCo", "JOHNSON_JOHNSON": "Johnson & Johnson",
}
TERMS = {"cogs": "cost of sales", "capex": "capital expenditure", "ppe net": "property and equipment, net", "sga": "selling and admin costs"}
SUGGEST = [
    ("free_cash_flow", "What was {name}'s free cash flow in FY{year}?"),
    ("current_ratio", "What was {name}'s current ratio in FY{year}?"),
    ("gross_margin", "What was {name}'s gross margin in FY{year}?"),
    ("revenue_growth", "What was {name}'s revenue growth in FY{year}?"),
    ("net_margin", "What was {name}'s net profit margin in FY{year}?"),
]
SYSTEMS = {
    "baseline": "Plain RAG", "right_filing": "Plus right filing and keyword search", "agent_no_graph": "Plus agents and checker",
    "agent": "Plus knowledge graph (CreditLens)", "agent_no_checker": "CreditLens without the checker",
}
app = FastAPI(title="CreditLens")
one_at_a_time = threading.Lock()  # one local model, so questions queue


def name(f):
    return NAMES.get(f["key"], f["company"])


def filing(doc):
    f = CATALOG[doc]
    return f"{name(f)} {f['form']}, {f['period_label']}"


def amount(value, unit):
    """A computed value, written the way a reader would."""
    if unit == "percent":
        return f"{value:.1%}"
    if not unit.startswith("usd"):
        return f"{value:,.2f}"
    sign, v = "-" if value < 0 else "", abs(value)
    return f"{sign}${v / 1e6:,.1f}".removesuffix(".0") + " million" if v >= 1e6 else f"{sign}${v:,.2f}"


def printed(f):
    """A figure in the unit the filing prints it in."""
    unit = f.get("unit", "usd")
    if unit == "percent":
        return f"{f['value']:g}%"
    return amount(f["value"] * agents.UNITS[unit], unit) if unit.startswith("usd") else f"{f['value']:,.10g}"


def label(raw):
    text = re.sub(r"\[(\d{4})\]", r" \1", raw).replace("_", " ").strip()
    for short, full in TERMS.items():
        text = re.sub(rf"\b{short}\b", full, text, flags=re.I)
    return text[:1].upper() + text[1:]


def boxes(f):
    """Where the figure sits on its page, as fractions of the page size."""
    path = PDFS / f"{f['doc']}.pdf"
    if not path.exists():
        return []
    row, number = f.get("row"), f"{abs(f['value']):,.10g}"
    title = ""
    if row:
        cells = [c.strip() for c in row.split("|")]
        title, digits = cells[0], f"{abs(f['value']):.0f}".rstrip("0")
        numbers = [c.strip("()$ ") for c in cells[1:] if re.search(r"\d", c)]
        number = next((n for n in numbers if re.sub(r"\D", "", n).rstrip("0") == digits), "")
    with pymupdf.open(path) as pdf:
        p = pdf[f["page"]]
        hits = p.search_for(number) if number else []
        if title:
            near = lambda a, b: abs((a.y0 + a.y1) - (b.y0 + b.y1)) < 8  # noqa: E731
            titles = p.search_for(title)
            hits = [h for h in hits if any(near(h, t) for t in titles)][:1]
            hits += [t for t in titles if any(near(h, t) for h in hits)]
        w, h = p.rect.width, p.rect.height
        return [[round(r.x0 / w, 4), round(r.y0 / h, 4), round(r.width / w, 4), round(r.height / h, 4)] for r in hits]


def worked(formula, figures):
    """Split a formula into text and figures, so the page can show the sum with real numbers in it."""
    for i in sorted(range(len(figures)), key=lambda i: -len(figures[i]["name"])):
        formula = re.sub(rf"(?<!\w){re.escape(figures[i]['name'])}(?!\w)", f"\0{i}\0", formula)
    parts = []
    for i, piece in enumerate(formula.split("\0")):
        if i % 2:
            parts.append({"figure": int(piece)})
        elif piece.strip():
            parts.append({"text": piece.replace("*", "×").replace("-", "−").replace("/", "÷").strip()})
    return parts


def explain(step):
    who = step["agent"]
    if who == "planner":
        if step.get("decision"):
            return step["decision"]
        plan = " and ".join(label(f["label"]).lower() for f in step["formulas"])
        return f"Chose {'; '.join(filing(d) for d in step['filings'])}. " + (f"Needs {plan}." if plan else "No standard formula fits, so it will read the text.")
    if who == "retriever":
        solved = sum(g["value"] is not None for g in step["graph"])
        return f"Opened {len(step['pages'])} pages" + (" and found the figures in the knowledge graph." if solved else " to read.")
    if who == "analyst":
        return "Used the figures from the knowledge graph." if step["route"] == "graph" else "Read the pages and listed the figures it relied on."
    return "Finished checking the figures against their pages." if step["ok"] else f"Sent it back. {step['problem']}"


def present(state, seconds):
    r = state["result"]
    if r["status"] == "abstained":
        return {"declined": r["text"], "seconds": seconds}
    figures = [
        {"name": label(f["name"]), "value": printed(f), "doc": f["doc"], "page": f["page"], "filing": filing(f["doc"]), "boxes": boxes(f)} for f in r["figures"]
    ]
    value = amount(r["value"], r["unit"]) if r.get("value") is not None else None
    verdict = {"yes": "Yes", "no": "No"}.get(r.get("verdict")) if agents.is_yes_no(state["question"]) else None
    prose = r["text"] if r["route"] == "reading" and len(re.findall(r"[A-Za-z]{2,}", r["text"])) > 4 else ""  # skip replies that are just the number
    return {
        "headline": verdict or value, "value": value, "text": prose, "figures": figures, "seconds": seconds,
        "formula": worked(r["formula"], r["figures"]) if r.get("formula") else [], "companies": sorted({CATALOG[f["doc"]]["key"] for f in r["figures"]}),
    }


class Ask(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    model: str | None = None


def model_problem(error):
    """What to tell the reader when the model fails. The Ollama client raises httpx errors as well as ConnectionError."""
    if isinstance(error, (ConnectionError, httpx.ConnectError)):
        return "Can't reach the model. If you use the local one, start Ollama, then ask again."
    if getattr(error, "status_code", None) == 404:
        return "That model isn't installed. Run: ollama pull qwen3.5:4b"
    return "Something went wrong while answering. The server log has the details."


@app.post("/api/ask")
def ask(body: Ask):
    """Streams one JSON line per agent step, then the answer."""
    options = llm.available()
    if body.model and body.model not in options:
        raise HTTPException(400, "That model is not available.")

    def events():
        with one_at_a_time:
            llm.use(options[body.model] if body.model else next(iter(options.values())))
            try:
                store.ready()
            except Exception as e:  # Milvus Lite raises several types; its files allow one program at a time
                print(f"index unavailable: {e!r}", flush=True)
                yield json.dumps({"error": "Can't open the search index. If an evaluation or another copy of CreditLens is running, close it and ask again. If you haven't built the index yet, run the setup step in the README."}) + "\n"
                return
            start, state = time.time(), {"question": body.question, "use_graph": True, "use_checker": True}
            try:
                for update in agents.build_graph().stream(dict(state), stream_mode="updates"):
                    for change in update.values():
                        state.update(change)
                    step = state["trace"][-1]
                    yield json.dumps({"step": {"agent": step["agent"], "text": explain(step), "ok": step.get("ok", True)}}) + "\n"
                yield json.dumps({"answer": present(state, round(time.time() - start, 1))}) + "\n"
            except Exception as e:  # the stream has started, so the page has to be told here
                print(f"ask failed: {e!r}", flush=True)
                yield json.dumps({"error": model_problem(e)}) + "\n"

    return StreamingResponse(events(), media_type="application/x-ndjson")


@app.get("/api/reads")
def reads(q: str = ""):
    """What the question already makes clear, before the model runs."""
    keys, quarter = find_companies(q), find_quarter(q)
    found = [NAMES.get(k) or next(name(f) for f in CATALOG.filings if f["key"] == k) for k in keys if any(f["key"] == k for f in CATALOG.filings)]
    years = [f"FY{y}" for y in find_years(q)]
    measures = [t for _, _, text in RATIOS.values() for t in text.removeprefix("net ").split(", ")]
    measure = max((m for m in measures if m.lower() in q.lower()), key=len, default=None)
    filings, reason = resolve(q) if keys else ([], "")
    return {"companies": found, "periods": ([f"Q{quarter}"] if quarter else []) + years, "measure": measure, "problem": "" if filings or not keys else reason}


@lru_cache(maxsize=1)
def company_list():
    out = {}
    for f in CATALOG.filings:
        c = out.setdefault(f["key"], {"key": f["key"], "name": name(f), "logo": (WEB / "logos" / f"{f['key']}.svg").exists(), "filings": [], "questions": []})
        c["filings"].append({"form": f["form"], "period": f["period_label"]})
    for c in out.values():
        years = [f["year"] for f in CATALOG.filings if f["key"] == c["key"] and f["form"] == "10-K"]
        for i, (ratio, text) in enumerate(SUGGEST):
            for year in sorted(years, reverse=True)[i % max(len(years), 1):]:
                question = text.format(name=c["name"], year=year).replace("s's ", "s' ")
                formula = RATIOS[ratio][0].replace("[Y]", f"[{year}]").replace("[P]", f"[{year - 1}]")
                if kg.solve(formula, [f["doc"] for f in resolve(question)[0]])[0] is not None:
                    c["questions"].append(question)
                    break
        c["questions"] = c["questions"][:3]
    return sorted(out.values(), key=lambda c: c["name"].lower())


@app.get("/api/start")
def start():
    return {"companies": company_list(), "models": list(llm.available()), "filings": len(CATALOG.filings), "results": results()}


def results():
    """Counts from the saved answers, so the page can never disagree with the files."""
    out = []
    for system, title in SYSTEMS.items():
        path = RESULTS / f"answers_{system}_test.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        if len(rows) < 87:  # not finished
            continue
        n = Counter(r["grade"] for r in rows if r["group"] != "unanswerable")
        refused = sum(r["grade"] == "correct" for r in rows if r["group"] == "unanswerable")
        out.append({"system": system, "title": title, "right": n["correct"], "wrong": n["wrong"] + n["wrong_scale"], "declined": n["abstained"], "refused": refused})
    return out


@lru_cache(maxsize=64)
def render(doc, page):
    with pymupdf.open(PDFS / f"{doc}.pdf") as pdf:
        return pdf[page].get_pixmap(dpi=140).tobytes("png")


@app.get("/api/page/{doc}/{page}.png")
def page_image(doc: str, page: int):
    if doc not in {f["doc"] for f in CATALOG.filings}:  # also keeps odd paths out
        raise HTTPException(404)
    try:
        return Response(render(doc, page), media_type="image/png", headers={"Cache-Control": "max-age=86400"})
    except (IndexError, ValueError):
        raise HTTPException(404) from None


@app.get("/")
def home():
    return FileResponse(WEB / "index.html")


app.mount("/", StaticFiles(directory=WEB), name="web")

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
