"""Does search find the page that holds the evidence? No model calls, so this runs in about a minute.

usage: python -m evals.retrieval [dev|test|all]
"""
import json
import sys
from pathlib import Path

from pagevouch.catalog import resolve
from pagevouch.config import RESULTS
from pagevouch.retrieve import find_pages

from .scoring import bootstrap

GOLD = json.loads(Path(__file__).with_name("gold").joinpath("financebench.json").read_text(encoding="utf-8"))
K = 5
SETUPS = {
    "dense": {"mode": "dense"},
    "bm25": {"mode": "bm25"},
    "hybrid": {},
    "dense + filing filter": {"mode": "dense", "filter": True},
    "hybrid + filing filter": {"filter": True},
}


def evaluate(setup, rows):
    opts = dict(setup)
    use_filter = opts.pop("filter", False)
    out = []
    for r in rows:
        docs = [f["doc"] for f in resolve(r["question"])[0]] or None if use_filter else None
        found = find_pages([r["question"]], docs, K, **opts)
        gold = {(r["doc"], p) for p in r["pages"]}
        out.append({"id": r["id"], "doc": any(d == r["doc"] for d, _ in found), "page": any(f in gold for f in found), "all": gold <= set(found), "found": found})
    return out


def main():
    split = sys.argv[1] if len(sys.argv) > 1 else "test"
    rows = [r for r in GOLD if split in ("all", r["split"])]
    report = {}
    print(f"{split}: {len(rows)} questions, top {K} pages\n{'setup':42} right filing   evidence page        every evidence page")
    for label, setup in SETUPS.items():
        res = evaluate(setup, rows)
        stats = {m: bootstrap([x[m] for x in res]) for m in ("doc", "page", "all")}
        report[label] = {"stats": stats, "rows": res}
        page = stats["page"]
        print(f"{label:42} {stats['doc'][0]:.3f}          {page[0]:.3f} ({page[1]:.2f}-{page[2]:.2f})   {stats['all'][0]:.3f}", flush=True)
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"retrieval_{split}.json").write_text(json.dumps(report, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
