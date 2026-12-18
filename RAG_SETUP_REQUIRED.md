# LogFob AI — RAG document upload setup

The uploaded project ZIP had these required RAG settings empty in its root `.env`:
- `GEMINI_API_KEY`
- `QDRANT_URL`
- `QDRANT_API_KEY`

When these values are empty, `backend/rag.py` intentionally stops before creating embeddings or storing vectors. This is why uploaded PDFs do not appear as Qdrant points.

## Configure the credentials

1. Open the project root (the folder containing `backend`, `frontend`, and `.env.example`).
2. If `.env` does not exist, copy the template:
   ```powershell
   Copy-Item .env.example .env
   ```
3. Open the root `.env` and fill in your own values:
   ```env
   GEMINI_API_KEY=your_Gemini_API_key
   GEMINI_EMBEDDING_MODEL=gemini-embedding-001

   QDRANT_URL=https://your-cluster-address
   QDRANT_API_KEY=your_Qdrant_API_key
   QDRANT_COLLECTION=logfob_documents
   QDRANT_VECTOR_SIZE=3072
   ```
4. Save `.env`, stop the Flask server with Ctrl+C, then restart from the project root:
   ```powershell
   py -m backend.app
   ```
5. Sign in to LogFob, upload a text-based PDF, and check the Flask terminal.
6. Open Qdrant Cloud → Collections → `logfob_documents` → Points. The point count should increase after a successful upload.

## Important checks

- Use a Gemini API key that has access to the configured embedding model.
- Use the Qdrant cluster URL and API key from the same Qdrant Cloud cluster.
- Keep the Gemini and Qdrant credentials only in the root `.env`, never in `frontend/.env`.
- Do not share `.env` or commit it to Git.
- Scanned/image-only PDFs may have no extractable text. This project currently uses text extraction, not OCR.
- If upload still fails, copy the full traceback printed in the Flask terminal. Do not share API keys or `.env` values.

## What this repair changes

The document upload route now logs the complete exception and traceback to the Flask terminal while keeping the browser error response free of secrets. It also points to the three required configuration variables. It does not fabricate credentials or claim that a cloud upload was tested.
