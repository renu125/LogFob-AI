# LogFob AI — Upgrade and Verification Notes

## Issues found in the uploaded `compressed_files.zip`

1. The ZIP stored backend, scripts, frontend source, images, and tests as root-level files rather than the folders expected by Python package imports and Vite.
2. The included SQLite database snapshot had 0 order rows and 0 products (it had 12 supplier rows). It was not the populated database previously verified in the user's local environment.
3. The frontend `index.html` referenced previously generated, hash-named `/assets/...` bundles rather than the Vite source entry `/src/main.tsx`.
4. The frontend API default used `localhost`; the Flask server binds to IPv4 loopback. The default now uses `127.0.0.1`, and CORS allows both local frontend hostnames.
5. The earlier tests changed the SQLAlchemy URI after the app factory had initialized the DB. The app factory now accepts test configuration before DB initialization.
6. The importer now accepts a ZIP or CSV path, performs the historical order/customer replacement in one transaction, and defaults to the bundled privacy-reduced sample.

## Current bundled sample verification

The bundled `backend/data/LogFob_DataCo_Sample.zip` was inspected directly:

- 5,000 order-line rows
- 80 distinct products
- 3,486 distinct customer IDs before one-way hashing
- 3,969 distinct order IDs
- 20 selected transaction/product/customer-segment/shipping fields
- No email, password, first/last name, street, phone, latitude, or longitude columns

The importer hashes customer numeric keys before storing customer aggregates.

## Changes included

- Rebuilt the correct `backend/`, `frontend/`, `scripts/`, `tests/`, `data/`, and `docs/` folder structure.
- Rebuilt a source-mode Vite `index.html`.
- Added stable project-root `.env` loading and consistent SQLite path resolution.
- Added `/api/diagnostics/data` with aggregate row counts only.
- Extended `/api/health` to report whether DataCo rows are loaded.
- Made dashboard and extended-module fetching independent, so one failed endpoint does not block all other views.
- Updated import/seed scripts to use predictable project-relative paths.
- Added a 5,000-row importer re-import test.
- Excluded the stale SQLite DB and original full dataset archive from this ZIP. The project creates its DB on first import; the privacy-reduced sample is bundled.
- Preserved existing React app theme, CSS, logo, and module imagery.

## Verification performed in this build environment

- Python syntax compilation (`compileall`): passed.
- Sample archive structure and row-count validation: passed.
- Expected sample product/customer/order counts: passed.
- Direct PII-column exclusion check: passed.
- Vite source entry and frontend API base checks: passed.
- `package.json` / lockfile metadata check: passed.

## Verification not completed here

- Backend pytest execution: not run because Flask and Flask-SQLAlchemy are not installed in this build environment, and package installation could not reach the package index.
- Frontend production build: not run because npm dependency installation timed out in this build environment; package lock metadata is present and consistent with `package.json`.
- Gemini and Qdrant live integrations: not tested because no user credentials or external service access were supplied.

Run the backend and frontend test commands in `README.md` on the Windows laptop after installing dependencies. Do not treat external AI/RAG features as verified until tested with valid credentials.


## Authentication and operations added in this continuation

- First-run administrator setup is available only when the `user` table is empty.
- User passwords are stored with Werkzeug's password hash helpers. No plain-text password is saved.
- Login state is held in a 12-hour HttpOnly Flask session cookie.
- Business `/api/*` routes now require an authenticated session; health and first-run/auth routes remain available as needed.
- CORS allows credentialed requests only from configured local frontend origins. Keep the frontend and API on the same hostname (both `localhost` or both `127.0.0.1`) during local use. The API client now selects the matching localhost host automatically unless `VITE_API_URL` is explicitly configured.
- Supplier, customer and shipment searches have expanded search fields and Enter-key support. Shipment details are historical DataCo outcomes; no live GPS tracking is implied.
- Large visual assets are used for the login and logistics sections. Reveal animation now keeps sections visible even if an observer animation is not triggered.
