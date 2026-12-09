"""Admin review of pending submissions."""
from datetime import datetime, timezone

from services import db
from services.languages import ORIGINAL
from services.scenes import scene_meta
from services.submissions import (
    EPISODE_MAX, SCENE_TITLE_MAX_LEN, SEASON_MAX, SOURCE_KINDS, TV, SubmissionError, _whole,
    check_original, japanese_lines, parse_timecode, source_text)

APPROVED, PENDING, REJECTED = "approved", "pending", "rejected"
REVIEWER = "manual"


def _now():
    return datetime.now(timezone.utc).isoformat()


SEARCH_SCAN = 1000   # rows looked through when searching
SEARCH_LIMIT = 200   # matches shown


def _char_key(char):
    return ((char.get("name") or "").strip().lower(), (char.get("anime") or "").strip().lower())


def _voiced_by(needle):
    """Characters (name, anime) voiced by a VA whose name or Japanese name
    contains `needle`, in any language. Searching the Japanese VA then also
    finds the dubs of that character, and the other way round."""
    rows = (db.get_client().table("characters")
            .select("name, anime, voice_actor:voice_actors(name, name_jp)")
            .execute().data)
    return {_char_key(r) for r in rows
            if any(needle in (v or "").lower()
                   for v in ((r.get("voice_actor") or {}).get("name"), (r.get("voice_actor") or {}).get("name_jp")))}


def _matches(row, needle, voiced=frozenset()):
    """Scene title (also of the paired Japanese line), character, anime, VA
    (romaji or Japanese, any language version) or sender."""
    char = row.get("character") or {}
    va = char.get("voice_actor") or {}
    original = row.get("original") or {}
    fields = (row.get("scene_title"), original.get("scene_title"),
              va.get("name"), va.get("name_jp"), char.get("name"), char.get("anime"),
              row.get("submitted_by"), row.get("contributor_email"))
    return any(needle in (f or "").lower() for f in fields) or _char_key(char) in voiced


def _is_dub(row):
    return ((row.get("character") or {}).get("language") or ORIGINAL) != ORIGINAL


def list_samples(status=PENDING, limit=50, query="", unpaired=False):
    """Voice lines with their character, VA and video, newest first.
    `query` keeps only lines whose voice actor, character (or anime) or
    sender (name or email) contains it, case-insensitive.
    `unpaired` keeps only dubs not yet linked to a Japanese scene."""
    needle = (query or "").strip().lower()
    if needle or unpaired:
        limit = SEARCH_SCAN
    rows = (
        db.get_client().table("audio_samples")
        .select(
            "id, original_id, storage_path, audio_url, duration_sec, video_start_sec, video_end_sec,"
            "transcript, status, submitted_by, contributor_email, review_note, reject_final, reviewed_at, created_at,"
            "scene_title, source_kind, source_season, source_episode, source_time_sec,"
            "video:videos(id, url, status),"
            "original:original_id(id, storage_path, audio_url, transcript, scene_title,"
            " source_kind, source_season, source_episode, source_time_sec),"
            "character:characters(id, name, anime, anime_id, language, status,"
            " voice_actor:voice_actors(id, name, name_jp, image_url, status))"
        )
        .eq("status", status)
        .order("created_at", desc=(status != PENDING))
        .limit(limit)
        .execute()
        .data
    )
    if needle:
        try:
            voiced = _voiced_by(needle)
        except Exception:  # noqa: BLE001 - the search still works on the rows themselves
            voiced = frozenset()
        rows = [r for r in rows if _matches(r, needle, voiced)]
    if unpaired:
        rows = [r for r in rows if _is_dub(r) and not r.get("original_id")]
    if needle or unpaired:
        rows = rows[:SEARCH_LIMIT]
    choices = {}   # (character, anime) -> Japanese lines, one lookup per character
    for row in rows:
        if _is_dub(row):
            char = row["character"]
            key = (char["name"].lower(), char["anime"].lower())
            if key not in choices:
                choices[key] = japanese_lines(char["name"], char["anime"], char.get("anime_id"))
            row["original_choices"] = choices[key]
        row["audio"] = db.audio_source(row)
        row["source_text"] = source_text(row)
        original = row.get("original")   # dub: the Japanese line of the same scene
        row["original_audio"] = db.audio_source(original) if original else ""
        if original:
            original["source_text"] = source_text(original)
        video = row["video"]
        row["sceneType"], row["sceneEmbedUrl"] = scene_meta(
            video["url"] if video else "", row["video_start_sec"], row["video_end_sec"])
    return rows


def count_by_status():
    client = db.get_client()
    return {
        status: client.table("audio_samples").select("id", count="exact")
        .eq("status", status).limit(1).execute().count or 0
        for status in (PENDING, APPROVED, REJECTED)
    }


