"""Public voice line submissions.

Everything a signed-in contributor sends is stored with status 'pending' and
only shows up in the game after an admin approves it (see services/review.py).
Each row records who sent it: their Google name, account id and email.
"""
import re
import uuid

from services import catalog, db
from services.names import match_character, same_character
from services.languages import LANGUAGES, ORIGINAL
from services.media import MediaError, check_audio_file, check_video_file

PENDING = "pending"
NAME_MAX_LEN = 80
TRANSCRIPT_MAX_LEN = 500
APPROVED = "approved"
LABEL_MAX_LEN = 80
SCENE_TITLE_MAX_LEN = 120
SEASON_MAX = 99
# Anime types (as MyAnimeList names them) (music videos, CMs and PVs left out)
SOURCE_KINDS = ("TV", "Movie", "OVA", "ONA", "Special", "TV Special")
TV = "TV"
EPISODE_MAX = 9999
SOURCE_TIME_MAX = 6 * 3600
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class SubmissionError(ValueError):
    """Invalid submission. `codes` are i18n keys shown on the form."""

    def __init__(self, codes):
        super().__init__(", ".join(codes))
        self.codes = codes


def _text(form, key, max_len):
    return (form.get(key) or "").strip()[:max_len]


def _whole(value, high):
    """Optional whole number 1..high. None when empty, False when invalid."""
    value = (value or "").strip()
    if not value:
        return None
    return int(value) if value.isdigit() and 1 <= int(value) <= high else False


def parse_timecode(value):
    """'1:02:03', '12:34' or '75' -> seconds. None when empty, False when invalid."""
    value = (value or "").strip()
    if not value:
        return None
    parts = value.split(":")
    if len(parts) > 3 or not all(p.isdigit() for p in parts):
        return False
    *rest, sec = [int(p) for p in parts]
    if rest and sec > 59 or len(rest) == 2 and rest[1] > 59:
        return False
    total = 0
    for p in [*rest, sec]:
        total = total * 60 + p
    return total if total <= SOURCE_TIME_MAX else False


