"""Admin → Google Login: credential checks (no internet — Google is faked), secure storage, and that the login page follows the admin's switch."""
import pytest

from app.services import google_check as gc
from app.services.google_check import Reply, Unreachable

# Dummy test credentials only - NOT real. They are assembled from pieces on purpose: the format checker under test needs
# values shaped like Google's, but a complete literal would look like a real leaked credential to secret scanners.
CID = "123456789012-" + "dummy-test-client-id" + ".apps.googleusercontent" + ".com"
SECRET = "GOCSPX" + "-" + "dummy-test-secret-not-real-0000"
ORIGIN = "http://127.0.0.1:8000"


class FakeGoogle:
    """Behaves like Google for the three requests the checker makes. Override the attributes to simulate each failure."""
    offline = False
    client_known = True
    secret_ok = True
    redirect_registered = True

    def get(self, url, params=None):
        if self.offline:
            raise Unreachable("no route to host")
        if url == gc.DISCOVERY_URL:
            return Reply(200, "{}")
        if not self.client_known:
            return Reply(401, "<h1>Error 401: invalid_client</h1> The OAuth client was not found.")
        if not self.redirect_registered:
            return Reply(400, "Error 400: redirect_uri_mismatch")
        return Reply(302, "", None, "https://accounts.google.com/v3/signin")

    def post(self, url, data):
        if self.offline:
            raise Unreachable("no route to host")
        if not self.client_known:
            return Reply(401, "", {"error": "invalid_client", "error_description": "The OAuth client was not found."})
        if not self.secret_ok:
            return Reply(401, "", {"error": "invalid_client", "error_description": "Unauthorized"})
        return Reply(400, "", {"error": "invalid_grant", "error_description": "Bad Request"})   # right credentials, fake code


def status(result, check_id):
    return next(c["status"] for c in result["checks"] if c["id"] == check_id)


# ------------------------------------------------------------------ the checker itself
def test_everything_correct_passes():
    r = gc.run_checks(CID, SECRET, "", ORIGIN, FakeGoogle())
    assert r["ok"] is True
    assert [status(r, i) for i in ("client_id_format", "secret_format", "reachable", "client_exists", "secret_live")] == ["pass"] * 5
    assert status(r, "origins") == "info"          # cannot be verified from the server, and says so


def test_client_id_only_is_enough_for_the_popup_button():
    r = gc.run_checks(CID, "", "", ORIGIN, FakeGoogle())
    assert r["ok"] is True and status(r, "secret_format") == "skip" and not any(c["id"] == "secret_live" for c in r["checks"])


@pytest.mark.parametrize("bad", ["", "my-app", "123456789012-abc", SECRET, "123 456.apps.googleusercontent.com"])
def test_malformed_client_id_is_rejected_without_calling_google(bad):
    class Boom(FakeGoogle):
        def get(self, *a, **k): raise AssertionError("must not call Google for a malformed ID")
        post = get
    r = gc.run_checks(bad, "", "", ORIGIN, Boom())
    assert r["ok"] is False and status(r, "client_id_format") == "fail" and status(r, "client_exists") == "skip"


def test_secret_that_is_really_a_client_id_is_caught():
    r = gc.run_checks(CID, CID, "", ORIGIN, FakeGoogle())
    assert r["ok"] is False and status(r, "secret_format") == "fail"


def test_unknown_client_id_fails():
    g = FakeGoogle(); g.client_known = False
    r = gc.run_checks(CID, SECRET, "", ORIGIN, g)
    assert r["ok"] is False and status(r, "client_exists") == "fail" and status(r, "secret_live") == "fail"
    assert "does not exist" in r["message"]


def test_wrong_secret_fails_with_a_clear_message():
    g = FakeGoogle(); g.secret_ok = False
    r = gc.run_checks(CID, SECRET, "", ORIGIN, g)
    assert r["ok"] is False and status(r, "client_exists") == "pass" and status(r, "secret_live") == "fail"
    assert "secret" in r["message"].lower()


def test_unregistered_redirect_uri_fails_only_when_one_was_given():
    g = FakeGoogle(); g.redirect_registered = False
    assert gc.run_checks(CID, "", "https://example.com/cb", ORIGIN, g)["ok"] is False
    assert gc.run_checks(CID, "", "", ORIGIN, g)["ok"] is True      # the placeholder redirect is expected to be refused


def test_offline_server_is_reported_as_not_working_rather_than_working():
    g = FakeGoogle(); g.offline = True
    r = gc.run_checks(CID, SECRET, "", ORIGIN, g)
    assert r["ok"] is False and status(r, "reachable") == "fail" and status(r, "client_exists") == "skip"


@pytest.mark.parametrize("uri,expected", [("", "skip"), ("https://example.com/cb", "pass"), ("http://localhost:8000/cb", "pass"), ("http://example.com/cb", "fail"),
                                           ("https://example.com/cb#x", "fail"), ("https://example.com/*", "fail"), ("example.com/cb", "fail")])
def test_redirect_uri_rules(uri, expected):
    assert gc.check_redirect_format(uri)["status"] == expected


def test_modern_secret_prefix_is_not_required_but_is_flagged():
    assert gc.check_secret_format("a" * 24)["status"] == "warn"
    assert gc.check_secret_format("has space " * 3)["status"] == "fail"


