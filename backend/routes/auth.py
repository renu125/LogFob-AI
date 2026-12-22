from sqlalchemy import or_
import time
import os
import re
from datetime import datetime
from flask import Blueprint, jsonify, request, session, current_app
from werkzeug.security import generate_password_hash, check_password_hash
from .common import db, User, error, body, current_user, user_json, start_session, _google_setting

bp = Blueprint("auth", __name__)

@bp.before_app_request
def require_login_for_api():
    if not request.path.startswith("/api/") or request.method == "OPTIONS":
        return None
    public_endpoints = {
        "/api/health", "/api/auth/status", "/api/auth/setup",
        "/api/auth/login", "/api/auth/register", "/api/auth/google", "/api/auth/logout",
    }
    if request.path in public_endpoints:
        return None
    user_id = session.get("user_id")
    if not user_id:
        return error("Authentication required. Please sign in.",401)
    user = db.session.get(User, user_id)
    if not user or not user.is_active:
        session.clear()
        return error("Your session is no longer valid. Please sign in again.",401)
    return None

@bp.get("/api/auth/status")
def auth_status():
    user_count = User.query.count()
    user = current_user()
    return jsonify({
        "setup_required": user_count == 0,
        "authenticated": bool(user and user.is_active),
        "user": (user_json(user) if user and user.is_active else None),
    })

@bp.post("/api/auth/setup")
def auth_setup():
    if User.query.count() > 0:
        return error("Initial setup is already complete. Please sign in.",409)
    data = body()
    username = str(data.get("username", "")).strip().lower()
    password = str(data.get("password", ""))
    if not re.fullmatch(r"[a-z0-9_.-]{3,40}", username):
        return error("Username must be 3–40 characters and use letters, numbers, dot, underscore or hyphen.",400)
    if len(password) < 12:
        return error("Use a password with at least 12 characters.",400)
    user = User(username=username, password_hash=generate_password_hash(password), role="admin")
    db.session.add(user)
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        return error("The first account could not be created. Please retry.",409)
    start_session(user)
    return jsonify({"authenticated": True, "user": user_json(user)}), 201

USERNAME = r"[a-z0-9_.-]{3,40}"
_DUMMY_HASH = generate_password_hash("timing-placeholder")

@bp.post("/api/auth/login")
def auth_login():
    data = body()
    name = str(data.get("username", "")).strip().lower()
    password = str(data.get("password", ""))
    # Per-process limit: 5 failures in 15 minutes for each name and address.
    attempts = current_app.extensions.setdefault("login_failures", {})
    key, now = (name, request.remote_addr), time.time()
    recent = [t for t in attempts.get(key, []) if now - t < 900]
    if len(recent) >= 5:
        return error("Too many failed attempts. Try again in 15 minutes.", 429)
    user = User.query.filter(or_(User.username == name, User.email == name)).first()
    valid = check_password_hash(user.password_hash if user else _DUMMY_HASH, password)
    if not (user and valid and user.is_active):
        attempts[key] = recent + [now]
        return error("Incorrect username or password.", 401)
    attempts.pop(key, None)
    return sign_in(user)

def sign_in(user, status=200):
    start_session(user)
    user.last_login_at = datetime.utcnow()
    db.session.commit()
    return jsonify({"authenticated": True, "user": user_json(user)}), status

@bp.post("/api/auth/register")
def auth_register():
    """Create credentials for a new Google user, or reset them after Google re-verification."""
    pending = session.get("pending_google")
    if not pending or time.time() - pending["at"] > 600:
        return error("Please continue with Google again.", 401)
    data = body()
    password = str(data.get("password", ""))
    if len(password) < 12:
        return error("Use a password with at least 12 characters.", 400)
    if password != str(data.get("confirm_password", "")):
        return error("Passwords do not match.", 400)
    user = User.query.filter_by(google_sub=pending["sub"]).first()
    status = 200
    if not user:
        username = str(data.get("username", "")).strip().lower()
        if not re.fullmatch(USERNAME, username):
            return error("Username must be 3–40 characters: letters, numbers, dot, underscore or hyphen.", 400)
        if User.query.filter_by(username=username).first():
            return error("That username is not available.", 409)
        user = User(username=username, email=pending["email"], google_sub=pending["sub"], role="admin")
        db.session.add(user)
        status = 201
    if user.is_active is False:
        return error("This account is disabled.", 403)
    user.password_hash = generate_password_hash(password)
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        return error("The account could not be saved. Please retry.", 409)
    return sign_in(user, status)

