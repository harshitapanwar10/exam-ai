# EXAMAI: free-hosting audit (Render + Supabase)

Audit date: 27 Dec 2026. Numbers come from the providers' own pages read on that date (links at the bottom). Free plans change, so
re-check before relying on any number. **I cannot see your Render or Supabase dashboards**, so what plan each of your services is on
is something *you* must confirm (steps at the end). Nothing here was changed in production.

## What EXAMAI uses

| Piece | Where it runs | Cost to you |
|---|---|---|
| Website (React) | Render **Static Site** `exam-ai-1` | Free to deploy; bandwidth + build minutes count against the workspace's monthly included amounts |
| API + OCR (Django, Tesseract) | Render **Docker Web Service** `exam-ai-ocr` | Free only if its plan is "Free" (check in the dashboard) |
| Database | Supabase Postgres | Free plan |
| Uploaded papers | Supabase Storage (private bucket) | Free plan |
| AI | Gemini free tier (your key) + free Wikipedia search | Free within Google's limits |
| OTP | `OTP_PROVIDER=demo` | Free (no SMS) |

## Render free limits (render.com/docs/free)

- **Free web service:** 750 instance hours per workspace per month. It **spins down after 15 minutes without incoming requests**; waking takes **about one minute**. Filesystem is **ephemeral** (lost on redeploy/restart/spin-down), no persistent disk, no SSH, one instance only. Render may restart it at any time.
- **Outbound SMTP ports 25/465/587 are blocked** on free services, so e-mail by normal SMTP will not work. (OTP is demo mode today, so you are not affected.)
- **When limits run out:** instance hours used up → all free web services are **suspended until next month**. Outbound bandwidth: *with* a payment method on file Render **bills** the overage; *without* one all free services are suspended for the month. Build minutes: with a payment method Render bills extra; without one new builds are disabled but running services keep running. **Rates are not published on that page.**
- **Free Postgres on Render** expires after 30 days (then deleted after a 14-day grace). **You do not use it** (you use Supabase), so do not create it.
- **Free Key Value** is in-memory only and loses data on restart. Not needed: EXAMAI runs background work in-process.
- The page does not say whether a card is required to sign up; it does say some limits behave differently "if you haven't added a payment method".
- **Heavy traffic warning:** Render may suspend a free service that generates unusually high outbound traffic.

### What this means for EXAMAI
1. **First visit after 15 idle minutes takes about a minute.** Tell students; it is normal on free hosting.
2. **A long OCR/AI job can be cut short** if the service has no incoming requests for 15 minutes while it works in the background (the browser page polls every few seconds while someone is watching, which keeps it awake; if nobody is watching it may sleep mid-job). Interrupted jobs are marked failed after 10 minutes and **"Retry missing / failed" continues** where they stopped.
3. **One free web service running 24/7 uses ~730 of the 750 hours.** A second free *web* service in the same workspace would exceed the 750 hours and suspend both. Static sites do not use instance hours.
4. **Files must never rely on the local disk.** EXAMAI already stores uploads in Supabase Storage.

## Supabase free plan (supabase.com/pricing)

- **Database 500 MB** per project (shared CPU, 500 MB RAM). **File storage 1 GB.** **Egress 5 GB** (+5 GB cached). **Max upload file size 50 MB** (EXAMAI's own limit is 25 MB, so it is inside this). 50,000 monthly active users. **2 active free projects.**
- **Free projects are paused after 1 week of inactivity.** A paused project means **the database is offline and the whole site stops working** until you restore it in the Supabase dashboard. This is the biggest operational risk for a quiet student project.
- **What happens when a limit is exceeded on Free** is **not stated** on the pages I read (pricing lists no overage price for Free). Possible outcomes are restrictions or a prompt to upgrade; **I could not confirm that Supabase never bills a Free project**, so check *Organization → Billing* and keep the project on the Free plan with no payment method added.
- The pages do not say whether a credit card is required for the Free plan.

### What this means for EXAMAI
- **Keep the project active:** log in or visit the site at least once a week, or add a free scheduled "ping" of `https://exam-ai-ocr.onrender.com/api/v1/health/` (for example a GitHub Actions schedule in your public repo). I have **not** added one; tell me if you want it.
- **Storage budget:** a typical scanned paper is a few MB, so 1 GB holds a few hundred papers. The admin AI Decision Engine page now shows uploaded bytes against the 1 GB free limit.
- **Database budget:** 500 MB is plenty for users/tests/results (text), but page images or very large `extracted_pages` JSON could grow it. Watch *Supabase → Reports → Database size*.

## Possible surprise charges (checklist)

1. `render.yaml` in the repo is an **old blueprint with PAID "starter" instances** (API + worker). **Never run "New → Blueprint" with it.** A warning is now at the top of the file. Your live services were created by hand.
2. Adding a **payment method** to Render changes free-limit behaviour from "suspend" to "bill overage" for bandwidth/build minutes.
3. Upgrading a Supabase project, enabling add-ons (compute, point-in-time recovery, custom domain) or going past Free quotas with a payment method can bill.
4. **AI:** `FREE_ONLY_MODE=True` (default) stops all OpenAI/Claude requests. Gemini's free quota can change or end; EXAMAI pauses it when the limit is hit and never switches to a paid provider. Tavily is optional and stops at 900 of its 1,000 free monthly credits.
5. Do not add `OPENAI_API_KEY` / `ANTHROPIC_API_KEY`, and do not set `FREE_ONLY_MODE=False`, unless you decide to pay.

## How to check your own plans (5 minutes)
1. Render dashboard → each service → **Settings → Instance Type** (should say *Free*) and **Billing** (no payment method needed).
2. Render → **Account Settings → Billing**: confirm "Free" and no upcoming invoices.
3. Supabase → your project → **Settings → Billing**: plan *Free*, spend cap on, and **Usage** (database size, storage, egress).
4. If the Supabase project shows *Paused*, click **Restore**.

## Alternatives if Render or Supabase free limits become a problem
Practical, free-tier options to evaluate (their terms also change; verify first): Neon or Supabase for Postgres; Cloudflare Pages / GitHub Pages for the static website; a small VPS or Oracle Cloud Always Free instance for the Docker API (more setup, no 15-minute sleep). None is migrated or changed by this project.

## Sources
- Render: Deploy for Free: https://render.com/docs/free
- Supabase: Pricing: https://supabase.com/pricing  ·  Billing guide: https://supabase.com/docs/guides/platform/billing-on-supabase
