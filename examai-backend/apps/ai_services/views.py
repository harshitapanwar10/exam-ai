from drf_spectacular.utils import OpenApiTypes, extend_schema
from rest_framework import mixins, viewsets
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.exceptions import Forbidden
from apps.core.permissions import IsFullAdmin
from apps.core.throttles import AIRateThrottle
from apps.question_papers.models import UploadedPaper
from apps.question_papers.services import papers_visible_to
from apps.questions.serializers import QuestionSerializer
from apps.questions.services import can_edit_question

from . import assistant, quota, services
from .models import AIEngineConfig, AIJob
from .serializers import (AIJobSerializer, EngineConfigSerializer, AskSerializer, ConceptSerializer, ExplainMCQSerializer, GenerateAnswersSerializer,
                          SimilarMCQSerializer, TopicQuestionsSerializer, RecommendSerializer, AnalyzeMistakesSerializer)

from rest_framework.generics import get_object_or_404


class _AI(APIView):
    throttle_classes = [AIRateThrottle]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if getattr(self, "block_during_test", True):
            from apps.core.exceptions import Conflict
            from apps.test_attempts.services import user_has_active_attempt
            if user_has_active_attempt(request.user):
                raise Conflict("The AI helper is switched off while a test is in progress.", "attempt_in_progress")


class GenerateAnswersView(_AI):
    block_during_test = False
    @extend_schema(request=GenerateAnswersSerializer, responses={202: AIJobSerializer}, tags=["ai"])
    def post(self, request, paper_id):
        s = GenerateAnswersSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        paper = get_object_or_404(papers_visible_to(request.user), pk=paper_id)
        d = s.validated_data
        job = services.start_answer_job(paper, request.user, force=d["force"], question_ids=d.get("question_ids"), only_missing=d["only_missing"],
                                        only_uncertain=d["only_uncertain"], mode=d.get("mode", ""))
        return Response(AIJobSerializer(job).data, status=202)


class AIStatusView(APIView):
    @extend_schema(responses=OpenApiTypes.OBJECT, tags=["ai"])
    def get(self, request):
        return Response(services.ai_status())


class TestConnectionView(APIView):
    """Administrators only: checks the AI key and model without exposing the key."""
    permission_classes = [IsFullAdmin]
    throttle_classes = [AIRateThrottle]

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT, tags=["ai"])
    def post(self, request):
        return Response(services.test_connection())


class PaperAnswerStatusView(APIView):
    """Progress + counts for one paper's answer key (polled by the answer-key page)."""
    @extend_schema(responses=OpenApiTypes.OBJECT, tags=["ai"])
    def get(self, request, paper_id):
        paper = get_object_or_404(papers_visible_to(request.user), pk=paper_id)
        job = paper.ai_jobs.order_by("-created_at").first()
        return Response({"ai": services.ai_status(), "summary": services.paper_answer_summary(paper),
                         "job": AIJobSerializer(job).data if job else None})


class JobViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = AIJobSerializer
    filterset_fields = ["paper", "status"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):          # schema generation has no real user
            return AIJob.objects.none()
        qs = AIJob.objects.select_related("paper")
        u = self.request.user
        from apps.core.permissions import is_full_admin
        return qs if is_full_admin(u) else qs.filter(requested_by=u)


