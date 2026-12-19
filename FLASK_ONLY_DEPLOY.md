# Flask-only deployment (single Render Web Service)

The React/Vite UI is built into `frontend/dist` and served by Flask. The browser calls `/api/...` on the same origin in production. Local Vite development continues to call Flask on port 5000.

## Render settings

- Root Directory: leave blank (repository root)
- Build Command: `pip install -r backend/requirements.txt && cd frontend && npm ci && npm run build`
- Start Command: `gunicorn backend.app:app`

Keep Gemini and Qdrant credentials only in Render Environment. Set `DATABASE_URL` to the PostgreSQL connection URL for persistent production data. No `VITE_API_URL` is required for the production frontend.

The existing frontend design and application features are unchanged; only serving/routing and production API base configuration were adjusted.

## Google sign-in (Render)

1. Google Cloud Console → APIs & Services → Credentials → your **Web application** OAuth client.
   - **Authorized JavaScript origins:** `https://<your-service>.onrender.com` (no trailing `/`, no path). Add `http://localhost:5173` and `http://127.0.0.1:5173` for local development. No redirect URI is needed for the Google button.
   - OAuth consent screen in **Testing** mode: add every allowed email under *Test users*, otherwise Google blocks the sign-in. Changes can take a few minutes to apply.
2. Render → Environment (all three, same Client ID in the first two):
   ```
   GOOGLE_CLIENT_ID=<client id>.apps.googleusercontent.com
   VITE_GOOGLE_CLIENT_ID=<the same client id>
   GOOGLE_ALLOWED_EMAILS=you@gmail.com,teammate@gmail.com
   SESSION_COOKIE_SECURE=true
   ```
   `VITE_GOOGLE_CLIENT_ID` is read **while the frontend is built**, so after adding or changing it you must trigger a new deploy (Manual Deploy → Clear build cache & deploy). Without it the Google button is not shown.
3. Check `https://<your-service>.onrender.com/api/health`: `"google_auth_configured": true`.

If sign-in fails, the on-screen message now says why (client ID mismatch, expired token, clock skew, Google unreachable, email not allowed) and the full reason is in the Render logs.
