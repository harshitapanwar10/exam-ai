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

## Copy the settings from the old service to `exam-ai-ocr`
A new Render service starts with **empty** settings. That is why it stopped with "missing DJANGO_SECRET_KEY / CORS_ALLOWED_ORIGINS / DATABASE_URL": the program is working correctly, it is only waiting for you to copy them. (I cannot read your Render dashboard, so you copy the values; never paste them into chat.)

Open the **old** service `exam-ai` → **Environment**, and the **new** service `exam-ai-ocr` → **Environment** in another browser tab. Add these to the new one (use the same value as the old one unless it says otherwise):

| Variable | Copy from the old service? | Needed to start? |
|---|---|---|
| `DJANGO_SECRET_KEY` | **Yes, copy the same value** (keeps existing logins working) | **Yes** |
| `DATABASE_URL` | **Yes, copy the same value** (same Supabase database = your users and papers stay) | **Yes** |
| `CORS_ALLOWED_ORIGINS` | **Yes, copy** (your website address `https://exam-ai-1-3sg5.onrender.com`) | **Yes** |
| `OTP_PROVIDER` | Yes: `demo` (free demo codes, no SMS) | for registration |
| `SUPABASE_URL` | Yes | for uploads |
| `SUPABASE_SERVICE_ROLE_KEY` | Yes | for uploads |
| `SUPABASE_STORAGE_BUCKET` | Yes (`question-papers`) | no |
| `BOOTSTRAP_ADMIN_USERNAME`, `BOOTSTRAP_ADMIN_PASSWORD` | Only if you still have them; skip otherwise (admin already exists) | no |

Do **not** copy: `DJANGO_ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS` (the new service trusts its own Render address automatically; a copied old address is harmless but unnecessary), `REDIS_URL`, `CELERY_EAGER`, `DB_USE_POOLER`, `DB_SSL_REQUIRE`, `PORT`, `DJANGO_SETTINGS_MODULE` (the Docker image already uses production settings).

Then: **Save** → **Manual Deploy → Deploy latest commit**. If something is still missing, the logs now show one short plain list of exactly what to add (no long error trace).

Also set, on the new service → Settings → **Health Check Path:** `/api/v1/health/`

**Test URL:** `https://<your-new-service>.onrender.com/api/v1/health/` (the address is at the top of the service page, ending `.onrender.com`). You want:
`"status":"ok"`, `"database":"ok"`, `"migrations":"ok"`, and under `optional_services` → `"ocr":"ready"` and `"sms_otp":"demo_mode_no_sms"`.

Both services use the **same Supabase database**, so nothing is lost, and the migrations are safe to run twice. Do not run both services against the database for long; once the new one works, suspend the old one.

Remaining steps after the health page is `ok`: website service → `VITE_API_URL` = the new address (no `/` at the end) → **Clear build cache & deploy**; then register, log in, and upload a scanned Hindi PDF.

## How this guide works
Do **one step**, then tell me the result before the next one. Secrets (passwords, keys) go **only** into Render's Environment page — never into chat or GitHub.

Everything is split in five parts. **Only Part A is needed for the website to start.** SMS, PDF storage and Redis are added later, one at a time.

## Fix for: `password authentication failed for user "postgres"`
Look at the user in that message. On Supabase's **Session pooler** the login name is **not** `postgres`; it is `postgres.<project-ref>` (yours: `postgres.jmajairtxctszurvbxnq`). The plain direct-connection string uses `postgres`, and pasting it (or editing only the password) gives exactly this error even with the right password.

Exact `DATABASE_URL` to use in Render (copy the whole thing from Supabase → **Connect → Session pooler**, then replace only the password part):

`postgresql://postgres.jmajairtxctszurvbxnq:YOUR_PASSWORD@aws-1-eu-west-2.pooler.supabase.com:5432/postgres`

