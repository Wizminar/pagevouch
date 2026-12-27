"""The demo: a small FastAPI server and a plain HTML page. Run `python server.py`, then open http://localhost:8000."""
import json
import queue
import re
import threading
import time
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx
import pymupdf
import uvicorn
from fastapi import FastAPI, HTTPException, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, SecretStr
from starlette.middleware.trustedhost import TrustedHostMiddleware

from pagevouch import agents, kg, llm, store
from pagevouch.catalog import CATALOG, find_companies, find_quarter, find_years, resolve
from pagevouch.config import PAGES, PDFS, RESULTS
from pagevouch.corpus import load_jsonl
from pagevouch.ontology import RATIOS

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
STATEMENTS = [
    ("Income statement", [("revenue", "Revenue or net sales"), ("gross_profit", "Gross profit"), ("operating_income", "Operating income"), ("net_income", "Net income")]),
    ("Cash flow", [("operating_cash_flow", "Operating cash flow"), ("capex", "Capital expenditure"), ("dividends_paid", "Dividends paid")]),
    ("Balance sheet", [("cash", "Cash and equivalents"), ("total_assets", "Total assets"), ("long_term_debt", "Long-term debt"), ("equity", "Shareholders' equity")]),
]
SYSTEMS = {
    "baseline": "Plain RAG", "right_filing": "Plus right filing and keyword search", "agent_no_graph": "Plus agents and checker",
    "agent": "Plus knowledge graph (PageVouch)", "agent_no_checker": "PageVouch without the checker",
}
app = FastAPI(title="PageVouch")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])  # other websites can't reach in and read or change settings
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


def printed_area(page):
    """The part of the page that has text, plus a margin. Some filings put a small page on a large sheet."""
    area = pymupdf.Rect()
    for b in page.get_text("blocks"):
        area |= pymupdf.Rect(b[:4])
    return (area + (-24, -24, 24, 24)) & page.rect if not area.is_empty else page.rect


def boxes(f):
    """Where the figure sits in the page picture, as fractions of its size."""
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
        area = printed_area(p)
        w, h = area.width, area.height
        return [[round((r.x0 - area.x0) / w, 4), round((r.y0 - area.y0) / h, 4), round(r.width / w, 4), round(r.height / h, 4)] for r in hits]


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


class Choice(BaseModel):
    source: Literal["local", "remote", "key"]
    provider: Literal["", "anthropic", "openai", "gemini", "groq", "other"] = ""
    url: str = Field("", max_length=500)
    key: SecretStr = SecretStr("")
    model: str = Field("", max_length=200)


def model_problem(error):
    """What to tell the reader when the model fails. The Ollama client raises httpx errors as well as ConnectionError."""
    m, status = llm.current(), getattr(error, "status_code", None)
    if isinstance(error, (ConnectionError, httpx.ConnectError)) or "Connection" in type(error).__name__:
        return "Can't reach the model. Start Ollama, then ask again." if m.source == "local" else "Can't reach the model. Check the address in Settings."
    if status in (401, 403):
        return "The provider rejected the API key. Check it in Settings."
    if status == 404:
        return f"That model isn't installed. Run: ollama pull {m.name}" if m.api == "ollama" else "The provider no longer has that model. Pick another in Settings."
    if status == 429:
        return "The provider says you've hit a limit or run out of credit. Wait, or pick another model in Settings."
    if status == 400:
        return "This model can't reply in the format PageVouch needs. Pick another in Settings."
    return "Something went wrong while answering. The server log has the details."


def answer(question, left):
    """The agents' steps, then the answer. Stops after the current step once the reader has left."""
    if left.is_set():
        return
    try:
        store.ready()
    except Exception as e:  # Milvus Lite raises several types; its files allow one program at a time
        print(f"index unavailable: {e!r}", flush=True)
        yield {"error": "Can't open the search index. If an evaluation or another copy of PageVouch is running, close it and ask again. If you haven't built the index yet, run the setup step in the README."}
        return
    start, state = time.time(), {"question": question, "use_graph": True, "use_checker": True}
    try:
        for update in agents.build_graph().stream(dict(state), stream_mode="updates"):
            for change in update.values():
                state.update(change)
            step = state["trace"][-1]
            yield {"step": {"agent": step["agent"], "text": explain(step), "ok": step.get("ok", True)}}
            if left.is_set():
                return
        yield {"answer": present(state, round(time.time() - start, 1))}
    except Exception as e:  # the stream has started, so the page has to be told here
        print(llm.redact(f"ask failed: {e!r}"), flush=True)
        yield {"error": model_problem(e)}


@app.post("/api/ask")
def ask(body: Ask):
    """Streams one JSON line per agent step, then the answer."""
    lines, left = queue.Queue(), threading.Event()

    def work():  # in its own thread, so the lock is always released, even when the reader closes the page
        with one_at_a_time:
            try:
                for line in answer(body.question, left):
                    lines.put(line)
            finally:
                lines.put(None)

    async def events():
        threading.Thread(target=work, daemon=True).start()
        try:
            while (line := await run_in_threadpool(lines.get)) is not None:
                yield json.dumps(line) + "\n"
        finally:
            left.set()

    return StreamingResponse(events(), media_type="application/x-ndjson")


