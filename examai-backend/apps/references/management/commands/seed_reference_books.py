from django.core.management.base import BaseCommand

from apps.references.models import ReferenceSource

BOOKS = [
    ("Rajasthan Geography – Nath Publication", "Rajasthan Geography", "https://www.scribd.com/document/851934099/Rajasthan-Geography-Nath-Publication-Book"),
    ("Nath Rajasthan History New", "Rajasthan History", "https://www.scribd.com/document/991294697/Nath-Raj-History-New"),
]
WAIT = ("Waiting for the PDF. Scribd only shows this book to signed-in/subscribed readers, so EXAMAI does not (and must not) download it. "
        "Press 'Upload PDF' and choose the PDF you are allowed to use. The book is used for answers only after it is fully indexed.")


class Command(BaseCommand):
    help = "Create the two starter reference books as 'waiting for the PDF' entries. Safe to re-run; never changes an existing book."

    def handle(self, *args, **options):
        made = 0
        for title, subject, url in BOOKS:
            _, created = ReferenceSource.objects.get_or_create(
                title=title, defaults={"kind": ReferenceSource.Kind.BOOK, "subject": subject, "url": url,
                                       "status": ReferenceSource.Status.AWAITING_FILE, "error": WAIT})
            made += created
        self.stdout.write(self.style.SUCCESS(f"{made} starter reference book(s) added."))
