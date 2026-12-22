# EXAMAI — fix "database error" and "Cannot reach the server"

I cannot see your Render or Supabase dashboards, so I could not read the real database error. What I did instead: checked the code line by line, reproduced the likely mistakes locally, and added **self-diagnosis** — after this update the health page tells you the exact problem in plain words.

## What I found in the code
| # | Finding | Effect |
|---|---|---|
| 1 | Your Start Command `gunicorn …` never runs `migrate`. | Even with a good connection the tables do not exist → registration fails. **Fixed by a new Start Command (below).** |
| 2 | `/` had no page. | The 404 you saw is harmless; `/` now answers with a small status message. |
| 3 | The health page hid the reason for a database error. | It now says e.g. `wrong_password` / `wrong_user_or_host` / `host_not_found` with a fix sentence (never shows secrets). |
| 4 | A broken `DATABASE_URL` (brackets `[ ]` left around the password, template text, unencoded `: / # ?`) gave an unreadable error or crashed. | Now a clear message in the Render **Logs**. |
| 5 | If `DATABASE_URL` is missing the app silently used `localhost` (always fails). | Production now refuses to start and says so. |
| 6 | "Cannot reach the server" is what a browser says when the API **refuses the website's address (CORS)**, is asleep, or the address is wrong. | The message now names the address it tried. The fix is setting `CORS_ALLOWED_ORIGINS` (below). |
| 7 | Plain Python on Render has no Tesseract OCR and no background worker. | Text PDFs can work with the stop-gap `CELERY_EAGER=True`; scanned papers/OCR need the Docker setup in `render.yaml` (do this after login works). |
Your database URL **format** itself (`postgres.<project-ref>` user, `aws-1-eu-west-2.pooler.supabase.com`, port 5432) matches what Supabase shows, and the code decodes `%40` correctly (tested with passwords containing `@ : / # [ ]`). `DB_USE_POOLER` is meant for the port-6543 pooler; with port 5432 you can leave it unset/False.

## About the error "Set DJANGO_SECRET_KEY to a long random value"

This is a safety check, not a bug. It means the variable `DJANGO_SECRET_KEY` is missing, or shorter than 40 characters, or starts with "insecure".

1. On your Windows computer open Command Prompt and run: `python -c "import secrets;print(secrets.token_urlsafe(50))"`
2. Copy the long text it prints. (No Python? Type 50+ random letters and numbers yourself, with no spaces.)
3. Render > `exam-ai` > Environment > Add `DJANGO_SECRET_KEY` = that text > Save. Never share it with anyone, not even me.

Since this update, the server lists **all** missing settings in one message in the Render logs, so you can fix them together in one go and redeploy once.

## Step 1 — Upload this update
Copy the files from `EXAMAI-fix-update.zip` (folders `examai-backend`, `examai-web`, and this file) over your repo folder (replace when asked) → GitHub Desktop → **Commit** → **Push origin**. Render redeploys by itself.

## Step 2 — Backend service (`exam-ai`) → Settings
* **Build Command:** `pip install -r requirements.txt`  (unchanged)
* **Start Command:** `sh docker/entrypoint.sh web`   ← new: runs migrations, security lock-down, exam list, first admin, then the server
* **Environment** (names are exact; secrets go only here, never in chat or GitHub):

