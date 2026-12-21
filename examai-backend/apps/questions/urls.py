from rest_framework.routers import DefaultRouter

from .views import QuestionViewSet, SavedQuestionViewSet, WrongAnswerViewSet

router = DefaultRouter()
router.register("saved", SavedQuestionViewSet, basename="saved-question")
router.register("wrong-answers", WrongAnswerViewSet, basename="wrong-answer")
router.register("", QuestionViewSet, basename="question")
urlpatterns = router.urls
