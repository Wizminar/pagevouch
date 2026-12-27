"""Knowledge graph of filings: Company -FILED-> Filing -REPORTS-> Fact -OF-> LineItem <-USES- Ratio, and Fact -ON-> Page.

Facts come from the printed statements by rule, never from a model: every value keeps its year, unit, page and source row.
"""
import json
import re
from collections import defaultdict
from functools import lru_cache

import networkx as nx

from .calc import evaluate, references
from .catalog import CATALOG
from .config import GRAPH, PAGES
from .corpus import load_jsonl, page_scale
from .ontology import LINE_ITEMS, POSITIVE, RATIOS

SCALES = {"thousands": 1e3, "millions": 1e6, "billions": 1e9}
TITLES = {
    "balance": re.compile(r"balance shee ?t|statements? of (consolidated )?financial (position|condition)", re.I),
    "cash": re.compile(r"statements? of (consolidated )?cash ?flow|cash flow statements?", re.I),
    "income": re.compile(r"statements? of (consolidated )?(net )?(income|operations|earnings)|(income|earnings|operations) statements?|results of operations", re.I),
}
NUM = re.compile(r"^\(?-?\$?\s?\(?(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\)?%?$")
YEAR = re.compile(r"(?<!\d)(20[0-3]\d)(?!\d)")
PATTERNS = {m: (stmt, [re.compile(p + r"$", re.I) for p in pats]) for m, (stmt, pats) in LINE_ITEMS.items()}


def parse_number(cell):
    cell = cell.strip()
    if cell in {"—", "–", "-", "— ", "$ —"}:
        return 0.0
    if not NUM.match(cell) or cell.endswith("%"):
        return None
    v = float(re.sub(r"[^\d.]", "", cell))
    return -v if "(" in cell or cell.startswith("-") else v


def header_years(lines):
    """Years of the value columns, in printed order. Filers disagree on the order, so it is read, never assumed."""
    best = []
    for line in lines[:18]:
        cells = line.split(" | ")
        if len(cells) >= 3 and sum(parse_number(c) is not None and not YEAR.fullmatch(c.strip()) for c in cells) >= 2:
            break  # first data row reached
        years = [int(y) for c in cells for y in YEAR.findall(c)]
        if len(years) >= 2:
            best = years
    return best


def match_metric(label, statement):
    label = re.sub(r"\s*\(?(see )?notes?\s*[\d, and]+\)?.*$|\s*\(\d\)$", "", label.strip(" :."), flags=re.I).strip(" ,:")
    hits = [(i, m) for m, (stmt, pats) in PATTERNS.items() if stmt == statement for i, p in enumerate(pats) if p.match(label)]
    return min(hits) if hits else None


def statement_kind(lines):
    head = " ".join(lines[:7])
    kinds = [k for k in ("cash", "balance", "income") if TITLES[k].search(head)]
    return kinds[0] if kinds else None


def page_facts(page, default_scale):
    lines = page["text"].splitlines()
    kind, years = statement_kind(lines), header_years(lines)
    if not kind or not years:
        return []
    scale = SCALES[page_scale(page["text"]) or default_scale]
    facts = []
    for line in lines:
        label, *cells = line.split(" | ")
        values = [v for v in map(parse_number, cells) if v is not None]
        if len(values) == len(years) + 1 and 0 < abs(values[0]) < 40:
            values = values[1:]  # a note reference printed in its own column
        if len(values) != len(years) or not (hit := match_metric(label, kind)):
            continue
        seen = set()
        for year, v in zip(years, values, strict=True):
            if year in seen:
                continue  # 10-Q pages print quarter then year-to-date; the quarter comes first
            seen.add(year)
            value = abs(v) if hit[1] in POSITIVE else v
            facts.append({"metric": hit[1], "year": year, "value": value * scale, "priority": hit[0], "page": page["page"], "row": line, "scale": scale, "statement": kind})
    return facts


def extract_filing(pages):
    """Pick one fact per (metric, year): the statement page that carries the most line items, then the best label."""
    declared = [s for p in pages if (s := page_scale(p["text"]))]
    default = max(set(declared), key=declared.count) if declared else "millions"
    per_page = [f for p in pages if (f := page_facts(p, default))]
    richness = {f[0]["page"]: len({x["metric"] for x in f}) for f in per_page}
    best = {}
    for f in (x for fs in per_page for x in fs):
        if richness[f["page"]] < 4:
            continue
        key, rank = (f["metric"], f["year"]), (-richness[f["page"]], f["priority"], f["page"])
        if key not in best or rank < best[key][0]:
            best[key] = (rank, f)
    return drop_unbalanced([f for _, f in best.values()])


