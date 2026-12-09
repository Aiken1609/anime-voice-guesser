"""
Anime Voice Guesser — Flask edition.

Routes
------
GET  /                  -> landing page (index.html)          [routes/pages.py]
GET  /guesser           -> game page, ?type=&mode=             [routes/pages.py]
GET  /privasi           -> privacy policy                      [routes/pages.py]
GET  /contribute        -> public voice line submission form   [routes/contribute.py]
POST /contribute        -> submit a voice line (status pending, signed in)
GET  /auth/google       -> sign in with Google (Supabase Auth)  [routes/auth.py]
GET  /auth/callback     -> back from Google
POST /auth/logout       -> sign out
GET  /admin/            -> review dashboard (Google, ADMIN_EMAILS only; 404 otherwise) [routes/admin.py]
GET  /api/questions     -> questions for ?type=character|actor [routes/api.py]
GET  /api/leaderboard   -> leaderboard (top 10) for ?type=
POST /api/leaderboard   -> submit a finished Infinity run
"""
import os
import secrets
from datetime import timedelta

from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix

from routes import admin_bp, api_bp, auth_bp, contribute_bp, pages_bp
from services.media import AUDIO_MAX_BYTES, VIDEO_MAX_BYTES


def create_app():
    app = Flask(__name__)
    if os.getenv("FLASK_ENV") == "production" and not os.getenv("SECRET_KEY"):
        raise RuntimeError("SECRET_KEY is required in production")
    app.secret_key = os.getenv("SECRET_KEY") or secrets.token_hex(32)
    app.config.update(
        MAX_CONTENT_LENGTH=AUDIO_MAX_BYTES + VIDEO_MAX_BYTES + 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv("FLASK_ENV") == "production",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=2),   # idle timeout: each request restarts the clock
    )
    if os.getenv("FLASK_ENV") == "production":
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    for bp in (pages_bp, api_bp, contribute_bp, auth_bp, admin_bp):
        app.register_blueprint(bp)
    # Shown in the footer of every public page
    app.jinja_env.globals["support_email"] = os.getenv("SUPPORT_EMAIL") or "animevoiceguesser@gmail.com"

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)