def _get(sample_id):
    rows = (db.get_client().table("audio_samples")
            .select("id, video_id, character:characters(id, status, voice_actor_id)")
            .eq("id", sample_id).execute().data)
    if not rows:
        raise LookupError(sample_id)
    return rows[0]


def clean_details(form):
    """The fields an admin can correct on a voice line (any status). Returns
    the columns to update, or raises ValueError with a message for the admin."""
    def seconds(value):
        value = (value or "").strip().replace(",", ".")
        if not value:
            return None
        try:
            number = float(value)
        except ValueError:
            raise ValueError("Detik mulai/selesai harus angka.") from None
        if number < 0:
            raise ValueError("Detik mulai/selesai tidak boleh negatif.")
        return number

    start, end = seconds(form.get("video_start")), seconds(form.get("video_end"))
    if start is not None and end is not None and end <= start:
        raise ValueError("Detik selesai harus setelah detik mulai.")
    kind = (form.get("source_kind") or TV).strip()
    if kind not in SOURCE_KINDS:
        raise ValueError("Jenis tayangan tidak dikenal.")
    season = _whole(form.get("source_season"), SEASON_MAX) if kind == TV else None
    episode = _whole(form.get("source_episode"), EPISODE_MAX) if kind != "Movie" else None
    if season is False or episode is False:
        raise ValueError("Season dan episode harus angka bulat (season maksimal 99).")
    time = parse_timecode(form.get("source_time"))
    if time is False:
        raise ValueError("Waktu di episode ditulis jam:menit:detik atau menit:detik, misalnya 12:34.")
    title = (form.get("scene_title") or "").strip()[:SCENE_TITLE_MAX_LEN]
    return {
        "video_start_sec": start,
        "video_end_sec": end,
        "transcript": (form.get("transcript") or "").strip()[:500] or None,
        "scene_title": title or None,
        "source_kind": kind,
        "source_season": season,
        "source_episode": episode,
        "source_time_sec": time,
    }


def update_details(sample_id, details):
    """Save corrected details (title, scene source, timestamps, transcript)
    without changing the status."""
    _get(sample_id)
    db.get_client().table("audio_samples").update(details).eq("id", sample_id).execute()


def approve(sample_id, video_start=None, video_end=None, transcript=None, details=None):
    """Approve a voice line, plus its video, character and VA if still pending.
    `details` (from clean_details) replaces the separate start/end/transcript."""
    client = db.get_client()
    sample = _get(sample_id)
    stamp = {"status": APPROVED, "reviewed_by": REVIEWER, "reviewed_at": _now()}
    fields = details if details is not None else {
        "video_start_sec": video_start,
        "video_end_sec": video_end,
        "transcript": transcript or None,
    }
    client.table("audio_samples").update({**stamp, **fields}).eq("id", sample_id).execute()

    if sample["video_id"]:
        client.table("videos").update(stamp).eq("id", sample["video_id"]).eq("status", PENDING).execute()
    char = sample["character"]
    client.table("characters").update({"status": APPROVED}).eq("id", char["id"]).eq("status", PENDING).execute()
    client.table("voice_actors").update({"status": APPROVED}) \
        .eq("id", char["voice_actor_id"]).eq("status", PENDING).execute()


def set_original(sample_id, original_id=None):
    """Link a dub voice line to the Japanese line of the same scene
    (None = unlink). Raises LookupError, or ValueError with a message."""
    rows = (db.get_client().table("audio_samples")
            .select("id, character:characters(name, anime, anime_id, language)")
            .eq("id", sample_id).execute().data)
    if not rows:
        raise LookupError(sample_id)
    char = rows[0]["character"]
    if (char.get("language") or ORIGINAL) == ORIGINAL:
        raise ValueError("Voice line Jepang tidak dipasangkan ke scene lain.")
    if original_id:
        try:
            check_original(db.get_client(), original_id, char)
        except SubmissionError:
            raise ValueError("Scene Jepang itu bukan milik karakter ini, atau belum disetujui.") from None
    db.get_client().table("audio_samples").update({"original_id": original_id or None})         .eq("id", sample_id).execute()


def reject(sample_id, note="", final=False):
    """Reject a voice line. The reason is required: the contributor reads it in
    their inbox. The line (and its files) is removed after
    inbox.RETENTION_DAYS, or when the contributor resends or deletes it.
    `final`: the contributor may not send it again, so resending cannot keep
    restarting the removal clock."""
    note = (note or "").strip()
    if not note:
        raise ValueError("Isi alasan penolakan dulu: kontributor membacanya di halaman Kiriman saya.")
    _get(sample_id)
    db.get_client().table("audio_samples").update({
        "status": REJECTED, "reviewed_by": REVIEWER, "reviewed_at": _now(),
        "review_note": note, "reject_final": bool(final),
    }).eq("id", sample_id).execute()
