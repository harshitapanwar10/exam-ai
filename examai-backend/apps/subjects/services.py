"""Taxonomy helpers used by other apps (AI classification, paper import)."""
from .models import Subject, Topic


def get_or_create_subject(examination, name):
    name = (name or "").strip()
    if not (name and examination):
        return None
    subject = Subject.objects.filter(examination=examination, name__iexact=name).first()
    return subject or Subject.objects.create(examination=examination, name=name[:150])


def get_or_create_topic(subject, name):
    name = (name or "").strip()
    if not (name and subject):
        return None
    topic = Topic.objects.filter(subject=subject, name__iexact=name).first()
    return topic or Topic.objects.create(subject=subject, name=name[:200])
