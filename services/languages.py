"""Voice languages: the Japanese original plus dubs (names as MyAnimeList
writes them)."""

ORIGINAL = "Japanese"
LANGUAGES = (
    ORIGINAL, "English", "Korean", "Mandarin", "Spanish", "Portuguese (BR)",
    "French", "German", "Italian", "Hungarian", "Hebrew", "Indonesian",
)


def clean_language(value, default=ORIGINAL):
    """A known language (case-insensitive), else `default`."""
    wanted = (value or "").strip().lower()
    return next((lang for lang in LANGUAGES if lang.lower() == wanted), default)


def sort_languages(langs):
    """Japanese first, then the rest in LANGUAGES order."""
    order = {lang: i for i, lang in enumerate(LANGUAGES)}
    return sorted(set(langs), key=lambda lang: order.get(lang, len(order)))
