from app.database import SessionLocal
from app.models.tables import PasswordResetToken, User, UserProfile
from tests.conftest import PW, make_admin, make_user, second_client


def test_register_login_logout_and_protected_routes(client):
    assert client.get("/api/portfolio/summary").status_code == 401
    u = make_user(client)
    assert u["role"] == "user" and "password" not in str(u).lower().replace("mustchangepassword", "")
    assert client.get("/api/auth/me").json()["authenticated"] is True
    assert client.get("/api/portfolio/summary").status_code == 200
    client.post("/api/auth/logout")
    assert client.get("/api/portfolio/summary").status_code == 401
    assert client.post("/api/auth/login", json={"email": "alice@example.com", "password": PW}).status_code == 200


def test_password_is_hashed_and_cookie_flags(client):
    r = client.post("/api/auth/register", json={"email": "h@example.com", "full_name": "H", "password": PW})
    assert "httponly" in r.headers["set-cookie"].lower() and "samesite=lax" in r.headers["set-cookie"].lower()
    with SessionLocal() as db:
        u = db.query(User).filter_by(email="h@example.com").one()
        assert u.password_hash.startswith("$argon2") and PW not in u.password_hash


def test_validation_and_duplicates(client):
    make_user(client)
    assert client.post("/api/auth/register", json={"email": "alice@example.com", "full_name": "x", "password": PW}).status_code == 409
    assert client.post("/api/auth/register", json={"email": "b@example.com", "full_name": "x", "password": "short"}).status_code == 422
    assert client.post("/api/auth/register", json={"email": "b@example.com", "full_name": "x", "password": "onlyletters"}).status_code == 422
    assert client.post("/api/auth/register", json={"email": "not-an-email", "full_name": "x", "password": PW}).status_code == 422
    bad = client.post("/api/auth/login", json={"email": "alice@example.com", "password": "wrong-pass1"})
    unknown = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "wrong-pass1"})
    assert bad.status_code == unknown.status_code == 401 and bad.json() == unknown.json()  # no account enumeration


def test_login_rate_limit(client):
    make_user(client)
    codes = [client.post("/api/auth/login", json={"email": "alice@example.com", "password": "nope-nope1"}).status_code for _ in range(12)]
    assert 429 in codes


def test_change_password_revokes_other_sessions(client):
    make_user(client)
    other = second_client("c@example.com")
    c2 = type(client)(client.app)
    c2.post("/api/auth/login", json={"email": "alice@example.com", "password": PW})
    assert client.post("/api/auth/change-password", json={"current_password": "bad", "new_password": "NewPass123!"}).status_code == 400
    assert client.post("/api/auth/change-password", json={"current_password": PW, "new_password": "NewPass123!"}).status_code == 200
    assert c2.get("/api/auth/me").json()["authenticated"] is False  # other device logged out
    assert client.get("/api/auth/me").json()["authenticated"] is True
    assert other.get("/api/auth/me").json()["authenticated"] is True  # different user untouched


def test_password_reset_flow(client, monkeypatch):
    make_user(client)
    sent = {}
    from app.services import auth_service
    monkeypatch.setattr(auth_service, "_send_reset_email", lambda to, link, otp, cfg: sent.update(to=to, link=link, otp=otp))
    assert client.post("/api/auth/forgot-password", json={"email": "ghost@example.com"}).status_code == 200  # same answer for unknown email
    assert not sent
    assert client.post("/api/auth/forgot-password", json={"email": "alice@example.com"}).status_code == 200
    token = sent["link"].split("token=")[1]
    with SessionLocal() as db:
        assert db.query(PasswordResetToken).one().token_hash != token  # only a hash is stored
    assert client.post("/api/auth/reset-password", json={"token": token, "new_password": "BrandNew123"}).status_code == 200
    assert client.post("/api/auth/reset-password", json={"token": token, "new_password": "Another123"}).status_code == 400  # single use
    assert client.post("/api/auth/login", json={"email": "alice@example.com", "password": "BrandNew123"}).status_code == 200


