"""The usual tutorial RAG, for comparison: embed, take the top 5 chunks, ask the model once. Same model, same permission to abstain."""
import time
from typing import Literal

from pydantic import BaseModel, Field

from . import store
from .agents import UNITS, Unit, abstain
from .catalog import resolve
from .llm import ask

PROMPT = """You are a careful financial analyst. Answer only from the passages. Do any arithmetic needed.
Give the unit the value is in: a figure from a table headed "in millions" is usd_millions.
Work first, then decide: set found to false only if the passages neither state the answer nor let you work it out."""


class Reply(BaseModel):
    working: str = Field(description="the printed figures that matter and a short calculation")
    value: float | None = Field(description="the numeric answer in answer_unit, or null")
    answer_unit: Unit
    verdict: Literal["yes", "no", "none"] = Field(description="yes or no for a yes/no question, otherwise none")
    answer: str = Field(description="one or two sentences")
    found: bool = Field(description="true if the answer is stated in the passages or can be worked out from them")


def run(question, right_filing=False):
    """`right_filing` adds the first improvement: hybrid search inside the filings the question names."""
    start = time.time()
    if right_filing:
        filings, reason = resolve(question)
        if not filings:
            return {**abstain(reason), "pages": [], "seconds": 0.0}
        hits = store.search(question, k=5, mode="hybrid", docs=[f["doc"] for f in filings])
    else:
        hits = store.search(question, k=5, mode="dense")
    text = "\n\n".join(f"[{i}] {h['doc']} page {h['page'] + 1}\n{h['text']}" for i, h in enumerate(hits, 1))
    r = ask(Reply, PROMPT, f"{text}\n\nQuestion: {question}")
    ok = bool(r and r.found)
    return {
        "status": "answered" if ok else "abstained", "value": r.value * UNITS[r.answer_unit] if ok and r.value is not None else None,
        "unit": r.answer_unit if r else None, "verdict": r.verdict if ok and r.verdict != "none" else None, "text": r.answer if r else "",
        "pages": [[h["doc"], h["page"]] for h in hits], "raw": r.model_dump() if r else None, "seconds": round(time.time() - start, 1),
    }