class EngineView(APIView):
    """Admin only: read / change how the decision engine chooses providers. Keys stay in the server environment."""
    permission_classes = [IsFullAdmin]
    throttle_classes = []

    @extend_schema(responses={200: OpenApiTypes.OBJECT}, tags=["ai"])
    def get(self, request):
        return Response(services.engine_overview())

    @extend_schema(request=EngineConfigSerializer, responses={200: OpenApiTypes.OBJECT}, tags=["ai"])
    def patch(self, request):
        s = EngineConfigSerializer(data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        from django.conf import settings
        if s.validated_data.get("free_only") is False and settings.FREE_ONLY_MODE:
            from rest_framework.exceptions import ValidationError
            raise ValidationError({"free_only": "Free-only mode is locked ON by the server (FREE_ONLY_MODE in Render). To allow paid providers the owner must set FREE_ONLY_MODE=False there first."})
        cfg = AIEngineConfig.get()
        for k, v in s.validated_data.items():
            setattr(cfg, k, v)
        cfg.save()
        return Response(services.engine_overview())


class EngineResumeView(APIView):
    """Admin only: let a paused (free quota used up) provider be asked again now. It never enables a paid provider."""
    permission_classes = [IsFullAdmin]
    throttle_classes = []

    @extend_schema(request=OpenApiTypes.OBJECT, responses={200: OpenApiTypes.OBJECT}, tags=["ai"])
    def post(self, request, name):
        from . import decision, providers
        if name not in providers.PROVIDERS:
            raise Forbidden("Unknown provider.")
        decision.clear_exhausted(name)
        return Response({"ok": True, "provider": name})


class EngineTestProviderView(APIView):
    """Admin only: one real request to one provider (so you see whether ITS key and model work). Never returns the key."""
    permission_classes = [IsFullAdmin]
    throttle_classes = []

    @extend_schema(request=OpenApiTypes.OBJECT, responses={200: OpenApiTypes.OBJECT}, tags=["ai"])
    def post(self, request, name):
        from . import providers
        if name not in providers.PROVIDERS:
            raise Forbidden("Unknown provider.")
        try:
            res = providers.build_provider(name).check()
            return Response({"ok": True, "provider": name, "model": res["model"], "latency_ms": res["latency_ms"],
                             "message": f"{providers.LABELS[name]} answered a real request."})
        except providers.AIConfigurationError as e:
            return Response({"ok": False, "provider": name, "code": "not_configured", "message": str(e)})
        except providers.AIError as e:
            return Response({"ok": False, "provider": name, "code": type(e).__name__, "message": str(e)})


class CancelJobView(APIView):
    @extend_schema(request=None, responses=AIJobSerializer, tags=["ai"])
    def post(self, request, job_id):
        job = get_object_or_404(AIJob.objects.select_related("paper"), pk=job_id)
        return Response(AIJobSerializer(services.cancel_job(job, request.user)).data)


class UsageView(APIView):
    @extend_schema(responses=OpenApiTypes.OBJECT, tags=["ai"])
    def get(self, request):
        return Response(quota.usage(request.user))


class AskView(_AI):
    @extend_schema(request=AskSerializer, responses=OpenApiTypes.OBJECT, tags=["ai"])
    def post(self, request):
        s = AskSerializer(data=request.data); s.is_valid(raise_exception=True)
        return Response(assistant.ask(request.user, s.validated_data["question"], s.validated_data["language"]))


class ExplainConceptView(_AI):
    @extend_schema(request=ConceptSerializer, responses=OpenApiTypes.OBJECT, tags=["ai"])
    def post(self, request):
        s = ConceptSerializer(data=request.data); s.is_valid(raise_exception=True)
        return Response(assistant.explain_concept(request.user, s.validated_data["topic"], s.validated_data["language"]))


class RevisionNotesView(_AI):
    @extend_schema(request=ConceptSerializer, responses=OpenApiTypes.OBJECT, tags=["ai"])
    def post(self, request):
        s = ConceptSerializer(data=request.data); s.is_valid(raise_exception=True)
        return Response(assistant.revision_notes(request.user, s.validated_data["topic"], s.validated_data["language"]))


def _owned_question(user, qid):
    from apps.questions.services import questions_visible_to
    q = get_object_or_404(questions_visible_to(user), pk=qid)
    if not can_edit_question(user, q):
        raise Forbidden("You cannot use this question.")
    return q


class ExplainMCQView(_AI):
    @extend_schema(request=ExplainMCQSerializer, responses=OpenApiTypes.OBJECT, tags=["ai"])
    def post(self, request):
        s = ExplainMCQSerializer(data=request.data); s.is_valid(raise_exception=True)
        d = s.validated_data
        q = _owned_question(request.user, d["question_id"]) if d.get("question_id") else None
        return Response(assistant.explain_mcq(request.user, question=q, text=d.get("question_text"),
                                              options=d.get("options"), language=d["language"]))


class SimilarMCQsView(_AI):
    @extend_schema(request=SimilarMCQSerializer, responses=OpenApiTypes.OBJECT, tags=["ai"])
    def post(self, request):
        s = SimilarMCQSerializer(data=request.data); s.is_valid(raise_exception=True)
        d = s.validated_data
        base = _owned_question(request.user, d["question_id"])
        items, saved = assistant.generate_mcqs(request.user, instruction={"similar_to": assistant._mcq_payload(base)},
                                               count=d["count"], language=d["language"], save=d["save"],
                                               examination=base.examination, subject=base.subject, topic=base.topic)
        return Response({"generated": items, "saved_questions": QuestionSerializer(saved, many=True, context={"request": request}).data})


class TopicQuestionsView(_AI):
    @extend_schema(request=TopicQuestionsSerializer, responses=OpenApiTypes.OBJECT, tags=["ai"])
    def post(self, request):
        s = TopicQuestionsSerializer(data=request.data); s.is_valid(raise_exception=True)
        d = s.validated_data
        subject = d.get("subject") or (d["topic"].subject if d.get("topic") else None)
        exam = d.get("examination") or (subject.examination if subject else None)
        label = d.get("topic_text") or (d["topic"].name if d.get("topic") else subject.name)
        instruction = {"exam": exam.name if exam else "Rajasthan government exams", "subject": subject.name if subject else None,
                       "topic": label, "difficulty": d["difficulty"]}
        items, saved = assistant.generate_mcqs(request.user, instruction=instruction, count=d["count"], language=d["language"],
                                               save=d["save"], examination=exam, subject=subject, topic=d.get("topic"),
                                               feature="topic_questions")
        body = {"generated": items, "saved_questions": QuestionSerializer(saved, many=True, context={"request": request}).data}
        if d["create_test"] and saved:
            from apps.test_series import services as ts
            from apps.test_series.models import TestSeries
            from apps.test_series.serializers import TestSeriesSerializer
            test = TestSeries.objects.create(created_by=request.user, title=f"{label} practice (AI)", kind="topic", examination=exam,
                                             subject=subject, topic=d.get("topic"), language=d["language"],
                                             duration_minutes=d.get("duration_minutes") or max(5, len(saved) * 2))
            ts.set_questions(test, request.user, [{"question": q.pk} for q in saved])
            test.refresh_from_db()
            body["test"] = TestSeriesSerializer(test, context={"request": request}).data
        return Response(body)


class RecommendTopicsView(_AI):
    @extend_schema(request=RecommendSerializer, responses=OpenApiTypes.OBJECT, tags=["ai"])
    def post(self, request):
        from apps.analytics import services as an
        from apps.core.exceptions import Conflict
        s = RecommendSerializer(data=request.data); s.is_valid(raise_exception=True)
        weak = an.weak_topics(request.user, exam=s.validated_data.get("examination"))
        if not weak:
            raise Conflict("Not enough test data yet: attempt at least 5 classified questions per topic first.", "not_enough_data")
        return Response(assistant.recommend_topics(request.user, weak, s.validated_data["language"]))


class AnalyzeMistakesView(_AI):
    @extend_schema(request=AnalyzeMistakesSerializer, responses=OpenApiTypes.OBJECT, tags=["ai"])
    def post(self, request):
        from apps.core.exceptions import Conflict
        from apps.results.models import TestResult
        from apps.test_series.services import answers_released
        s = AnalyzeMistakesSerializer(data=request.data); s.is_valid(raise_exception=True)
        result = get_object_or_404(TestResult.objects.filter(user=request.user).select_related("test"), attempt_id=s.validated_data["attempt"])
        if not answers_released(result.test, request.user):
            raise Conflict("Answers for this test have not been released yet.", "answers_not_released")
        return Response(assistant.analyze_mistakes(request.user, result, s.validated_data["language"]))
