"""Reference data. Real exam bodies/subjects only — no student data, no answers."""
from .models import Examination

DEFAULT_EXAMINATIONS = [
    ("RPSC", "Rajasthan Public Service Commission", "State services and recruitment exams conducted by RPSC."),
    ("RSSB / RSMSSB", "Rajasthan Staff Selection Board", "Subordinate and ministerial recruitment exams conducted by RSSB."),
    ("Rajasthan Basic Computer Instructor", "Rajasthan Staff Selection Board", "Basic Computer Instructor recruitment exam."),
    ("REET", "Board of Secondary Education, Rajasthan", "Rajasthan Eligibility Examination for Teachers."),
    ("CET", "Rajasthan Staff Selection Board", "Common Eligibility Test."),
    ("Patwar", "Rajasthan Staff Selection Board", "Patwari recruitment exam."),
    ("LDC", "Rajasthan Staff Selection Board", "Lower Division Clerk recruitment exam."),
    ("Rajasthan Police", "Rajasthan Police Recruitment Board", "Constable / Sub-Inspector recruitment exams."),
    ("Other Rajasthan Government Exams", "Various", "Other Rajasthan government recruitment examinations."),
]


def seed_default_examinations():
    created = 0
    for name, authority, description in DEFAULT_EXAMINATIONS:
        _, was_created = Examination.objects.get_or_create(
            name__iexact=name, defaults={"name": name, "authority": authority, "description": description})
        created += was_created
    return created
