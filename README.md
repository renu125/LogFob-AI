# LogFob AI — Logistics & Supply Chain Intelligence

This is the existing LogFob AI project, reorganized into its required backend, frontend, scripts, data, and documentation folders. The existing theme, logo, font choices, modules, and application source are retained.

The bundled `backend/data/LogFob_DataCo_Sample.zip` is a privacy-reduced sample containing 5,000 historical order-line rows. The importer hashes the sample's customer numeric keys before storing pseudonymous customer aggregates. It does not import names, emails, passwords, street addresses, phone numbers, or exact coordinates.

Historical DataCo order/shipping records are not live inventory or GPS data. Inventory and supplier examples are synthetic demo data and are kept separately labelled.

## Prerequisites

- Windows 10/11
- Python 3.10 or newer (Python 3.11 recommended)
- Node.js 18 or newer and npm
- VS Code (recommended)

## 1. Open the project

Extract the ZIP. Open the `LogFob-AI` folder (the folder containing `backend`, `frontend`, `scripts`, and `README.md`) in VS Code.

## 2. Backend setup (PowerShell)

Run these commands from the project root:

```powershell
py --version
py -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
py -m pip install --upgrade pip
pip install -r backend\requirements.txt
```

The execution-policy command only permits script activation for the current PowerShell process. The following `Activate.ps1` command actually activates the environment.

## 3. Configure environment

Optional for basic local use:

```powershell
Copy-Item .env.example .env
```

The default SQLite database is `backend\logfob.db`. The Flask app and all import scripts use the same absolute database location by default, irrespective of the terminal's current folder.

Do not put Gemini or Qdrant API keys in any frontend environment file. Keep them only in the root `.env` file.

## 4. Import DataCo sample

From the project root, with `.venv` activated:

```powershell
py -m scripts.import_dataco
```

The default importer uses `backend\data\LogFob_DataCo_Sample.zip`. Successful output should report approximately:

- `rows_imported`: 5000
- `products`: 80 (the product count in this bundled sample)
- `pseudonymous_customers`: number of unique sample customer keys
- `pii_fields_excluded`: true
- `customer_identifiers_hashed`: true

Re-running the import replaces historical order/customer aggregates from the selected source while preserving manually maintained stock balances and demo supplier/inventory records.

To import a different DataCo ZIP or CSV:

```powershell
py -m scripts.import_dataco --archive "C:\path\to\your\DataCo.zip"
```

Or set `DATACO_ZIP` in the root `.env` file. A DataCo ZIP must contain a file named `DataCoSupplyChainDataset.csv`.

## 5. Seed clearly labelled demo inventory and suppliers

```powershell
py -m scripts.seed_demo_data
```

This imports the sample records from `data\demo_inventory.csv` and `data\demo_suppliers.csv`. These are synthetic records, not genuine supplier or live warehouse data. The seed operation is designed to skip records already present.

## 6. Verify the data

Start the backend as shown below, then open these URLs in a browser:

- `http://127.0.0.1:5000/api/health`
- `http://127.0.0.1:5000/api/diagnostics/data`
- `http://127.0.0.1:5000/api/dashboard`

The diagnostics endpoint returns aggregate row counts only; it does not reveal file paths or customer identifiers.

## 7. Start the Flask backend

Open VS Code Terminal 1 in the project root:

```powershell
.\.venv\Scripts\Activate.ps1
py -m backend.app
```

Backend base URL: `http://127.0.0.1:5000`

Keep this terminal running.

## 8. Start the React frontend

Open VS Code Terminal 2:

```powershell
cd frontend
npm ci
npm run dev
```

Open the local URL shown by Vite, normally `http://127.0.0.1:5173`.

Frontend API URL automatically uses the same hostname as the page (`localhost` or `127.0.0.1`) to keep the login session cookie on the same host. For local development, leave `VITE_API_URL` blank in `frontend\.env`; if you change it, restart Vite. Always use the same browser hostname for the frontend during a session.

## 9. Build and test

Frontend production build:

```powershell
cd frontend
npm run build
```

Backend tests (from the project root, with the virtual environment activated):

```powershell
cd ..
py -m pytest -q
```

Backend source syntax check:

```powershell
py -m compileall backend scripts tests
```

## 10. First login and account security

