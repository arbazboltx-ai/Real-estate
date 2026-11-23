"""Knowledge base: extract text from uploaded documents, chunk it, embed it
when an AI key is configured, and retrieve the most relevant chunks for a query.

Retrieval uses cosine similarity over stored embeddings, and falls back to
keyword overlap when embeddings are unavailable (no key, or the embedding
endpoint rejected the request).
"""
import math
import re
from pathlib import Path

from django.conf import settings

from .models import KnowledgeChunk, KnowledgeDoc

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
MAX_UPLOAD_MB = 10
CHUNK_SIZE = 900
CHUNK_OVERLAP = 120
MAX_CHUNKS = 200

_TOKEN_RE = re.compile(r"[a-z0-9']{3,}")


def extract_text(uploaded_file):
    """Plain text from a pdf, docx, txt or md upload. Raises ValueError on failure."""
    name = Path(uploaded_file.name).suffix.lower()
    data = uploaded_file.read()
    uploaded_file.seek(0)
    if name == ".pdf":
        import io
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    if name == ".docx":
        import io
        from docx import Document
        doc = Document(io.BytesIO(data))
        return "\n".join(p.text for p in doc.paragraphs)
    return data.decode("utf-8", errors="replace")


def chunk_text(text):
    text = re.sub(r"[ \t]+", " ", text).strip()
    if not text:
        return []
    chunks, start = [], 0
    while start < len(text) and len(chunks) < MAX_CHUNKS:
        end = min(start + CHUNK_SIZE, len(text))
        chunks.append(text[start:end].strip())
        if end == len(text):
            break
        start = end - CHUNK_OVERLAP
    return [c for c in chunks if c]


def embed_texts(texts):
    """Embeddings from the configured endpoint, or None if unavailable."""
    if not (settings.AI_API_KEY and settings.AI_EMBED_MODEL):
        return None
    try:
        import httpx
        resp = httpx.post(
            f"{settings.AI_BASE_URL.rstrip('/')}/embeddings",
            headers={"Authorization": f"Bearer {settings.AI_API_KEY}"},
            json={"model": settings.AI_EMBED_MODEL, "input": texts},
            timeout=30,
        )
        resp.raise_for_status()
        data = sorted(resp.json()["data"], key=lambda d: d["index"])
        return [d["embedding"] for d in data]
    except Exception:  # noqa: BLE001 - no key, wrong model, network
        return None


def index_document(doc: KnowledgeDoc):
    """Extract, chunk and (when possible) embed a freshly uploaded document."""
    try:
        text = extract_text(doc.file)
    except Exception as e:  # noqa: BLE001
        doc.error = f"Couldn't read this file: {e}"[:500]
        doc.save(update_fields=["error"])
        return doc
    chunks = chunk_text(text)
    embeddings = embed_texts(chunks) if chunks else None
    doc.chunks.all().delete()
    KnowledgeChunk.objects.bulk_create([
        KnowledgeChunk(doc=doc, position=i, text=chunk,
                       embedding=embeddings[i] if embeddings else None)
        for i, chunk in enumerate(chunks)
    ])
    doc.text = text[:200000]
    doc.chunk_count = len(chunks)
    doc.embedded = bool(embeddings)
    doc.error = "" if chunks else "No readable text found in this file."
    doc.save(update_fields=["text", "chunk_count", "embedded", "error"])
    return doc


def _cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def _keyword_score(query_tokens, text):
    tokens = set(_TOKEN_RE.findall(text.lower()))
    return len(query_tokens & tokens)


def retrieve(company_id, query, k=4):
    """The k most relevant knowledge chunks for this company, best first."""
    chunks = list(KnowledgeChunk.objects.filter(doc__company_id=company_id))
    if not chunks or not query.strip():
        return []
    query_embedding = embed_texts([query[:2000]]) if all(c.embedding for c in chunks) else None
    if query_embedding:
        vector = query_embedding[0]
        ranked = sorted(chunks, key=lambda c: _cosine(vector, c.embedding), reverse=True)
        return [c.text for c in ranked[:k]]
    query_tokens = set(_TOKEN_RE.findall(query.lower()))
    scored = [(c, _keyword_score(query_tokens, c.text)) for c in chunks]
    scored = [pair for pair in scored if pair[1] > 0]
    scored.sort(key=lambda pair: pair[1], reverse=True)
    return [c.text for c, _score in scored[:k]]