| Name | Value |
|---|---|
| `DJANGO_SETTINGS_MODULE` | `config.settings.prod` |
| `DJANGO_SECRET_KEY` | a long random text (40+ characters) |
| `DJANGO_ALLOWED_HOSTS` | `exam-ai-x2ds.onrender.com` |
| `CORS_ALLOWED_ORIGINS` | your **website** address, e.g. `https://YOUR-SITE.onrender.com` (copy it from the static site's page; `https://`, no `/` at the end) |
| `CSRF_TRUSTED_ORIGINS` | `https://exam-ai-x2ds.onrender.com` |
| `FRONTEND_URL` | your website address (same as CORS) |
| `DATABASE_URL` | Supabase → **Connect → Session pooler** string, with your password put in place of `[YOUR-PASSWORD]` **and the square brackets removed** |
| `DB_SSL_REQUIRE` | `True` |
| `STORAGE_BACKEND` | `supabase` |
| `SUPABASE_URL` | `https://jmajairtxctszurvbxnq.supabase.co` |
| `SUPABASE_SERVICE_ROLE_KEY` | Supabase → Settings → API → *service_role* (secret) |
| `SUPABASE_STORAGE_BUCKET` | `question-papers` (create it with `examai-backend/supabase/storage_setup.sql` in Supabase SQL Editor) |
| `OTP_PROVIDER` | `msg91` |
| `MSG91_AUTH_KEY`, `MSG91_TEMPLATE_ID` | from MSG91 (required — production will not start without them) |
| `REDIS_URL` | the *Internal* URL of a Render **Key Value** (Redis) instance |
| `CELERY_EAGER` | `True` (temporary stop-gap: no worker yet) |
| `BOOTSTRAP_ADMIN_USERNAME`, `BOOTSTRAP_ADMIN_PASSWORD` | your Super Admin login (password 12+ characters); delete the password variable after first login |
Remove `DB_USE_POOLER` or set it to `False`. Special characters in the **password** inside `DATABASE_URL`: `@`→`%40`, `:`→`%3A`, `/`→`%2F`, `?`→`%3F`, `#`→`%23`, `%`→`%25`. (Easiest: reset the database password in Supabase to letters and numbers only.)
Click **Save → Manual Deploy → Deploy latest commit**.

## Step 3 — Read the health page
Open `https://exam-ai-x2ds.onrender.com/api/v1/health/` (free Render sleeps: the first load can take ~1 minute).
* `"status":"ok"` with database, migrations, cache all `ok` → go to Step 4.
* Otherwise it shows `database_problem` and a `hint`:

| `database_problem` | Do this |
|---|---|
| `database_url_not_set` | `DATABASE_URL` is missing on **this** service (check you edited the backend, not the website; check the name has no spaces) |
| `wrong_password` | In Supabase → Settings → Database → **Reset database password**, paste the new one into `DATABASE_URL` |
| `wrong_user_or_host` | Copy the whole string again from **Connect → Session pooler**; user must look like `postgres.jmajairtxctszurvbxnq` |
| `host_not_found` / `timeout` | Re-copy the host; make sure the Supabase project is **Active** (not paused) |
| `ssl` | Remove any `sslmode=` from the URL |
| `migrations: pending` | Use the new Start Command from Step 2 |
Still stuck? Render → backend → **Logs** → copy the lines around `health: database check failed` and `Database settings:` (they contain no passwords) and send them to me.

## Step 4 — Website (Static Site) → Settings
* Build: `npm install && npm run build`, Publish: `dist` (as you have).
* `VITE_API_URL` = `https://exam-ai-x2ds.onrender.com` (no `/` at the end).
* **Redirects/Rewrites** tab: add a **Rewrite**: source `/*` → destination `/index.html`.
* After any change to `VITE_API_URL`: **Manual Deploy → Clear build cache & deploy** (the address is baked in at build time).
* Hard-refresh the page (Ctrl+Shift+R) or open it in a private window.

## Step 5 — Registration
Open the website → Register → enter number. If you see "Cannot reach the server (exam-ai-x2ds.onrender.com)…": the backend is asleep (retry in a minute) or `CORS_ALLOWED_ORIGINS` does not exactly equal the website address. If you see "We could not send the SMS right now": the database/CORS are fine and MSG91 is the remaining step (check `MSG91_AUTH_KEY`, `MSG91_TEMPLATE_ID`, template/DLT approval, MSG91 balance). I have **not** verified real MSG91 delivery.

## Feature status (what is built and tested in the code — not yet proven on your Render)
Complete and covered by 355 automated tests + browser tests locally: registration with OTP, login, token refresh, logout/all devices, password reset, duplicate-number prevention, PDF upload, MCQ extraction (options A–E), timed tests with auto-submit, +/− marking (one-third negative), results, analytics, wrong-answer notebook, saved questions, leaderboards, admin dashboard, user/paper management, activity logs.
The older note that `ai_services`, `test_series`, `test_attempts`, `results`, `analytics`, `leaderboards`, `moderation` are empty is **out of date** — they are implemented and tested.
Not proven online yet: real SMS, Supabase file storage, OCR for scanned papers (needs the Docker/Blueprint setup), live AI answer identification (needs an AI provider key), the Android APK.
