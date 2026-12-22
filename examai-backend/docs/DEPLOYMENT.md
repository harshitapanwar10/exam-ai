# EXAMAI — database setup, migrations and production deployment

Target layout (adapt to your host): **Supabase** (PostgreSQL + private Storage) · **one Linux server** running nginx + gunicorn + a Celery worker + Celery beat + Redis ·
the **website** as static files on any static host · the **Android app** built separately (`examai-web/ANDROID.md`).
Use two DNS names with HTTPS certificates, e.g. `api.yourcompany.in` (backend) and `app.yourcompany.in` (website). The Android app needs the HTTPS API address too.

## 1. Database setup (first install)
1. Supabase → New project. Settings → Database: copy the **direct** connection string (port 5432) and the **pooler** string (port 6543).
2. SQL editor → run `supabase/storage_setup.sql` (creates the *private* `question-papers` bucket).
3. On the server, with the production environment loaded (section 3):
```bash
export DATABASE_URL="<DIRECT 5432 string>"        # migrations need the direct connection
python manage.py migrate
python manage.py seed_reference_data              # exam list; safe to re-run
python manage.py enable_rls                       # RLS on every table, revokes anon/authenticated API grants. Re-run after adding tables
python manage.py createsuperuser
python manage.py shell -c "from apps.accounts.models import User; u=User.objects.get(username='YOURNAME'); u.role='superuser'; u.save()"
```
4. Afterwards set `DATABASE_URL` to the **pooler** string and `DB_USE_POOLER=True` for the running web/worker processes.

## 2. Migrating an existing database (upgrade)
```bash
bash scripts/backup_db.sh                          # 1. ALWAYS take a dump first (Windows: scripts\backup_db.ps1)
python manage.py showmigrations | findstr "[ ]"    # 2. (Linux: | grep "\[ \]") what is pending
python manage.py migrate                           # 3. apply — direct connection
python manage.py enable_rls                        # 4. if new tables appeared
python manage.py check --deploy                    # 5. should report no issues
```
**Upgrading from the previous ZIP:** run `pip install -r requirements.txt` then `python manage.py migrate` — the upgraded SimpleJWT (5.5.1) ships migration `token_blacklist.0013`, which is pending on any database created before. `python manage.py doctor` lists pending migrations.
Rollback = restore the dump from step 1 (`bash scripts/restore_db.sh backups/<file>`), redeploy the previous code. This release adds migrations for mobile OTP, sessions, login events and
nullable e-mail/unique phone on `accounts`; they were exercised on a fresh database (the test-suite runs all migrations) but **not** against a large pre-existing production database — rehearse on a copy.

## 3. Environment variables (server only)
Required in production (the app **refuses to start** otherwise): `DJANGO_SETTINGS_MODULE=config.settings.prod`, `DJANGO_SECRET_KEY` (≥40 random chars),
`DJANGO_ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, `DATABASE_URL`. Needed for features (the site starts without them and shows a clear message): `SUPABASE_URL` + `SUPABASE_SERVICE_ROLE_KEY` (PDF storage), `MSG91_AUTH_KEY` + `MSG91_TEMPLATE_ID` (SMS sign-up). `REDIS_URL` is optional. Production refuses `STORAGE_BACKEND=local` and any `OTP_PROVIDER` except `msg91`.
Also set: `CORS_ALLOWED_ORIGINS=https://app.yourcompany.in,https://localhost,capacitor://localhost` (the last two are the Android WebView origins — required for the APK),
`CSRF_TRUSTED_ORIGINS`, `FRONTEND_URL`, `REDIS_URL`, e-mail settings, and the AI key if you use AI (`AI_PROVIDER`, `AI_API_KEY`). See `.env.example` for every variable and `docs/MSG91.md` for OTP.
Generate a secret: `python -c "import secrets;print(secrets.token_urlsafe(64))"`. Never commit `.env`; never put the service-role key or MSG91 key in the website/APK.

## 4. Run the processes (Ubuntu example)
```bash
sudo apt install -y python3-venv nginx redis-server tesseract-ocr tesseract-ocr-hin tesseract-ocr-eng postgresql-client
python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
python manage.py collectstatic --noinput
gunicorn config.wsgi:application --workers 3 --timeout 60 --bind 127.0.0.1:8000        # web  (systemd service)
celery -A config worker -l info --concurrency 2                                         # OCR/AI worker (systemd service)
celery -A config beat -l info                                                           # exactly ONE beat process (auto-submits expired tests)
```
nginx: terminate HTTPS (Let's Encrypt), `proxy_pass http://127.0.0.1:8000`, forward `X-Forwarded-Proto https`, `client_max_body_size 30m`.
**Recommended nginx hardening:** block or IP-restrict `location /admin/` (Django's built-in admin lives on the API host) and, if you do not want public API docs, `location /api/docs/` and `/api/schema/`.
Health check: `GET /api/v1/health/`.

## 5. Website
```bash
cd examai-web
VITE_API_URL=https://api.yourcompany.in npm run build      # Windows CMD:  set VITE_API_URL=https://api.yourcompany.in && npm run build
```
Upload `dist/` to a static host. Configure the host so unknown paths serve `index.html` (single-page app fallback). `VITE_API_URL` is public by design — it must contain **no secrets**.

## 6. Security checklist before go-live
- [ ] `python manage.py check --deploy` clean; HTTPS only; `DEBUG` cannot be enabled (prod forces `False`).
- [ ] `python manage.py otp_selftest` shows msg91 and a real handset received an SMS (`docs/MSG91.md`).
- [ ] `CORS_ALLOWED_ORIGINS` lists exact origins, never `*`.
- [ ] Super Admin accounts have long unique passwords; create staff with the narrowest role (Super Admin → Staff).
- [ ] Supabase bucket is private (no public policies); RLS enabled (`enable_rls`).
- [ ] Backups scheduled (cron `scripts/backup_db.sh`) **and** a restore rehearsed; Storage bucket copied separately.
- [ ] Rate limits left at defaults (the relaxed limits used by the E2E suite exist only in its throw-away server).
- [ ] `pip-audit -r requirements.txt` and `npm audit --omit=dev` re-run before each release (both reported 0 known issues on the delivery date).

## 7. Known limitations
See `README.md` §9 and the final delivery report: real MSG91 delivery, live Supabase Storage, live AI provider, Celery on real Redis under load, the PowerShell scripts and the APK build were **not** verified in the build environment.
