"""Flask blueprints: HTML pages, JSON API, public contributions, admin."""
from routes.admin import admin_bp
from routes.api import api_bp
from routes.auth import auth_bp
from routes.contribute import contribute_bp
from routes.pages import pages_bp

__all__ = ["admin_bp", "api_bp", "auth_bp", "contribute_bp", "pages_bp"]
