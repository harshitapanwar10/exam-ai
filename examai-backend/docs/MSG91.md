> **OPTIONAL and PAID.** EXAMAI works free with `OTP_PROVIDER=demo` (see `docs/FREE_OTP.md`). Use this file only if you later buy real SMS.

# MSG91 mobile OTP — configuration, testing and what is (not) verified

> **Honest status:** the MSG91 integration is written and unit-tested against a *simulated* provider and a *simulated* MSG91 error reply.
> **No real SMS has ever been sent by this code.** Real delivery is proven only when an SMS arrives on a real phone (steps below).
> The parameter names (`template_id`, `mobile` with country code and no `+`, `otp`, `otp_expiry` in minutes) match third-party MSG91 documentation
> I could read; I could **not** open MSG91's own documentation from the build environment, so the exact endpoint
> (`https://control.msg91.com/api/v5/otp`) and the `authkey` request header were written from knowledge and must be confirmed by your first real test.

## 1. Credentials you must obtain from MSG91
| What | Where you get it | Env var |
|---|---|---|
| Auth key | MSG91 dashboard → your profile / API → *Authkey* | `MSG91_AUTH_KEY` |
| OTP template id | MSG91 dashboard → **OTP** → Templates → create a template that contains the OTP variable, get it **approved** (for Indian numbers the SMS template and sender id must also be registered on **DLT**) | `MSG91_TEMPLATE_ID` |
| Switch | — | `OTP_PROVIDER=msg91` |

Optional tuning (defaults in brackets): `OTP_LENGTH` [6] (must match the template), `OTP_TTL_SECONDS` [300], `OTP_RESEND_COOLDOWN_SECONDS` [60],
`OTP_MAX_ATTEMPTS` [5], `OTP_MAX_PER_PHONE_PER_HOUR` [5], `OTP_MAX_PER_IP_PER_HOUR` [20], `OTP_VERIFIED_TOKEN_SECONDS`.
Keys live **only** in the server environment. They are never sent to the website or the APK (the frontend only calls `/auth/register/otp/send/` and `/verify/`).
If your MSG91 account restricts API calls by IP, whitelist the server's public IP.

## 2. Simulated vs real — how to tell
| | Development (`OTP_PROVIDER=console`) | Production (`OTP_PROVIDER=msg91`) |
|---|---|---|
| Who sends | nobody — the code is written to the server log | MSG91 → operator → the phone |
| API reply `delivery` | `"development"` (+ `dev_code`, **only if** `DEBUG=True`) | `"sms"` (never a code) |
| App UI | amber banner "Development mode — no SMS was sent" with the code | "We sent a code by SMS" |
| Production start-up | **refused** (`ImproperlyConfigured`) | allowed only if key + template are set |
Tests that enforce this: `apps/core/tests/test_security_audit.py::test_dev_otp_code_is_only_ever_exposed_for_console_provider_with_debug` and
`::test_production_settings_refuse_to_start_with_development_otp_or_weak_config`.

## 3. Check the configuration (sends nothing)
```
python manage.py otp_selftest
```
Prints the provider, masked key/template, limits, and warnings. "Configuration looks complete" means *values are present* — **not** that SMS works.

## 4. Real-device test (costs one SMS)
1. Put the three variables above in the server environment (Windows CMD: `set OTP_PROVIDER=msg91`, `set MSG91_AUTH_KEY=...`, `set MSG91_TEMPLATE_ID=...`).
2. Run `python manage.py otp_selftest --send +91XXXXXXXXXX` using **your own** number. The command says *"MSG91 ACCEPTED the request"* when MSG91 replies `type: success`.
3. **Look at the phone.** The SMS arriving is the only proof of delivery. If MSG91 accepted but nothing arrives: check DLT template/sender approval, the number's DND status, and the MSG91 dashboard's delivery report.
4. Then test the real flow end-to-end: open the app → Register → enter the number → receive the SMS → enter the code → create the account. Also test: wrong code (5 attempts then locked), resend before 60 s (refused), a number that is already registered (refused).
5. Only after step 4 succeeds on a real handset may the feature be called verified.

## 5. Errors and what the user sees
| Situation | Server | User |
|---|---|---|
| key/template missing at runtime | `OTPDeliveryFailed` (503 `otp_delivery_failed`), nothing logged with secrets | "We could not send the SMS right now." |
| MSG91 rejects (bad key, template, balance, IP) | logs `MSG91 rejected OTP send: <status> <body>` (no key, no code) | same generic message |
| network/timeout (10 s) | logs `MSG91 request failed` | same generic message |
| too many requests | 429 with `retry_after` | wait message |
Codes are stored only as HMAC-SHA256 hashes, are single-use, expire, and the verified-phone token is signed and short-lived.