* User `postgres.jmajairtxctszurvbxnq`, host `aws-1-eu-west-2.pooler.supabase.com`, port `5432`, database `postgres`.
* Replace `YOUR_PASSWORD` including **no** square brackets and no spaces. Use a password of letters and numbers only (reset it in Supabase → Settings → Database if unsure). If it has symbols: `@`→`%40`, `#`→`%23`, `?`→`%3F`, `:`→`%3A`, `/`→`%2F`, `%`→`%25`.
* Render has only one place for this (backend `exam-ai` → Environment → `DATABASE_URL`). The code reads no other database variable, so nothing else can override it. Check you edited the **backend** service, there is no second `DATABASE_URL` row, and press **Save** then redeploy.
* Safety net added in code: if the user is plain `postgres` on the pooler and `SUPABASE_URL` is set, the server uses `postgres.<ref>` itself and writes a warning in the logs. Without `SUPABASE_URL` it stops with a clear message. The password is never changed or printed, and password checking stays fully on.
* The health page now says `pooler_user_format` for this exact mistake.

## A. Required settings to start the website (backend `exam-ai` → Environment)

Settings → **Start Command:** `sh docker/entrypoint.sh web` (it runs migrations, creates the first admin, then starts the server). Build Command stays `pip install -r requirements.txt`.

| Name | Value | Public or secret |
|---|---|---|
| `DJANGO_SETTINGS_MODULE` | `config.settings.prod` | public |
| `DJANGO_SECRET_KEY` | 40+ random letters/numbers, no spaces. Make one: `python -c "import secrets;print(secrets.token_urlsafe(50))"` | **SECRET** |
| `DJANGO_ALLOWED_HOSTS` | `exam-ai-x2ds.onrender.com` | public |
| `CORS_ALLOWED_ORIGINS` | `https://exam-ai-1-3sg5.onrender.com` (no `/` at the end) | public |
| `CSRF_TRUSTED_ORIGINS` | `https://exam-ai-x2ds.onrender.com` | public |
| `DATABASE_URL` | `postgresql://postgres.jmajairtxctszurvbxnq:YOUR_PASSWORD@aws-1-eu-west-2.pooler.supabase.com:5432/postgres` (user must be `postgres.jmajairtxctszurvbxnq`, see the box above) | **SECRET** |

Notes:
* `DATABASE_URL` special characters in the password: `@`→`%40`, `:`→`%3A`, `/`→`%2F`, `?`→`%3F`, `#`→`%23`, `%`→`%25`. Easiest: reset the Supabase database password to letters and numbers only.
* Do **not** add `DB_USE_POOLER`: the Session pooler (port 5432) works normally. Remove it or leave it `False`. `DB_SSL_REQUIRE` is not needed either; production always uses SSL.
* Optional but recommended: `FRONTEND_URL` = your website address; `BOOTSTRAP_ADMIN_USERNAME` and `BOOTSTRAP_ADMIN_PASSWORD` (12+ characters, **SECRET**) create your Super Admin on first start; delete the password variable after your first login.
* If anything is missing the server now lists **all** problems together in Render → Logs, so you fix them in one go.
* Accounts needed for Part A: Render and Supabase only.

Save → **Manual Deploy → Deploy latest commit**. Then open `https://exam-ai-x2ds.onrender.com/api/v1/health/` (free Render sleeps; the first load can take a minute).
* `"status":"ok"` with database, migrations, cache `ok` → Part A is done.
* Otherwise read `database_problem` and `hint`:

| `database_problem` | Do this |
|---|---|
| `pooler_user_format` | The user is plain `postgres`; use `postgres.jmajairtxctszurvbxnq` (see the box above) |
| `database_url_not_set` | `DATABASE_URL` is missing on **this** service (not the website), or the name has a typo/space |
| `wrong_password` | Supabase → Settings → Database → Reset database password; paste the new one into `DATABASE_URL` |
| `wrong_user_or_host` | Copy the whole string again from Connect → Session pooler; user looks like `postgres.jmajairtxctszurvbxnq` |
| `host_not_found` / `timeout` | Re-copy the host; make sure the Supabase project is **Active** (not paused) |
| `ssl` | Remove any `sslmode=` from the URL |
| `migrations: pending` | Use the Start Command above |

The health page also shows `optional_services` (`sms_otp`, `file_storage`). `not_configured` there is normal until you do Parts B and C and does **not** stop the website.

**Website (Static Site)** → Settings: Build `npm install && npm run build`, Publish `dist`, `VITE_API_URL` = `https://exam-ai-x2ds.onrender.com` (no `/` at the end). Redirects/Rewrites tab: **Rewrite** `/*` → `/index.html`. After changing `VITE_API_URL`: Manual Deploy → **Clear build cache & deploy**. Then open the site in a private window.

