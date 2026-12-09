"""What the player guesses, and how they play."""

GAME_TYPES = ("character", "actor")   # tebak karakter / tebak voice actor
DEFAULT_GAME_TYPE = "character"

GAME_MODES = ("infinity", "classic")
DEFAULT_MODE = "infinity"


def clean_game_type(value):
    return value if value in GAME_TYPES else DEFAULT_GAME_TYPE


def clean_mode(value):
    return value if value in GAME_MODES else DEFAULT_MODE
