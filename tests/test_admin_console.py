"""Admin Console: role-based access on every endpoint, announcements lifecycle, notifications, activity log, last-admin protection."""
from tests.conftest import PW, make_admin, make_user, second_client

ADMIN_GETS = ["/api/admin/stats", "/api/admin/users", "/api/admin/users/1", "/api/admin/announcements", "/api/admin/notifications", "/api/admin/notifications/abc", "/api/admin/audit"]


def test_every_admin_endpoint_is_closed_to_normal_users_and_anonymous(alice, client):
    for url in ADMIN_GETS:
        assert alice.get(url).status_code == 403, url
    assert alice.post("/api/admin/announcements", json={"message": "x"}).status_code == 403
    assert alice.patch("/api/admin/announcements/1", json={"message": "x"}).status_code == 403
    assert alice.delete("/api/admin/announcements/1").status_code == 403
    assert alice.post("/api/admin/notifications", json={"title": "t", "message": "m"}).status_code == 403
    assert alice.patch("/api/admin/users/1", json={"is_active": False}).status_code == 403
    from fastapi.testclient import TestClient
    from app.main import app
    anon = TestClient(app)
    for url in ADMIN_GETS:
        assert anon.get(url).status_code == 401, url


def test_a_user_cannot_promote_themselves(alice):
    me = alice.get("/api/auth/me").json()["user"]
    r = alice.patch("/api/users/me", json={"role": "admin", "full_name": "Alice"})   # unknown field is ignored, never applied
    assert r.status_code in (200, 422)
    assert alice.get("/api/auth/me").json()["user"]["role"] == "user"
    assert alice.patch(f"/api/admin/users/{me['id']}", json={"role": "admin"}).status_code == 403


def test_announcement_lifecycle_and_visibility_for_users(alice):
    admin = make_admin()
    draft = admin.post("/api/admin/announcements", json={"title": "Maintenance", "message": "Tonight 10pm", "level": "critical", "published": False})
    assert draft.status_code == 201 and draft.json()["published"] is False
    aid = draft.json()["id"]
    assert alice.get("/api/announcements").json()["items"] == []                                   # drafts are invisible to users
    assert admin.patch(f"/api/admin/announcements/{aid}", json={"published": True}).json()["published"] is True
    seen = alice.get("/api/announcements").json()["items"]
    assert [(a["title"], a["level"]) for a in seen] == [("Maintenance", "critical")]
    assert admin.patch(f"/api/admin/announcements/{aid}", json={"message": "Tonight 11pm", "level": "warning"}).json()["message"] == "Tonight 11pm"
    assert admin.get("/api/admin/announcements?status=published").json()["items"][0]["level"] == "warning"
    assert admin.get("/api/admin/announcements?status=draft").json()["items"] == []
    assert admin.patch(f"/api/admin/announcements/{aid}", json={"published": False}).status_code == 200
    assert alice.get("/api/announcements").json()["items"] == []
    assert admin.post("/api/admin/announcements", json={"message": "x", "level": "bogus"}).status_code == 422
    assert admin.delete(f"/api/admin/announcements/{aid}").status_code == 204
    assert admin.get("/api/admin/announcements").json()["items"] == []
    assert admin.delete(f"/api/admin/announcements/{aid}").status_code == 404


