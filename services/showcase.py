"""The homepage carousel: a few voice actors, each with the characters they
voiced and, where the project has one, the scene for that character.

Everything comes from our own data (Supabase or the local list): who is
shown, the photo and Japanese name the admin set, roles and scenes.
"""
from services import db
from services.names import same_character
from services.languages import ORIGINAL
from services.questions import APPROVED, LOCAL_QUESTIONS, get_questions

SHOWCASE_SIZE = 5
MAX_ROLES = 5


def _initials(name):
    return "".join(part[0] for part in name.split()[:2]).upper()


class _Board:
    """Collects voice actors and their roles without duplicates."""

    def __init__(self):
        self.actors = {}

    def actor(self, name, jp="", image="", blog=""):
        entry = self.actors.setdefault(name, {
            "actor": name, "jp": "", "image": "", "initials": _initials(name),
            "blog": "", "roles": [],
        })
        entry["jp"] = entry["jp"] or jp or ""
        entry["image"] = entry["image"] or image or ""
        entry["blog"] = entry["blog"] or blog or ""
        return entry

    @staticmethod
    def role(entry, character, anime, scene_type="none", embed=""):
        for r in entry["roles"]:
            if same_character(r["character"], character):
                if embed and r["sceneType"] == "none":
                    r.update(sceneType=scene_type, sceneEmbedUrl=embed)
                return
        entry["roles"].append({"character": character, "anime": anime,
                               "sceneType": scene_type or "none", "sceneEmbedUrl": embed or ""})

    def add_questions(self, questions):
        for q in questions:
            entry = self.actor(q["actor"], q["jp"], q["actorImage"], q.get("actorBlog", ""))
            self.role(entry, q["character"], q["anime"], q["sceneType"], q["sceneEmbedUrl"])
            for character, anime in q["roles"]:
                self.role(entry, character, anime)


def _db_characters(board, language):
    """Every approved character of an approved VA in this language, scene or not."""
    rows = (
        db.get_client().table("characters")
        .select("name, anime, status, voice_actor:voice_actors(name, name_jp, image_url, blog_url, status)")
        .eq("status", APPROVED)
        .eq("language", language)   # one cast per carousel: Japanese or one dub
        .execute()
        .data
    )
    for row in rows:
        va = row.get("voice_actor") or {}
        if va.get("status") == APPROVED:
            board.role(board.actor(va["name"], va.get("name_jp"), va.get("image_url"), va.get("blog_url")),
                       row["name"], row["anime"])


def _base(language):
    board = _Board()
    board.add_questions([q for q in get_questions("character") if q["language"] == language])
    if db.is_enabled():
        try:
            _db_characters(board, language)
        except Exception:  # noqa: BLE001 - the carousel must never break the page
            pass
    if not board.actors and language == ORIGINAL:
        board.add_questions(LOCAL_QUESTIONS)
    return list(board.actors.values())


def _with_scenes_first(entry):
    entry["roles"].sort(key=lambda r: r["sceneType"] == "none")
    return entry


def get_showcase(size=SHOWCASE_SIZE, *, language=ORIGINAL):
    """Up to `size` voice actors of one voice language, those with the most scenes first."""
    actors = sorted(_base(language), key=lambda a: (-sum(r["sceneType"] != "none" for r in a["roles"]), a["actor"]))
    picked = [_with_scenes_first(a) for a in actors[:size]]
    for entry in picked:
        entry["roles"] = entry["roles"][:MAX_ROLES]
    return picked
