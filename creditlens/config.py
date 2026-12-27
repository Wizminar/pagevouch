import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.getenv("CREDITLENS_DATA", ROOT / "data"))
PDFS = DATA / "pdfs"
PAGES = DATA / "pages.jsonl"
CHUNKS = DATA / "chunks.jsonl"
MILVUS_URI = os.getenv("CREDITLENS_MILVUS", str(DATA / "milvus.db"))  # file path = Milvus Lite, http://... = server
GRAPH = DATA / "graph.json"
RESULTS = ROOT / "results"

EMBED = "BAAI/bge-small-en-v1.5"
# Any LangChain "provider:model" string. Local and free by default; see README for the cloud options.
LLM = os.getenv("CREDITLENS_LLM", "ollama:qwen3.5:4b")
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
