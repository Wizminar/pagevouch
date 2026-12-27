"""Four agents on a LangGraph state machine: plan -> retrieve -> answer -> check (-> retrieve once more, or abstain).

The model decides what to look for and reads prose. Code does everything that must be exact: looking up printed figures
in the graph, arithmetic, units, and checking that every figure the model quotes is really on the page it cites.
"""
import re
import time
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from . import kg
from .calc import FormulaError, evaluate, references
from .catalog import find_years, resolve
from .corpus import page_scale
from .llm import ask
from .ontology import LINE_ITEMS, RATIOS
from .retrieve import find_pages, pages

PAGES_READ = 4
PAGE_CHARS = 3600
UNITS = {"usd": 1, "usd_thousands": 1e3, "usd_millions": 1e6, "usd_billions": 1e9, "percent": 0.01, "number": 1}
Unit = Literal["usd", "usd_thousands", "usd_millions", "usd_billions", "percent", "number"]


class Formula(BaseModel):
    label: str = Field(description="what this computes, with its fiscal year")
    formula: str = Field(description="formula over item[year] references")
    unit: Literal["usd", "percent", "number"]


class Plan(BaseModel):
    formulas: list[Formula] = Field(description="empty when no listed line item answers the question")
    search_queries: list[str] = Field(description="1 or 2 short searches using words a filing would print")


class Figure(BaseModel):
    name: str = Field(description="short snake_case name")
    value: float = Field(description="the number exactly as printed, without scaling")
    unit: Unit
    source: int = Field(description="number of the page block it is printed on")


class Reading(BaseModel):
    figures: list[Figure] = Field(description="every printed number the answer relies on")
    formula: str = Field(description="how to get the numeric answer from figure names, or empty")
    answer_unit: Unit
    verdict: Literal["yes", "no", "none"] = Field(description="yes or no for a yes/no question, otherwise none")
    answer: str = Field(description="one or two sentences")
    sources: list[int] = Field(description="page block numbers used")
    found: bool = Field(description="true if the answer is stated on the pages or can be worked out from them")


class State(TypedDict, total=False):
    question: str
    filings: list
    plan: dict
    evidence: list
    result: dict
    problem: str
    tries: int
    trace: list
    use_graph: bool  # these two are switched off only to measure what each part adds
    use_checker: bool


ITEMS = ", ".join(LINE_ITEMS)
RATIO_LINES = "\n".join(f"- {text}: {formula}  ({unit})" for formula, unit, text in RATIOS.values())
PLAN_PROMPT = f"""You plan how to answer a question about a company's financial filing.

If the answer is a figure or ratio from the main financial statements, write it as a formula.
Line items you may use, each with a year in brackets: {ITEMS}
Functions: avg(a, b), abs(a), max, min.
Standard ratios, where Y is the asked fiscal year and P the year before:
{RATIO_LINES}

Rules:
- Replace Y and P with real years, for example current_assets[2021] / current_liabilities[2021].
- If the question defines the metric itself, follow that definition exactly.
- A single line item is a formula too: total_assets[2021].
- A 3 year average of a ratio is avg(ratio of year 1, ratio of year 2, ratio of year 3).
- For a question about change or improvement, give one formula per year so they can be compared.
- If the question names one of the standard ratios, always give its formula, even when it also asks for an opinion on it.
- If the question is about anything these line items do not measure (segments, products, legal matters, people, guidance),
  return an empty formulas list. Never use a line item as a stand-in for something else."""

READ_PROMPT = """You are a careful financial analyst. Answer only from the numbered page blocks.

Rules:
- Copy each number exactly as printed and give its unit. A page headed "in millions" prints usd_millions.
- Never do arithmetic yourself. List the printed figures and write a formula over their names, for example
  revolver_2023 - revolver_2022 for "by how much did it increase", fee_a + fee_b for a total, or one name alone for a single figure.
  Divide only when a ratio or a percentage change is asked. Use exactly the names you listed, not a or b.
- For a percentage answer the formula gives a fraction and answer_unit is percent.
- Table columns are labelled with years. Check which column is which year.
- Work first, then decide: set found to false only if the pages neither state the answer nor let you work it out.
  Do not substitute a similar item."""


def step(state, agent, **info):
    return [*state.get("trace", []), {"agent": agent, **info}]