You can already sign in at `/admin` with the Super Admin from `BOOTSTRAP_ADMIN_*`.

## B. Registration code (FREE demo OTP — no SMS account)
Add one variable:

| Name | Value |
|---|---|
| `OTP_PROVIDER` | `demo` |

What happens: no SMS is sent. The registration screen says **DEMO MODE — no SMS was sent** and shows the 6-digit code (valid 5 minutes, 60 s resend wait, 5 wrong tries allowed). This does **not** prove the number belongs to the user; it is for a college demo. Password reset by SMS is switched off in demo mode (use the email link or ask the admin). Details: `examai-backend/docs/FREE_OTP.md`.
Real SMS (`OTP_PROVIDER=msg91` + `MSG91_AUTH_KEY` + `MSG91_TEMPLATE_ID`) is optional, paid, and untested by me. Firebase phone login is not free (needs the paid Blaze plan), so it is not used.

## C. PDF storage and OCR (needed to upload papers)
Uses your Supabase account (already created).

| Name | Value | |
|---|---|---|
| `SUPABASE_URL` | `https://jmajairtxctszurvbxnq.supabase.co` | public |
| `SUPABASE_SERVICE_ROLE_KEY` | Supabase → Settings → API Keys → the **secret** key (`sb_secret_...`) or the legacy `service_role` key. Both work. | **SECRET — never in the website** |
| `SUPABASE_STORAGE_BUCKET` | `question-papers` (optional; this is the default) | public |
| `STORAGE_BACKEND` | `supabase` (default, optional) | public |

Notes:
* **"Storage upload failed (400)" fix:** new-style secret keys (`sb_secret_...`) must be sent in the `apikey` header only. The old code also sent them as a Bearer token and Supabase refused that with 400. Fixed in the code; the key itself was fine.
* The private bucket `question-papers` is now **created automatically** on the first upload if it does not exist (never public). You can still create it by hand with `examai-backend/supabase/storage_setup.sql`.
* If an upload fails, the message now names the cause (e.g. "the bucket does not exist", "Supabase rejected the secret key") and Render → Logs has a line `Supabase storage upload failed: HTTP … reason=…` (the key is never logged).
* The key must belong to the same project as `SUPABASE_URL`, with no spaces or quotes around it.

### OCR for scanned papers (Hindi + English) — needs the Docker service
Render's plain "Python" service cannot install Tesseract, so scanned papers fail with "The OCR engine (Tesseract) is not installed". The repository's `examai-backend/Dockerfile` already installs Tesseract with English (`eng`) and Hindi (`hin`). You must run the backend as a **Docker** service (this is free too). Render cannot convert an existing Python service, so you create a **new** one:

1. Render → **New +** → **Web Service** → pick the `exam-ai` repository.
2. **Name:** `exam-ai-ocr` (any name). **Language:** `Docker`. **Branch:** `main`. **Root Directory:** `examai-backend`. **Instance Type:** `Free`.
3. Leave **Start Command / Docker Command empty** (the image starts itself with migrations first).
4. Under **Environment**, add the same variables as the old service (Part A, B, C). Copy them one by one from the old service's Environment page. Do **not** add `PORT`.
5. Click **Create Web Service** and wait for the first build (about 5–10 minutes).
6. Open `https://<new-service>.onrender.com/api/v1/health/`. You want `"status":"ok"` and `"ocr":"ready"` under `optional_services`.
7. The new service has a **new address**. Website service → Environment → set `VITE_API_URL` to the new address (no `/` at the end) → **Manual Deploy → Clear build cache & deploy**. (`DJANGO_ALLOWED_HOSTS` is trusted automatically for the Render address; `CORS_ALLOWED_ORIGINS` stays your website address.)
8. When everything works, you can suspend or delete the old Python service so you do not run two.

How it behaves:
* **Typed PDFs** are read from their text layer with **no OCR** (fast). Only pages without usable text are OCR'd, page by page (Hindi + English together, `hin+eng`).
* The upload now returns at once; the paper page shows live progress ("Reading page 3 of 10") while a background thread in the same server does the work, so long OCR cannot hit the request time limit.
* `health` → `optional_services.ocr`: `ready`, `not_installed` (you are still on the Python service), or `missing_language_hin`.

