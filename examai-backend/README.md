# EXAMAI - Backend (Phase 1)

Django + Django REST Framework API for an AI-assisted online test-series platform for Rajasthan government exams
(RPSC, RSSB/RSMSSB, REET, CET, Patwar, LDC, Rajasthan Police, Computer Instructor, and any exam you add).

**Student journey:** upload a question paper (PDF, scanned PDF, JPG/PNG, several images) -> OCR + text extraction (Hindi + English)
-> MCQs, options and any answers printed in the paper are extracted -> optional AI answer generation with sources ->
one click creates a timed test -> attempt it (timer, question palette, mark-for-review, auto-save) -> server-side scoring
with negative marking -> history, analytics, leaderboards.

Backend only. No frontend is included (see "Connecting a website / APK").

---------------------------------------------------------------------------------------------------

## 1. What is in the box

| App | Responsibility |
|---|---|
| `accounts` | Users, roles (student / moderator / administrator / superuser), JWT login, e-mail verification, password reset, profile + leaderboard privacy |
| `examinations`, `subjects` | Exam / subject / topic taxonomy (seed with `manage.py seed_reference_data`) |
| `question_papers` | Upload validation, Supabase storage, Celery OCR/extraction pipeline, review/confirm, answer-key import |
| `questions` | Questions, options, answers, answer sources, correction history, saved questions, wrong-answer notebook, rule-based bilingual parser |
| `ai_services` | Provider adapters (Gemini / Anthropic / OpenAI-compatible), whole-paper answer generation job, study assistant, quotas, AI logs |
| `test_series` | Tests (from a paper, from the question bank, or hand-picked), marking scheme, publication + moderation rules, answer-release policy |
| `test_attempts` | Start/resume, auto-save, submit, server-side deadline, auto-submit task |
| `results` | Scoring, per-question breakdown, solutions, rescoring, rank/percentile |
| `analytics` | Overview, subject/topic accuracy, weak topics, history, improvement, comparison, readiness - from real results only |
| `leaderboards` | Overall / exam / test / weekly / monthly boards with fairness + privacy rules |
| `moderation` | Reports, test feedback, and the `/api/v1/admin/` APIs (users, papers, tests, reports, stats, AI logs, activity logs) |
| `notifications`, `core` | In-app notifications; storage, errors, permissions, throttles, audit log |

Interactive docs: **`/api/docs/`** (Swagger UI), schema at `/api/schema/`. The schema validates with **0 warnings** and a test keeps it that way.
Every endpoint lives under **`/api/v1/`**. Errors always look like `{"error": {"code", "message", "details"}}`.

---------------------------------------------------------------------------------------------------

## 2. Run it locally

> Windows (CMD) step-by-step: [docs/WINDOWS_SETUP.md](docs/WINDOWS_SETUP.md) · Production: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) · SMS/OTP: [docs/MSG91.md](docs/MSG91.md)
> Note: the app reads **environment variables only** (it does not load `.env` by itself) — export them or `set` them before running.