def plan(state):
    filings, reason = resolve(state["question"])
    if not filings:
        return {"filings": [], "result": abstain(reason), "trace": step(state, "planner", decision=reason)}
    docs = [f["doc"] for f in filings]
    years = find_years(state["question"]) or [max(f["year"] for f in filings)]
    p = ask(Plan, PLAN_PROMPT, f"Fiscal years in question: {years}\nQuestion: {state['question']}")
    formulas = []
    for f in p.formulas[:4] if p else []:
        try:
            if refs := references(f.formula):
                formulas += [f.model_dump()] if all(m in LINE_ITEMS for m, _ in refs) else []
        except (FormulaError, ValueError):
            continue
    out = {"formulas": formulas, "queries": (p.search_queries[:2] if p else [])}
    return {"filings": docs, "plan": out, "tries": 0, "trace": step(state, "planner", filings=docs, **out)}


def retrieve(state):
    formulas = state["plan"]["formulas"] if state["use_graph"] else []
    items = sorted({m for f in formulas for m, _ in references(f["formula"])})
    queries = [state["question"], *state["plan"]["queries"]]
    found = find_pages(queries, state["filings"], k=PAGES_READ * (1 + state["tries"]), graph_items=items)
    if state["tries"] and state["result"]["status"] == "abstained":
        found = found[PAGES_READ:] or found  # nothing in the first pages, so read the next ones
    else:
        found = found[:PAGES_READ]
    solved = []
    for f in formulas:
        try:
            value, facts, missing = kg.solve(f["formula"], state["filings"])
        except FormulaError as e:
            value, facts, missing = None, [], [str(e)]
        if value is not None and f["unit"] != "usd" and abs(value) > 1e5:
            value, missing = None, ["not a possible ratio, so the formula mixes units"]
        solved.append({**f, "value": value, "facts": facts, "missing": missing})
    trace = step(state, "retriever", queries=queries, pages=[list(p) for p in found], graph=[{k: s[k] for k in ("label", "formula", "value", "missing")} for s in solved])
    return {"evidence": found, "plan": {**state["plan"], "solved": solved}, "trace": trace}


def show(value, unit):
    if unit == "percent":
        return f"{value:.1%}"
    if unit.startswith("usd"):
        return f"${value / 1e6:,.1f} million" if abs(value) >= 1e6 else f"${value:,.2f}"
    return f"{value:,.2f}"


def is_yes_no(question):
    return bool(re.match(r"^\s*(is|are|was|were|does|do|did|has|have|can|could|will)\b", question.strip(), re.I))


def answer(state):
    solved = [s for s in state["plan"]["solved"] if s["value"] is not None]
    wants_number = len(state["plan"]["formulas"]) == 1 and not is_yes_no(state["question"])
    if wants_number and solved and state["tries"] == 0:
        s = solved[0]
        result = {
            "status": "answered", "route": "graph", "value": s["value"], "unit": s["unit"], "verdict": None,
            "text": f"{s['label']}: {show(s['value'], s['unit'])}, computed as {s['formula']}.",
            "figures": [{"name": f"{f['metric']}[{f['year']}]", "value": f["value"], "doc": f["doc"], "page": f["page"], "row": f["row"]} for f in s["facts"]],
            "formula": s["formula"],
        }
        return {"result": result, "trace": step(state, "analyst", route="graph", answer=result["text"])}

    blocks = "\n\n".join(f"[{i}] {d} page {p + 1}\n{pages()[d, p][:PAGE_CHARS]}" for i, (d, p) in enumerate(state["evidence"], 1))
    computed = "".join(f"\n- {s['label']} = {show(s['value'], s['unit'])} ({s['formula']})" for s in solved)
    note = f"\n\nAlready computed from the statements:{computed}" if computed else ""
    retry = f"\n\nYour last answer was rejected: {state['problem']}" if state.get("problem") else ""
    r = ask(Reading, READ_PROMPT, f"{blocks}{note}{retry}\n\nQuestion: {state['question']}")
    if r is None or not r.found:
        result = abstain("The filing pages found do not state this.")
    else:
        result = {"status": "answered", "route": "reading", "verdict": None if r.verdict == "none" else r.verdict, "text": r.answer, "raw": r.model_dump(), "graph_support": bool(solved)}
    return {"result": result, "trace": step(state, "analyst", route="reading", answer=result["text"], reading=r.model_dump() if r else None)}


def numbers_on(text):
    return {abs(float(n.replace(",", ""))) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text) if n.replace(",", "").replace(".", "").isdigit()}


def slug(name):
    return re.sub(r"\W+", "_", name.lower()).strip("_") or "x"


