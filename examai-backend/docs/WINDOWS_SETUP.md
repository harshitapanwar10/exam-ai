# EXAMAI on Windows (CMD) — install and run for development

Everything below is typed in **Command Prompt (cmd.exe)**. The backend does **not** read a `.env` file by itself: variables must be set in the
window with `set NAME=value` (they last until that window closes) — or put them in a `setenv.cmd` file you `call` (template below).

## 1. Install once
| Program | Notes |
|---|---|
| Python 3.12 or newer (64-bit) | tick "Add python.exe to PATH" |
| PostgreSQL 15+ | remember the `postgres` password; or use your Supabase database instead |
| Node.js 20 LTS or newer | for the website / APK |
| Tesseract OCR with **Hindi** | Windows installer from the UB-Mannheim build; in the installer tick *Additional language data → Hindi*; add `C:\Program Files\Tesseract-OCR` to PATH |
| Git (optional) | |
| Android Studio (only for the APK) | see `examai-web\ANDROID.md` |

## 2. Database
```
"C:\Program Files\PostgreSQL\16\bin\psql" -U postgres -c "CREATE DATABASE examai;"
```
(or use your Supabase connection string as `DATABASE_URL`.)

## 3. Backend
```
cd examai-backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt

set DJANGO_SETTINGS_MODULE=config.settings.dev
set DJANGO_SECRET_KEY=dev-only-secret-key-change-me-0123456789
set DATABASE_URL=postgresql://postgres:YOUR_PASSWORD@localhost:5432/examai
set STORAGE_BACKEND=local
set OTP_PROVIDER=console
set CORS_ALLOWED_ORIGINS=http://localhost:5173

python manage.py migrate
python manage.py seed_reference_data
python manage.py createsuperuser
python manage.py runserver 127.0.0.1:8000
```
Dev mode: background jobs run inline (`CELERY_EAGER=true`), so Redis is **not** needed. OTP codes appear in the app (amber banner) and in this window — **no SMS is sent**.
Make your superuser an administrator for the Super Admin panel:
```
python manage.py shell -c "from apps.accounts.models import User; u=User.objects.get(username='YOURNAME'); u.role='superuser'; u.save()"
```
Handy: save the `set ...` lines above in `setenv.cmd` and run `call setenv.cmd` in each new window.

## 4. Website
Open a second CMD window:
```
cd examai-web
npm install
npm run dev
```
Open http://localhost:5173 . In development the website talks to the backend through Vite's proxy (`/api` → `127.0.0.1:8000`), so leave `VITE_API_URL` unset.
Super Admin panel: http://localhost:5173/admin (log in with the superuser).

## 5. Tests
```
cd examai-backend && .venv\Scripts\activate
set DJANGO_SETTINGS_MODULE=config.settings.test
set DATABASE_URL=postgresql://postgres:YOUR_PASSWORD@localhost:5432/examai_test
pytest -q
```
Browser end-to-end (needs the backend running against a scratch database, and `npm run build` + `npm run preview`):
```
cd examai-web
npm run build
start /b npm run preview
node e2e\run.mjs
```
(`e2e\README.md` explains the throw-away database and the test-only relaxed rate limits. Never relax limits in production.)

## 6. Backups on Windows
```
set DATABASE_URL=postgresql://postgres:YOUR_PASSWORD@localhost:5432/examai
powershell -ExecutionPolicy Bypass -File scripts\backup_db.ps1
powershell -ExecutionPolicy Bypass -File scripts\restore_db.ps1 -File backups\examai-YYYYMMDD-HHMMSS.dump
```
(needs `pg_dump`/`pg_restore` from the PostgreSQL install on PATH. The PowerShell scripts were written but not run on a Windows machine here.)

## 7. Common problems
* **"Internal Server Error" on any screen (for example "Send verification code")** — the real reason is printed in the CMD window that runs `runserver`. To find the usual causes automatically:
  ```
  python manage.py doctor
  ```
  It checks the settings module, database connection, **unapplied migrations**, cache, OTP provider, exam list and OCR, and tells you the fix. The most common cause is a skipped or outdated `python manage.py migrate` — run it again **every time** you install a new backend ZIP or `pip install -r requirements.txt` (the upgraded SimpleJWT adds one migration, `token_blacklist.0013`).
  Other causes: `DJANGO_SETTINGS_MODULE` not set to `config.settings.dev` in this CMD window (the other settings need Redis/production values), or a wrong `DATABASE_URL`.
* `tesseract is not installed` / Hindi missing → install Tesseract with the Hindi data and re-open CMD so PATH refreshes.
* `connection refused` → PostgreSQL service not running (`services.msc` → postgresql-x64-16).
* `CORS` errors in the browser → add the exact origin to `CORS_ALLOWED_ORIGINS` and restart the backend.
