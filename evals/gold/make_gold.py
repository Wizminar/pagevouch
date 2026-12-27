"""Hand annotation of FinanceBench answers into forms that code can score. Indices are rows of the open-source file.

number : (value, kind) with kind usd | percent | number. USD values are absolute dollars.
yesno  : the direction of the reference answer.
Questions whose reference is free text are used for retrieval only, because scoring them needs an LLM judge.
"""
import hashlib
import json
import re
from pathlib import Path

from pagevouch.catalog import CATALOG
from pagevouch.corpus import questions

EXTRA_NUMBERS = {
    15: (0, "usd"), 16: (9.5, "number"), 28: (2018e6, "usd"), 87: (2.7, "number"), 91: (20e9, "usd"), 92: (13.2e9, "usd"),
    95: (66.56, "usd"), 122: (411e6, "usd"), 126: (400e6, "usd"), 127: (8.4e9, "usd"), 129: (1, "percent"),
    133: (77.78e6, "usd"), 140: (36, "percent"),
}
YES = [7, 14, 31, 37, 44, 50, 53, 54, 60, 61, 62, 64, 73, 76, 77, 78, 79, 80, 93, 98, 105, 118, 130, 131, 135, 145]
NO = [2, 5, 13, 26, 47, 85, 88, 111, 121, 144, 146]
BILLIONS = {1, 45, 119}


def split_of(company_key):
    """About one third of companies are dev. Everything tuned was tuned there; test companies are only reported on."""
    return "dev" if int(hashlib.sha1(company_key.encode()).hexdigest(), 16) % 3 == 0 else "test"


def main():
    out = []
    for i, q in enumerate(questions()):
        target = None
        if q["question_type"] == "metrics-generated":
            raw = q["answer"].strip()
            v = float(re.sub(r"[$,%]", "", raw))
            kind = "usd" if "$" in raw else "percent" if "%" in raw else "number"
            if kind == "usd":
                v *= 1e9 if i in BILLIONS else 1e6
            target = {"type": "number", "value": v, "kind": kind, "decimals": len(raw.rstrip("%").partition(".")[2]) if kind != "usd" else 0}
            if i in BILLIONS:
                target["half_step"] = 0.05e9  # printed as $8.70 but rounded to one decimal: 3M's figure is 8.738
        elif i in EXTRA_NUMBERS:
            v, kind = EXTRA_NUMBERS[i]
            target = {"type": "number", "value": v, "kind": kind, "decimals": len(str(v).partition(".")[2]) if v % 1 else 0}
        elif i in YES or i in NO:
            target = {"type": "yesno", "value": "yes" if i in YES else "no"}
        out.append({
            "id": f"fb{i:03d}", "split": split_of(CATALOG[q["doc_name"]]["key"]), "question": q["question"], "answer": q["answer"],
            "doc": q["doc_name"], "pages": sorted({e["evidence_page_num"] for e in q["evidence"]}), "target": target,
            "category": q["question_type"],
        })
    Path(__file__).with_name("financebench.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    for s in ("dev", "test"):
        rows = [r for r in out if r["split"] == s]
        kinds = [r["target"]["type"] if r["target"] else "text" for r in rows]
        print(s, len(rows), {k: kinds.count(k) for k in ("number", "yesno", "text")}, len({r["doc"] for r in rows}), "filings")


if __name__ == "__main__":
    main()
