"""Suspend -> locked out -> reactivate -> back in, with every piece of the user's data intact."""
import pytest
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.question_papers.models import UploadedPaper
from apps.results.models import TestResult
from apps.test_attempts.tests.conftest import make_test, tq_ids
from apps.test_series.tests.conftest import make_paper

pytestmark = pytest.mark.django_db
AD = "/api/v1/admin/"
A = "/api/v1/attempts/"
PW = "Str0ng-Pass-123"


def _login(username, password=PW):
    return APIClient().post("/api/v1/auth/login/", {"identifier": username, "password": password}, format="json")


def test_suspend_blocks_login_reactivate_restores_it_and_keeps_all_data(auth, admin_user, make_user):
    user = make_user(username="aspirant1")
    paper = make_paper(user)
    test = make_test(user)
    owner = auth(user)
    attempt = owner.post(A + "start/", {"test": str(test.pk)}, format="json").data
    ids = tq_ids(test)
    assert owner.post(f"{A}{attempt['id']}/submit/", {"responses": [
        {"test_question": ids[0], "selected_option": "A"}]}, format="json").status_code in (200, 201)

    login = _login("aspirant1")
    assert login.status_code == 200
    old_access, old_refresh = login.data["access"], login.data["refresh"]

    counts_before = (UploadedPaper.objects.filter(uploaded_by=user).count(), TestResult.objects.filter(user=user).count())
    assert counts_before[0] >= 1 and counts_before[1] == 1

    # --- suspend ---------------------------------------------------------------------------------------
    adm = auth(admin_user)
    assert adm.patch(f"{AD}users/{user.pk}/state/", {"status": "suspended"}, format="json").status_code == 200

    blocked = _login("aspirant1")
    assert blocked.status_code in (400, 401, 403)
    assert "suspended" in str(blocked.data).lower() or "disabled" in str(blocked.data).lower() or blocked.status_code == 401
    live = APIClient()
    live.credentials(HTTP_AUTHORIZATION=f"Bearer {old_access}")
    assert live.get("/api/v1/users/me/").status_code == 401                 # live access token dies at once
    assert APIClient().post("/api/v1/auth/token/refresh/", {"refresh": old_refresh}, format="json").status_code in (400, 401)

    # data is NOT deleted while suspended
    assert (UploadedPaper.objects.filter(uploaded_by=user).count(), TestResult.objects.filter(user=user).count()) == counts_before

    # --- reactivate ------------------------------------------------------------------------------------
    assert adm.patch(f"{AD}users/{user.pk}/state/", {"status": "active"}, format="json").status_code == 200
    again = _login("aspirant1")
    assert again.status_code == 200
    # tokens issued BEFORE the suspension stay dead; a fresh login works
    assert live.get("/api/v1/users/me/").status_code == 401
    fresh = APIClient()
    fresh.credentials(HTTP_AUTHORIZATION=f"Bearer {again.data['access']}")
    assert fresh.get("/api/v1/users/me/").status_code == 200

    # previous data intact and still visible to its owner
    assert (UploadedPaper.objects.filter(uploaded_by=user).count(), TestResult.objects.filter(user=user).count()) == counts_before
    assert fresh.get(f"/api/v1/papers/{paper.pk}/").status_code == 200
    assert fresh.get("/api/v1/results/").data["count"] == 1
    ov = adm.get(f"{AD}users/{user.pk}/overview/").data
    assert ov["counts"]["papers"] >= 1 and ov["results"]
    assert User.objects.get(pk=user.pk).status == "active"
