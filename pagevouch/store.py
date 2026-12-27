"""Milvus: dense vectors plus Milvus' native BM25 function, searched together."""
import hashlib
import re
from functools import lru_cache

import numpy as np
import Stemmer
from pymilvus import (
    AnnSearchRequest,
    DataType,
    Function,
    FunctionType,
    MilvusClient,
    RRFRanker,
)

from .catalog import CATALOG
from .config import CHUNKS, DATA, EMBED, MILVUS_URI, QUERY_PREFIX
from .corpus import load_jsonl

COLLECTION = "chunks_base"
FIELDS = ["text", "doc", "page"]


STEM = Stemmer.Stemmer("english")
STOP = set("a an and are as at be by for from has have in is it its of on or that the this to was were what which with".split())


def lexical(text):
    """Stemmed, stop-word-free text for BM25. Done here because Milvus Lite accepts stemmer filters but ignores them,
    so "dividend payment" would not match "Dividends paid". Client-side stemming acts the same on Lite and server."""
    return " ".join(STEM.stemWords([t for t in re.findall(r"\d[\d.,]*\d|[a-z0-9][a-z0-9.&-]*", text.lower()) if t not in STOP]))


@lru_cache(maxsize=1)
def embedder():
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(EMBED)
    model.max_seq_length = 384
    if model.device.type != "cpu":
        model.half()  # 2x faster on Apple GPUs; cosine to full precision is above 0.9995
    return model


@lru_cache(maxsize=1)
def client():
    return MilvusClient(MILVUS_URI)


def vectors(texts, batch):
    """Embeddings with a per-text cache, so changing a few chunks re-embeds only those chunks."""
    path = DATA / "vectors_base.npz"
    keys = [hashlib.sha1(t.encode()).hexdigest() for t in texts]
    cache = {}
    if path.exists():
        with np.load(path) as z:
            cache = dict(zip(z["keys"].tolist(), z["vecs"], strict=True))
    new = [i for i, k in enumerate(keys) if k not in cache]
    if new:
        vecs = embedder().encode([texts[i] for i in new], batch_size=batch, normalize_embeddings=True, show_progress_bar=False)
        cache.update({keys[i]: v for i, v in zip(new, vecs.astype("float16"), strict=True)})
        np.savez(path, keys=np.array(keys), vecs=np.stack([cache[k] for k in keys]))
    return np.stack([cache[k] for k in keys]).astype("float32")


def build(batch=128):
    c, coll = client(), COLLECTION
    if c.has_collection(coll):
        c.drop_collection(coll)
    schema = c.create_schema(auto_id=False)
    schema.add_field("id", DataType.INT64, is_primary=True)
    schema.add_field("text", DataType.VARCHAR, max_length=8000)
    schema.add_field("lex", DataType.VARCHAR, max_length=8000, enable_analyzer=True)
    schema.add_field("doc", DataType.VARCHAR, max_length=100)
    schema.add_field("company", DataType.VARCHAR, max_length=60)
    schema.add_field("year", DataType.INT64)
    schema.add_field("page", DataType.INT64)
    schema.add_field("dense", DataType.FLOAT_VECTOR, dim=384)
    schema.add_field("sparse", DataType.SPARSE_FLOAT_VECTOR)
    schema.add_function(Function(name="bm25", function_type=FunctionType.BM25, input_field_names=["lex"], output_field_names=["sparse"]))
    index = c.prepare_index_params()
    index.add_index("dense", index_type="FLAT", metric_type="IP")
    index.add_index("sparse", index_type="SPARSE_INVERTED_INDEX", metric_type="BM25")
    c.create_collection(coll, schema=schema, index_params=index)

    rows = load_jsonl(CHUNKS)
    vecs = vectors([r["text"] for r in rows], batch)
    for i in range(0, len(rows), 2000):
        c.insert(coll, [
            {**r, "text": r["text"][:3500], "lex": lexical(r["text"][:3500]), "company": CATALOG[r["doc"]]["key"], "year": CATALOG[r["doc"]]["year"], "dense": v.tolist()}
            for r, v in zip(rows[i : i + 2000], vecs[i : i + 2000], strict=True)
        ])
    return len(rows)


def complete():
    """Whether every chunk is in the index. An interrupted build leaves some out."""
    if not client().has_collection(COLLECTION):
        return False
    client().load_collection(COLLECTION)
    rows = client().query(COLLECTION, filter="id >= 0", output_fields=["count(*)"])[0]["count(*)"]
    with open(CHUNKS, encoding="utf-8") as f:
        return rows == sum(1 for _ in f)


@lru_cache(maxsize=1)
def ready():
    client().load_collection(COLLECTION)  # a collection reopened from disk must be loaded before it can be searched
    return COLLECTION


def _expr(docs):
    return "" if docs is None else "doc in [" + ", ".join(f'"{d}"' for d in docs) + "]"


def search(query, k=20, mode="hybrid", docs=None):
    """mode: dense | bm25 | hybrid. `docs` restricts the search to those filings inside Milvus."""
    coll, expr = ready(), _expr(docs)
    reqs = []
    if mode != "bm25":
        vec = embedder().encode(QUERY_PREFIX + query, normalize_embeddings=True, show_progress_bar=False).tolist()
        reqs.append(AnnSearchRequest([vec], "dense", {"metric_type": "IP"}, limit=max(k, 50), expr=expr))
    if mode != "dense":
        reqs.append(AnnSearchRequest([" ".join(dict.fromkeys(lexical(query).split()))], "sparse", {"metric_type": "BM25"}, limit=max(k, 50), expr=expr))
    if len(reqs) == 1:
        r = reqs[0]
        hits = client().search(coll, data=r.data, anns_field=r.anns_field, search_params=r.param, limit=k, filter=expr, output_fields=FIELDS)[0]
    else:
        hits = client().hybrid_search(coll, reqs, RRFRanker(60), limit=k, output_fields=FIELDS)[0]
    return [{"id": h["id"], "score": h["distance"], **h["entity"]} for h in hits]
