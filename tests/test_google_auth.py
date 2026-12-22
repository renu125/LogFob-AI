import os
import tempfile
import time

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from google.auth import crypt, jwt
from google.auth.exceptions import TransportError
from google.oauth2 import id_token

from backend.app import create_app
from backend.models import User, db

CLIENT_ID = "123456-test.apps.googleusercontent.com"
EMAIL = "owner@example.com"
KID = "test-key-1"


def _keypair():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    public_pem = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    return private_pem, public_pem


GOOD_PRIVATE, GOOD_PUBLIC = _keypair()
OTHER_PRIVATE, _ = _keypair()


def make_token(private_pem=GOOD_PRIVATE, **overrides):
    now = int(time.time())
    claims = {
        "iss": "https://accounts.google.com", "aud": CLIENT_ID, "sub": "google-sub-1",
        "email": EMAIL, "email_verified": True, "iat": now, "exp": now + 3600,
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    signer = crypt.RSASigner.from_string(private_pem, key_id=KID)
    return jwt.encode(signer, claims).decode()


@pytest.fixture(autouse=True)
def google_env(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("GOOGLE_ALLOWED_EMAILS", f"{EMAIL}, other@example.com")
    monkeypatch.setattr(id_token, "_fetch_certs", lambda request, url: {KID: GOOD_PUBLIC})


@pytest.fixture()
def client():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///" + path.replace("\\", "/")})
    with app.app_context():
        db.drop_all()
        db.create_all()
    with app.test_client() as c:
        c.app_ref = app
        yield c
    with app.app_context():
        db.session.remove()
        db.drop_all()
    os.unlink(path)


def google_raw(client, token):
    return client.post("/api/auth/google", json={"credential": token})


def test_valid_token_signs_in_and_creates_session(client):
    r = google(client, make_token())
    assert r.status_code == 200 and r.get_json()["authenticated"] is True
    status = client.get("/api/auth/status").get_json()
    assert status["authenticated"] is True
    assert client.get("/api/products").status_code == 200  # session cookie really works


def test_second_login_reuses_same_user(client):
    google(client, make_token())
    client.post("/api/auth/logout")
    assert google(client, make_token()).status_code == 200
    with client.app_ref.app_context():
        assert User.query.filter_by(email=EMAIL).count() == 1


def test_existing_password_admin_with_same_email_is_linked(client):
    with client.app_ref.app_context():
        from werkzeug.security import generate_password_hash
        db.session.add(User(username="boss", password_hash=generate_password_hash("x" * 14), email=EMAIL, role="admin"))
        db.session.commit()
    assert google(client, make_token()).status_code == 200
    with client.app_ref.app_context():
        user = User.query.filter_by(email=EMAIL).one()
        assert user.username == "boss" and user.google_sub == "google-sub-1"


def test_wrong_client_id_gives_clear_message(client):
    r = google(client, make_token(aud="someone-else.apps.googleusercontent.com"))
    assert r.status_code == 401
    assert "VITE_GOOGLE_CLIENT_ID" in r.get_json()["error"]


def test_expired_token(client):
    now = int(time.time())
    r = google(client, make_token(iat=now - 7200, exp=now - 3600))
    assert r.status_code == 401 and "expired" in r.get_json()["error"].lower()


def test_small_clock_skew_is_tolerated(client):
    now = int(time.time())
    assert google(client, make_token(iat=now + 5, exp=now + 3600)).status_code == 200


def test_forged_signature_rejected(client):
    r = google(client, make_token(private_pem=OTHER_PRIVATE))
    assert r.status_code == 401
    assert client.get("/api/auth/status").get_json()["authenticated"] is False


def test_wrong_issuer_rejected(client):
    assert google(client, make_token(iss="https://evil.example.com")).status_code == 401


def test_email_not_on_allow_list(client):
    r = google(client, make_token(email="stranger@example.com"))
    assert r.status_code == 403
    assert client.get("/api/auth/status").get_json()["authenticated"] is False


def test_unverified_email_rejected(client):
    assert google(client, make_token(email_verified=False)).status_code == 403


def test_missing_credential_and_garbage_token(client):
    assert client.post("/api/auth/google", json={}).status_code == 400
    assert google(client, "not-a-jwt").status_code == 401


def test_google_unreachable_returns_503(client, monkeypatch):
    def boom(request, url):
        raise TransportError("network down")
    monkeypatch.setattr(id_token, "_fetch_certs", boom)
    r = google(client, make_token())
    assert r.status_code == 503 and "Could not reach Google" in r.get_json()["error"]


@pytest.mark.parametrize("client_id,emails", [
    ("", EMAIL),
    ("your-google-oauth-web-client-id.apps.googleusercontent.com", EMAIL),
    (CLIENT_ID, ""),
    (CLIENT_ID, "your-google-email@gmail.com"),
])
def test_unconfigured_or_placeholder_settings_return_503(client, monkeypatch, client_id, emails):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", client_id)
    monkeypatch.setenv("GOOGLE_ALLOWED_EMAILS", emails)
    assert google(client, make_token()).status_code == 503
    assert client.get("/api/health").get_json()["google_auth_configured"] is False


def test_health_reports_configured(client):
    assert client.get("/api/health").get_json()["google_auth_configured"] is True


def test_quoted_env_values_are_accepted(client, monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", f'"{CLIENT_ID}"')
    monkeypatch.setenv("GOOGLE_ALLOWED_EMAILS", f'"{EMAIL}"')
    assert google(client, make_token()).status_code == 200


def google(client, token):
    """Google sign-in, finishing the new-user credentials step when asked."""
    r = google_raw(client, token)
    if (r.get_json() or {}).get("needs_credentials"):
        r = client.post("/api/auth/register", json={"username": "newuser", "password": "p" * 12, "confirm_password": "p" * 12})
        r.status_code = 200 if r.status_code == 201 else r.status_code
    return r


def test_new_google_user_must_create_credentials_then_can_use_password(client):
    assert google_raw(client, make_token()).get_json()["needs_credentials"] is True
    assert client.get("/api/products").status_code == 401
    assert google(client, make_token()).status_code == 200
    client.post("/api/auth/logout")
    for name in ("newuser", EMAIL):
        assert client.post("/api/auth/login", json={"username": name, "password": "p" * 12}).status_code == 200


def test_register_needs_google_and_login_is_rate_limited(client):
    assert client.post("/api/auth/register", json={}).status_code == 401
    codes = [client.post("/api/auth/login", json={"username": "x", "password": "y"}).status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]