**Render Free limits (be honest with yourself about these):**
* Only 512 MB RAM and a small CPU share. Scanning is slow: expect roughly half a minute or more per Hindi page. The image is set to one process, one OCR thread and 150-dpi pages to save memory (`OCR_DPI`, `WEB_CONCURRENCY`; you can raise `OCR_DPI` to `200` for sharper text at the cost of memory).
* Upload scanned papers of about 10 pages at a time. A very large scan can run out of memory, and Render then restarts the server; press **reprocess** on the paper afterwards.
* The free service sleeps after 15 minutes without visits and takes about a minute to wake. Keep the paper's page open while it is being read (it checks progress every 2 seconds). If the server restarts in the middle, the paper stays "processing"; press **reprocess**.
* OCR is never perfect on poor scans or handwriting: always check the questions in "awaiting verification" before making a test.
* I could not build the Docker image here (no Docker engine in my workspace). The Dockerfile only adds `tesseract-ocr`, `tesseract-ocr-eng` and `tesseract-ocr-hin` through apt and was already in the repository; the first Render build is its real test. If the build fails, send me the last lines of the build log.

## D. Optional background services
**You do not need Redis or a worker on Render Free.**
* Paper processing (reading the PDF and saving the MCQs) runs inside the server (in a background thread) when no queue is available; the paper page shows progress. A typed PDF takes a few seconds. Nothing needs to be set: with no `REDIS_URL`, the server does this automatically (`CELERY_EAGER` is optional; `True` is the same thing, `False` turns it off).
* If you *do* add `REDIS_URL` but Redis cannot be reached, the paper is still processed in the request (before this fix it failed with "The processing queue is unavailable").
* Only if you deploy a separate worker later: set `REDIS_URL` and `CELERY_EAGER=False`.
* **Scanned PDFs / photos** need OCR (Tesseract): see the Docker steps at the end of Part C.
* Very large papers may be slow in the request; split them into smaller files.

## E. Final deployment and testing
1. Part A → health page shows `ok`.
2. Website opens, no "Cannot reach the server" message.
3. Sign in to `/admin` with the Super Admin.
4. After Part B: register a student with a real mobile number (OTP SMS arrives).
5. After Part C: upload a typed PDF paper and take a test.
Tell me the result of each step; I will not call the site "working" before steps 1–4 are confirmed.

## Feature status (what is built and tested in the code — not yet proven on your Render)
Complete and covered by 357 automated tests + browser tests locally: registration with OTP, login, token refresh, logout/all devices, password reset, duplicate-number prevention, PDF upload, MCQ extraction (options A–E), timed tests with auto-submit, +/− marking (one-third negative), results, analytics, wrong-answer notebook, saved questions, leaderboards, admin dashboard, user/paper management, activity logs.
The older note that `ai_services`, `test_series`, `test_attempts`, `results`, `analytics`, `leaderboards`, `moderation` are empty is **out of date** — they are implemented and tested.
Not proven online yet: real SMS, Supabase file storage, OCR for scanned papers (needs the Docker/Blueprint setup), live AI answer identification (needs an AI provider key), the Android APK.

## F. AI answer key and Kruti Dev (new)

**What it does.** Upload a paper → questions are extracted → (if the box "Generate the answer key automatically with AI" is ticked) the AI answers every question in the background → open the paper, check the key, press **Create test & start**. Nothing has to be typed by hand. The page **My papers → (paper) → View & edit answer key** shows each question with the AI answer, short explanation, confidence, source links and status, and lets you regenerate one/selected/all, retry the missing ones, or correct an answer by hand.

**Honesty rules built in.** The AI may answer "not sure" – those questions are marked *Needs manual check* and are **not scored** in a test. Source links are shown only when the AI provider's own web search really returned them; otherwise the answer is labelled *AI suggestion – unverified*. AI answers can never be labelled "officially verified". Answers you corrected by hand are never overwritten.

**Setup (Render → `exam-ai-ocr` → Environment). The AI key is a secret – paste it only in Render, never in GitHub or the website.**
| Name | Value | Needed? |
|---|---|---|
| `AI_PROVIDER` | `gemini` (default), `anthropic` or `openai` | optional |
| `AI_API_KEY` | the key from your provider's website | **required for AI** |
| `AI_MODEL` | leave EMPTY (Gemini picks a model your key can use automatically) | optional |
| `AI_WEB_SEARCH` | `true` (default) / `false` | optional |
| `AI_ANSWER_BATCH_SIZE`, `AI_PAPER_ANSWER_LIMIT_PER_DAY`, `AI_DAILY_LIMIT_STUDENT` | limits | optional |

