"""Stable names for choice sets so the OpenAPI schema has clear enum names (referenced by SPECTACULAR_SETTINGS)."""
from apps.accounts.models import StudentProfile, User
from apps.ai_services.models import AIJob
from apps.moderation.models import UserReport
from apps.question_papers.models import UploadedPaper
from apps.questions.models import AnswerHistory, CorrectAnswer, Question, QuestionOption
from apps.test_attempts.models import TestAttempt
from apps.test_series.models import TestSeries

UserRoleEnum = User.Role
UserStatusEnum = User.Status
ProfileLanguageEnum = StudentProfile.Language
PaperStatusEnum = UploadedPaper.Status
PaperPublicationEnum = UploadedPaper.Publication
TestPublicationEnum = TestSeries.Publication
TestLanguageEnum = TestSeries.Language
AnswerStatusEnum = CorrectAnswer.Status
OptionLabelEnum = QuestionOption.Label
AttemptStatusEnum = TestAttempt.Status
AIJobStatusEnum = AIJob.Status
ReportStatusEnum = UserReport.Status
QuestionVerificationEnum = Question.Verification