@bp.post("/api/auth/google")
def auth_google():
    client_id = _google_setting("GOOGLE_CLIENT_ID")
    allowed_emails = {
        item.strip().strip("\"'").lower()
        for item in (os.getenv("GOOGLE_ALLOWED_EMAILS") or "").split(",")
        if item.strip() and not item.strip().lower().startswith("your-")
    }
    if not client_id:
        return error("Google sign-in is not configured. Set GOOGLE_CLIENT_ID in the backend environment (.env locally, Render Environment in production).",503)
    if not allowed_emails:
        return error("Google sign-in is restricted. Set GOOGLE_ALLOWED_EMAILS (comma-separated) in the backend environment.",503)

    data = body()
    credential = str(data.get("credential", "")).strip()
    if not credential:
        return error("Google credential is missing.",400)

    try:
        from google.oauth2 import id_token
        from google.auth.transport import requests as google_requests
        from google.auth.exceptions import GoogleAuthError, TransportError

        class _TimeoutRequest(google_requests.Request):
            # Google's default is 120 s, longer than gunicorn's 30 s worker timeout.
            def __call__(self, url, method="GET", body=None, headers=None, timeout=8, **kwargs):
                return super().__call__(url, method=method, body=body, headers=headers, timeout=timeout, **kwargs)

        claims = id_token.verify_oauth2_token(
            credential, _TimeoutRequest(), audience=client_id, clock_skew_in_seconds=10
        )
    except TransportError as exc:
        current_app.logger.exception("Google sign-in: could not reach Google to verify the token: %s", exc)
        return error("Could not reach Google to verify the sign-in. Please try again in a moment.",503)
    except (ValueError, GoogleAuthError) as exc:
        reason = str(exc).lower()
        current_app.logger.warning("Google sign-in rejected: %s", exc)
        if "audience" in reason or "recipient" in reason:
            message = ("Google sign-in rejected: the Client ID does not match. GOOGLE_CLIENT_ID (backend) must be "
                       "exactly the same as VITE_GOOGLE_CLIENT_ID used when the frontend was built.")
        elif "expired" in reason:
            message = "The Google sign-in expired. Please click the Google button again."
        elif "too early" in reason or "too late" in reason or "clock" in reason:
            message = "Google sign-in failed because the server clock is out of sync. Please try again shortly."
        else:
            message = "Google identity could not be verified. Please try signing in again."
        return error(message,401)
    except Exception as exc:
        current_app.logger.exception("Google sign-in failed unexpectedly: %s", exc)
        return error(f"Google sign-in failed on the server ({type(exc).__name__}). Check the server logs.",500)

    email = str(claims.get("email", "")).strip().lower()
    google_sub = str(claims.get("sub", "")).strip()
    if not email or not google_sub or claims.get("email_verified") is not True:
        return error("Use a Google account with a verified email address.",403)
    if email not in allowed_emails:
        return error("This Google account is not authorized for this LogFob workspace.",403)

    user = User.query.filter(
        (User.google_sub == google_sub) | (User.email == email)
    ).first()
    if user:
        if user.google_sub and user.google_sub != google_sub:
            return error("This email is already linked to a different Google identity.", 409)
        if user.is_active is False:
            return error("This account is disabled.", 403)
        user.email = email
        user.google_sub = google_sub
    if not user or data.get("reset"):
        db.session.commit()
        session.clear()
        session["pending_google"] = {"sub": google_sub, "email": email, "at": time.time()}
        return jsonify({"authenticated": False, "needs_credentials": True, "email": email,
                        "name": claims.get("name"), "username": user.username if user else None})
    return sign_in(user)

@bp.get("/api/auth/me")
def auth_me():
    user = current_user()
    if not user or not user.is_active:
        return error("Authentication required.",401)
    return jsonify(user_json(user))

@bp.post("/api/auth/logout")
def auth_logout():
    session.clear()
    return jsonify({"logged_out": True})
