"""CSRF token for POST forms (admin and contributor), kept in the session."""
import hmac
import secrets

from flask import abort, request, session


def token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def check():
    sent = request.form.get("csrf", "")
    if not sent or not hmac.compare_digest(sent, session.get("csrf", "")):
        abort(400)
