# LogFob AI repair notes

## Changes in this build

1. **Local login session persistence**
   - The frontend now derives its local API hostname from the hostname used to open the website.
   - This prevents mixing `localhost` and `127.0.0.1`, which are separate cookie hosts.
   - `credentials: "include"` is now applied after caller options so a request cannot accidentally override it.

2. **Post-login verification**
   - Username/password, first-run setup, and Google sign-in now check `/api/auth/status` after authentication.
   - The workspace opens only after the backend confirms that the browser session is active.
   - If the cookie is not persisted, the login screen displays a clear error instead of opening a workspace that produces repeated 401 responses.

3. **Backend requirements file**
   - Removed a stray literal `\\n` from the final `google-auth` requirement entry. It could make pip reject the dependency line.

4. **Configuration guidance**
   - Added the local HTTP `SESSION_COOKIE_SECURE=false` setting to `.env.example`.
   - Updated the README to explain same-host local development and cookie requirements.

## Validation status

- Python source compilation: passed (`compileall`).
- JSON syntax for frontend package files: checked.
- Backend pytest suite: not executed in this environment because Flask is not installed here.
- Frontend production build: not completed because `npm ci` could not finish downloading dependencies in this environment; the subsequent build therefore reported missing React/Vite packages. Run `npm ci` in the project environment before `npm run build`.
- Google sign-in still requires the user's own matching OAuth Client ID and allowed email in the root `.env`; external Google credentials cannot be tested from this ZIP alone.
- Gemini and Qdrant features require valid backend credentials and network access.

## Latest fix: chatbot works without a Gemini key
- `/api/chat` used to return HTTP 503 when `GEMINI_API_KEY` was empty (or when Gemini failed), so the chatbot-first screen showed only an error.
- It now answers from the app's own validated data (stock, delivery risk, top products, suppliers, purchase orders, customer segments, countries, demand forecast) and adds a warning telling you to set the key for full AI answers. Same JSON shape, so the frontend is unchanged.
- Gemini context now lists products that have stock entered first (the old alphabetical limit hid them).
- Frontend (`frontend/`) was not modified. Backend tests: 12 passed. Frontend build: passed.

## Latest fix: RAG / document upload hardening (backend only)
- `backend/rag.py`: Qdrant Cloud rejects filters on un-indexed fields, so the delete-by-`sha256` step in every upload could fail. A keyword payload index on `sha256` is now created automatically.
- The Qdrant vector size is now taken from the embedding the Gemini model actually returns (not only `QDRANT_VECTOR_SIZE`). If an existing collection has a different size, you get a clear message instead of an opaque Qdrant error.
- Chunks are embedded in batches (1 call per 50 chunks instead of 1 per chunk) with retry/backoff, and upserted in batches. Large PDFs are much faster and less likely to hit rate limits.
- Password-protected PDFs are now detected correctly (pypdf returns 0 for a wrong password instead of raising).
- `retrieve()` / `delete_document()` no longer create an empty collection as a side effect when none exists.
- `backend/app.py`: upload errors now tell you what is wrong (missing settings -> 503, bad/encrypted/empty document or vector-size mismatch -> 422) instead of one generic message; chat/retrieval failures are logged with a traceback; `/api/health` reports `rag_configured` (true/false only, no secrets).
- `backend/services.py`: the local fallback chat no longer prints "on-time rate None%" when no data is imported.
- `backend/requirements.txt`: `qdrant-client>=1.10` (`query_points` does not exist in 1.9).
- New `tests/test_rag.py` (10 tests: batching, de-duplication, retrieval, delete, size mismatch, encrypted PDF, API upload/chat/delete flow). Total: 23 backend tests passing.
- Frontend (`frontend/`) was not modified. It still builds cleanly (`npm ci && npm run build`).

## Google authentication fixes (backend only)
- `/api/auth/google` returned the same generic "could not be verified" message for every failure and logged nothing. It now returns a specific message (Client ID mismatch, expired token, clock skew, Google unreachable -> 503, invalid issuer/signature -> 401) and logs the real reason.
- Wrong-issuer tokens raised `GoogleAuthError`, which the route did not catch (would have been a 500); now handled as 401.
- 10 s clock-skew tolerance, and an 8 s timeout when fetching Google's certificates (the library default of 120 s outlives gunicorn's 30 s worker timeout).
- `.env.example` placeholders (`your-...`), surrounding quotes and spaces in `GOOGLE_CLIENT_ID` / `GOOGLE_ALLOWED_EMAILS` are handled; placeholders count as "not configured" (503 with a clear message).
- `/api/health` reports `google_auth_configured` (true/false only).
- `requirements.txt`: `google-auth[requests]` and `requests` listed explicitly (the verification code imports `requests`).
- New `tests/test_google_auth.py`: 18 tests using real RS256-signed tokens (valid, forged signature, wrong issuer/audience, expired, clock skew, allow-list, unverified email, account linking, session cookie works, Google unreachable). Total: 41 backend tests passing.
- Frontend not modified.
