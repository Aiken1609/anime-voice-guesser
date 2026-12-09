"""HTML pages: landing page and the game page."""
from flask import Blueprint, current_app, render_template, request, send_from_directory

from services.game_types import GAME_TYPES, clean_game_type, clean_mode
from services.languages import LANGUAGES, ORIGINAL, clean_language
from services.leaderboard import get_leaderboard
from services.questions import dub_languages
from services.showcase import get_showcase

LEADERBOARD_LIMIT = 10

pages_bp = Blueprint("pages", __name__)


@pages_bp.get("/")
def index():
    return render_template(
        "index.html",
        # Board tebak VA dibuka dengan bahasa Jepang; bahasa lain diambil JS dari /api/leaderboard
        leaderboards={t: get_leaderboard(t, limit=LEADERBOARD_LIMIT, language=ORIGINAL) for t in GAME_TYPES},
        board_languages=LANGUAGES,
        showcase=get_showcase(),
        # Semua dub MyAnimeList selalu tampil; yang belum punya voice line tidak bisa dipilih
        dub_options=_dub_options(),
        original=ORIGINAL,
    )


def _dub_options():
    ready = set(dub_languages())
    return [(lang, lang in ready) for lang in LANGUAGES if lang != ORIGINAL]


@pages_bp.get("/guesser")
def guesser():
    return render_template(
        "guesser.html",
        game_type=clean_game_type(request.args.get("type")),
        mode=clean_mode(request.args.get("mode")),
        # Tebak VA: bahasa dipilih sebelum main; tebak karakter: diganti di dalam game
        language=clean_language(request.args.get("lang")),
        original=ORIGINAL,
        all_languages=LANGUAGES,
    )


@pages_bp.get("/privasi")
def privacy():
    return render_template("privacy.html")


@pages_bp.get("/favicon.ico")
def favicon():
    # Some browsers and crawlers ask for /favicon.ico directly, without reading <link rel="icon">
    return send_from_directory(current_app.static_folder, "favicon.ico", max_age=86400)