def test_notifications_to_all_and_selected_with_read_status(alice):
    bob = second_client()
    admin = make_admin()
    ids = {u["email"]: u["id"] for u in admin.get("/api/admin/users").json()["items"]}
    r = admin.post("/api/admin/notifications", json={"title": "Hello all", "message": "Welcome", "category": "update", "audience": "all"})
    assert r.status_code == 201 and r.json()["recipients"] == 3
    r2 = admin.post("/api/admin/notifications", json={"title": "Just Bob", "message": "Hi Bob", "audience": "selected", "user_ids": [ids["bob@example.com"]]})
    assert r2.json()["recipients"] == 1
    assert alice.get("/api/notifications").json()["unread"] == 1 and bob.get("/api/notifications").json()["unread"] == 2
    item = alice.get("/api/notifications").json()["items"][0]
    assert item["title"] == "Hello all" and item["read"] is False
    assert bob.post(f"/api/notifications/{item['id']}/read").status_code == 404                     # not Bob's row: no cross-user access
    assert alice.post(f"/api/notifications/{item['id']}/read").json()["unread"] == 0
    assert bob.post("/api/notifications/read-all").json()["unread"] == 0
    hist = {n["title"]: n for n in admin.get("/api/admin/notifications").json()["items"]}
    assert hist["Hello all"]["recipients"] == 3 and hist["Hello all"]["read"] == 2 and hist["Hello all"]["unread"] == 1
    assert {x["name"]: x["read"] for x in admin.get(f"/api/admin/notifications/{hist['Just Bob']['batchId']}").json()["items"]} == {"Bob": True}
    assert admin.post("/api/admin/notifications", json={"title": "x", "message": "y", "audience": "selected", "user_ids": []}).status_code == 400
    assert admin.post("/api/admin/notifications", json={"title": "x", "message": "y", "audience": "selected", "user_ids": [9999]}).status_code == 400


def test_activity_log_records_admin_actions_in_order(alice):
    admin = make_admin()                                    # logging in as an administrator is itself logged
    a = admin.post("/api/admin/announcements", json={"message": "Note"}).json()
    admin.patch(f"/api/admin/announcements/{a['id']}", json={"message": "Note 2"})
    admin.post("/api/admin/notifications", json={"title": "T", "message": "M"})
    bob_id = second_client("carol@example.com").get("/api/auth/me").json()["user"]["id"]
    admin.patch(f"/api/admin/users/{bob_id}", json={"is_active": False})
    actions = [e["action"] for e in admin.get("/api/admin/audit").json()["items"]]
    assert actions[0] == "user.disable"
    for wanted in ("admin.login", "announcement.create", "announcement.update", "notification.send"):
        assert wanted in actions, wanted
    assert actions.index("announcement.update") < actions.index("announcement.create")            # newest first
    only = admin.get("/api/admin/audit?group=announcements").json()["items"]
    assert only and all(e["action"].startswith("announcement.") for e in only)
    assert admin.get("/api/admin/audit?group=bogus").status_code == 422
    assert admin.get("/api/admin/audit").json()["items"][0]["adminEmail"] == "root@example.com"


def test_user_search_status_filter_details_and_last_admin_protection(alice):
    admin = make_admin()
    assert [u["email"] for u in admin.get("/api/admin/users?q=ALICE").json()["items"]] == ["alice@example.com"]
    assert admin.get("/api/admin/users?q=%25").json()["items"] == []                                 # '%' is literal, not a wildcard
    uid = admin.get("/api/admin/users?q=alice").json()["items"][0]["id"]
    d = admin.get(f"/api/admin/users/{uid}").json()
    assert "passwordhash" not in str(d).lower().replace("_", "") and "argon2" not in str(d).lower() and d["email"] == "alice@example.com" and "activeSessions" in d
    admin.patch(f"/api/admin/users/{uid}", json={"is_active": False})
    assert [u["email"] for u in admin.get("/api/admin/users?status=inactive").json()["items"]] == ["alice@example.com"]
    assert alice.get("/api/users/me").status_code in (401, 403)                                    # deactivated users are locked out immediately
    s = admin.get("/api/admin/stats").json()
    assert s["inactiveUsers"] == 1 and s["activeUsers"] == 1 and s["users"] == 2 and "recentActivity" in s
    me = admin.get("/api/auth/me").json()["user"]["id"]
    assert admin.patch(f"/api/admin/users/{me}", json={"is_active": False}).status_code in (400, 403, 409)   # cannot lock out the last admin
    assert admin.post(f"/api/admin/users/{me}/delete", json={"confirm_email": "root@example.com"}).status_code in (400, 403, 409)


def test_existing_user_flows_still_work(alice):
    assert alice.get("/api/announcements").status_code == 200
    assert alice.get("/api/notifications").json() == {"items": [], "unread": 0}
    assert alice.post("/api/auth/change-password", json={"current_password": PW, "new_password": "Another-Pass9"}).status_code == 200
