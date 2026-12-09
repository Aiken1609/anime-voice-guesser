"""Leaderboard store, one board per game type (character / actor).

Supabase table `leaderboard` when configured, otherwise a local JSON file
(data/leaderboard.json). Old local rows without `game_type` count as 'actor'.

The voice actor board is split per voice language (Japanese = original, others
dub); the character board is one board (players may switch dubs mid-game).
Rows without `language` count as Japanese.
"""
import json
import threading
from pathlib import Path

from services import db
from services.languages import ORIGINAL, clean_language

LEADERBOARD_FILE = Path(__file__).resolve().parent.parent / "data" / "leaderboard.json"

MAX_ROWS_PER_TYPE = 50   # local file only: cap so it doesn't grow forever
LEGACY_GAME_TYPE = "actor"
PLAYER_NAME_MAX_LEN = 24
DEFAULT_PLAYER = "Anonymous"

_DEFAULT_ROWS = [
    {"player": "Rekaya", "streak": 47, "score": 18420},
    {"player": "Minori_", "streak": 39, "score": 15980},
    {"player": "seiyuu_hunter", "streak": 31, "score": 13110},
]

_lock = threading.Lock()


# --- input cleaning --------------------------------------------------------
def _to_non_negative_int(value):
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _clean_player(name):
    name = str(name or "").strip()[:PLAYER_NAME_MAX_LEN]
    return name or DEFAULT_PLAYER


# --- local JSON file -------------------------------------------------------
def _read_rows():
    if not LEADERBOARD_FILE.exists():
        _write_rows(_DEFAULT_ROWS)
    with LEADERBOARD_FILE.open("r", encoding="utf-8") as f:
        return json.load(f)


def _write_rows(rows):
    LEADERBOARD_FILE.parent.mkdir(parents=True, exist_ok=True)
    with LEADERBOARD_FILE.open("w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)


def _sorted_by_score(rows):
    return sorted(rows, key=lambda r: r.get("score", 0), reverse=True)


def _board_language(game_type, language):
    """The board a score belongs to: actor = per language, character = one board."""
    return clean_language(language) if game_type == "actor" else None


def _of_board(rows, game_type, language):
    return [r for r in rows if r.get("game_type", LEGACY_GAME_TYPE) == game_type
            and (language is None or r.get("language", ORIGINAL) == language)]


def _public(row):
    return {"player": row["player"], "streak": row["streak"], "score": row["score"]}


# --- Supabase --------------------------------------------------------------
def _db_top(game_type, language, limit):
    query = db.get_client().table("leaderboard").select("player, streak, score").eq("game_type", game_type)
    if language is not None:
        query = query.eq("language", language)
    return query.order("score", desc=True).limit(limit).execute().data


# --- public API ------------------------------------------------------------
def get_leaderboard(game_type, limit=10, language=ORIGINAL):
    """Top `limit` entries of one board, sorted by score (desc).
    `language` picks the voice actor board; the character board ignores it."""
    language = _board_language(game_type, language)
    if db.is_enabled():
        return _db_top(game_type, language, limit)
    with _lock:
        rows = _of_board(_read_rows(), game_type, language)
    return [_public(r) for r in _sorted_by_score(rows)[:limit]]


def add_score(game_type, player, streak, score, limit=10, language=ORIGINAL):
    """Save an Infinity Mode result. Returns that board's top `limit`."""
    board_lang = _board_language(game_type, language)
    entry = {
        "game_type": game_type,
        "language": board_lang or ORIGINAL,
        "player": _clean_player(player),
        "streak": _to_non_negative_int(streak),
        "score": _to_non_negative_int(score),
    }
    if db.is_enabled():
        db.get_client().table("leaderboard").insert(entry).execute()
        return _db_top(game_type, board_lang, limit)
    with _lock:
        rows = _read_rows() + [entry]
        board = _sorted_by_score(_of_board(rows, game_type, board_lang))
        in_board = {id(r) for r in board}
        others = [r for r in rows if id(r) not in in_board]
        _write_rows(others + board[:MAX_ROWS_PER_TYPE])
    return [_public(r) for r in board[:limit]]