**Cost.** EXAMAI itself adds no paid service. The AI key belongs to a third-party provider: Google Gemini has had a free tier with usage limits, Anthropic and OpenAI are paid. Check the provider's current pricing page before you start. Without a key, everything else still works and the page says "AI is not set up".

**Kruti Dev 010.** Text that is stored in Kruti Dev (Latin letters that look like Hindi in the old font) is detected when the PDF is read and converted to real Hindi Unicode before the questions are extracted; the original text is kept. Upload form → "Hindi text in the PDF" lets you force *Unicode* or *Kruti Dev 010*. If the converted text looks wrong the app falls back to OCR and shows a note. No font file is bundled and none is needed for the conversion. Limits: the mapping follows the standard Kruti Dev 010 keyboard layout and has been tested on generated text, not on a large set of real papers – check the first papers you upload.

**New defaults for tests:** 1 mark per question, negative marking 1/3 mark (stored exactly as 0.333333), language Bilingual, time chosen by you.

**Deploy.** Render → `exam-ai-ocr` → Manual Deploy → Deploy latest commit (database changes are applied automatically at start-up; no data is deleted). Then redeploy the Static Site (`exam-ai-1`) so the new pages appear. Then add `AI_API_KEY` (and `AI_PROVIDER` if not Gemini) and redeploy `exam-ai-ocr` once more.

## G. Turn on the AI answer key with Google Gemini (step by step)

**Why the page says "AI answer generation is not set up":** the website asks the server, and the server has no `AI_API_KEY` yet. The code is ready; only the key is missing. (You can check any time: open `https://exam-ai-ocr.onrender.com/api/v1/health/` and look for `"ai_answers": "configured"`.)

**Step 1 – get a free Gemini key.** Open Google AI Studio (aistudio.google.com), sign in with a Google account, choose **Get API key → Create API key**. Copy it. Treat it like a password: never post it in chat, GitHub or the website.

**Step 2 – add it in Render.** Render dashboard → service **exam-ai-ocr** → **Environment** → **Add Environment Variable**:
| Key | Value |
|---|---|
| `AI_API_KEY` | the key you copied (paste only the key: no quotes; stray spaces are removed automatically) |
| `AI_PROVIDER` | `gemini` (this is already the default; adding it is optional) |
Click **Save Changes**. Render restarts the service by itself (or use **Manual Deploy → Deploy latest commit** after the new code is pushed).

**Step 3 – test.** Log in as the Super Admin → open any paper → **View & edit answer key** → **Test AI connection**. It tells you in plain words whether the key and model are fine. (This check does not use up your daily answer quota.)

**Free-tier limits (Google changes them – check aistudio.google.com/rate-limit for your real numbers).** The free tier has small per-minute and per-day request limits, per Google project (not per key), and a daily reset at midnight US Pacific time. Newer/stronger models can have very low free limits (reports: about 20 requests a day for "Flash" models, more for "Flash-Lite"). EXAMAI sends 5 questions per request (`AI_ANSWER_BATCH_SIZE`), so a 100-question paper needs about 20 requests. If you hit the limit the job stops, keeps the answers already made, and says so; press **Retry missing / failed** later. Free-tier prompts may be used by Google to improve its products, so do not send private material. Google Search grounding (the source links) may not be included in the free tier; the app then falls back to normal answers labelled **AI suggestion – unverified**, without any links. **Model name – you do not need to set `AI_MODEL`.** Google retires and restricts model names (for example the 2.5 models are served only to older projects, so a fixed name gives "model not found" on a new key). EXAMAI therefore asks Google which models *your key* can use and picks the best one automatically (newest *Flash-Lite* first because it has the largest free quota, then *Flash*). If a model is refused it tries the next one. Only set `AI_MODEL` if you want a specific model (for example a Flash model for better quality); if that name ever stops working, **delete** `AI_MODEL` in Render. `AI_PROVIDER` is not needed either (`gemini` is the default).

**Test AI connection** (admin button) asks Google for the model list (proves the key) and then sends one real small request (proves the model answers). It uses one request of your daily quota.

