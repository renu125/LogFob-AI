"""Document RAG helpers: PDF/TXT text extraction, Gemini embeddings, Qdrant storage."""
import os
import time
import uuid
import hashlib
import logging
from pathlib import Path

from pypdf import PdfReader
from qdrant_client import QdrantClient, models
from google import genai

log = logging.getLogger(__name__)

EMBED_BATCH_SIZE = 50
UPSERT_BATCH_SIZE = 64
EMBED_RETRIES = 3


def _env(name):
    return (os.getenv(name) or "").strip()


def _clients():
    missing = [k for k in ("GEMINI_API_KEY", "QDRANT_URL", "QDRANT_API_KEY") if not _env(k)]
    if missing:
        raise RuntimeError("Document RAG requires these settings in the root .env: " + ", ".join(missing))
    return (
        QdrantClient(url=_env("QDRANT_URL"), api_key=_env("QDRANT_API_KEY"), timeout=60),
        genai.Client(api_key=_env("GEMINI_API_KEY")),
    )


def _collection_name():
    return _env("QDRANT_COLLECTION") or "logfob_documents"


def extract_text(path):
    if str(path).lower().endswith(".pdf"):
        reader = PdfReader(path)
        if reader.is_encrypted:
            # pypdf returns 0 (not an exception) when the empty password is wrong.
            try:
                ok = reader.decrypt("")
            except Exception:
                ok = 0
            if not ok:
                raise ValueError("Password-protected PDFs are not supported.")
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    else:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    text = " ".join(text.split())
    if not text.strip():
        raise ValueError("The document contains no extractable text (scanned/image-only PDFs need OCR).")
    return text


def chunks(text, size=1100, overlap=160):
    text = " ".join(text.split())
    if not text:
        return []
    result = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        result.append(text[start:end])
        if end == len(text):
            break
        start = end - overlap
    return result


def embed_many(client, texts):
    """Embed texts in batches (one API call per batch, not per chunk) with retry."""
    model = _env("GEMINI_EMBEDDING_MODEL") or "gemini-embedding-001"
    vectors = []
    for i in range(0, len(texts), EMBED_BATCH_SIZE):
        batch = texts[i:i + EMBED_BATCH_SIZE]
        for attempt in range(EMBED_RETRIES):
            try:
                response = client.models.embed_content(model=model, contents=batch)
                break
            except Exception:
                if attempt == EMBED_RETRIES - 1:
                    raise
                log.warning("Embedding batch failed (attempt %d); retrying", attempt + 1, exc_info=True)
                time.sleep(2 ** attempt)
        got = [e.values for e in (response.embeddings or [])]
        if len(got) != len(batch):
            raise RuntimeError(f"Gemini returned {len(got)} embeddings for {len(batch)} text chunks.")
        vectors.extend(got)
    return vectors


def embed(client, text):
    return embed_many(client, [text])[0]


def _collection_exists(q, collection):
    return collection in [c.name for c in q.get_collections().collections]


def _ensure_payload_index(q, collection):
    # Qdrant Cloud rejects filters on un-indexed payload fields; delete-by-sha256 needs this.
    try:
        q.create_payload_index(collection_name=collection, field_name="sha256",
                               field_schema=models.PayloadSchemaType.KEYWORD)
    except Exception:
        log.warning("Could not create payload index on 'sha256' for %s", collection, exc_info=True)


def _ensure_collection(q, collection, dimension):
    if not _collection_exists(q, collection):
        q.create_collection(collection_name=collection,
                            vectors_config=models.VectorParams(size=dimension, distance=models.Distance.COSINE))
    else:
        vectors = q.get_collection(collection).config.params.vectors
        existing = getattr(vectors, "size", None)
        if existing and existing != dimension:
            raise ValueError(
                f"Qdrant collection '{collection}' stores {existing}-dimension vectors but the embedding model "
                f"returns {dimension}. Use a new QDRANT_COLLECTION name or delete the old collection.")
    _ensure_payload_index(q, collection)


def delete_document_vectors(q, collection, sha):
    q.delete(collection_name=collection, points_selector=models.FilterSelector(
        filter=models.Filter(must=[models.FieldCondition(key="sha256", match=models.MatchValue(value=sha))])))


def store_document(path, filename):
    q, g = _clients()
    collection = _collection_name()
    text = extract_text(path)
    parts = chunks(text)
    if not parts:
        raise ValueError("No text chunks were created from this document.")
    digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    vectors = embed_many(g, parts)
    dimension = len(vectors[0])
    configured = _env("QDRANT_VECTOR_SIZE")
    if configured and configured.isdigit() and int(configured) != dimension:
        log.warning("QDRANT_VECTOR_SIZE=%s differs from the embedding size %d; using %d", configured, dimension, dimension)
    _ensure_collection(q, collection, dimension)
    delete_document_vectors(q, collection, digest)
    points = [
        models.PointStruct(id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"{digest}:{i}")), vector=vector,
                           payload={"text": part, "filename": filename, "chunk": i, "sha256": digest})
        for i, (part, vector) in enumerate(zip(parts, vectors))
    ]
    for i in range(0, len(points), UPSERT_BATCH_SIZE):
        q.upsert(collection_name=collection, points=points[i:i + UPSERT_BATCH_SIZE], wait=True)
    return {"filename": filename, "chunks": len(points), "sha256": digest, "status": "Indexed"}


def delete_document(filename, sha):
    q, _ = _clients()
    collection = _collection_name()
    if not _collection_exists(q, collection):
        return
    _ensure_payload_index(q, collection)
    delete_document_vectors(q, collection, sha)


def retrieve(question, limit=5):
    q, g = _clients()
    collection = _collection_name()
    if not _collection_exists(q, collection):
        return []
    vector = embed(g, question)
    _ensure_collection(q, collection, len(vector))
    found = q.query_points(collection_name=collection, query=vector, limit=limit, with_payload=True).points
    return [{"text": p.payload.get("text", ""), "filename": p.payload.get("filename", ""), "chunk": p.payload.get("chunk")}
            for p in found if p.payload]
