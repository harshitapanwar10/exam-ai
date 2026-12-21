"""Check the OTP/SMS configuration WITHOUT sending anything, or (explicitly) send one real code to a number you own.

    python manage.py otp_selftest                      # configuration report only, no network call
    python manage.py otp_selftest --send +919876543210 # sends ONE real OTP through the configured provider

Only a real handset receiving the SMS proves delivery. "MSG91 accepted the request" is NOT the same as "the SMS arrived".
"""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.otp import MSG91Provider, OTPDeliveryFailed, normalize_phone


def _mask(v):
    return "(not set)" if not v else (v[:3] + "…" + v[-2:] + f"  ({len(v)} chars)" if len(v) > 8 else "(set)")


class Command(BaseCommand):
    help = "Report OTP provider configuration; optionally send one real test OTP."

    def add_arguments(self, p):
        p.add_argument("--send", metavar="PHONE", help="Really send ONE OTP SMS to this number (costs an SMS credit).")

    def handle(self, *a, send=None, **o):
        prov = settings.OTP_PROVIDER
        problems = []
        out = self.stdout.write
        out(f"OTP_PROVIDER        = {prov}")
        out(f"MSG91_AUTH_KEY      = {_mask(settings.MSG91_AUTH_KEY)}")
        out(f"MSG91_TEMPLATE_ID   = {_mask(settings.MSG91_TEMPLATE_ID)}")
        out(f"OTP length/ttl/…    = {settings.OTP_LENGTH} digits, {settings.OTP_TTL_SECONDS}s, resend {settings.OTP_RESEND_COOLDOWN_SECONDS}s, {settings.OTP_MAX_ATTEMPTS} attempts")
        out(f"DEBUG               = {settings.DEBUG}")
        if prov == "msg91":
            if not settings.MSG91_AUTH_KEY: problems.append("MSG91_AUTH_KEY is empty")
            if not settings.MSG91_TEMPLATE_ID: problems.append("MSG91_TEMPLATE_ID is empty")
        elif prov == "console":
            problems.append("OTP_PROVIDER=console: codes are printed in the server log and NO SMS is sent (development only; production refuses to start with it)")
        else:
            problems.append(f"OTP_PROVIDER={prov}: not a real SMS provider")
        if settings.OTP_LENGTH != 6: problems.append("OTP_LENGTH is not 6; make sure your MSG91 template matches")
        for x in problems: self.stderr.write(self.style.WARNING("! " + x))
        if not problems:
            out(self.style.SUCCESS("Configuration looks complete. This does NOT prove SMS delivery — run with --send <your number> and check your phone."))
        if not send:
            return
        if prov != "msg91" or problems:
            raise CommandError("--send needs OTP_PROVIDER=msg91 with MSG91_AUTH_KEY and MSG91_TEMPLATE_ID set.")
        phone = normalize_phone(send)
        out(f"Sending ONE real OTP to {phone[:-4].replace(phone[3:-4], '*' * len(phone[3:-4]))}{phone[-4:]} …")
        try:
            MSG91Provider().send(phone, "".join(__import__("secrets").choice("0123456789") for _ in range(settings.OTP_LENGTH)))
        except OTPDeliveryFailed:
            raise CommandError("MSG91 did not accept the request (see the server log line 'MSG91 rejected OTP send' / 'MSG91 request failed'). Common causes: wrong auth key, template not DLT-approved, sender/route not enabled, IP whitelisting on the MSG91 account, no SMS balance.")
        out(self.style.SUCCESS("MSG91 ACCEPTED the request. Delivery is confirmed ONLY if the SMS arrives on that phone — check it now."))
        out("(The code in this test message is random and is not stored, so it cannot be used to log in.)")
