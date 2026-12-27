"""Search chunks, hand back whole pages: chunks find the table, pages keep it readable.

A cross-encoder reranker was tried and removed: on the dev split it found no extra evidence pages and was slower.
"""
from functools import lru_cache

from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever

from . import kg, store
from .config import PAGES
from .corpus import load_jsonl


@lru_cache(maxsize=1)
def pages():
    return {(p["doc"], p["page"]): p["text"] for p in load_jsonl(PAGES)}


def find_pages(queries, docs=None, k=5, mode="hybrid", graph_items=()):
    """Ranked [(doc, page)]. `graph_items` are line items the graph can point to directly; those pages go first."""
    first = [(d, p) for d in docs or [] for p in kg.pages_for(d, graph_items)[:2]] if graph_items else []
    hits = {}
    for q in queries:
        for rank, h in enumerate(store.search(q, k=30, mode=mode, docs=docs)):
            h["rrf"] = hits.get(h["id"], h).get("rrf", 0) + 1 / (60 + rank)
            hits[h["id"]] = h
    ranked = [(h["doc"], h["page"]) for h in sorted(hits.values(), key=lambda h: -h["rrf"])]
    return list(dict.fromkeys(first + ranked))[:k]


class FilingRetriever(BaseRetriever):
    """The same search as a standard LangChain retriever, so it drops into any chain."""

    k: int = 5
    docs: list[str] | None = None

    def _get_relevant_documents(self, query, *, run_manager=None):
        return [Document(pages()[key], metadata={"doc": key[0], "page": key[1]}) for key in find_pages([query], self.docs, self.k)]
