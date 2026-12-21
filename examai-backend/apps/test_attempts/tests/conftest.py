from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.test_series import services as ts
from apps.test_series.tests.conftest import make_paper


def make_test(owner, *, n=4, answers=("A", "B", "C", "D"), marks="4", neg="1", status="published", visibility="private",
              answer_status="source_supported", **kw):
    paper = make_paper(owner, n, answers=answers, answer_status=answer_status)
    test = ts.create_from_paper(owner, paper, {"title": "T", "marks_per_question": Decimal(marks),
                                               "negative_marks_per_question": Decimal(neg), "duration_minutes": 30, **kw})
    if visibility == "public":
        test.visibility = "public"; test.save()
    if status == "published":
        test.publication_status, test.published_at = "published", timezone.now(); test.save()
    return test


@pytest.fixture
def mk_test():
    return make_test


def tq_ids(test):
    return list(test.test_questions.order_by("position").values_list("pk", flat=True))