**About source links.** With search available, Gemini reports the websites it searched. EXAMAI keeps a link the AI cites only if its website was among them, so the website is genuine, but the exact page path is written by the AI and is not guaranteed. Without search, answers have no links.

**Which service to redeploy:** only **exam-ai-ocr** (the backend). The website (Static Site) needs a redeploy only because of the new buttons in this update.

## H. Online sources for the AI answer key (free)

**Why you saw "Internet search was not available…":** Gemini's built-in Google Search is **not included in the free tier of current Gemini 3.x models** (the older 2.5 models had a free allowance, but Google serves them only to older projects). Your key is on a newer model, so Google refuses the search tool. That is a Google plan limit, not a bug.

**What EXAMAI does now (no payment, no card):** before the AI answers, EXAMAI searches online itself and gives the AI the snippets as *evidence*:
| Source | Cost | Needs a key? | Notes |
|---|---|---|---|
| **Wikipedia** (English and Hindi, Wikimedia API) | free | no | on by default; general GK, history, geography, polity, science. Text is CC BY-SA, so the link is always shown. Not an official source. |
| **Tavily** (optional) | free plan: **1,000 credits per month, no credit card** (a limited free plan, not unlimited) | yes: `TAVILY_API_KEY` | web search; government (`gov.in`, `nic.in`), NCERT and Rajasthan pages are ranked first. EXAMAI stops at 900 searches a month (`AI_TAVILY_MONTHLY_BUDGET`) so you are never pushed to a paid plan. About 1 credit per question. |

Not used: Google Custom Search (closing 1 Jan 2027, closed to new users), Brave (asks for a card), scraping DuckDuckGo/Google (against their terms).

**(Updated rule – commit after b841f0e.)** A link is shown only if a page EXAMAI found has a sentence that (1) contains the answer option the AI chose, (2) contains none of the other options, and (3) shares key words with the question. That sentence is shown under the link. EXAMAI also runs a second search for the chosen answer. The AI's own quote is only a hint. Press **Test AI connection** (admin): the second green/red box says whether *this server* can reach Wikipedia. After each run the answer-key page says whether search worked, failed (with the reason, e.g. `HTTP 403`) or partly failed.

**(Old rule)** How a link gets shown. The AI must copy one exact sentence from the evidence ("evidence quote"). EXAMAI checks that this sentence really occurs in the page it found. Only then is the answer marked **Backed by sources** with that page's link. Otherwise the answer is **AI suggestion – unverified** with no link. Links are never typed in by the AI or by us. Search results are cached for 7 days, failures never stop the job, and repeated failures pause searching for that job.

**Honest limits.** Wikipedia cannot answer everything (current affairs, exact Rajasthan government schemes, recent notifications). Without Tavily there is no search of official government sites; with it, results depend on what Tavily finds. A source link means a page containing the supporting sentence was found; it is still not an official answer key. Always check answers for important exams.

**Optional Tavily setup.** Create a free account at tavily.com (no card), copy the API key, then Render → `exam-ai-ocr` → Environment → add `TAVILY_API_KEY` → Save. Skip this if you only want Wikipedia. Redeploy **exam-ai-ocr** after adding it.

