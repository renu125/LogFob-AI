import uuid
import hashlib
from pathlib import Path
from flask import Blueprint, jsonify, request, current_app
from werkzeug.utils import secure_filename
from .common import db, Document, sibling, error, _upload_folder

bp = Blueprint("documents", __name__)

@bp.get("/api/documents")
def documents():
    return jsonify([{"id":d.id,"filename":d.filename,"file_size":d.file_size,"chunks":d.chunk_count,
        "status":d.status,"created_at":d.created_at.isoformat()} for d in Document.query.order_by(Document.created_at.desc()).all()])

@bp.post("/api/documents")
def upload_document():
    f=request.files.get("file")
    if not f or not f.filename: return error("Choose a PDF or TXT file.",400)
    filename=secure_filename(f.filename)
    if not filename: return error("The filename is not valid.",400)
    ext=Path(filename).suffix.lower()
    if ext not in (".pdf",".txt"): return error("Only PDF and TXT files are supported.",400)
    content=f.read()
    if not content: return error("The selected document is empty.",400)
    if len(content)>15*1024*1024: return error("File exceeds the 15 MB upload limit.",413)
    if ext==".pdf" and not content.lstrip().startswith(b"%PDF-"):
        return error("The uploaded file does not have a valid PDF signature.",400)
    if ext==".txt":
        try: content.decode("utf-8")
        except UnicodeDecodeError: return error("TXT documents must use UTF-8 text encoding.",400)
    digest=hashlib.sha256(content).hexdigest()
    existing=Document.query.filter_by(sha256=digest).first()
    if existing: return jsonify({"error":"This exact document has already been uploaded.","document_id":existing.id}),409
    folder=_upload_folder()
    stored=f"{uuid.uuid4().hex}{ext}"; path=folder/stored; path.write_bytes(content)
    try:
        store_document=sibling("rag").store_document
        result=store_document(str(path),filename)
        doc=Document(filename=filename,stored_name=stored,sha256=digest,file_size=len(content),chunk_count=result["chunks"],status="Indexed")
        db.session.add(doc); db.session.commit()
        return jsonify({"id":doc.id,"filename":filename,"chunks":doc.chunk_count,"status":doc.status}),201
    except Exception as exc:
        # Full traceback goes to the Flask terminal; the browser only gets a safe message.
        current_app.logger.exception("Document indexing failed for %s: %s", filename, exc)
        db.session.rollback()
        try:
            path.unlink(missing_ok=True)
        except Exception:
            current_app.logger.exception("Could not remove failed upload file: %s", path.name)
        if isinstance(exc, ValueError):
            # Our own validation messages (no text, encrypted PDF, vector-size mismatch).
            return error(str(exc),422)
        if isinstance(exc, RuntimeError):
            # Our own messages: missing settings or an unexpected embedding response.
            return error(str(exc),503)
        return jsonify({
            "error": f"Document indexing failed ({type(exc).__name__}). Check the Flask terminal for the detailed "
                     "error and confirm GEMINI_API_KEY, QDRANT_URL and QDRANT_API_KEY are correct."
        }), 503

@bp.delete("/api/documents/<int:docid>")
def remove_document(docid):
    doc=Document.query.get_or_404(docid); path=_upload_folder()/doc.stored_name
    try:
        delete_document=sibling("rag").delete_document
        delete_document(doc.filename,doc.sha256)
        path.unlink(missing_ok=True)
        db.session.delete(doc); db.session.commit()
        return jsonify({"deleted":True})
    except Exception:
        db.session.rollback()
        return error("Document could not be removed from the document index. Check Qdrant connectivity.",503)
