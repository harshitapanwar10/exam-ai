"""Find out why the server answers "Internal Server Error": checks settings module, database, migrations, cache, OTP provider, OCR.

    python manage.py doctor
"""
import os
import shutil

from django.conf import settings
from django.core.cache import cache
from django.core.management.base import BaseCommand
from django.db import connection
from django.db.migrations.executor import MigrationExecutor


class Command(BaseCommand):
    help = "Diagnose common set-up problems (read-only; sends nothing)."

    def handle(self, *a, **o):
        bad = 0

        def check(name, fn):
            nonlocal bad
            try:
                msg = fn() or "ok"
                self.stdout.write(self.style.SUCCESS(f"[ OK ] {name}: {msg}"))
            except Exception as e:                     # noqa: BLE001 - report everything
                bad += 1
                self.stdout.write(self.style.ERROR(f"[FAIL] {name}: {type(e).__name__}: {str(e)[:300]}"))

        def settings_mod():
            m = os.environ.get("DJANGO_SETTINGS_MODULE", "")
            if m.endswith(".prod") and settings.DEBUG is False and "localhost" in str(settings.ALLOWED_HOSTS):
                raise RuntimeError("production settings on a local machine")
            if m.endswith(".base"):
                raise RuntimeError("config.settings.base needs Redis; for local work use config.settings.dev")
            return f"{m} (DEBUG={settings.DEBUG})"

        def db():
            with connection.cursor() as c:
                c.execute("select 1")
            d = settings.DATABASES["default"]
            return f"connected to {d['NAME']} on {d['HOST']}:{d['PORT']}"

        def migrations():
            ex = MigrationExecutor(connection)
            pending = ex.migration_plan(ex.loader.graph.leaf_nodes())
            if pending:
                raise RuntimeError(f"{len(pending)} migration(s) not applied (first: {pending[0][0]}). Run: python manage.py migrate")
            return "all applied"

        def cache_():
            cache.set("doctor", "1", 5)
            if cache.get("doctor") != "1":
                raise RuntimeError("cache did not store a value")
            return settings.CACHES["default"]["BACKEND"].rsplit(".", 1)[-1]

        def otp():
            p = settings.OTP_PROVIDER
            return f"{p} ({'NO SMS is sent; code shown in the app/server window' if p == 'console' else 'real SMS via MSG91'})"

        def ref():
            from apps.examinations.models import Examination
            if not Examination.objects.exists():
                raise RuntimeError("no exams yet. Run: python manage.py seed_reference_data")
            return f"{Examination.objects.count()} exams"

        def ocr():
            if not shutil.which("tesseract"):
                raise RuntimeError("tesseract not found on PATH (needed for scanned PDFs / images; text PDFs still work)")
            import pytesseract
            langs = set(pytesseract.get_languages(config=""))
            miss = {"eng", "hin"} - langs
            if miss:
                raise RuntimeError(f"language data missing: {sorted(miss)}")
            return "tesseract with eng + hin"

        check("settings module", settings_mod)
        check("database", db)
        check("migrations", migrations)
        check("cache", cache_)
        check("OTP provider", otp)
        check("reference data", ref)
        check("OCR", ocr)
        self.stdout.write("")
        self.stdout.write("Everything above is OK." if not bad else f"{bad} problem(s) found. Fix the [FAIL] lines first; the real error also prints in the window that runs 'runserver'.")