**Other settings (all optional):** `AI_SEARCH_MODE` (`auto`; `off` switches searching off; `grounding` uses only the provider's own search), `AI_SEARCH_WIKIPEDIA` (`True`), `AI_SEARCH_CACHE_DAYS` (7).


## I. Multi-AI Answer Decision Maker (Phase A: engine + admin settings API)

**What it does.** For each question EXAMAI can ask several AI providers on their own, then compare. Three modes (set per run, or the admin default):
- **Fast**: one provider, no web search.
- **Research** (default): one provider + free Wikipedia/Tavily evidence; a source link appears only if a page really supports the chosen option.
- **Multi-AI**: every enabled provider answers independently. Same answer from all = **AI agreement** (shown as *not verified* unless a page supports it). Different answers = the engine researches each disputed option, asks a judge again with that evidence, and accepts the judge's choice only if a source page supports it; otherwise the question is **AI disagreement** and stays for manual review. It never decides by majority vote.

**Keys (all optional; Render → `exam-ai-ocr` → Environment).** Your existing `AI_API_KEY` keeps working as the Gemini key. To add more providers add `OPENAI_API_KEY` and/or `ANTHROPIC_API_KEY`. Keys live only in Render, never in the database or the website. Multi-AI needs at least two providers with keys.

**Cost.** Gemini free tier = no charge within Google's limits. OpenAI and Claude API calls are **paid per use** and are separate from ChatGPT/Claude subscriptions (OpenAI only gives free monthly API credits to paid Pro/Business plans, if linked to an API account). Nothing paid is switched on unless you add those keys. The admin settings API supports a per-provider daily request limit and an enable/disable switch.

**Admin API (Phase A).** `GET/PATCH /api/v1/ai/engine/` (primary, backup, enabled providers, default mode, max research attempts, daily limits, price per 1M tokens for cost estimates) and `POST /api/v1/ai/engine/test/<gemini|openai|anthropic>/` (one real request). The screens for these arrive in the next phase.

**Migrations** (run automatically): `questions 0004`, `ai_services 0005` - they only add columns/tables.


## J. Free for students: FREE_ONLY_MODE

Students never pay in EXAMAI: there are no plans, credits, ads or payment code. The only costs are the owner's optional AI keys.

- **`FREE_ONLY_MODE=True` (default).** OpenAI and Claude never receive a request, even if their keys are set (blocked in two places in the code and shown as "blocked by free-only mode" on the admin page). To allow them you must set `FREE_ONLY_MODE=False` in Render **and** untick "Block all paid providers" on the admin AI Decision Engine page.
- **Free providers:** Gemini (your `AI_API_KEY`, within Google's free limits, which Google can change) and the optional **free open-source route**: any OpenAI-compatible service with a free tier. Set `FREEAI_BASE_URL`, `FREEAI_MODEL` (exact free model name) and `FREEAI_API_KEY`. EXAMAI cannot check that service's terms, so read them yourself.
- **When a free quota runs out:** EXAMAI pauses that provider for 60 minutes, keeps every finished answer, shows a clear message and never switches to a paid provider. Press "Retry missing / failed" later and only the unanswered questions are asked.
- **Migration:** `ai_services 0006` adds one column.

## K. Maths check, date check, final statuses, resource dashboard (free-for-students phase 2)

- **Calculation:** for arithmetic questions ("Simplify 12 + 15 × 3 − 8", "15% of 240", "square root of 196") EXAMAI reads the numbers from the question text itself and computes them with a whitelisted, exact-fraction evaluator (no `eval`). If exactly one option equals the result the answer is **Verified by calculation** and overrides a wrong AI answer. An expression written by the AI is only a consistency check and never upgrades a status.
- **Current affairs:** questions that depend on "recent/current/latest/appointed…" or a recent year are **not** marked verified unless a supporting source carries a recent publication date (only some Tavily results have one; Wikipedia pages do not). Otherwise they stay AI suggestion/agreement and say why.
- **Final statuses shown to students:** Verified with reliable sources · Verified by calculation · AI agreement – not independently verified · AI disagreement – manual review required · Insufficient evidence · Pending generation (no answer yet) · Generation failed (retry with "Retry missing / failed") · plus Conflicting sources / Unreadable question.
- **Admin → AI Decision Engine:** cache reuse, stored answers, failed jobs, OCR usage, storage vs the 1 GB Supabase limit, paused providers with an "Ask it again now" button (free providers only), Tavily credits used.
- **Hosting limits:** see `FREE-HOSTING-AUDIT.md`.
- **Migration:** `questions 0005` (adds two status choices; no data changes).

## L. Admin Panel (separate login) and how to set the admin password

- **Admin login page:** `https://exam-ai-1-3sg5.onrender.com/admin/login` (students are refused there; students use `/login`).
- **Status page (anyone):** `https://exam-ai-1-3sg5.onrender.com/status` — says in plain English if the server is asleep, or the database is down.
- **Admin username:** whatever you choose below, or your existing admin. Nothing is created automatically with a known password.
- **First admin (only if no administrator exists yet):** on Render service `exam-ai-ocr` → Environment add `BOOTSTRAP_ADMIN_USERNAME` and `BOOTSTRAP_ADMIN_PASSWORD` (you choose it, at least 12 characters; never share it in chat or GitHub) → Manual Deploy. Then **delete `BOOTSTRAP_ADMIN_PASSWORD`**.
- **Reset the password of an EXISTING admin:** add `BOOTSTRAP_ADMIN_USERNAME` (that admin), `BOOTSTRAP_ADMIN_PASSWORD` (new, 12+ chars) and `BOOTSTRAP_ADMIN_RESET_PASSWORD=yes` → Manual Deploy → then delete all three variables. Students and unknown names are refused; nothing is deleted.
- **Redeploy both services:** `exam-ai-ocr` (backend, new migration `core 0002`, additive) and `exam-ai-1` (static site). Manual Deploy → Deploy latest commit.
- `FREE_ONLY_MODE` is unchanged (ON).

## M. "Not Found" on /login, /admin/login, /status (website service `exam-ai-1`)

**Cause:** the website is a single page app. Only `/` is a real file; `/login`, `/admin/login`, `/status`... exist inside the JavaScript. The live Static Site was created by hand, so the rewrite rule from `render.yaml` was never applied to it, and Render answers "Not Found" for every address except `/`.

**Fix 1 (in the code, automatic):** `npm run build` now also writes `dist/404.html` (a copy of `index.html`). Render shows `404.html` for unknown addresses, so every page opens directly and after refresh. Test locally without any rewrite rule: all 6 public routes open and survive a reload.

**Fix 2 (the proper one, 1 minute, recommended):** Render → `exam-ai-1` → Redirects/Rewrites → Add rule: Source `/*`, Destination `/index.html`, Action **Rewrite** → Save. Needs no redeploy.

Also check `exam-ai-1` → Environment: `VITE_API_URL` = `https://exam-ai-ocr.onrender.com` (no `/` at the end).

## N. Reference library (books, previous-year papers, official keys)

Admin Panel → **Reference library** (`/admin/library`). Add a PDF (up to 50 MB) or a public link, choose its type, and EXAMAI indexes it automatically (page numbers, chapters, searchable passages; Kruti Dev is converted; scanned pages are read with OCR, max 40 scanned pages per document).
- **Priority** comes from the type: 1 official answer key · 2 government publication · 3 NCERT · 4 your reference book / previous-year paper · 5 trusted web page. Gemini is only the helper after these.
- Previous-year papers / answer keys must print the questions with options and answers ("Ans: B" or an answer-key table). A student question that matches one of them is answered with the PRINTED answer (matched by option text, so shuffled options are fine).
- Students see: book name, chapter, page, priority, the real sentence, and the verification status. No book, page, link or quote is ever generated by the AI. No source found = **UNVERIFIED – AI suggestion only**.
- Two sources that disagree are both shown as "Conflicting sources".
- **New database tables (additive migrations):** `references_referencesource`, `references_referencechunk`, `references_referencequestion`, plus four new columns on `questions_answerreference`. No existing data is changed.
- **Free resources:** files go to your existing Supabase bucket (`references/…`; 1 GB free storage), text goes to your existing Supabase Postgres (500 MB free; a 300-page text book is about 1–2 MB). No new service, no paid API.
- Redeploy both `exam-ai-ocr` and `exam-ai-1`. If a Render free instance restarts while a big file is being indexed, press **Re-index**.

## O. The two starter books (Nath Geography + Nath History) and staying online

- After the backend redeploy, the library contains two entries, **"Rajasthan Geography – Nath Publication"** and **"Nath Rajasthan History New"**, with status **Waiting for PDF**. Their Scribd pages show only a title, a page count (159 and 254) and sign-in/subscribe buttons; no book text is public, so EXAMAI does not and must not download them.
- To activate one: Admin Panel → Reference library → **Upload PDF** on that book → choose the PDF you are allowed to use. The status changes to *Reading pages… n of N*, then **Active · fully indexed** only if at least 90% of the pages were really read. Otherwise it shows **Incomplete · not used** with the reason.
- A book is never used for answers before it is fully indexed; saving a link alone does nothing.
- **Free hosting limits (honest):** a Render Free web service sleeps after ~15 minutes without visits (about 1 minute to wake) and has 750 free instance hours per month; files and the database are safe in Supabase, but the Supabase free project pauses after 1 week without activity. A free uptime pinger (for example UptimeRobot) opening `https://exam-ai-ocr.onrender.com/api/v1/health/` every 5 minutes would keep ONE free backend awake (about 744 h/month, just under 750); you must create that account yourself and check Render's current terms. 24/7 cannot be promised on free hosting.
