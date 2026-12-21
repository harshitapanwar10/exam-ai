from django.core.management.base import BaseCommand

from apps.examinations.services import seed_default_examinations


class Command(BaseCommand):
    help = "Create the default Rajasthan examination list (RPSC, RSSB, REET, Patwar, LDC, Police ...). Safe to re-run."

    def handle(self, *args, **options):
        n = seed_default_examinations()
        self.stdout.write(self.style.SUCCESS(f"{n} examination(s) created."))