def named_formula(formula, names):
    """Small models list "Net sales (2022)" and then use it in a formula. Turn both into the same plain identifier."""
    for name in sorted(names, key=len, reverse=True):
        formula = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", f"v_{slug(name)}", formula)
    return re.sub(r"\b([A-Za-z_]\w*)\b(?!\s*[\[(])", r"\1[0]", formula)


def verify_reading(result, evidence, strict=True):
    """Return (updated result, problem). `strict=False` only does the arithmetic, to measure what verification adds."""
    raw, values, figures = result["raw"], {}, []
    for f in raw["figures"]:
        if not strict:
            values[f"v_{slug(f['name'])}"] = f["value"] * UNITS[f["unit"]]
            continue
        if not 1 <= f["source"] <= len(evidence):
            return result, f"{f['name']} cites a page that was not provided"
        cited = evidence[f["source"] - 1]
        # The model often copies the right figure and miscounts the page, so correct the citation if another page it read has it.
        printed = [p for p in (cited, *evidence) if abs(f["value"]) in numbers_on(pages()[p][:PAGE_CHARS])]
        if not printed:
            return result, f"{f['name']} = {f['value']:g} is not printed on {cited[0]} page {cited[1] + 1}"
        doc, page = printed[0]
        text = pages()[doc, page]
        unit = f["unit"]
        scale = page_scale(text)
        if unit.startswith("usd_") and scale:
            unit = f"usd_{scale}"  # the page header, not the model, decides thousands or millions
        if unit in ("usd_millions", "usd_billions") and abs(f["value"]) >= 1e7:
            unit = "usd"  # printed in full, such as $4,200,000,000; no company reports ten million millions
        values[f"v_{slug(f['name'])}"] = f["value"] * UNITS[unit]
        figures.append({**f, "unit": unit, "doc": doc, "page": page})
    out = {**result, "figures": figures, "value": None, "unit": raw["answer_unit"], "formula": raw["formula"]}
    if raw["formula"].strip():
        expr = named_formula(raw["formula"], [f["name"] for f in raw["figures"]])
        try:
            out["value"] = evaluate(expr, {(k, 0): v for k, v in values.items()})
        except (FormulaError, ValueError) as e:
            if len(values) == 1:
                return {**out, "formula": "", "value": next(iter(values.values()))}, ""
            if raw["verdict"] != "none":
                return {**out, "formula": ""}, ""  # a yes or no rests on the verified figures, not on this formula
            return result, f"the formula could not be computed: {e}"
    elif len(values) == 1:
        out["value"] = next(iter(values.values()))
    return out, ""


def check(state):
    result = state["result"]
    if not state["use_checker"]:
        if result["route"] == "reading":
            result = verify_reading(result, state["evidence"], strict=False)[0]
        return {"result": result, "problem": "", "trace": step(state, "checker", ok=None, problem="switched off")}
    if result["status"] == "abstained":
        problem = "" if state["tries"] else result["text"]
        return {"problem": problem, "tries": state["tries"] + 1, "trace": step(state, "checker", ok=not problem, problem=problem)}
    problem = ""
    if result["route"] == "graph":
        for f in result["figures"]:
            if f["row"] not in pages()[f["doc"], f["page"]]:
                problem = f"{f['name']} is not on its cited page"
    else:
        result, problem = verify_reading(result, state["evidence"])
        if problem and state["tries"]:
            result = abstain(f"Could not verify the answer: {problem}.")
            problem = ""
    return {"result": result, "problem": problem, "tries": state["tries"] + 1, "trace": step(state, "checker", ok=not problem, problem=problem)}


def abstain(reason):
    return {"status": "abstained", "route": "none", "value": None, "unit": None, "verdict": None, "text": reason, "figures": []}


def build_graph():
    g = StateGraph(State)
    for name, fn in (("plan", plan), ("retrieve", retrieve), ("answer", answer), ("check", check)):
        g.add_node(name, fn)
    g.add_edge(START, "plan")
    g.add_conditional_edges("plan", lambda s: "retrieve" if s["filings"] else END, ["retrieve", END])
    g.add_edge("retrieve", "answer")
    g.add_edge("answer", "check")
    g.add_conditional_edges("check", lambda s: "retrieve" if s["problem"] else END, ["retrieve", END])
    return g.compile()


def run(question, use_graph=True, use_checker=True):
    start = time.time()
    s = build_graph().invoke({"question": question, "use_graph": use_graph, "use_checker": use_checker})
    return {**s["result"], "pages": [list(p) for p in s.get("evidence", [])], "trace": s["trace"], "seconds": round(time.time() - start, 1)}