# ------------------------------------------------------------------ admin endpoints
@pytest.fixture
def google(monkeypatch):
    fake = FakeGoogle()
    monkeypatch.setattr(gc, "Http", lambda: fake)
    return fake


def test_google_endpoints_are_admin_only(alice):
    assert alice.get("/api/admin/google-config").status_code == 403
    assert alice.post("/api/admin/google-config/test", json={}).status_code == 403
    assert alice.put("/api/admin/google-config", json={"client_id": CID}).status_code == 403
    assert alice.delete("/api/admin/google-config").status_code == 403


def test_save_test_and_login_page_follow_the_admin_switch(client, google):
    from tests.conftest import make_admin
    admin = make_admin()
    assert admin.get("/api/admin/google-config").json()["clientId"] == ""
    assert client.get("/api/auth/providers").json() == {"google": None}

    saved = admin.put("/api/admin/google-config", json={"client_id": CID, "client_secret": SECRET, "redirect_uri": "", "enabled": True})
    assert saved.status_code == 200
    body = saved.json()
    assert body["enabled"] is True and body["clientId"] == CID and body["secret"]["configured"] is True
    assert SECRET not in saved.text and body["secret"]["hint"] == f"{SECRET[:4]}…{SECRET[-4:]}"          # the secret is never sent back
    assert client.get("/api/auth/providers").json() == {"google": CID}                  # login page now offers Google

    t = admin.post("/api/admin/google-config/test", json={})                            # blank = test what is saved
    assert t.status_code == 200 and t.json()["ok"] is True
    assert admin.get("/api/admin/google-config").json()["lastCheck"]["matchesSaved"] is True

    google.secret_ok = False
    assert admin.post("/api/admin/google-config/test", json={}).json()["ok"] is False

    off = admin.put("/api/admin/google-config", json={"client_id": CID, "redirect_uri": "", "enabled": False}).json()   # no secret sent = keep it
    assert off["enabled"] is False and off["secret"]["configured"] is True
    assert client.get("/api/auth/providers").json() == {"google": None}


def test_secret_is_encrypted_in_the_database(client, google):
    from app.database import SessionLocal
    from app.models.tables import AppSetting
    from tests.conftest import make_admin
    make_admin().put("/api/admin/google-config", json={"client_id": CID, "client_secret": SECRET, "enabled": True})
    with SessionLocal() as db:
        stored = db.get(AppSetting, "google_client_secret").value
    assert stored.startswith("enc1:") and SECRET not in stored


def test_malformed_values_are_refused_and_nothing_is_saved(client, google):
    from tests.conftest import make_admin
    admin = make_admin()
    assert admin.put("/api/admin/google-config", json={"client_id": "nope", "enabled": True}).status_code == 400
    assert admin.put("/api/admin/google-config", json={"client_id": CID, "redirect_uri": "http://evil.example/cb", "enabled": True}).status_code == 400
    assert admin.get("/api/admin/google-config").json()["clientId"] == ""


def test_test_endpoint_can_check_unsaved_values(client, google):
    from tests.conftest import make_admin
    admin = make_admin()
    ok = admin.post("/api/admin/google-config/test", json={"client_id": CID, "client_secret": SECRET}).json()
    assert ok["ok"] is True
    assert admin.get("/api/admin/google-config").json()["clientId"] == ""               # testing never saves
    bad = admin.post("/api/admin/google-config/test", json={"client_id": "garbage"}).json()
    assert bad["ok"] is False


def test_remove_deletes_everything_and_switches_login_off(client, google):
    from tests.conftest import make_admin
    admin = make_admin()
    admin.put("/api/admin/google-config", json={"client_id": CID, "client_secret": SECRET, "enabled": True})
    assert admin.delete("/api/admin/google-config").json()["clientId"] == ""
    assert client.get("/api/auth/providers").json() == {"google": None}
    assert admin.delete("/api/admin/google-config").status_code == 404


def test_actions_are_logged_without_the_secret(client, google):
    from tests.conftest import make_admin
    admin = make_admin()
    admin.put("/api/admin/google-config", json={"client_id": CID, "client_secret": SECRET, "enabled": True})
    admin.post("/api/admin/google-config/test", json={})
    log = admin.get("/api/admin/audit?group=google")
    assert {e["action"] for e in log.json()["items"]} == {"google.config", "google.test"}
    assert SECRET not in log.text


def test_google_sign_in_uses_the_saved_client_id(client, google, monkeypatch):
    """The ID token's audience must equal the client ID saved in the admin page (and login must refuse when it is switched off)."""
    from app.services import auth_service
    from tests.conftest import make_admin
    admin = make_admin()
    r = client.post("/api/auth/google", json={"credential": "x" * 40})
    assert r.status_code == 400                                                           # not set up -> refused before contacting Google
    admin.put("/api/admin/google-config", json={"client_id": CID, "enabled": True})
    seen = {}
    monkeypatch.setattr(auth_service, "_verify_google_token", lambda cred, cid: seen.update(cid=cid) or {"email": "g.user@example.com", "name": "G User"})
    r = client.post("/api/auth/google", json={"credential": "x" * 40})
    assert r.status_code == 200 and seen["cid"] == CID and r.json()["user"]["email"] == "g.user@example.com"
