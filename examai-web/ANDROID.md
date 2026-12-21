# Building the EXAMAI Android app (APK)

The `android/` folder is a Capacitor 6 project: a native shell that loads the website bundle **from inside the app** and calls your **HTTPS API**.
> **Status:** the project, guards and bundle pipeline are tested. **An APK has NOT been built or run** in the delivery environment (no Android SDK, no device). The steps below are what *you* do in Android Studio.

## 0. What you need first
1. A **deployed backend with a public HTTPS address**, e.g. `https://api.yourcompany.in` (see `examai-backend/docs/DEPLOYMENT.md`). Not `localhost`, not `http://`, not an IP address, not a placeholder — the build refuses those.
2. On that backend set `CORS_ALLOWED_ORIGINS` to include `https://localhost` and `capacitor://localhost` (the app's WebView origins), and restart it.
3. Windows: Node 20+, **Android Studio** (it installs the Android SDK and a JDK 17+; accept the SDK licences).

## 1. Build the web bundle for Android and copy it into the project (Windows CMD)
```
cd examai-web
npm install
set VITE_API_URL=https://api.yourcompany.in
npm run android:sync
```
`android:sync` = check the URL → type-check → production build → scan the bundle for placeholders → `cap sync` → scan the Android assets. It **stops with a clear message** if the address is empty, `http://`, `localhost`, an IP, a `.local/.test/.example` name or the template placeholder.
If you skip this step, Gradle itself refuses to build (the project ships a marker page that the sync replaces).

## 2. Build the APK in Android Studio
1. `npm run android:open` (or Android Studio → *Open* → the `examai-web\android` folder). Wait for the Gradle sync to finish (first time downloads dependencies).
2. **Debug APK (for your own phone):** *Build → Build Bundle(s) / APK(s) → Build APK(s)*. Output: `examai-web\android\app\build\outputs\apk\debug\app-debug.apk`. Copy it to the phone and install (allow "install unknown apps").
3. **Release build for the Play Store:** *Build → Generate Signed App Bundle / APK* → create a keystore (**back it up and never lose it**) → choose *Android App Bundle* for Play Store, or *APK* for direct sharing. Output under `android\app\release\`.
4. Command line alternative (needs `ANDROID_HOME` set): `cd android && gradlew assembleDebug` (Windows CMD: `gradlew.bat assembleDebug`).
Change `versionCode`/`versionName` in `android\app\build.gradle` for every release. App id: `in.examai.app` (change in `capacitor.config.ts` **and** `android/app/build.gradle` before the first Play Store upload if you want another).

## 3. What to test on the phone (checklist — not yet done by me)
- [ ] App opens to the login screen (not an "EXAMAI is not configured" screen — that screen means the build had no valid API address).
- [ ] Register with a real number (needs the backend on `OTP_PROVIDER=msg91`; see `docs/MSG91.md`), log in, force-close the app, reopen → still signed in.
- [ ] Upload → tap the upload area → the Android file picker opens → choose a PDF from *Downloads/Files* → extraction → questions appear. Also pick a photo (JPG/PNG).
- [ ] Start a test, answer, rotate the phone, lock/unlock, switch apps and return → timer and answers intact; submit → result.
- [ ] Back button behaviour, offline message ("Cannot reach the server"), logout.

## 4. How the app is configured / hardened
| Item | Setting |
|---|---|
| API address | baked at build time from `VITE_API_URL`; validated at build time (`scripts/check-env.mjs`) **and** at run time (`src/lib/apiurl.ts`) |
| Cleartext HTTP | disabled (`usesCleartextTraffic=false`, Capacitor `cleartext:false`, `allowMixedContent:false`) |
| Permissions | only `INTERNET`. The file picker needs no storage permission (Android's system picker) |
| Cloud backup | disabled (`allowBackup=false`, `data_extraction_rules.xml`) so sign-in tokens never leave the phone in a backup |
| Sign-in | access token (15 min) + rotating refresh token (7 days) kept in the WebView's private `localStorage`; survives app restarts; "Log out of all devices" and admin suspension revoke it server-side |
| Routing | hash routes inside the app (no server to fall back to `index.html`) |
| Secrets | none in the app: no MSG91 key, no Supabase key |

## 5. Known limitations
- Tokens are in WebView `localStorage` (app-private, not in backups) — **not** in the Android Keystore. For higher assurance add a Keystore-backed secure-storage plugin and re-test on a device.
- No push notifications, no camera scanner (photos are chosen through the picker), no in-app update.
- Not tested: real devices, Android versions, the file picker, Play Store packaging. A browser simulation of the Android WebView (`e2e/native.mjs`, 11 checks) covers routing, login persistence, upload flow, exam, results and the configuration guard.
