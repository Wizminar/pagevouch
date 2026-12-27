"""PDF filings -> page text -> chunks that carry their own company, period and unit header."""
import json
import re
import urllib.request
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

from .config import CHUNKS, DATA, PAGES, PDFS

RAW = "https://raw.githubusercontent.com/patronus-ai/financebench/main"
CHUNK_CHARS = 1100


def load_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def questions():
    return load_jsonl(DATA / "financebench_open_source.jsonl")


def fetch(url, path):
    """Download beside the target, then rename, so a broken download is never mistaken for a finished one."""
    part = path.with_name(path.name + ".part")
    urllib.request.urlretrieve(url, part)
    part.replace(path)


def download():
    """Fetch FinanceBench (CC-BY-NC-4.0) from its own repository; nothing is redistributed here."""
    PDFS.mkdir(parents=True, exist_ok=True)
    for name in ("financebench_open_source.jsonl", "financebench_document_information.jsonl"):
        if not (DATA / name).exists():
            fetch(f"{RAW}/data/{name}", DATA / name)
    todo = [d for d in sorted({q["doc_name"] for q in questions()}) if not (PDFS / f"{d}.pdf").exists()]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda d: fetch(f"{RAW}/pdfs/{d}.pdf", PDFS / f"{d}.pdf"), todo))


def clean_layout(text):
    """Turn layout-preserving text into `label | value | value` rows."""
    rows = []
    text = re.sub(r"[\xa0\u2000-\u200b\u202f]", " ", text)        # non-breaking spaces hide "BALANCE SHEETS" from search
    for line in text.splitlines():
        line = re.sub(r"\s*\.{4,}\s*\|?", "  ", line.strip())     # dotted leaders between a label and its value
        line = re.sub(r"\s{2,}|\t", " | ", line.strip())
        line = re.sub(r"(?<![\w.])[$€£]\s*\|\s*", "", line)      # a lone currency sign in its own cell
        line = re.sub(r"\s*\|\s*(\)|%|\)%)", r"\1", line)        # "(1,577 | )" -> "(1,577)"
        line = re.sub(r"\(\s*\|\s*", "(", line)
        if line.strip(" |"):
            rows.append(line.strip(" |"))
    return "\n".join(rows)


def _read_pdf(doc):
    import pymupdf

    with pymupdf.open(PDFS / f"{doc}.pdf") as pdf:
        return [{"doc": doc, "page": i, "text": clean_layout(p.get_text(sort=True))} for i, p in enumerate(pdf)]


def extract_pages():
    docs = sorted(p.stem for p in PDFS.glob("*.pdf"))
    part = PAGES.with_name(PAGES.name + ".part")
    with ProcessPoolExecutor(6) as pool, open(part, "w", encoding="utf-8") as out:
        for pages in pool.map(_read_pdf, docs):
            for page in pages:
                out.write(json.dumps(page, ensure_ascii=False) + "\n")
    part.replace(PAGES)


SCALE = re.compile(r"\b(?:in|\$)?\s*\(?(?:in\s+)?(thousands|millions|billions)\b", re.I)


def page_scale(text):
    """Units declared near the top of a page ("in millions"), or None if the page does not say."""
    m = SCALE.search("\n".join(text.splitlines()[:14]))
    return m.group(1).lower() if m else None


def page_title(text):
    lines = [ln for ln in text.splitlines()[:8] if "table of contents" not in ln.lower() and re.search(r"[A-Za-z]{4}", ln)]
    return " / ".join(lines[:3])[:160]


def chunk_page(page, meta):
    """Split on lines. Every chunk repeats the filing, page title and unit, so table rows keep their meaning."""
    header = f"{meta['company']} {meta['form']} {meta['period_label']}"
    title, scale = page_title(page["text"]), page_scale(page["text"])
    prefix = f"{header} | {title}" + (f" | amounts in {scale}" if scale else "")
    chunks, buf, size = [], [], 0
    for line in page["text"].splitlines():
        for part in (line[i : i + CHUNK_CHARS] for i in range(0, len(line), CHUNK_CHARS)):
            if size + len(part) > CHUNK_CHARS and buf:
                chunks.append(buf)
                buf, size = buf[-1:] if len(buf[-1]) < 200 else [], 0
                size = sum(map(len, buf))
            buf.append(part)
            size += len(part) + 1
    if buf:
        chunks.append(buf)
    return [{"doc": page["doc"], "page": page["page"], "text": prefix + "\n" + "\n".join(b)} for b in chunks]


def build_chunks():
    from .catalog import CATALOG

    n, part = 0, CHUNKS.with_name(CHUNKS.name + ".part")
    with open(part, "w", encoding="utf-8") as out:
        for page in load_jsonl(PAGES):
            if len(page["text"]) < 40:
                continue
            for c in chunk_page(page, CATALOG[page["doc"]]):
                out.write(json.dumps({"id": n, **c}, ensure_ascii=False) + "\n")
                n += 1
    part.replace(CHUNKS)
    return n
