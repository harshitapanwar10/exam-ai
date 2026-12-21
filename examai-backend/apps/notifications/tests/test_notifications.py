import pytest

from apps.notifications.models import Notification
from apps.notifications.services import notify

pytestmark = pytest.mark.django_db
N = "/api/v1/notifications/"


def test_list_unread_and_mark_read(auth, student):
    for i in range(3):
        notify(student, "system", f"n{i}", "msg", {"x": i})
    c = auth(student)
    assert c.get(N).data["count"] == 3 and c.get(N + "unread-count/").data["unread"] == 3
    first = c.get(N).data["results"][0]["id"]
    r = c.post(N + "mark-read/", {"ids": [first]}, format="json")
    assert r.status_code == 200 and c.get(N + "unread-count/").data["unread"] == 2
    c.post(N + "mark-read/", {}, format="json")                      # no ids = mark all
    assert c.get(N + "unread-count/").data["unread"] == 0
    assert c.get(N + "?is_read=false").data["count"] == 0


def test_notifications_are_private(auth, student, make_user):
    n = notify(student, "system", "secret")
    other = auth(make_user("student"))
    assert other.get(N).data["count"] == 0 and other.get(f"{N}{n.pk}/").status_code == 404
    other.post(N + "mark-read/", {"ids": [str(n.pk)]}, format="json")
    n.refresh_from_db()
    assert n.is_read is False                                         # cannot mark someone else's notification


def test_notify_never_raises(student, monkeypatch):
    monkeypatch.setattr(Notification.objects, "create", lambda **k: (_ for _ in ()).throw(RuntimeError("db hiccup")))
    assert notify(student, "system", "x") is None


def test_requires_auth(client):
    assert client.get(N).status_code == 401 and client.post(N + "mark-read/", {}, format="json").status_code == 401
