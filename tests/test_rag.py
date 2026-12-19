import io
import math
import os
import tempfile
import zlib

import pytest
from pypdf import PdfWriter
from qdrant_client import QdrantClient

from backend import rag
from backend.app import create_app
from backend.models import db

DIM = 32


def _vec(text, dim=DIM):
    v = [0.0] * dim
    for word in text.lower().split():
        v[zlib.crc32(word.encode()) % dim] += 1.0
    norm = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / norm for x in v]


class _Emb:
    def __init__(self, values):
        self.values = values


class FakeGenai:
    """Stands in for google.genai.Client (embeddings + generation)."""
    def __init__(self, dim=DIM):
        self.dim = dim
        self.embed_calls = 0
        self.models = self

    def embed_content(self, model, contents):
        self.embed_calls += 1
        items = contents if isinstance(contents, list) else [contents]
        return type("R", (), {"embeddings": [_Emb(_vec(t, self.dim)) for t in items]})()

    def generate_content(self, model, contents):
        return type("R", (), {"text": "Grounded answer from documents."})()


@pytest.fixture()
def fake_services(monkeypatch):
    qdrant = QdrantClient(":memory:")
    gen = FakeGenai()
    monkeypatch.setattr(rag, "_clients", lambda: (qdrant, gen))
    monkeypatch.setattr(rag.time, "sleep", lambda s: None)
    monkeypatch.setenv("QDRANT_COLLECTION", "test_docs")
    return qdrant, gen


def _txt(tmp_path, name, body):
    p = tmp_path / name
    p.write_text(body, encoding="utf-8")
    return str(p)


def test_store_batches_embeddings_and_indexes_chunks(tmp_path, fake_services):
    qdrant, gen = fake_services
    body = " ".join(f"word{i}" for i in range(1200))  # several chunks
    result = rag.store_document(_txt(tmp_path, "a.txt", body), "a.txt")
    assert result["chunks"] > 2 and result["status"] == "Indexed"
    assert qdrant.count("test_docs").count == result["chunks"]
    assert gen.embed_calls == 1  # one batched call, not one per chunk


def test_restore_same_document_does_not_duplicate(tmp_path, fake_services):
    qdrant, _ = fake_services
    path = _txt(tmp_path, "a.txt", "pallet racking safety inspection " * 80)
    first = rag.store_document(path, "a.txt")
    second = rag.store_document(path, "a.txt")
    assert first["chunks"] == second["chunks"]
    assert qdrant.count("test_docs").count == first["chunks"]


def test_retrieve_returns_relevant_chunk_and_delete_removes_it(tmp_path, fake_services):
    qdrant, _ = fake_services
    r1 = rag.store_document(_txt(tmp_path, "ship.txt", "container customs clearance freight forwarder"), "ship.txt")
    rag.store_document(_txt(tmp_path, "hr.txt", "holiday leave payroll onboarding"), "hr.txt")
    hits = rag.retrieve("customs freight clearance", limit=1)
    assert hits and hits[0]["filename"] == "ship.txt"
    rag.delete_document("ship.txt", r1["sha256"])
    assert all(h["filename"] != "ship.txt" for h in rag.retrieve("customs freight clearance", limit=5))


def test_retrieve_on_missing_collection_is_empty(fake_services):
    assert rag.retrieve("anything") == []


def test_vector_size_mismatch_gives_clear_error(tmp_path, fake_services, monkeypatch):
    rag.store_document(_txt(tmp_path, "a.txt", "alpha beta gamma"), "a.txt")
    monkeypatch.setattr(rag, "_clients", lambda: (fake_services[0], FakeGenai(dim=16)))
    with pytest.raises(ValueError, match="dimension"):
        rag.store_document(_txt(tmp_path, "b.txt", "delta epsilon"), "b.txt")


def test_empty_text_and_encrypted_pdf_rejected(tmp_path):
    with pytest.raises(ValueError, match="no extractable text"):
        rag.extract_text(_txt(tmp_path, "blank.txt", "   \n  "))
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.encrypt("secret")
    pdf = tmp_path / "locked.pdf"
    with open(pdf, "wb") as fh:
        writer.write(fh)
    with pytest.raises(ValueError, match="Password-protected"):
        rag.extract_text(str(pdf))


def test_missing_settings_message(monkeypatch):
    for k in ("GEMINI_API_KEY", "QDRANT_URL", "QDRANT_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY, QDRANT_URL, QDRANT_API_KEY"):
        rag._clients()


@pytest.fixture()
def client():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///" + path.replace("\\", "/")})
    with app.app_context():
        db.drop_all()
        db.create_all()
    with app.test_client() as c:
        assert c.post("/api/auth/setup", json={"username": "admin", "password": "Test-Only-Password-123!"}).status_code == 201
        yield c
    with app.app_context():
        db.session.remove()
        db.drop_all()
    os.unlink(path)


def _upload(client, name, data):
    return client.post("/api/documents", data={"file": (io.BytesIO(data), name)}, content_type="multipart/form-data")


def test_api_upload_without_credentials_names_missing_settings(client, monkeypatch):
    for k in ("GEMINI_API_KEY", "QDRANT_URL", "QDRANT_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    r = _upload(client, "a.txt", b"hello logistics")
    assert r.status_code == 503
    assert "QDRANT_URL" in r.get_json()["error"]
    assert client.get("/api/documents").json == []  # nothing half-saved
    assert client.get("/api/health").json["rag_configured"] is False


def test_api_upload_chat_delete_flow(client, fake_services, monkeypatch):
    r = _upload(client, "guide.txt", b"Receiving dock procedure: inspect pallets and log damage on arrival.")
    assert r.status_code == 201, r.get_json()
    docs = client.get("/api/documents").json
    assert len(docs) == 1 and docs[0]["status"] == "Indexed"
    assert _upload(client, "guide.txt", b"Receiving dock procedure: inspect pallets and log damage on arrival.").status_code == 409

    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    import google.genai as genai
    monkeypatch.setattr(genai, "Client", lambda api_key=None: fake_services[1])
    chat = client.post("/api/chat", json={"message": "receiving dock pallets damage"})
    body = chat.get_json()
    assert chat.status_code == 200 and body["answer"]
    assert body["sources"] and body["sources"][0]["filename"] == "guide.txt"

    assert client.delete(f"/api/documents/{docs[0]['id']}").status_code == 200
    assert client.get("/api/documents").json == []
    assert fake_services[0].count("test_docs").count == 0


def test_api_encrypted_pdf_returns_422(client, fake_services):
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.encrypt("secret")
    buf = io.BytesIO()
    writer.write(buf)
    r = _upload(client, "locked.pdf", buf.getvalue())
    assert r.status_code == 422 and "Password-protected" in r.get_json()["error"]
    assert client.get("/api/documents").json == []
