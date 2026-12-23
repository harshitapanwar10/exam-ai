# Free OTP (demo mode)

Why not real free SMS? Firebase Phone Authentication is **not available on the no-cost Spark plan** (Firebase pricing page: phone auth is billed per SMS on the pay-as-you-go Blaze plan, with no free SMS quota listed), and Indian SMS needs paid gateways with DLT registration. No genuinely free real-SMS route exists, so EXAMAI ships a **demo OTP**.

| | Demo OTP (`OTP_PROVIDER=demo`) | Real SMS OTP (`OTP_PROVIDER=msg91`) |
|---|---|---|
| Cost | Free | Paid (MSG91 + DLT) |
| SMS sent? | **No** | Yes |
| Code shown | On the registration screen, with a "DEMO MODE" notice | Only on the phone |
| Proves the number is yours? | **No** | Yes |
| Password reset by SMS | Switched off (it would let anyone reset anyone's password) | Works |

Rules (both modes): 6 digits, valid 5 minutes (`OTP_TTL_SECONDS`), 60 s resend cool-down, 5 wrong tries then the code is dead, a used code/verification proof cannot be used twice, per-phone and per-IP hourly limits. Demo mode is **never switched on by default**: you must set `OTP_PROVIDER=demo`. The health page shows `sms_otp: demo_mode_no_sms`. Existing users and data are untouched (no database change).
