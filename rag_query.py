# rag_query.py
# Query your local RAG store and optionally synthesize an answer.

import os
import sys
import json
import argparse
from pathlib import Path
from typing import List, Dict, Tuple

# ---- OpenAI (embeddings + answer) ----
from openai import OpenAI

# ---- Vector backends (FAISS first; Chroma fallback) ----
try:
    import faiss                   # pip install faiss-cpu
except Exception:
    faiss = None

try:
    import chromadb                # pip install chromadb
    from chromadb.utils import embedding_functions
except Exception:
    chromadb = None


# ---------- Utilities ----------

def load_metadata(store_dir: Path) -> Tuple[List[str], List[Dict]]:
    """
    Tries to load text chunks + metadata from a few common filenames that
    the indexer might have written.
    Returns (ids, records) where:
      ids     = list of string ids aligned to vector order
      records = list of dicts with at least {"id", "text", ...}
    """
    candidates = [
        "chunks.jsonl", "meta.jsonl", "documents.jsonl",
        "metadata.jsonl", "meta.json", "documents.json", "metadata.json"
    ]
    for name in candidates:
        p = store_dir / name
        if p.exists():
            if p.suffix == ".jsonl":
                ids, recs = [], []
                with p.open("r", encoding="utf-8") as f:
                    for line in f:
                        if line.strip():
                            obj = json.loads(line)
                            # Normalize minimal shape
                            _id = str(obj.get("id") or obj.get("chunk_id") or obj.get("doc_id") or len(ids))
                            text = obj.get("text") or obj.get("content") or obj.get("chunk") or ""
                            recs.append({"id": _id, "text": text, **obj})
                            ids.append(_id)
                return ids, recs
            else:
                data = json.loads(p.read_text(encoding="utf-8"))
                # Expect either list of records or dict with "records"
                if isinstance(data, dict) and "records" in data:
                    data = data["records"]
                ids = [str(r.get("id") or i) for i, r in enumerate(data)]
                recs = [{"id": ids[i], "text": (r.get("text") or r.get("content") or ""), **r} for i, r in enumerate(data)]
                return ids, recs

    # If nothing found, return empty; caller will warn gracefully
    return [], []


def print_hits(hits: List[Tuple[int, float]], records: List[Dict], title: str = "Top matches"):
    print(f"\n{title}:")
    for rank, (idx, score) in enumerate(hits, 1):
        rec = records[idx] if 0 <= idx < len(records) else {"id": str(idx), "text": "(no text)"}
        preview = rec.get("text", "")
        preview = preview.replace("\n", " ").strip()
        if len(preview) > 240:
            preview = preview[:240] + " …"
        src = rec.get("source") or rec.get("filepath") or rec.get("doc") or ""
        page = rec.get("page") or rec.get("page_number") or ""
        where = f"  — {src}{(' • p.' + str(page)) if page != '' else ''}" if (src or page) else ""
        print(f"{rank:>2}. [score={score:.4f}] {preview}{where}")


# ---------- FAISS path ----------

def query_faiss(store_dir: Path, query: str, top_k: int, emb_model: str, answer: bool, answer_model: str):
    if faiss is None:
        raise RuntimeError("FAISS not installed. Run: pip install faiss-cpu")

    index_path = None
    for name in ["index.faiss", "faiss.index", "index"]:
        p = store_dir / name
        if p.exists():
            index_path = p
            break
    if index_path is None:
        raise FileNotFoundError(f"Couldn't find a FAISS index in {store_dir}. "
                                f"Looked for index.faiss / faiss.index / index.")

    print(f"📦 Loading FAISS index: {index_path}")
    index = faiss.read_index(str(index_path))
    dim = index.d
    print(f"   → index dimension: {dim}")

    ids, records = load_metadata(store_dir)
    if not records:
        # We'll still return vector hits, but can't show text context nicely
        print("⚠️ No metadata file found (chunks.jsonl / meta.jsonl / *.json). Results will show ids only.")
        records = [{"id": str(i), "text": ""} for i in range(index.ntotal)]

    # Embed query
    client = OpenAI()
    emb = client.embeddings.create(
        model=emb_model,               # e.g., "text-embedding-3-small" (1536) or "text-embedding-3-large" (3072)
        input=query
    ).data[0].embedding

    if len(emb) != dim:
        raise ValueError(
            f"Embedding dimension mismatch: query({len(emb)}) vs index({dim}). "
            f"Be sure to use the same embedding model as indexing."
        )

    import numpy as np
    q = np.array([emb], dtype="float32")
    distances, indices = index.search(q, top_k)

    idxs = indices[0].tolist()
    dists = distances[0].tolist()
    hits = list(zip(idxs, dists))
    print_hits(hits, records, title="Top retrieved chunks")

    answer_text = None
    if answer:
        # Build a succinct context
        selected = []
        for i in idxs:
            if 0 <= i < len(records):
                t = (records[i].get("text") or "").strip()
                if t:
                    selected.append(t)
        context = "\n\n---\n\n".join(selected[:min(top_k, 8)])

        if not context:
            print("\n⚠️ Skipping synthesis — no context text available.")
        else:
            print("\n🧠 Calling LLM to synthesize an answer…")
            completion = client.chat.completions.create(
                model=answer_model,  # e.g., "gpt-4o-mini" (fast/cheap) or another you prefer
                messages=[
                    {"role": "system", "content": "You answer strictly using the provided context. If unsure, say you don't know."},
                    {"role": "user", "content": f"Question:\n{query}\n\nContext:\n{context}"}
                ],
                temperature=0.2,
            )
            answer_text = completion.choices[0].message.content.strip()
            print("\n💬 Answer:\n" + answer_text)

    return hits, records, answer_text