def settings():
    """What Settings shows. Says whether a key is held, never the key."""
    m = llm.current()
    place = {"local": "this computer", "remote": urlsplit(m.url).netloc}.get(m.source) or llm.PROVIDERS.get(m.provider, (urlsplit(m.url).netloc or m.provider,))[0]
    return {"source": m.source, "provider": m.provider, "url": m.url, "model": m.name, "place": place, "keys": llm.has_keys(), "tested": m == llm.from_text("ollama:qwen3.5:4b"),
            "providers": [{"id": k, "name": n, "saved": llm.has_key(u)} for k, (n, u) in llm.PROVIDERS.items()]}


def fixable(work):
    try:
        return work()
    except llm.ModelError as e:
        raise HTTPException(400, str(e)) from None


@app.post("/api/models")
def models(c: Choice):
    return {"models": fixable(lambda: llm.find_models(c.source, c.provider, c.url, c.key.get_secret_value().strip()))[2]}


@app.post("/api/settings")
def save(c: Choice):
    if not one_at_a_time.acquire(blocking=False):
        raise HTTPException(409, "A question is still being answered. Save again when it finishes.")
    try:
        fixable(lambda: llm.choose(c.source, c.model, c.provider, c.url, c.key.get_secret_value().strip()))
    finally:
        one_at_a_time.release()
    return settings()


@app.post("/api/forget-keys")
def forget():
    llm.forget_keys()
    return settings()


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
                value, used, _ = kg.solve(formula, [f["doc"] for f in resolve(question)[0]])
                if value is not None and all(shown(f) for f in used):
                    c["questions"].append(question)
                    break
        c["questions"] = c["questions"][:3]
        facts = annual(c["key"])
        latest = max((y for y in facts if "revenue" in facts[y] or "net_income" in facts[y]), default=None)
        c["latest"] = latest and {"year": latest, **{m: millions(facts[latest][m]["value"]) if m in facts[latest] else None for m in ("revenue", "net_income")}}
    return sorted(out.values(), key=lambda c: c["name"].lower())


PARTIAL_PAGE = re.compile(r"parent company|guarantee|quarterly results", re.I)
WRONG_ROW = re.compile(r"attributable to (redeemable |the )?non-?controlling|due within one year", re.I)


@lru_cache(maxsize=1)
def page_tops():
    return {(p["doc"], p["page"]): p["text"][:400] for p in load_jsonl(PAGES)}


def shown(f):
    """Whether a graph figure is safe to list as the company's own. Some pages cover only the parent, one group or one quarter."""
    return not PARTIAL_PAGE.search(page_tops().get((f["doc"], f["page"]), "")) and not WRONG_ROW.search(f["row"].split("|")[0])


def annual(key):
    """{year: {line item: fact}} from a company's 10-Ks. Each year comes from the earliest filing that covers it, as first printed."""
    filings = sorted((f for f in CATALOG.filings if f["key"] == key and f["form"] == "10-K"), key=lambda f: f["year"])
    out = {}
    for f in filings:
        for year in range(f["year"] - 2, f["year"] + 1):
            for metric, _ in (row for _, rows in STATEMENTS for row in rows):
                if (fact := kg.fact(f["doc"], metric, year)) and shown(fact):
                    out.setdefault(year, {}).setdefault(metric, fact)
    return out


def millions(value, places=0):
    text = f"{abs(value) / 1e6:,.{places}f}"
    return f"({text})" if value < 0 else text


@app.get("/api/company/{key}")
def company(key: str):
    if key not in {f["key"] for f in CATALOG.filings}:
        raise HTTPException(404)
    facts = annual(key)
    years = sorted(facts, reverse=True)[:5]
    places = int(any(f["value"] % 1e6 for y in years for f in facts[y].values()))  # one table, one number of decimals
    cell = lambda f: f and {"text": millions(f["value"], places), "doc": f["doc"], "metric": f["metric"], "year": f["year"]}  # noqa: E731
    sections = [{"title": title, "rows": [{"name": text, "cells": [cell(facts[y].get(m)) for y in years]} for m, text in rows if any(m in facts[y] for y in years)]}
                for title, rows in STATEMENTS]
    return {"years": years, "sections": [s for s in sections if s["rows"]]}


@app.get("/api/figure/{doc}/{metric}/{year}")
def figure(doc: str, metric: str, year: int):
    f = kg.fact(doc, metric, year)
    if not f:
        raise HTTPException(404)
    return {"doc": doc, "page": f["page"], "filing": filing(doc), "boxes": boxes(f)}


@app.get("/api/start")
def start():
    return {"companies": company_list(), "model": settings(), "filings": len(CATALOG.filings), "results": results()}


def results():
    """Counts from the saved answers, so the page can never disagree with the files."""
    out = []
    for system, title in SYSTEMS.items():
        path = RESULTS / f"answers_{system}_test.jsonl"
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []
        if len(rows) < 87:  # not finished
            continue
        n = Counter(r["grade"] for r in rows if r["group"] != "unanswerable")
        refused = sum(r["grade"] == "correct" for r in rows if r["group"] == "unanswerable")
        out.append({"system": system, "title": title, "right": n["correct"], "wrong": n["wrong"] + n["wrong_scale"], "declined": n["abstained"], "refused": refused})
    return out


@lru_cache(maxsize=64)
def render(doc, page):
    with pymupdf.open(PDFS / f"{doc}.pdf") as pdf:
        return pdf[page].get_pixmap(dpi=150, clip=printed_area(pdf[page])).tobytes("png")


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
