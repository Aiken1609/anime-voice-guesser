"""A contributor's own submissions ("Kiriman saya") and the cleanup of
rejected ones.

A rejected voice line stays visible to its sender (with the admin's reason)
for RETENTION_DAYS, so they can fix it and send it again. After that, or as
soon as they resend or delete it, the row and its files are removed so they
stop taking storage. The cleanup runs when an admin opens the dashboard
(`purge_expired`), at most once per PURGE_EVERY seconds: no cron needed. The
same run retries file removals that failed earlier (`storage_cleanup`).
"""
import logging
import math
import time
from datetime import datetime, timedelta, timezone

from services import db
from services.languages import ORIGINAL
from services.submissions import UUID_RE, format_timecode

log = logging.getLogger(__name__)

REJECTED, PENDING, APPROVED = "rejected", "pending", "approved"
RETENTION_DAYS = 14
LIST_LIMIT = 50
PURGE_BATCH = 50
PURGE_EVERY = 3600         # seconds between two automatic cleanups
BADGE_REFRESH = 300        # seconds the navbar count is cached in the session
CLEANUP_TABLE = "storage_cleanup"

_last_purge = 0.0

_COLUMNS = (
    "id, status, scene_title, source_kind, source_season, source_episode, source_time_sec,"
    "storage_path, audio_url, duration_sec, transcript, original_id, review_note, reject_final, reviewed_at, created_at,"
    "character_id, video_id, video:videos(id, url, status),"
    "character:characters(name, anime, anime_id, language, voice_actor:voice_actors(name, name_jp))"
)


def _parse_time(value):
    if not value:
        return None
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def delete_at(row):
    """When a rejected row is removed (None for other statuses)."""
    reviewed = _parse_time(row.get("reviewed_at"))
    if row.get("status") != REJECTED or not reviewed:
        return None
    return reviewed + timedelta(days=RETENTION_DAYS)


def days_left(row, now=None):
    """Whole days until a rejected row is removed (at least 1 while it is shown)."""
    when = delete_at(row)
    if not when:
        return None
    seconds = (when - (now or datetime.now(timezone.utc))).total_seconds()
    return max(1, math.ceil(seconds / 86400))


def _expired(row, now):
    when = delete_at(row)
    return bool(when and when <= now)


def list_mine(user_id):
    """The contributor's voice lines, newest first. Rejected lines past their
    removal date are left out even before the cleanup has run."""
    rows = (db.get_client().table("audio_samples").select(_COLUMNS)
            .eq("contributor_id", user_id)
            .order("created_at", desc=True)
            .limit(LIST_LIMIT)
            .execute().data)
    now = datetime.now(timezone.utc)
    shown = []
    for row in rows:
        if _expired(row, now):
            continue
        row["audio"] = db.audio_source(row)
        row["days_left"] = days_left(row, now)
        shown.append(row)
    return shown


def get_rejected(user_id, sample_id, resendable=True):
    """One of the contributor's rejected voice lines still in the inbox, or None.
    With `resendable` (the default), lines rejected for good are left out."""
    sample_id = (sample_id or "").strip().lower()
    if not user_id or not UUID_RE.match(sample_id):
        return None
    query = (db.get_client().table("audio_samples").select(_COLUMNS)
             .eq("id", sample_id).eq("contributor_id", user_id).eq("status", REJECTED))
    if resendable:
        query = query.eq("reject_final", False)
    rows = query.execute().data
    if not rows or _expired(rows[0], datetime.now(timezone.utc)):
        return None
    row = rows[0]
    row["audio"] = db.audio_source(row)
    row["video_url"] = (row.get("video") or {}).get("url") or ""
    return row


def prefill(row):
    """Form values for sending a rejected voice line again. The clip itself is
    cut again by the contributor (a browser cannot refill a file input)."""
    char = row.get("character") or {}
    va = char.get("voice_actor") or {}
    time_sec = row.get("source_time_sec")
    return {
        "resubmit_of": row["id"],
        "va_name": va.get("name") or "",
        "va_name_jp": va.get("name_jp") or "",
        "language": char.get("language") or ORIGINAL,
        "anime": char.get("anime") or "",
        "anime_id": char.get("anime_id") or "",
        "character": char.get("name") or "",
        "original_id": row.get("original_id") or "",
        "scene_title": row.get("scene_title") or "",
        "source_kind": row.get("source_kind") or "TV",
        "source_season": str(row["source_season"]) if row.get("source_season") else "",
        "source_episode": str(row["source_episode"]) if row.get("source_episode") else "",
        "source_time": format_timecode(time_sec) if isinstance(time_sec, (int, float)) else "",
        "transcript": row.get("transcript") or "",
    }


# ---------------------------------------------------------------- removal

def _count(client, table, column, value):
    return (client.table(table).select("id", count="exact").eq(column, value)
            .limit(1).execute().count or 0)