def test_bootstrap_admin_requires_env_and_forces_change(client, monkeypatch):
    from app.config import settings
    from app.services import auth_service
    with SessionLocal() as db:
        auth_service.bootstrap_admin(db)
        assert db.query(User).filter_by(role="admin").count() == 0  # no default admin
    monkeypatch.setattr(settings, "ADMIN_EMAIL", "boss@example.com")
    monkeypatch.setattr(settings, "ADMIN_PASSWORD", "BootPass123!")
    with SessionLocal() as db:
        auth_service.bootstrap_admin(db)
    c = type(client)(client.app)
    c.post("/api/auth/login", json={"email": "boss@example.com", "password": "BootPass123!"})
    assert c.get("/api/portfolio/summary").status_code == 403  # locked until password changed
    assert c.get("/api/admin/stats").status_code == 403
    assert c.post("/api/auth/change-password", json={"current_password": "BootPass123!", "new_password": "ChangedPass123"}).status_code == 200
    assert c.get("/api/admin/stats").status_code == 200


def test_cross_site_post_blocked(client):
    r = client.post("/api/auth/login", json={"email": "a@b.co", "password": "x"}, headers={"origin": "https://evil.example"})
    assert r.status_code == 403


def test_bootstrap_rejects_unusable_admin_credentials(client, monkeypatch):
    from app.config import settings
    from app.services import auth_service
    for email, pw in (("admin@localhost", "GoodPass123!"), ("not-an-email", "GoodPass123!"), ("ok@example.com", "short")):
        monkeypatch.setattr(settings, "ADMIN_EMAIL", email)
        monkeypatch.setattr(settings, "ADMIN_PASSWORD", pw)
        with SessionLocal() as db:
            auth_service.bootstrap_admin(db)
            assert db.query(User).filter_by(role="admin").count() == 0  # refused, not created-but-unusable


def _admin_client(client):
    from app.security import hash_password
    with SessionLocal() as db:
        a = User(email="boss@example.com", full_name="Boss", password_hash=hash_password("Admin-Pass-1!"), role="admin")
        a.profile = UserProfile(onboarding_completed=True)
        db.add(a)
        db.commit()
    assert client.post("/api/auth/login", json={"email": "boss@example.com", "password": "Admin-Pass-1!"}).status_code == 200
    return client


def test_reset_with_emailed_code_then_login(client, monkeypatch):
    make_user(client)
    client.post("/api/auth/logout")
    sent = {}
    from app.services import auth_service
    monkeypatch.setattr(auth_service, "_send_reset_email", lambda to, link, otp, cfg: sent.update(to=to, link=link, otp=otp))
    r = client.post("/api/auth/forgot-password", json={"email": "alice@example.com"})
    assert r.status_code == 200 and r.json()["method"] == "both"
    assert len(sent["otp"]) == 6 and sent["link"]
    with SessionLocal() as db:
        from app.models.tables import PasswordResetOtp
        assert db.query(PasswordResetOtp).one().code_hash != sent["otp"]          # only a hash is stored
    bad = client.post("/api/auth/reset-password-code", json={"email": "alice@example.com", "code": "000000" if sent["otp"] != "000000" else "111111", "new_password": "BrandNew123"})
    assert bad.status_code == 400
    ok = client.post("/api/auth/reset-password-code", json={"email": "alice@example.com", "code": sent["otp"], "new_password": "BrandNew123"})
    assert ok.status_code == 200
    assert client.post("/api/auth/reset-password-code", json={"email": "alice@example.com", "code": sent["otp"], "new_password": "Another123"}).status_code == 400   # single use
    assert client.post("/api/auth/reset-password", json={"token": sent["link"].split("token=")[1], "new_password": "Another123"}).status_code == 400   # link died with the code
    assert client.post("/api/auth/login", json={"email": "alice@example.com", "password": "BrandNew123"}).status_code == 200