On the first launch, open the frontend URL. LogFob AI displays a one-time administrator setup screen. Choose a username (3–40 characters using letters, numbers, dot, underscore or hyphen) and a strong password of at least 12 characters. The first administrator account is created in the local SQLite database and is automatically signed in. After that, the setup endpoint closes; use the login screen for subsequent visits. There is no public registration page.

The backend stores only a Werkzeug password hash, not the plain-text password. Sessions use an HttpOnly cookie and the API requires an authenticated session for business data routes. Use the Sign out control in the top header to end the session. Local HTTP development uses `SESSION_COOKIE_SECURE=false` and `SameSite=Lax`. Do not mix `localhost` and `127.0.0.1` between the frontend and API. For deployment beyond localhost, set a long random `SECRET_KEY`, HTTPS, and `SESSION_COOKIE_SECURE=true`; do not use the development setup on a public network without these settings.

## 11. Google sign-in setup

Google sign-in is optional. To enable it:

1. In Google Cloud Console, create an OAuth 2.0 Client ID with application type **Web application**.
2. Add your local frontend origin (normally `http://localhost:5173` and `http://127.0.0.1:5173`) to **Authorized JavaScript origins**.
3. Copy the same Client ID into the root `.env` as `GOOGLE_CLIENT_ID` and into `frontend/.env` as `VITE_GOOGLE_CLIENT_ID`.
4. Add the exact Google account email(s) allowed to access this private workspace to root `.env` as a comma-separated `GOOGLE_ALLOWED_EMAILS` list.
5. Install the added backend dependency with `pip install -r backend\\requirements.txt`, then restart Flask and Vite.

The backend verifies Google's signed ID token and checks the verified email against `GOOGLE_ALLOWED_EMAILS`. Do not publish the allowlist or OAuth client secret (this implementation does not require a client secret). Google sign-in is not available until both Client ID values and the email allowlist are configured. Existing username/password login remains available.

## 12. Gemini assistant and Qdrant RAG

For Gemini chat, set `GEMINI_API_KEY` and optionally `GEMINI_MODEL` in the root `.env`.

For document RAG, also configure `QDRANT_URL`, `QDRANT_API_KEY`, `QDRANT_COLLECTION`, and `QDRANT_VECTOR_SIZE`. Start the app, open the Documents module, and upload supported text-based PDF or UTF-8 TXT knowledge files. Sample knowledge documents are in `docs\sample-knowledge`; they are sample content, not official company policy.

External Gemini/Qdrant calls require valid credentials and network access. They cannot be considered verified merely because the frontend or backend starts.

## Troubleshooting

### PowerShell activation is blocked

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

### `vite` is not recognized

Run `npm ci` from the `frontend` folder, then `npm run dev`.

### Frontend says “Failed to fetch”

1. Confirm Flask is running in Terminal 1.
2. Open `http://127.0.0.1:5000/api/health`.
3. Confirm frontend `VITE_API_URL` is `http://127.0.0.1:5000/api` if set.
4. Restart Vite after changing a frontend `.env` file.

### Dashboard shows zero orders

Run this from the project root:

```powershell
py -m scripts.import_dataco
```

Then restart Flask and refresh the browser. Check `/api/diagnostics/data` for imported row counts.

### Database was imported into a different file

The default database path is `backend\logfob.db`. The app and scripts now resolve the same path through `backend\config.py`. If you have an older populated database elsewhere, back it up before changing `DATABASE_URL`; do not delete it.

### Gemini or Qdrant is unavailable

Check the `.env` values, credentials, model/collection configuration, internet connectivity, and provider quota. Basic dashboard, orders, products, inventory, reports, and forecast data do not require Gemini or Qdrant.

## Project structure

```text
LogFob-AI/
  backend/                 Flask API, models, analytics, AI/RAG services
    data/                  DataCo sample archive
    uploads/               Uploaded documents (not source-controlled)
  data/                    Clearly labelled demo inventory/supplier CSVs
  docs/                    Sample knowledge documents and logo previews
  frontend/                React + TypeScript + Vite application
    public/                Logo and logistics image assets
    src/                   App, API client, styles, entry point
  scripts/                 Data import, demo seed, ML scripts
  tests/                   Backend API tests
  .env.example
  .gitignore
  README.md
```


See `RAG_SETUP_REQUIRED.md` for the required Gemini and Qdrant credentials and upload verification steps.