def drop_unbalanced(facts):
    """Assets must equal liabilities plus equity. Where they do not, the wrong page was read, so drop that page's facts."""
    at = {(f["metric"], f["year"]): f for f in facts}
    bad = set()
    for (metric, year), f in at.items():
        other = at.get(("liabilities_and_equity", year))
        if metric == "total_assets" and other and abs(f["value"] - other["value"]) > 1e-6 * abs(f["value"]):
            bad |= {f["page"], other["page"]}
    return [f for f in facts if f["page"] not in bad]


def build():
    by_doc = defaultdict(list)
    for p in load_jsonl(PAGES):
        by_doc[p["doc"]].append(p)
    g = nx.MultiDiGraph()
    for ratio, (formula, unit, text) in RATIOS.items():
        g.add_node(f"ratio:{ratio}", kind="Ratio", formula=formula, unit=unit, text=text)
        for metric, _ in references(formula.replace("[Y]", "[1]").replace("[P]", "[0]")):
            g.add_edge(f"ratio:{ratio}", f"item:{metric}", key="USES")
    for metric, (stmt, _) in LINE_ITEMS.items():
        g.add_node(f"item:{metric}", kind="LineItem", statement=stmt)
    for doc, pages in by_doc.items():
        f = CATALOG[doc]
        g.add_node(f"company:{f['key']}", kind="Company", name=f["company"])
        g.add_node(f"filing:{doc}", kind="Filing", form=f["form"], year=f["year"], quarter=f["quarter"])
        g.add_edge(f"company:{f['key']}", f"filing:{doc}", key="FILED")
        for fact in extract_filing(pages):
            node, page = f"fact:{doc}:{fact['metric']}:{fact['year']}", f"page:{doc}:{fact['page']}"
            g.add_node(node, kind="Fact", **{k: fact[k] for k in ("metric", "year", "value", "row", "scale")}, doc=doc, page=fact["page"])
            g.add_node(page, kind="Page", doc=doc, page=fact["page"], statement=fact["statement"])
            g.add_edge(f"filing:{doc}", node, key="REPORTS")
            g.add_edge(node, f"item:{fact['metric']}", key="OF")
            g.add_edge(node, page, key="ON")
    GRAPH.write_text(json.dumps(nx.node_link_data(g, edges="edges")), encoding="utf-8")
    load.cache_clear()
    return g


@lru_cache(maxsize=1)
def load():
    return nx.node_link_graph(json.loads(GRAPH.read_text(encoding="utf-8")), edges="edges")


def fact(doc, metric, year):
    g, node = load(), f"fact:{doc}:{metric}:{year}"
    return dict(g.nodes[node]) if node in g else None


def line_items(name):
    """Line items behind a ratio (one USES hop), or the item itself."""
    g = load()
    if f"ratio:{name}" in g:
        return [v.removeprefix("item:") for _, v, k in g.out_edges(f"ratio:{name}", keys=True) if k == "USES"]
    return [name] if f"item:{name}" in g else []


def pages_for(doc, metrics):
    """Pages of a filing that print any of these line items: the graph's contribution to retrieval."""
    g, wanted, pages = load(), set(metrics), defaultdict(set)
    for _, node, k in g.out_edges(f"filing:{doc}", keys=True):
        if k == "REPORTS" and g.nodes[node]["metric"] in wanted:
            pages[g.nodes[node]["page"]].add(g.nodes[node]["metric"])
    return sorted(pages, key=lambda p: (-len(pages[p]), p))


def solve(formula, docs):
    """Evaluate a formula from graph facts. Returns (value, facts used, references that no filing in `docs` reports)."""
    used, missing = {}, []
    for metric, year in references(formula):
        found = next((f for d in docs if (f := fact(d, metric, year))), None)
        if found:
            used[(metric, year)] = found
        else:
            missing.append((metric, year))
    if missing:
        return None, list(used.values()), missing
    return evaluate(formula, {k: f["value"] for k, f in used.items()}), list(used.values()), []


def balance_check():
    """Self-test on the accounting identity: total assets must equal liabilities plus equity in every filing-year."""
    g, ok, bad = load(), 0, []
    for _, d in g.nodes(data=True):
        if d.get("kind") == "Fact" and d["metric"] == "total_assets":
            other = fact(d["doc"], "liabilities_and_equity", d["year"])
            if other:
                if abs(d["value"] - other["value"]) <= 1e-6 * abs(d["value"]):
                    ok += 1
                else:
                    bad.append((d["doc"], d["year"], d["value"], other["value"]))
    return ok, bad