def test_code_is_burned_after_too_many_wrong_guesses(client, monkeypatch):
    make_user(client)
    sent = {}
    from app.services import auth_service
    monkeypatch.setattr(auth_service, "_send_reset_email", lambda to, link, otp, cfg: sent.update(otp=otp))
    client.post("/api/auth/forgot-password", json={"email": "alice@example.com"})
    wrong = "000000" if sent["otp"] != "000000" else "111111"
    for _ in range(5):
        assert client.post("/api/auth/reset-password-code", json={"email": "alice@example.com", "code": wrong, "new_password": "BrandNew123"}).status_code == 400
    from app.security import auth_limiter
    auth_limiter.reset()
    assert client.post("/api/auth/reset-password-code", json={"email": "alice@example.com", "code": sent["otp"], "new_password": "BrandNew123"}).status_code == 400
    assert client.post("/api/auth/reset-password-code", json={"email": "ghost@example.com", "code": "123456", "new_password": "BrandNew123"}).status_code == 400


def test_admin_email_settings_control_method_and_never_leak_password(client, monkeypatch):
    make_user(client)
    sent = {}
    from app.services import auth_service
    monkeypatch.setattr(auth_service, "_send_reset_email", lambda to, link, otp, cfg: sent.update(link=link, otp=otp, cfg=cfg))
    adm = _admin_client(type(client)(client.app))
    assert adm.get("/api/admin/email-config").json()["configured"] is False
    assert client.get("/api/admin/email-config").status_code in (401, 403)                      # not for ordinary users
    saved = adm.put("/api/admin/email-config", json={"host": "smtp.test", "port": 587, "security": "starttls", "username": "u@test", "password": "s3cret-app-pass",
                                                      "from_addr": "noreply@test.example", "base_url": "https://app.example.com/", "method": "otp", "minutes": 10, "enabled": True})
    assert saved.status_code == 200
    body = saved.text
    assert "s3cret-app-pass" not in body and saved.json()["password"]["configured"] and saved.json()["baseUrl"] == "https://app.example.com"
    client.post("/api/auth/forgot-password", json={"email": "alice@example.com"})
    assert sent["otp"] and sent["link"] is None and sent["cfg"].minutes == 10                   # code-only mode
    adm.put("/api/admin/email-config", json={"host": "smtp.test", "from_addr": "noreply@test.example", "base_url": "https://app.example.com", "method": "link"})
    client.post("/api/auth/forgot-password", json={"email": "alice@example.com"})
    assert sent["otp"] is None and sent["link"].startswith("https://app.example.com/#/reset-password?token=")   # link built from the admin address, not request headers
    assert adm.get("/api/admin/email-config").json()["password"]["configured"]                  # blank password on save keeps the stored one
    assert adm.put("/api/admin/email-config", json={"host": "smtp.test", "from_addr": "not-an-email"}).status_code in (400, 422)
    assert adm.delete("/api/admin/email-config").status_code == 200


def test_admin_email_test_reports_exact_failure_and_success(client, monkeypatch):
    adm = _admin_client(client)
    from app.services import auth_service
    import smtplib
    assert adm.post("/api/admin/email-config/test", json={}).status_code == 400                  # nothing configured
    def boom(msg, cfg=None): raise smtplib.SMTPAuthenticationError(535, b"bad creds")
    monkeypatch.setattr(auth_service, "smtp_deliver", boom)
    r = adm.post("/api/admin/email-config/test", json={"host": "smtp.test", "username": "u", "password": "p", "from_addr": "a@test.example"}).json()
    assert r["ok"] is False and "App Password" in r["message"]
    got = {}
    monkeypatch.setattr(auth_service, "smtp_deliver", lambda msg, cfg=None: got.update(to=msg["To"], host=cfg.host))
    r = adm.post("/api/admin/email-config/test", json={"host": "smtp.test", "from_addr": "a@test.example", "to": "me@example.com"}).json()
    assert r["ok"] is True and got == {"to": "me@example.com", "host": "smtp.test"}
    assert adm.get("/api/admin/email-config").json()["lastTest"]["ok"] is True
