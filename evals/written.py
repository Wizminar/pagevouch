"""Hand-grading for the 15 prose questions: both systems' answers side by side, shuffled so the grader cannot tell which is which.

usage: python -m evals.written sheet    write results/written_to_grade.csv (fill in score_1 and score_2: 0 wrong, 1 partly, 2 right)
       python -m evals.written score    reveal which system was which and total the scores
"""
import csv
import json
import random
import sys

from pagevouch.config import RESULTS

SHEET = RESULTS / "written_to_grade.csv"
KEY = RESULTS / "written_key.json"
PAIR = ("baseline", "agent")


def sheet():
    if SHEET.exists():
        sys.exit(f"{SHEET} already exists. Move it first, so finished grading is not overwritten.")
    recs = {s: {r["id"]: r for r in map(json.loads, (RESULTS / f"answers_{s}_written.jsonl").read_text(encoding="utf-8").splitlines())} for s in PAIR}
    rng, key, rows = random.Random(11), {}, []
    for qid, r in recs["agent"].items():
        order = rng.sample(PAIR, 2)
        key[qid] = order
        shown = [recs[s][qid]["prediction"] for s in order]
        shown = ["(declined to answer)" if p["status"] == "abstained" else p["text"] for p in shown]
        rows.append({"id": qid, "question": r["question"], "reference": r["reference"], "answer_1": shown[0], "score_1": "", "answer_2": shown[1], "score_2": "", "note": ""})
    with open(SHEET, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, rows[0])
        w.writeheader()
        w.writerows(rows)
    KEY.write_text(json.dumps(key), encoding="utf-8")
    print(f"{len(rows)} questions written to {SHEET}")


def score():
    key, points = json.loads(KEY.read_text(encoding="utf-8")), {s: [] for s in PAIR}
    for row in csv.DictReader(open(SHEET, encoding="utf-8-sig")):
        for i, system in enumerate(key[row["id"]], 1):
            if row[f"score_{i}"].strip() not in ("0", "1", "2"):
                sys.exit(f"{row['id']} score_{i} needs 0, 1 or 2")
            points[system].append(int(row[f"score_{i}"]))
    for s, p in points.items():
        print(f"{s}: right {p.count(2)}, partly {p.count(1)}, wrong or declined {p.count(0)} of {len(p)}")


if __name__ == "__main__":
    {"sheet": sheet, "score": score}[sys.argv[1]]()
