# rag_service.py
import os
import json
from typing import List, Tuple
import faiss
import numpy as np
from openai import OpenAI

# --- config ---
STORE_DIR = os.getenv("RAG_STORE_DIR", "rag_store")
EMBED_MODEL = os.getenv("RAG_EMBED_MODEL", "text-embedding-3-large")  # must match your index (3072-dim)
ANSWER_MODEL = os.getenv("RAG_ANSWER_MODEL", "gpt-4o-mini")
TOP_K = int(os.getenv("RAG_TOP_K", "5"))

# --- load index + metadata once ---
_client = OpenAI()
_index = faiss.read_index(f"{STORE_DIR}/faiss.index")
with open(f"{STORE_DIR}/chunks.json", "r") as f:
    _chunks = json.load(f)  # [{ "text": ..., "meta": {...}}, ...]

def _embed(texts: List[str]) -> np.ndarray:
    resp = _client.embeddings.create(model=EMBED_MODEL, input=texts)
    vecs = [np.array(d.embedding, dtype="float32") for d in resp.data]
    return np.vstack(vecs)

def _search(query: str, k: int = TOP_K) -> List[Tuple[float, dict]]:
    q = _embed([query]).astype("float32")
    D, I = _index.search(q, k)  # distances, indices
    results = []
    for dist, idx in zip(D[0], I[0]):
        if idx < 0: 
            continue
        results.append((float(dist), _chunks[idx]))
    return results

def answer_with_rag(query: str) -> dict:
    # retrieve
    hits = _search(query, TOP_K)
    context_snippets = "\n\n---\n\n".join(
        f"[{i+1}] {h[1]['text']}" for i, h in enumerate(hits)
    )

    system = (
        "You are ERIC, a sales assistant. Use only the provided context to answer. "
        "If something is unclear or missing, say so briefly. Be concise and actionable."
    )
    user = (
        f"Customer said: {query}\n\n"
        f"Context from ERIC Sales Manual:\n{context_snippets}\n\n"
        f"Return:\n- 2-4 suggested follow-up questions\n- Recommended next step\n- Any policy/compliance caution"
    )

    chat = _client.chat.completions.create(
        model=ANSWER_MODEL,
        messages=[
            {"role":"system","content":system},
            {"role":"user","content":user}
        ],
        temperature=0.2
    )

    text = chat.choices[0].message.content.strip()
    return {
        "query": query,
        "answer": text,
        "sources": [h[1].get("meta", {}) for h in hits]
    }

