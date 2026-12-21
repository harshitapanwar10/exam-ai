# EXAMAI — web app + Android app (Phase 2)

React + Vite + TypeScript. One codebase for the website and the Android APK (Capacitor). It only talks to the Django API
(`/api/v1`); it contains **no secrets** and never sees Supabase service keys.

## Run locally (Windows / macOS / Linux)
```
npm install
npm run dev          # http://localhost:5173 — /api is proxied to Django on http://127.0.0.1:8000
```
Start the backend first (`python manage.py runserver`). With `OTP_PROVIDER=console` and `DEBUG=True` the registration screen shows a
clearly labelled **"Development mode — no SMS was sent"** banner with the code. With `OTP_PROVIDER=msg91` it says the code was sent by SMS.

## Production website
```
VITE_API_URL=https://api.yourcompany.in npm run build     # outputs dist/ — host on any static host
```
Add the site origin to the backend `CORS_ALLOWED_ORIGINS`.

## Android APK
Full instructions: **[ANDROID.md](ANDROID.md)**. Short version (Windows CMD):
```
set VITE_API_URL=https://api.yourcompany.in
npm run android:sync       # refuses empty / http / localhost / IP / placeholder addresses, then builds and syncs
npm run android:open       # Android Studio -> Build -> Build APK(s)
```
**The APK has not been built or run in the delivery environment** (no Android SDK / device).

## Screens
Student: register (mobile OTP) · login · forgot password · dashboard · upload paper · my papers (+ extracted questions, answer key,
create & start test) · test series · exam player (timer, palette, mark for review, autosave, resume) · results (+ solutions) ·
performance analytics · saved questions · wrong-answer notebook · leaderboard · notifications · account settings (profile, mobile change
by OTP, password, sessions, log out everywhere, deactivate).
Admin (`/admin`, staff only): overview charts · users (search, filters, profile, activate/deactivate/suspend, delete, CSV export) ·
uploaded papers (owner, extraction status, questions, delete, review) · test series (review) · attempts & results · activity logs
(login history, admin actions, AI log) · reports · staff & permissions.

## Tests
`e2e/` — Playwright against the real backend; see `e2e/README.md`. 24 steps, all pass (see project report).
