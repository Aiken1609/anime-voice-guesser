"""JSON API under /api."""
from flask import Blueprint, jsonify, request, session

from services.game_types import clean_game_type
from services.leaderboard import add_score, get_leaderboard
from services.showcase import get_showcase
from services.questions import (
    MIN_STAGE_SECONDS, MULTIPLIERS, SAMPLE_STAGES, answer_names, get_questions, languages_of)
from services.languages import clean_language

LEADERBOARD_LIMIT = 10

api_bp = Blueprint("api", __name__, url_prefix="/api")


@api_bp.get("/questions")
def questions():
    game_type = clean_game_type(request.args.get("type"))
    language = clean_language(request.args.get("lang"))
    questions_ = get_questions(game_type, language)
    return jsonify(
        questions=questions_,
        languages=languages_of(questions_),
        names=answer_names(game_type, language),
        multipliers=MULTIPLIERS,
        stages=SAMPLE_STAGES,
        minStageSeconds=MIN_STAGE_SECONDS,
    )


@api_bp.get("/showcase")
def showcase():
    """Homepage carousel: voice actors, their roles and scenes.
    `lang` picks the cast: Japanese (default) or one dub."""
    return jsonify(actors=get_showcase(language=clean_language(request.args.get("lang"))))


@api_bp.get("/leaderboard")
def leaderboard_get():
    """One board; `lang` picks the voice actor board's language (default Japanese)."""
    game_type = clean_game_type(request.args.get("type"))
    return jsonify(get_leaderboard(game_type, limit=LEADERBOARD_LIMIT,
                                   language=clean_language(request.args.get("lang"))))


@api_bp.post("/leaderboard")
def leaderboard_post():
    """Save a score the player chose to publish. Signed in: always under the
    account name (a guest cannot post as someone's account by typing it)."""
    payload = request.get_json(silent=True) or {}
    user = session.get("user")
    player = (user.get("name") or user.get("email", "").split("@")[0]) if user else payload.get("player")
    rows = add_score(
        game_type=clean_game_type(payload.get("game_type")),
        player=player,
        streak=payload.get("streak", 0),
        score=payload.get("score", 0),
        limit=LEADERBOARD_LIMIT,
        language=clean_language(payload.get("language")),
    )
    return jsonify(rows), 201