# ---------- Chroma path ----------

def query_chroma(store_dir: Path, query: str, top_k: int, emb_model: str, answer: bool, answer_model: str):
    if chromadb is None:
        raise RuntimeError("Chroma not installed. Run: pip install chromadb")

    print(f"📦 Opening Chroma store: {store_dir}")
    client = chromadb.PersistentClient(path=str(store_dir))
    # Assume a single default collection name. If your indexer used a custom name,
    # you can add an arg or discover first collection.
    colls = client.list_collections()
    if not colls:
        raise RuntimeError("No Chroma collections found in this store.")
    collection = client.get_collection(name=colls[0].name)

    # Use OpenAI embeddings
    openai_client = OpenAI()

    def embed(texts: List[str]) -> List[List[float]]:
        return [
            openai_client.embeddings.create(model=emb_model, input=t).data[0].embedding
            for t in texts
        ]

    results = collection.query(
        query_embeddings=embed([query]),
        n_results=top_k,
        include=["documents", "metadatas", "distances"]
    )

    docs = results.get("documents", [[]])[0]
    metas = results.get("metadatas", [[]])[0]
    dists = results.get("distances", [[]])[0]
    hits = []
    for i, (doc, meta, dist) in enumerate(zip(docs, metas, dists)):
        preview = (doc or "").replace("\n", " ").strip()
        if len(preview) > 240:
            preview = preview[:240] + " …"
        src = (meta or {}).get("source") or (meta or {}).get("filepath") or ""
        page = (meta or {}).get("page") or (meta or {}).get("page_number") or ""
        where = f"  — {src}{(' • p.' + str(page)) if page != '' else ''}" if (src or page) else ""
        print(f"{i+1:>2}. [score={dist:.4f}] {preview}{where}")
        hits.append((i, dist))

    answer_text = None
    if answer and docs:
        context = "\n\n---\n\n".join(docs[:min(top_k, 8)])
        print("\n🧠 Calling LLM to synthesize an answer…")
        completion = openai_client.chat.completions.create(
            model=answer_model,
            messages=[
                {"role": "system", "content": "You answer strictly using the provided context. If unsure, say you don't know."},
                {"role": "user", "content": f"Question:\n{query}\n\nContext:\n{context}"}
            ],
            temperature=0.2,
        )
        answer_text = completion.choices[0].message.content.strip()
        print("\n💬 Answer:\n" + answer_text)

    return hits, docs, answer_text


# ---------- CLI ----------

def main():
    parser = argparse.ArgumentParser(description="Query your local RAG store.")
    parser.add_argument("--store", default="rag_store", help="Path to the vector store directory")
    parser.add_argument("--query", required=True, help="Your natural-language question")
    parser.add_argument("--top_k", type=int, default=5, help="Number of chunks to retrieve")
    parser.add_argument("--embed_model", default=os.getenv("RAG_EMBEDDING_MODEL", "text-embedding-3-small"),
                        help="OpenAI embedding model used at index time (must match dimensions)")
    parser.add_argument("--answer", action="store_true", help="Also synthesize an answer with an LLM")
    parser.add_argument("--answer_model", default=os.getenv("RAG_ANSWER_MODEL", "gpt-4o-mini"),
                        help="OpenAI chat model for synthesis")
    args = parser.parse_args()

    store_dir = Path(args.store)
    if not store_dir.exists():
        print(f"❌ Store not found: {store_dir}")
        sys.exit(1)

    # Decide backend by presence of FAISS / Chroma artifacts
    faiss_present = any((store_dir / n).exists() for n in ["index.faiss", "faiss.index", "index"])
    chroma_present = any((store_dir / n).exists() for n in ["chroma.sqlite3", ".chroma", "chroma.sqlite"])

    if faiss_present:
        query_faiss(store_dir, args.query, args.top_k, args.embed_model, args.answer, args.answer_model)
    elif chroma_present:
        query_chroma(store_dir, args.query, args.top_k, args.embed_model, args.answer, args.answer_model)
    else:
        print("❌ Could not detect a known vector store in the given directory.")
        print("   Looked for FAISS (index.faiss/faiss.index) or Chroma (chroma.sqlite3/.chroma).")
        sys.exit(1)


if __name__ == "__main__":
    # Requires OPENAI_API_KEY in env
    if not os.getenv("OPENAI_API_KEY"):
        print("❌ Missing OPENAI_API_KEY in environment.")
        sys.exit(1)
    main()