Requirements: Python 3.12+, PostgreSQL 15+, Tesseract OCR with the `eng` and `hin` language packs (`apt install tesseract-ocr tesseract-ocr-hin tesseract-ocr-eng`), Redis (only for real background processing).

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env                       # edit DATABASE_URL etc. For local work use config.settings.dev
export DJANGO_SETTINGS_MODULE=config.settings.dev
python manage.py migrate
python manage.py seed_reference_data       # default exam list (safe to re-run)
python manage.py createsuperuser
python manage.py runserver
# in other terminals (needs Redis):
celery -A config worker -l info            # OCR + AI jobs
celery -A config beat -l info              # auto-submits attempts whose time ran out
```
Dev settings send e-mail to the console and process Celery tasks inline when `CELERY_EAGER=true`.

### Tests
```bash
pytest                   # needs a reachable PostgreSQL (see config/settings/test.py: DATABASE_URL)
pytest -k attempts       # one area
```
**346 tests**, run against real PostgreSQL (never SQLite). They include real generated PDFs and images (English + Hindi) pushed
through real Tesseract, two-thread race tests for submit/start, and the Swagger validity check.

---------------------------------------------------------------------------------------------------

## 3. Supabase setup

1. Create a project. In **Settings -> Database** copy the connection string. Use the **pooler** URL (port 6543) as `DATABASE_URL` with `DB_USE_POOLER=True`; run migrations over the direct connection (5432).
2. In the SQL editor run `supabase/storage_setup.sql` - creates the **private** `question-papers` bucket with no public policies.
3. Put `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` in the **server** environment only. The service-role key must never reach a website or the APK; students only ever receive short-lived signed URLs (`SIGNED_URL_TTL_SECONDS`).
4. Run `python manage.py migrate`, then **`python manage.py enable_rls`**. Supabase exposes every table through its auto-generated REST API; this command turns on Row Level Security for all tables and revokes `anon`/`authenticated` grants so the API cannot be used to bypass Django. Re-run it after adding apps/tables.
5. Set `DJANGO_SETTINGS_MODULE=config.settings.prod`. Production refuses to start with a weak `DJANGO_SECRET_KEY` or with local-disk storage, forces HTTPS and secure cookies, and `manage.py check --deploy` is clean.

## 4. Deployment

```bash
python manage.py collectstatic --noinput
gunicorn config.wsgi:application --workers 3 --timeout 60 --bind 0.0.0.0:8000
celery -A config worker -l info --concurrency 2     # OCR is CPU heavy; size to your machine; install tesseract-ocr-hin there too
celery -A config beat -l info                        # exactly ONE beat process
```
Put gunicorn behind HTTPS (nginx / a platform router), serve `/static/` (Django admin) from nginx or object storage, and give the worker the same environment as the web process. Redis is the Celery broker (`REDIS_URL`).
Health check: `GET /api/v1/health/` (checks the database).

## 5. Backups

* **Database:** enable Supabase automatic backups (Pro plan: daily + point-in-time recovery). Independent copy: `pg_dump "$DIRECT_DATABASE_URL" --format=custom --no-owner -f examai-$(date +%F).dump`; restore with `pg_restore --clean --if-exists --no-owner -d "$TARGET_URL" examai-YYYY-MM-DD.dump`. Test a restore before you need it.
* **Files:** the `question-papers` bucket is not part of a database dump. Copy it periodically (Supabase dashboard export, or `rclone`/S3-compatible sync against the project's S3 endpoint).
* Keep `.env` / secrets in a password manager, not in the repo.

---------------------------------------------------------------------------------------------------

## 6. Rules the system enforces (and where they are tested)

**Answers are never silently trusted.** Statuses: *AI Suggested, Source Supported, Officially Verified, Needs Manual Verification, Disputed, Corrected*.
* The AI may answer `null` ("not sure") - that is stored as *Needs Manual Verification*. It is told never to guess.
* *Source Supported* needs a source URL that the provider's own search actually returned. Otherwise the answer stays *AI Suggested*.
* *Officially Verified* can only be set by a person with the verify permission, and only with an HTTPS reference on an official domain (`rpsc.rajasthan.gov.in`, `rssb.rajasthan.gov.in`, `rajasthan.gov.in`, `ncert.nic.in`). AI output can never reach it, and an uploader's key is at most *Source Supported*.
* The model's self-reported confidence is stored but is never used as proof of correctness. Every change to an answer is kept in a history table.

**Exam engine.** The deadline is fixed by the server at start (a small grace period covers network delay). Correct answers are never sent while a test is running; the AI helper is switched off during a test. One in-progress attempt per user/test is enforced by a database constraint; submit locks the row so a double click or two devices score exactly once. Late answers are rejected, expired attempts are auto-submitted (also by a periodic task), nothing can be edited after submission, and the score always comes from the saved answers - never from what the client claims. Marking is per test (e.g. +4 / -1). Questions with no usable answer are **void** (nobody gains or loses marks) and a result states how many were scored against unverified AI answers. Retake policy: unlimited / limited / once. Answers are released right away, after the test window, or manually.

**Public tests.** Private tests start immediately. A public test with unverified or void questions goes to a moderator first; a clean one publishes at once.

**Leaderboards.** First attempt per user per test only; public published tests only; the test creator, opted-out users (privacy setting), excluded users and implausibly fast attempts are not ranked; boards need a minimum number of tests. Nothing is cached - they are computed from real results.

**Security.** JWT access + rotating refresh with blacklist; suspended users lose access immediately; role/permission checks on every admin API; per-role AI quotas; rate limits on login, password reset, upload and AI; strict CORS; upload validation by content (magic bytes, size, page count, encrypted/active-content PDFs rejected, image pixel limits); users can only see their own papers, attempts, results, notebooks and notifications; every staff action is written to an audit log.

---------------------------------------------------------------------------------------------------

## 7. API map (all under `/api/v1/`)

| Group | Main endpoints |
|---|---|
| auth | `POST auth/register/ login/ logout/ token/refresh/ email/verify/ email/resend/ password/forgot/ password/reset/ password/change/` |
| users | `GET/PATCH users/me/`, `POST users/me/deactivate/` |
| examinations / subjects / topics | CRUD (read for everyone, write for taxonomy managers) |
| papers | `POST papers/` (multipart), `GET papers/{id}/status/ questions/ download-url/`, `POST papers/{id}/reprocess/ confirm/ answer-key/` |
| questions | list/filter/search, `PATCH`, `PUT {id}/options/`, `PUT {id}/answer/`, `POST {id}/verify/ dispute/ mark-duplicate/`, `GET {id}/history/`, `questions/saved/`, `questions/wrong-answers/` |
| ai | `POST ai/papers/{id}/generate-answers/`, `GET ai/jobs/ usage/`, `POST ai/ask/ explain-mcq/ explain-concept/ revision-notes/ similar-mcqs/ topic-questions/ recommend-topics/ analyze-mistakes/` |
| tests | CRUD, `POST tests/from-paper/ generate/`, `PUT {id}/questions/`, `GET {id}/validate/`, `POST {id}/publish/ unpublish/ release-answers/ bookmark/` |
| attempts | `POST attempts/start/`, `GET attempts/ {id}/ {id}/questions/`, `POST {id}/save/ submit/` |
| results | `GET results/ {attempt_id}/ {attempt_id}/solutions/`, `POST {attempt_id}/rescore/` |
| analytics | `overview/ subjects/ topics/ weak-topics/ history/ improvement/ compare/ readiness/` |
| leaderboards | `overall/ weekly/ monthly/ exam/{id}/ test/{id}/` |
| notifications, reports, feedback | `GET notifications/ unread-count/`, `POST notifications/mark-read/`, `POST reports/`, `POST feedback/` |
| admin | `admin/users/ papers/ tests/ reports/ ai-logs/ activity-logs/ stats/ leaderboard-exclusions/` |

List endpoints are paginated (`?page=`), and support filtering/search/ordering where it makes sense. The Django Admin at `/admin/` is the initial management UI.

## 8. Sample requests and responses (captured from a real run of the full journey)


### 1. Register and log in
```http
POST /api/v1/auth/login/
{
  "identifier": "ravi",
  "password": "***"
}
```
```json
{
  "access": "eyJhbGciOiJIUzI1NiIsInR5c...",
  "refresh": "eyJhbGciOiJIUzI1NiIsInR5c...",
  "user": {
    "id": "e9c93074-fefa-4faf-b442-e31b177c8c37",
    "username": "ravi",
    "email": "ravi@example.com",
    "full_name": "Ravi Sharma",
    "role": "student",
    "status": "active",
    "email_verified": false,
    "created_at": "2026-12-13T19:50:17.218578+05:30",
    "last_login": "2026-12-13T19:50:17.229862+05:30",
    "profile": {
      "bio": "",
      "preferred_language": "en",
      "target_examinations": [],
      "preparation_status": "beginner",
      "show_on_leaderboard": true,
      "display_name": ""
    }
  }
}
```
Send `Authorization: Bearer <access>` on every other call. Without it:
```json
{
  "error": {
    "code": "not_authenticated",
    "message": "Authentication credentials were not provided.",
    "details": null
  }
}
```

### 2. Upload a question paper (PDF / scanned PDF / JPG / PNG, multipart) - processing runs in Celery
```http
POST /api/v1/papers/        (multipart: title, files[, examination, subject, exam_year])
```
```json
{
  "id": "3664a164-4abb-4ba1-a47b-edd9bca6f739",
  "title": "REET Mock 2024",
  "original_filename": "reet.pdf",
  "file_format": "pdf",
  "file_size": 11602687,
  "examination": null,
  "subject": null,
  "exam_year": null,
  "is_previous_year": false,
  "status": "uploaded",
  "publication_status": "private",
  "rejection_reason": "",
  "progress_percent": 0,
  "current_step": "",
  "error_message": "",
  "page_count": 0,
  "extraction_method": "",
  "questions_found": 0,
  "questions_flagged": 0,
  "uploaded_by": "e9c93074-fefa-4faf-b442-e31b177c8c37",
  "uploaded_by_name": "Ravi Sharma",
  "created_at": "2026-12-13T19:50:17.408601+05:30",
  "processed_at": null
}
```
Poll `GET /api/v1/papers/{id}/status/` until `status` is `awaiting_verification`:
```json
{
  "id": "3664a164-4abb-4ba1-a47b-edd9bca6f739",
  "status": "awaiting_verification",
  "progress_percent": 100,
  "current_step": "Awaiting your review",
  "error_message": "",
  "warnings": [],
  "page_count": 1,
  "questions_found": 3,
  "questions_flagged": 0
}
```

### 3. Extracted questions (Hindi scanned PDF, via OCR)
```json
{
  "count": 3,
  "next": null,
  "previous": null,
  "results": [
    {
      "id": "6f570187-a3e6-4b3d-ac9d-d8b8af991308",
      "paper": "3664a164-4abb-4ba1-a47b-edd9bca6f739",
      "question_number": 1,
      "text_en": "",
      "text_hi": "राजस्थान की राजधानी क्या है?",
      "examination": null,
      "subject": null,
      "topic": null,
      "difficulty": "unknown",
      "question_type": "mcq",
      "has_figure": false,
      "source_page": 1,
      "flags": [],
      "is_duplicate": false,
      "is_incomplete": false,
      "verification_status": "unverified",
      "extraction_confidence": 0.9041666666666667,
      "origin": "paper",
      "options": [
        {
          "label": "A",
          "text_en": "",
          "text_hi": "जयपुर",
          "image_path": ""
        },
        {
          "label": "B",
          "text_en": "",
          "text_hi": "जोधपुर",
          "image_path": ""
        },
        {
          "label": "C",
          "text_en": "",
          "text_hi": "उदयपुर",
          "image_path": ""
        },
        {
          "label": "D",
          "text_en": "",
          "text_hi": "कोटा",
          "image_path": ""
        }
      ],
      "answer": null,
      "references": [],
      "created_at": "2026-12-13T19:50:18.163579+05:30"
    }
  ]
}
```

### 4. Answer key, test creation, publish
`POST /api/v1/papers/{id}/answer-key/` body `{"text": "1-A 2-A 3-A"}` -> `{
  "applied": [
    1,
    2,
    3
  ],
  "skipped": [],
  "official": false
}`

`POST /api/v1/tests/from-paper/` body `{
  "paper": "3664a164-4abb-4ba1-a47b-edd9bca6f739",
  "duration_minutes": 30,
  "marks_per_question": "2",
  "negative_marks_per_question": "0.5"
}` creates a draft; `POST /api/v1/tests/{id}/publish/` publishes it
(`report.summary` tells you how many questions are verified / unverified / void).

### 5. Take the test: start, questions (no answers are ever sent), save, submit
```json
{
  "id": "def9c69c-1c3d-4e12-b5ff-805fdc6ce932",
  "test": "86265e74-0ef5-4152-a5d3-db01c270205a",
  "test_title": "REET Mock 2024",
  "attempt_number": 1,
  "status": "in_progress",
  "started_at": "2026-12-13T19:50:18.263472+05:30",
  "deadline_at": "2026-12-13T20:20:18.263472+05:30",
  "submitted_at": null,
  "duration_minutes": 30,
  "question_count": 3,
  "remaining_seconds": 1799,
  "server_time": "2026-12-13T14:20:18.268448Z",
  "result_available": false,
  "resumed": false
}
```
```json
{
  "attempt": {
    "id": "def9c69c-1c3d-4e12-b5ff-805fdc6ce932",
    "test": "86265e74-0ef5-4152-a5d3-db01c270205a",
    "test_title": "REET Mock 2024",
    "attempt_number": 1,
    "status": "in_progress",
    "started_at": "2026-12-13T19:50:18.263472+05:30",
    "deadline_at": "2026-12-13T20:20:18.263472+05:30",
    "submitted_at": null,
    "duration_minutes": 30,
    "question_count": 3,
    "remaining_seconds": 1799,
    "result_available": false
  },
  "questions": [
    {
      "test_question": "644f325c-2c87-4229-a8f9-33a197ade4ae",
      "position": 1,
      "marks": 2.0,
      "negative_marks": 0.5,
      "question_type": "mcq",
      "text_en": "",
      "text_hi": "राजस्थान की राजधानी क्या है?",
      "has_figure": false,
      "options": [
        {
          "label": "A",
          "text_en": "",
          "text_hi": "जयपुर"
        },
        {
          "label": "B",
          "text_en": "",
          "text_hi": "जोधपुर"
        },
        {
          "label": "C",
          "text_en": "",
          "text_hi": "उदयपुर"
        },
        {
          "label": "D",
          "text_en": "",
          "text_hi": "कोटा"
        }
      ],
      "response": {
        "selected_option": null,
        "marked_for_review": false,
        "time_spent_seconds": 0
      }
    }
  ],
  "palette": [
    {
      "test_question": "644f325c-2c87-4229-a8f9-33a197ade4ae",
      "position": 1,
      "state": "not_visited"
    },
    {
      "test_question": "63ae9f59-0d41-41a7-802f-66675263f91b",
      "position": 2,
      "state": "not_visited"
    }
  ],
  "...": "remaining questions omitted"
}
```
`POST /api/v1/attempts/{id}/save/`:
```json
{
  "responses": [
    {
      "test_question": "644f325c-2c87-4229-a8f9-33a197ade4ae",
      "selected_option": "A"
    },
    {
      "test_question": "63ae9f59-0d41-41a7-802f-66675263f91b",
      "selected_option": "C",
      "marked_for_review": true
    }
  ]
}
```
Submitting twice is rejected: `{
  "error": {
    "code": "already_submitted",
    "message": "This attempt has already been submitted.",
    "details": null
  }
}`

### 6. Result (computed on the server)
```json
{
  "id": "e65f2ab2-49d9-416d-a1e7-15a783f88ece",
  "attempt": "def9c69c-1c3d-4e12-b5ff-805fdc6ce932",
  "test": "86265e74-0ef5-4152-a5d3-db01c270205a",
  "test_title": "REET Mock 2024",
  "attempt_number": 1,
  "score": "1.50",
  "max_score": "6.00",
  "total_marks": "6.00",
  "percentage": "25.00",
  "correct_count": 1,
  "incorrect_count": 1,
  "unanswered_count": 1,
  "void_count": 0,
  "unverified_count": 0,
  "accuracy": "50.00",
  "time_taken_seconds": 0,
  "submitted_at": "2026-12-13T19:50:18.292187+05:30",
  "auto_submitted": false,
  "version": 1,
  "rescored_at": null,
  "standing": {
    "rank": null,
    "participants": 0,
    "percentile": null
  },
  "answers_released": true,
  "subject_breakdown": [
    {
      "subject": "Unclassified",
      "correct": 1,
      "incorrect": 1,
      "unanswered": 1,
      "void": 0,
      "score": 1.5
    }
  ],
  "questions": [
    {
      "position": 1,
      "selected_option": "A",
      "correct_option": "A",
      "outcome": "correct",
      "marks": "2.00",
      "negative_marks": "0.50",
      "marks_awarded": "2.00",
      "answer_basis": "verified",
      "marked_for_review": false,
      "time_spent_seconds": 0,
      "subject": null,
      "topic": null
    },
    {
      "position": 2,
      "selected_option": "C",
      "correct_option": "A",
      "outcome": "incorrect",
      "marks": "2.00",
      "negative_marks": "0.50",
      "marks_awarded": "-0.50",
      "answer_basis": "verified",
      "marked_for_review": true,
      "time_spent_seconds": 0,
      "subject": null,
      "topic": null
    },
    "..."
  ]
}
```

---------------------------------------------------------------------------------------------------

## 9. Honest status: what was and was not verified

**Verified by automated tests in this repository** (real PostgreSQL, real Tesseract, real PyMuPDF):
registration/login/JWT/permissions for all four roles, file validation, PDF text extraction, **scanned-PDF and image OCR in English and Hindi**, bilingual question parsing (incl. OCR-misread option labels and garbled text layers), answers printed in a paper, answer verification rules, test generation/publication/moderation, attempts, timer expiry, grace period, auto-submit, negative marking, void/unverified scoring, duplicate/concurrent submission, results/rescoring, analytics, leaderboards, reports/feedback, admin APIs, notifications, and a warning-free OpenAPI schema.

**NOT verified - needs your credentials/infrastructure; code is written against the documented provider APIs and tested only with mocked HTTP:**
* **Live Supabase Storage** (REST contract tested with a mock) and a Supabase-hosted database / pooler.
* **Live AI providers** (Gemini / Anthropic / OpenAI-compatible): request shape and response parsing are unit-tested with recorded-format mocks; no real call was made. Quality of AI answers is unmeasured. Provider API formats change - recheck if a provider returns errors.
* **Celery with a real Redis broker** (tests run tasks eagerly); the beat schedule is configured but not observed running.
* **Real exam scans.** OCR was tested on generated pages with a clean font. Phone photos, skewed or noisy scans, tables, figures and legacy Hindi fonts (e.g. Kruti Dev, which looks like plain ASCII) will be less accurate; every extracted paper therefore goes through a review step (`confirm`) and low-confidence questions are flagged. Questions that rely on images/figures are flagged, not interpreted.
* Outgoing e-mail through a real SMTP server; load/performance under many simultaneous students.

**Known limits / not built:** payments (tests are free), a web/mobile frontend (Phase 2), image-based option text, automatic scraping of official answer keys (staff attach the official source manually), and per-student shuffling of questions.

## 10. Connecting a website / APK later
Any client (React, Flutter, Capacitor) only needs `API_BASE_URL`, the JWT pair from `auth/login/`, and the endpoints above. The attempt endpoints already provide what an exam screen needs: `remaining_seconds` + `server_time` (for the countdown), the question list, a palette with `not_visited / not_answered / answered / marked / answered_marked`, bulk auto-save and submit. Add the site's origin to `CORS_ALLOWED_ORIGINS`.


---

## Mobile registration, sessions and Super Admin (added)

**Registration (3 calls):** `POST auth/register/otp/send/ {phone}` -> SMS code (6 digits, 5 min expiry, 60 s resend
cool-down, 5 codes/hour/number, 20/hour/IP, 5 wrong tries then locked; only an HMAC of the code is stored) ->
`POST auth/register/otp/verify/ {phone, code}` returns a single-use `verification_token` (15 min) ->
`POST auth/register/ {verification_token, full_name, username, password, confirm_password, email?}`.
A number that is already registered is refused before any SMS is sent (409 `phone_already_registered`).

**Login** uses username (or email or mobile number) + password; no OTP. Passwords are hashed with Argon2id.
Access token 15 min, refresh token 7 days with rotation and blacklisting; each login creates a device session
(`GET auth/sessions/`, `DELETE auth/sessions/{id}/`, `POST auth/logout-all/`). Revoking a session, logging out, changing/resetting
the password or suspending the account kills live access tokens immediately. Failed and successful logins are recorded.
**Forgot password:** `password/forgot/ {phone}` (SMS code) or `{email}` (link), then `password/reset/`.
**Change mobile number:** `users/me/phone/send-otp/` then `users/me/phone/confirm/` (needs OTP).
**Anonymous upload** gets 401 "Please register or log in to upload your question paper and start your test."
**Dashboard summary:** `GET users/me/dashboard/` (own records only).

**Super Admin API** (`/api/v1/admin/`, roles administrator/superuser or moderators holding the permission):
`stats/` (totals, active users, daily/monthly registrations, failed logins), `users/?search=` (name, username, phone, email),
`users/{id}/overview/` (uploads, results, recent logins), `users/{id}/state/` (activate / suspend / role / permissions),
`DELETE users/{id}/ {confirm_username}` (administrators and superusers only; last superuser protected),
`users/export/` (CSV, formula-injection safe, audited), `papers/` (+`{id}/questions/`, DELETE), `tests/`, `results/`,
`login-history/`, `activity-logs/`, `reports/`, `ai-logs/`.
The Super Admin *screens* are Phase 2 (frontend); this is the complete API they will call. Django's own `/admin/` is also available.

**Backup / restore** (needs PostgreSQL client tools; on Windows install them from postgresql.org):
```
# Windows PowerShell                                           # Linux / macOS
$env:DATABASE_URL="postgresql://user:pass@host:5432/db"         DATABASE_URL=... ./scripts/backup_db.sh
.\scripts\backup_db.ps1                                         DATABASE_URL=... ./scripts/restore_db.sh backups/FILE.dump
.\scripts\restore_db.ps1 backups\FILE.dump
```
Use the Supabase *direct* connection string (port 5432) for dumps. Backups are written to `backups/` (git-ignored) with a SHA-256 checksum.
Run `python manage.py migrate` and `python manage.py enable_rls` after a restore into a fresh project.
The Bash round trip (dump -> restore into an empty database -> data present) was tested; the PowerShell versions were not run here.

**Not verified:** real SMS delivery through MSG91 (the request format follows MSG91's OTP API but no live call was made — test with your own key
and DLT template before launch), and the PowerShell scripts.
