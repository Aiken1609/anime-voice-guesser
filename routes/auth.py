"""Sign-in (Google via Supabase Auth) and sign-out, for contributors and the admin."""
import os

from flask import Blueprint, redirect, request, session, url_for

from services import auth, csrf, db, rate_limit

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")

# Google accounts that may open /admin/ (comma-separated in ADMIN_EMAILS).
ADMIN_EMAILS = {e.strip().lower() for e in
                (os.getenv("ADMIN_EMAILS") or "animevoiceguesser@gmail.com").split(",") if e.strip()}


def current_user():
    """The signed-in contributor {id, email, name, avatar}, or None."""
    return session.get("user")


def is_admin():
    user = current_user()
    return bool(user and (user.get("email") or "").lower() in ADMIN_EMAILS)


@auth_bp.app_context_processor
def _inject_user():
    return {"current_user": current_user(), "is_admin": is_admin(), "auth_enabled": db.is_enabled()}


def _safe_next(target):
    # Only paths on this site: "/contribute" yes, "//evil.com" or "https://..." no.
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return url_for("contribute.form")


def _client_ip():
    return request.headers.get("X-Forwarded-For", request.remote_addr or "?").split(",")[0].strip()


@auth_bp.get("/google")
def google():
    if not db.is_enabled():
        return redirect(url_for("contribute.form"))
    if not rate_limit.allow(("auth-start", _client_ip()), 20, 600):
        return redirect(url_for("contribute.form", auth="busy"))
    verifier = auth.new_verifier()
    session["pkce"] = verifier
    session["auth_next"] = _safe_next(request.args.get("next"))
    return redirect(auth.authorize_url(url_for("auth.callback", _external=True), verifier))


@auth_bp.get("/callback")
def callback():
    verifier = session.pop("pkce", None)
    target = _safe_next(session.pop("auth_next", None))
    code = request.args.get("code")
    if request.args.get("error") or not code or not verifier:
        return redirect(url_for("contribute.form", auth="failed"))
    try:
        user = auth.exchange(code, verifier)
    except auth.AuthError:
        return redirect(url_for("contribute.form", auth="failed"))
    session["user"] = user
    session.permanent = True   # expires after 2 hours idle (app.py)
    return redirect(target)


@auth_bp.post("/logout")
def logout():
    csrf.check()
    session.pop("user", None)
    return redirect(_safe_next(request.form.get("next")))

