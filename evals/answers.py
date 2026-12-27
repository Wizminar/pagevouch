"""Ask every question to a system and save the full record of each answer, so any score can be checked by hand.

usage: python -m evals.answers run  <system> <dev|test|written> [limit]
       python -m evals.answers report <dev|test>
systems, each adding to the one before: baseline, right_filing, agent_no_graph, agent. agent_no_checker is agent minus one part.
"written" is 15 test questions answered in prose. Code cannot grade those, so a person does (evals/written.py).
"""
import json
import random
import sys
from functools import partial
from pathlib import Path

from pagevouch import agents, baseline
from pagevouch.config import LLM, RESULTS

from .scoring import bootstrap, grade, mcnemar

HERE = Path(__file__).with_name("gold")
SYSTEMS = {
    "baseline": baseline.run,
    "right_filing": partial(baseline.run, right_filing=True),
    "agent_no_graph": partial(agents.run, use_graph=False),
    "agent_no_checker": partial(agents.run, use_checker=False),
    "agent": agents.run,
}
PAIRS = [("right_filing", "baseline"), ("agent_no_graph", "right_filing"), ("agent", "agent_no_graph"), ("agent", "agent_no_checker"), ("agent", "baseline")]


def dataset(split):
    everything = json.loads((HERE / "financebench.json").read_text(encoding="utf-8"))
    if split == "written":
        return random.Random(7).sample([r for r in everything if not r["target"] and r["split"] == "test"], 15)
    rows = [r for r in everything if r["target"]]
    rows += [{**r, "target": None, "category": "unanswerable", "answer": "(not in the filings)"} for r in json.loads((HERE / "unanswerable.json").read_text(encoding="utf-8"))]
    return [r for r in rows if r["split"] == split]


def group(r):
    return "unanswerable" if r["target"] is None else r["target"]["type"]


def run(system, split, limit=None):
    """Appends one JSON line per question and skips ones already done, so a stopped run resumes."""
    path = RESULTS / f"answers_{system}_{split}.jsonl"
    path.parent.mkdir(exist_ok=True)
    done = {json.loads(line)["id"] for line in path.read_text(encoding="utf-8").splitlines()} if path.exists() else set()
    for r in dataset(split)[:limit]:
        if r["id"] in done:
            continue
        pred = SYSTEMS[system](r["question"])
        rec = {"id": r["id"], "group": "written" if split == "written" else group(r), "grade": "ungraded" if split == "written" else grade(pred, r["target"]), "question": r["question"], "reference": r["answer"], "target": r["target"], "model": LLM, "prediction": pred}
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(f"{r['id']} {rec['group']:12} {rec['grade']:11} {pred['seconds']:5}s  {pred.get('route', '')}", flush=True)


def report(split):
    recs = {}
    for s in SYSTEMS:
        path = RESULTS / f"answers_{s}_{split}.jsonl"
        if path.exists():
            recs[s] = {r["id"]: r for r in map(json.loads, path.read_text(encoding="utf-8").splitlines())}
    ids = set.intersection(*(set(r) for r in recs.values()))
    lines = [f"{split} split, model {LLM}, {len(ids)} questions answered by every system", "", "| System | Questions | n | Correct (95% CI) | Wrong | of which wrong scale | Abstained | Median s |", "|---|---|---|---|---|---|---|---|"]
    for s, by_id in recs.items():
        for g in ("number", "yesno", "unanswerable"):
            rows = [by_id[i] for i in ids if by_id[i]["group"] == g]
            if not rows:
                continue
            c, lo, hi = bootstrap([r["grade"] == "correct" for r in rows])
            count = lambda *k, rows=rows: sum(r["grade"] in k for r in rows)  # noqa: E731
            secs = sorted(r["prediction"]["seconds"] for r in rows)[len(rows) // 2]
            lines.append(f"| {s} | {g} | {len(rows)} | {c:.0%} ({lo:.0%} to {hi:.0%}) | {count('wrong', 'wrong_scale')} | {count('wrong_scale')} | {count('abstained')} | {secs} |")
    lines += ["", "| Compared on number and yes/no questions | Only first correct | Only second correct | Exact McNemar p |", "|---|---|---|---|"]
    for a, b in PAIRS:
        if a in recs and b in recs:
            pair = [(recs[a][i]["grade"] == "correct", recs[b][i]["grade"] == "correct") for i in sorted(ids) if recs[a][i]["group"] != "unanswerable"]
            won, lost, p = mcnemar(*map(list, zip(*pair, strict=True)))
            lines.append(f"| {a} vs {b} | {won} | {lost} | {'<0.0001' if p < 0.0001 else f'{p:.4f}'} |")
    text = "\n".join(lines)
    (RESULTS / f"summary_{split}.md").write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    if sys.argv[1] == "run":
        run(sys.argv[2], sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else None)
    else:
        report(sys.argv[2])
