"""Local test data for e2e/engine.mjs (run ONLY against a throw-away test database):
   python manage.py shell < e2e/seed_engine.py
Puts realistic decision details on the first questions of the papers called "AI Flow Paper <device>"."""
from apps.question_papers.models import UploadedPaper
from apps.questions.models import CorrectAnswer
from apps.questions.services import apply_answer

S = CorrectAnswer.Status
for paper in UploadedPaper.objects.filter(title__startswith="AI Flow Paper"):
    qs = list(paper.questions.order_by("question_number"))
    if len(qs) < 4:
        continue
    q1, q2, q3, q4 = qs[:4]
    decision = {"mode": "multi", "agreement": "agree",
                "providers": {"gemini": {"answer": "B", "confidence": 0.9, "model": "g", "explanation": "because g"},
                              "openai": {"answer": "B", "confidence": 0.9, "model": "o", "explanation": "because o"}},
                "other_options": {"A": "A is wrong because x"},
                "math": {"expression": "2+2", "value": "4", "option": "B", "source": "question"},
                "date_check": {"ok": False, "note": "Current-affairs question: no dated source"}}
    apply_answer(q1, option="B", status=S.AI_AGREEMENT, source="ai", change_type="ai_generated", decision=decision, confidence=0.9,
                 reason="seed", explanation="Both AIs chose B", short_explanation="Both AIs chose B")
    apply_answer(q3, option=None, status=S.GENERATION_FAILED, source="ai", change_type="ai_generated", reason="Generation failed: seed",
                 short_explanation="The AI request for this question failed. Press 'Retry missing / failed'.")
print("seeded engine test data")
