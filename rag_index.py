# rag_index.py
import os, json, math, uuid, argparse, numpy as np
from typing import List, Dict
from pypdf import PdfReader
import tiktoken
from openai import OpenAI

EMBED_MODEL = "text-embedding-3-large"  # high quality; use -small if you want cheaper
INDEX_DIR = "rag_store"
INDEX_FILE = os.path.join(INDEX_DIR, "faiss.index")
META_FILE  = os.path.join(INDEX_DIR, "meta.json")

def ensure_dir():
    os.makedirs(INDEX_DIR, exist_ok=True)

def load_pdf_text(path: str) -> str:
    reader = PdfReader(path)
    pages = []
    for i, p in enumerate(reader.pages):
        try:
            pages.append(p.extract_text() or "")
        except Exception:
            pages.append("")
    return "\n\n".join(pages)

def chunk_text(text: str, target_tokens=500, overlap_tokens=80) -> List[str]:
    enc = tiktoken.get_encoding("cl100k_base")
    toks = enc.encode(text)
    chunks = []
    i = 0
    while i < len(toks):
        window = toks[i:i+target_tokens]
        chunk = enc.decode(window)
        chunks.append(chunk)
        i += target_tokens - overlap_tokens
    return [c.strip() for c in chunks if c.strip()]

def embed_texts(client: OpenAI, texts: List[str]) -> np.ndarray:
    # OpenAI v1: one call for many inputs
    res = client.embeddings.create(model=EMBED_MODEL, input=texts)
    vecs = [np.array(d.embedding, dtype="float32") for d in res.data]
    return np.vstack(vecs)

def build_faiss(index_dim: int):
    import faiss  # local import so import error is clearer
    index = faiss.IndexFlatIP(index_dim)  # cosine via normalized vectors
    return index

def normalize_rows(x: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(x, axis=1, keepdims=True) + 1e-12
    return x / norms

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", required=True, help="Path to the sales manual PDF")
    ap.add_argument("--title", default="Sales Manual", help="Document title label")
    args = ap.parse_args()

    ensure_dir()
    client = OpenAI()

    print(f"📖 reading PDF: {args.pdf}")
    text = load_pdf_text(args.pdf)
    if not text.strip():
        raise ValueError("No text extracted from PDF (is it scanned?).")

    print("🧩 chunking…")
    chunks = chunk_text(text, target_tokens=500, overlap_tokens=80)
    print(f"➡️ {len(chunks)} chunks")

    print("🔢 embedding…")
    vecs = embed_texts(client, chunks)
    vecs = normalize_rows(vecs)

    print("📦 building FAISS index…")
    index = build_faiss(vecs.shape[1])
    index.add(vecs)

    meta = []
    for i, chunk in enumerate(chunks):
        meta.append({
            "id": str(uuid.uuid4()),
            "doc_title": args.title,
            "chunk_index": i,
            "text": chunk[:4000]  # safety cap
        })

    print(f"💾 saving to {INDEX_DIR}/")
    # save FAISS
    import faiss
    faiss.write_index(index, INDEX_FILE)
    with open(META_FILE, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    print("✅ done.")

if __name__ == "__main__":
    main()