def purge(sample_id):
    """Remove a rejected voice line for good: its audio file, its scene video
    (file + row, when nothing else uses it), the row itself, and the character
    / voice actor it created if they are still pending and now unused.
    Returns False when it is not a rejected line. A failed file removal raises
    before the row is deleted, so the next cleanup tries again."""
    client = db.get_client()
    rows = (client.table("audio_samples")
            .select("id, status, storage_path, video_id, character_id")
            .eq("id", sample_id).execute().data)
    if not rows or rows[0]["status"] != REJECTED:
        return False
    sample = rows[0]

    video = None
    if sample.get("video_id"):
        found = (client.table("videos").select("id, status, storage_path")
                 .eq("id", sample["video_id"]).execute().data)
        video = found[0] if found else None
        if video and (video["status"] == APPROVED
                      or _count(client, "audio_samples", "video_id", video["id"]) > 1):
            video = None   # still used elsewhere: keep it

    if sample.get("storage_path"):
        db.remove(db.AUDIO_BUCKET, sample["storage_path"])
    if video and video.get("storage_path"):
        db.remove(db.VIDEO_BUCKET, video["storage_path"])
    client.table("audio_samples").delete().eq("id", sample["id"]).execute()
    if video:
        client.table("videos").delete().eq("id", video["id"]).execute()

    drop_unused_pending(client, sample.get("character_id"))
    return True


def video_in_use(client, video_id):
    """Some voice line still points to this scene video."""
    return _count(client, "audio_samples", "video_id", video_id) > 0


def drop_unused_pending(client, character_id):
    """A character / voice actor that only this submission created."""
    if not character_id:
        return
    chars = (client.table("characters").select("id, status, voice_actor_id")
             .eq("id", character_id).execute().data)
    if not chars or chars[0]["status"] != PENDING:
        return
    char = chars[0]
    if _count(client, "audio_samples", "character_id", char["id"]) or _count(client, "videos", "character_id", char["id"]):
        return
    client.table("characters").delete().eq("id", char["id"]).execute()
    actors = (client.table("voice_actors").select("id, status")
              .eq("id", char["voice_actor_id"]).execute().data)
    if actors and actors[0]["status"] == PENDING \
            and not _count(client, "characters", "voice_actor_id", actors[0]["id"]):
        client.table("voice_actors").delete().eq("id", actors[0]["id"]).execute()


def discard(user_id, sample_id):
    """The contributor deletes (or resent) one of their rejected lines."""
    row = get_rejected(user_id, sample_id, resendable=False)
    return bool(row) and purge(row["id"])


def purge_expired(force=False):
    """Remove rejected lines older than RETENTION_DAYS. Throttled to once per
    PURGE_EVERY unless `force`. Returns how many were removed."""
    global _last_purge
    if not force and time.monotonic() - _last_purge < PURGE_EVERY:
        return 0
    _last_purge = time.monotonic()
    retry_cleanup()
    cutoff = (datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)).isoformat()
    rows = (db.get_client().table("audio_samples").select("id")
            .eq("status", REJECTED).lt("reviewed_at", cutoff)
            .limit(PURGE_BATCH).execute().data)
    removed = 0
    for row in rows:
        try:
            removed += purge(row["id"])
        except Exception:  # noqa: BLE001 - one broken file must not stop the rest
            log.exception("could not remove rejected voice line %s", row["id"])
    return removed


def queue_cleanup(client, bucket, path, video_id=None):
    """Remember a file (and / or an unused video row) that could not be removed."""
    try:
        client.table(CLEANUP_TABLE).insert(
            {"bucket": bucket, "path": path, "video_id": video_id}).execute()
    except Exception:  # noqa: BLE001
        log.exception("could not queue cleanup of %s/%s (video %s)", bucket, path, video_id)


def retry_cleanup():
    """Try the queued removals again. An entry stays until it succeeds."""
    client = db.get_client()
    try:
        rows = client.table(CLEANUP_TABLE).select("*").limit(PURGE_BATCH).execute().data
    except Exception:  # noqa: BLE001 - table missing: nothing queued
        log.exception("could not read the cleanup queue")
        return 0
    done = 0
    for row in rows:
        try:
            if row.get("bucket") and row.get("path"):
                db.remove(row["bucket"], row["path"])
            if row.get("video_id"):
                found = (client.table("videos").select("id, status")
                         .eq("id", row["video_id"]).execute().data)
                if found and found[0]["status"] != APPROVED and not video_in_use(client, row["video_id"]):
                    client.table("videos").delete().eq("id", row["video_id"]).execute()
            client.table(CLEANUP_TABLE).delete().eq("id", row["id"]).execute()
            done += 1
        except Exception:  # noqa: BLE001 - stays queued for the next run
            log.exception("cleanup retry failed for %s", row.get("id"))
    return done


# ---------------------------------------------------------------- navbar badge

def unseen_rejected(user_id, seen_iso=None):
    """Rejected lines reviewed after the contributor last opened the inbox."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)).isoformat()
    query = (db.get_client().table("audio_samples").select("id", count="exact")
             .eq("contributor_id", user_id).eq("status", REJECTED).gt("reviewed_at", cutoff))
    if seen_iso:
        query = query.gt("reviewed_at", seen_iso)
    return int(query.limit(1).execute().count or 0)