def format_timecode(seconds):
    h, rem = divmod(int(seconds), 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def source_text(row):
    """Where in the anime a line is from: 'S1 E5, 12:34', 'OVA E2, 3:10',
    'Movie, 1:02:03' (parts that exist)."""
    kind = row.get("source_kind") or TV
    where = " ".join(p for p in (
        "" if kind == TV else kind,
        f"S{row['source_season']}" if row.get("source_season") else "",
        f"E{row['source_episode']}" if row.get("source_episode") else "") if p)
    time = format_timecode(row["source_time_sec"]) if row.get("source_time_sec") is not None else ""
    return ", ".join(p for p in (where, time) if p)


def _file(files, key):
    f = files.get(key)
    return f if f and f.filename else None


def _like_exact(value):
    """Case-insensitive exact match for PostgREST ilike (escape wildcards)."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def known_names():
    """Approved VA / character names and every series' display name, to suggest
    consistent spelling."""
    client = db.get_client()
    actors = client.table("voice_actors").select("name").eq("status", "approved").execute().data
    chars = client.table("characters").select("name, anime").eq("status", "approved").execute().data
    try:
        series = [r["display_name"] for r in catalog.all_series(client)]
    except Exception:  # noqa: BLE001
        series = []
    return {
        "actors": sorted({r["name"] for r in actors}),
        "characters": sorted({r["name"] for r in chars}),
        "anime": sorted(set(series) or {r["anime"] for r in chars}),
    }


def _line_label(line, number):
    """How a Japanese voice line is named in the dub form and the admin: its
    scene title (else transcript, else 'Scene n'), then where it is in the anime."""
    text = (line.get("scene_title") or line.get("transcript") or "").strip()
    if text:
        text = text if len(text) <= LABEL_MAX_LEN else text[:LABEL_MAX_LEN - 1] + "…"
    else:
        start, end = line.get("video_start_sec"), line.get("video_end_sec")
        times = f" ({start:g}s to {end:g}s)" if start is not None and end is not None else ""
        text = f"Scene {number}{times}"
    where = source_text(line)
    return f"{text} ({where})" if where else text


def _local_series(client, anime, anime_id=None):
    """The series of a typed / picked anime, without creating one."""
    try:
        if anime_id and UUID_RE.match(str(anime_id)):
            row = catalog.get_series(anime_id, client)
            if row:
                return row
        return catalog.find_by_text(catalog.all_series(client), anime)
    except Exception:  # noqa: BLE001
        return None


def japanese_lines(character, anime, anime_id=None):
    """Approved Japanese voice lines of one character, for a dub contributor to
    say which scene their line dubs. [{id, label, audio}]
    The character is found in its series whatever spelling was typed
    ('KonoSuba' / the full title, 'Kazuma' / 'Kazuma Satou')."""
    character, anime = (character or "").strip(), (anime or "").strip()
    if not character or not (anime or anime_id):
        return []
    client = db.get_client()
    series = _local_series(client, anime, anime_id)
    if series:
        rows = catalog.series_characters(client, series)
        known = match_character(character, rows)
        rows = [r for r in rows if known and same_character(r["name"], known["name"])]
    else:
        rows = _same_character(client, character, anime)
    chars = [r for r in rows if r.get("language", ORIGINAL) == ORIGINAL]
    if not chars:
        return []
    lines = (client.table("audio_samples")
             .select("id, storage_path, audio_url, transcript, video_start_sec, video_end_sec, created_at,"
                     " scene_title, source_kind, source_season, source_episode, source_time_sec")
             .in_("character_id", [c["id"] for c in chars])
             .eq("status", APPROVED)
             .order("created_at")
             .execute().data)
    return [{"id": l["id"], "label": _line_label(l, i), "audio": db.audio_source(l)}
            for i, l in enumerate(lines, 1)]


def same_character_row(a, b):
    """Two character rows are the same character: same series (or anime text
    for rows not linked yet) and same name (loosely: 'Kazuma' = 'Kazuma Satou')."""
    if a.get("anime_id") and b.get("anime_id"):
        same_series = a["anime_id"] == b["anime_id"]
    else:
        same_series = catalog.norm(a.get("anime")) == catalog.norm(b.get("anime"))
    return same_series and same_character(a.get("name"), b.get("name"))


def check_original(client, original_id, character):
    """The dubbed scene must be an approved Japanese line of this same character.
    `character`: {name, anime, anime_id} of the dub."""
    rows = (client.table("audio_samples")
            .select("id, status, character:characters(name, anime, anime_id, language)")
            .eq("id", original_id).execute().data)
    char = rows[0]["character"] if rows else None
    ok = (char and rows[0]["status"] == APPROVED
          and (char.get("language") or ORIGINAL) == ORIGINAL
          and same_character_row(char, character))
    if not ok:
        raise SubmissionError(["errOriginal"])


def validate(form, files, resubmit=False):
    """Check the form. Returns a clean dict, or raises SubmissionError.
    `resubmit`: a rejected line sent again, where a missing file means the
    stored one is kept (a new scene clip still needs its new audio)."""
    errors = []
    data = {
        "va_name": _text(form, "va_name", NAME_MAX_LEN),
        "va_name_jp": _text(form, "va_name_jp", NAME_MAX_LEN),
        "character": _text(form, "character", NAME_MAX_LEN),
        "anime": _text(form, "anime", NAME_MAX_LEN),
        "language": (form.get("language") or ORIGINAL).strip(),
        "transcript": _text(form, "transcript", TRANSCRIPT_MAX_LEN),
        "scene_title": _text(form, "scene_title", SCENE_TITLE_MAX_LEN),
        "audio": None,   # ("file", ext, content_type, seconds, bytes)
        "video": None,   # ("file", ext, content_type, bytes)
    }
    for key, code in (("va_name", "errVaName"), ("character", "errCharacter"), ("anime", "errAnime")):
        if not data[key]:
            errors.append(code)
    if data["language"] not in LANGUAGES:
        errors.append("errLanguage")
    # Where the scene is in the anime: lets the admin match a dub to the Japanese line
    if not data["scene_title"]:
        errors.append("errSceneTitle")
    kind = (form.get("source_kind") or TV).strip()
    if kind not in SOURCE_KINDS:
        errors.append("errSourceKind")
        kind = TV
    data["source_kind"] = kind
    # Season only for TV; a movie has no episodes (fields the form hid are ignored)
    data["source_season"] = _whole(form.get("source_season"), SEASON_MAX) if kind == TV else None
    data["source_episode"] = _whole(form.get("source_episode"), EPISODE_MAX) if kind != "Movie" else None
    if data["source_season"] is False or data["source_episode"] is False:
        errors.append("errSourceEpisode")
    data["source_time"] = parse_timecode(form.get("source_time"))
    if data["source_time"] is None or data["source_time"] is False:
        errors.append("errSourceTime")
    # The series the contributor picked from the suggestions (empty = typed)
    picked = (form.get("anime_id") or "").strip().lower()
    data["anime_id"] = picked if UUID_RE.match(picked) else None
    # Dub: which Japanese voice line (same scene) this dubs. Empty = not in the list.
    original_id = (form.get("original_id") or "").strip().lower()
    data["original_id"] = None
    if data["language"] != ORIGINAL and original_id:
        if UUID_RE.match(original_id):
            data["original_id"] = original_id
        else:
            errors.append("errOriginal")

    # Contributors only upload: the scene clip cut in their browser (max. 1 minute,
    # starting where the voice line starts) and the voice line audio taken from
    # it. CDN links are set by the admin directly in the database.
    try:
        video_file = _file(files, "video_file")
        if video_file:
            raw = video_file.read()
            data["video"] = ("file", *check_video_file(video_file.filename, raw), raw)
        elif not resubmit:
            errors.append("errVideoMissing")
    except MediaError as e:
        errors.append(e.code)
    try:
        audio_file = _file(files, "audio_file")
        if audio_file:
            raw = audio_file.read()
            data["audio"] = ("file", *check_audio_file(audio_file.filename, raw), raw)
        elif not resubmit or data["video"]:
            errors.append("errAudioMissing")
    except MediaError as e:
        errors.append(e.code)
    # The clip starts with the voice line and plays to its end
    data["video_start"] = 0.0 if data["video"] else None
    data["video_end"] = None

    if errors:
        raise SubmissionError(errors)
    return data


def _find_or_create_actor(client, name, name_jp):
    rows = client.table("voice_actors").select("id, image_url").ilike("name", _like_exact(name)).execute().data
    if rows:
        return rows[0]["id"]
    # The photo is added by the admin (/admin/actors: CDN link or upload)
    row = {"name": name, "name_jp": name_jp or None, "status": PENDING}
    return client.table("voice_actors").insert(row).execute().data[0]["id"]


def _same_character(client, name, anime):
    """Rows of this character (name + anime, any VA, any language)."""
    return (client.table("characters").select("id, voice_actor_id, name, anime, language")
            .ilike("name", _like_exact(name))
            .ilike("anime", _like_exact(anime))
            .execute().data)


def _find_or_create_character(client, actor_id, character, series, language):
    """The (VA, character, language) row. `character` is the resolved
    {name, anime, anime_id}; every language and every spelling of the
    character stays one character."""
    rows = catalog.character_rows(client, series, character["name"])
    mine = [r for r in rows if r["voice_actor_id"] == actor_id and r.get("language", ORIGINAL) == language]
    if mine:
        row = mine[0]
        if not row.get("anime_id"):   # an older row: tie it to the series now
            client.table("characters").update({"anime_id": character["anime_id"]}).eq("id", row["id"]).execute()
        return row["id"]
    row = {"voice_actor_id": actor_id, "name": character["name"], "anime": character["anime"],
           "anime_id": character["anime_id"],
           "language": language, "status": PENDING}
    return client.table("characters").insert(row).execute().data[0]["id"]


def resolve_identity(client, data):
    """Series + character for a submission, whatever spelling was typed.
    Returns (series row, {name, anime, anime_id})."""
    series = catalog.resolve_series(client, data["anime"], anime_id=data.get("anime_id"))
    name = catalog.resolve_character(client, series, data["character"])
    return series, {"name": name, "anime": series["display_name"], "anime_id": series["id"]}


def save(data, user):
    """Store a validated submission (files + rows), all as 'pending'.
    `user` is the signed-in contributor {id, email, name}."""
    client = db.get_client()
    series, character = resolve_identity(client, data)
    if data.get("original_id"):   # checked before anything is stored
        check_original(client, data["original_id"], character)
    who = {"submitted_by": user["name"], "contributor_id": user["id"],
           "contributor_email": user["email"] or None}
    actor_id = _find_or_create_actor(client, data["va_name"], data["va_name_jp"])
    character_id = _find_or_create_character(client, actor_id, character, series, data["language"])

    video_id = None
    if data["video"]:
        _, ext, content_type, raw = data["video"]
        path = f"pending/{uuid.uuid4().hex}{ext}"
        video = {"url": db.upload(db.VIDEO_BUCKET, path, raw, content_type), "storage_path": path}
        video.update(character_id=character_id, status=PENDING, **who)
        video_id = client.table("videos").insert(video).execute().data[0]["id"]

    sample = {
        "character_id": character_id,
        "video_id": video_id,
        "original_id": data.get("original_id"),
        "video_start_sec": data["video_start"],
        "video_end_sec": data["video_end"],
        "transcript": data["transcript"] or None,
        "scene_title": data["scene_title"],
        "source_kind": data["source_kind"],
        "source_season": data["source_season"],
        "source_episode": data["source_episode"],
        "source_time_sec": data["source_time"],
        "status": PENDING,
        **who,
    }
    if data["audio"][0] == "file":
        _, ext, content_type, seconds, raw = data["audio"]
        path = f"pending/{uuid.uuid4().hex}{ext}"
        db.upload(db.AUDIO_BUCKET, path, raw, content_type)
        sample.update(storage_path=path, duration_sec=seconds)
    else:
        sample["audio_url"] = data["audio"][1]
    client.table("audio_samples").insert(sample).execute()
