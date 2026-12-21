import itertools

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

_counter = itertools.count(1)


@pytest.fixture(autouse=True)
def _clean_cache():
    cache.clear()          # resets throttling counters between tests
    yield
    cache.clear()


@pytest.fixture
def client():
    return APIClient()


@pytest.fixture
def make_user(db):
    from apps.accounts.models import StudentProfile, User

    def _make(role="student", password="Str0ng-Pass-123", email=None, **extra):
        n = next(_counter)
        user = User.objects.create_user(
            username=extra.pop("username", f"user{n}"), email=email or f"user{n}@example.com", password=password,
            full_name=extra.pop("full_name", f"User {n}"), role=role, email_verified=True, **extra)
        StudentProfile.objects.get_or_create(user=user)
        return user
    return _make


@pytest.fixture
def auth():
    """auth(user) -> APIClient authenticated with a real JWT for that user."""
    from rest_framework_simplejwt.tokens import RefreshToken

    def _auth(user):
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(user).access_token}")
        return c
    return _auth


@pytest.fixture
def student(make_user):
    return make_user("student")


@pytest.fixture
def admin_user(make_user):
    return make_user("administrator")


@pytest.fixture
def moderator(make_user):
    from apps.core.permissions import DEFAULT_MODERATOR_PERMISSIONS
    return make_user("moderator", moderator_permissions=list(DEFAULT_MODERATOR_PERMISSIONS))


@pytest.fixture(autouse=True)
def _clean_storage():
    from apps.core.storage import MemoryStorage
    MemoryStorage._files.clear()
    yield
    MemoryStorage._files.clear()
