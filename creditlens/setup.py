"""Build everything from scratch: python -m creditlens.setup

Each step is skipped if its output already exists. Delete a file under data/ to rebuild it.
"""
from . import corpus, kg, store
from .config import CHUNKS, GRAPH, PAGES


def main():
    print("1/4 Downloading FinanceBench questions and filings")
    corpus.download()
    print("2/4 Reading pages and splitting them into chunks")
    if not PAGES.exists():
        corpus.extract_pages()
    if not CHUNKS.exists():
        corpus.build_chunks()
    print("3/4 Building the knowledge graph")
    if not GRAPH.exists():
        kg.build()
    print("4/4 Embedding chunks into Milvus")
    try:
        store.ready()
    except Exception:  # Milvus raises several types when the collection does not exist yet
        store.build()
    print("Ready. Start the demo with: streamlit run app.py")


if __name__ == "__main__":
    main()
