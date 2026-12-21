import pytest

from apps.question_papers.models import UploadedPaper
from apps.questions.models import Question, QuestionOption
from apps.questions.services import apply_answer


def make_paper(user, n=4, *, status="awaiting_verification", answers=("A", "B", "C", "D"), answer_status="source_supported",
               publication="private", title="Paper"):
    import uuid
    p = UploadedPaper.objects.create(uploaded_by=user, title=title, original_filename="a.pdf", storage_location="x",
                                     file_format="pdf", file_size=1, content_hash=uuid.uuid4().hex * 2, status=status,
                                     publication_status=publication)
    for i in range(1, n + 1):
        q = Question.objects.create(paper=p, question_number=i, text_en=f"Question {i}?")
        for l in "ABCD":
            QuestionOption.objects.create(question=q, label=l, text_en=f"opt {l}")
        if answers and i <= len(answers) and answers[i - 1]:
            apply_answer(q, option=answers[i - 1], status=answer_status, source="manual", change_type="manual_correction")
    return p


@pytest.fixture
def mk_paper():
    return make_paper
