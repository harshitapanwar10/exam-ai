# End-to-end tests

Drives the real UI in Chromium against a real Django server + PostgreSQL (no mocks).

1. Start PostgreSQL, create an empty database, `python manage.py migrate && python manage.py seed_reference_data`,
   create a superuser and set its role to `superuser`.
2. Start Django (`OTP_PROVIDER=console`, `DEBUG=True` so the dev code is echoed and clearly labelled).
   **Only for this isolated test server** raise the rate limits, because one machine makes hundreds of auth calls a minute:
   `THROTTLE_AUTH=1000/min THROTTLE_ANON=5000/min THROTTLE_USER=5000/min OTP_MAX_PER_IP_PER_HOUR=1000 OTP_MAX_PER_PHONE_PER_HOUR=50`.
   Never use these values in production; the throttles themselves are covered by the backend pytest suite.
3. `npm run build && npx vite preview --port 4173` (proxies `/api` to Django).
4. `BASE=http://127.0.0.1:4173 ADMIN_USER=... ADMIN_PASS=... node e2e/run.mjs` — screenshots go to `$SHOTS`.

## Native-mode (Android WebView simulation) — `e2e/native.mjs`
Builds the bundle the way Android does and runs it in a phone-sized Chromium that *pretends* to be the Capacitor WebView (`window.androidBridge`).
It is **not** an APK test. `NATIVE_API` is a stand-in HTTPS address used only so the bundle has something valid to call: Playwright intercepts those requests and forwards them to the local Django server, so no traffic leaves the machine and browser CORS is not exercised (verify CORS with a preflight against your real backend).
```
# 1. a native-style bundle (in a scratch copy of the project, so android/ keeps no stand-in address)
set VITE_API_URL=https://api.mysite.in && npm run android:sync
# 2. a web bundle built WITHOUT an address (used to prove the "not configured" screen)
set VITE_API_URL= && npm run build
# 3. run (Django on 127.0.0.1:8000, throw-away database)
set NATIVE_DIST=<scratch copy>\dist && set NATIVE_API=https://api.mysite.in && set BAD_DIST=<this project>\dist && node e2e\native.mjs
```

## Scanned-paper OCR in the browser (phone-size window)
Generate a scanned Hindi and English PDF (`make_scanned_pdf` in `examai-backend/apps/question_papers/tests/factories.py`), run the backend with `PROCESS_IN_BACKGROUND_THREAD=true`, then:
`SCAN_HI=hi.pdf SCAN_EN=en.pdf BASE=http://127.0.0.1:4173 node e2e/ocr.mjs`
