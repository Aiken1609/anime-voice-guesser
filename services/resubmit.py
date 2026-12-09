"""Sending a rejected voice line again ("Perbaiki dan kirim ulang").

The rejected row is updated in place (same id, status back to 'pending'). The
contributor keeps the stored scene clip and audio, or sends a new cut of
either. Files that are no longer used are removed only after the update is
saved; a removal that fails is queued in `storage_cleanup` and retried by
`inbox.retry_cleanup`. If saving fails, the new uploads are removed and the old
files stay untouched.
"""
import logging
import uuid
from datetime import datetime, timezone

from services import db, inbox
from services.submissions import (
    PENDING, SubmissionError, _find_or_create_actor, _find_or_create_character, check_original,
    resolve_identity)

log = logging.getLogger(__name__)

REJECTED, APPROVED = "rejected", "approved"


def _upload(bucket, ext, content_type, raw):
    path = f"pending/{uuid.uuid4().hex}{ext}"
    db.upload(bucket, path, raw, content_type)
    return path


def _remove_file(client, bucket, path, video_id=None):
    """Remove a storage file now, or queue it for a later retry."""
    try:
        db.remove(bucket, path)
    except Exception:  # noqa: BLE001
        log.exception("could not remove %s/%s, queued for retry", bucket, path)
        inbox.queue_cleanup(client, bucket, path, video_id)
        return False
    return True


def _drop_video(client, video_id):
    """An old scene video this line no longer uses: file + row, unless it is
    approved or another voice line still points to it."""
    found = (client.table("videos").select("id, status, storage_path")
             .eq("id", video_id).execute().data)
    if not found or found[0]["status"] == APPROVED or inbox.video_in_use(client, video_id):
        return
    video = found[0]
    if video.get("storage_path") and not _remove_file(client, db.VIDEO_BUCKET, video["storage_path"], video_id):
        return   # the row goes with the file on the retry
    try:
        client.table("videos").delete().eq("id", video_id).execute()
    except Exception:  # noqa: BLE001
        log.exception("could not delete video row %s, queued for retry", video_id)
        inbox.queue_cleanup(client, None, None, video_id)


def _rollback(client, audio_path, video_path, video_id):
    """Saving failed: take back what this attempt uploaded."""
    if audio_path:
        _remove_file(client, db.AUDIO_BUCKET, audio_path)
    if video_id:
        try:
            client.table("videos").delete().eq("id", video_id).execute()
        except Exception:  # noqa: BLE001
            log.exception("rollback: could not delete video row %s", video_id)
            inbox.queue_cleanup(client, None, None, video_id)
    if video_path:
        _remove_file(client, db.VIDEO_BUCKET, video_path)


def resave(data, user, row):
    """Update the contributor's rejected line `row` (from inbox.get_rejected,
    so owner, status and age are already checked) with the validated `data`.
    `data["video"]` / `data["audio"]` are None when the stored file is kept."""
    client = db.get_client()
    series, character = resolve_identity(client, data)
    if data.get("original_id"):
        check_original(client, data["original_id"], character)
    who = {"submitted_by": user["name"], "contributor_id": user["id"],
           "contributor_email": user["email"] or None}
    actor_id = _find_or_create_actor(client, data["va_name"], data["va_name_jp"])
    character_id = _find_or_create_character(client, actor_id, character, series, data["language"])

    audio_path = video_path = video_id = None
    try:
        update = {
            "character_id": character_id,
            "original_id": data.get("original_id"),
            "transcript": data["transcript"] or None,
            "scene_title": data["scene_title"],
            "source_kind": data["source_kind"],
            "source_season": data["source_season"],
            "source_episode": data["source_episode"],
            "source_time_sec": data["source_time"],
            "status": PENDING,
            "review_note": None,
            "reviewed_by": None,
            "reviewed_at": None,
            "created_at": datetime.now(timezone.utc).isoformat(),
            **who,
        }
        if data["video"]:
            _, ext, content_type, raw = data["video"]
            video_path = _upload(db.VIDEO_BUCKET, ext, content_type, raw)
            video = {"url": db.public_url(db.VIDEO_BUCKET, video_path), "storage_path": video_path,
                     "character_id": character_id, "status": PENDING, **who}
            video_id = client.table("videos").insert(video).execute().data[0]["id"]
            update.update(video_id=video_id, video_start_sec=0.0, video_end_sec=None)
        if data["audio"]:
            _, ext, content_type, seconds, raw = data["audio"]
            audio_path = _upload(db.AUDIO_BUCKET, ext, content_type, raw)
            update.update(storage_path=audio_path, audio_url=None, duration_sec=seconds)
        saved = (client.table("audio_samples").update(update)
                 .eq("id", row["id"]).eq("contributor_id", user["id"]).eq("status", REJECTED)
                 .eq("reject_final", False)
                 .execute().data)
        if not saved:   # deleted, expired or already resent in the meantime
            raise SubmissionError(["errResubmitGone"])
    except Exception:
        _rollback(client, audio_path, video_path, video_id)
        raise

    _cleanup_old(client, row, character_id, new_audio=bool(audio_path), new_video=bool(video_id))


def _cleanup_old(client, row, character_id, new_audio, new_video):
    """After a successful update: drop what the line no longer uses."""
    try:
        if new_audio and row.get("storage_path"):
            _remove_file(client, db.AUDIO_BUCKET, row["storage_path"])
        old_video = row.get("video_id")
        if old_video and new_video:
            _drop_video(client, old_video)
        elif old_video and row.get("character_id") != character_id:
            # The kept clip follows the line to its corrected character
            (client.table("videos").update({"character_id": character_id})
             .eq("id", old_video).eq("status", PENDING).execute())
        if row.get("character_id") and row["character_id"] != character_id:
            inbox.drop_unused_pending(client, row["character_id"])
    except Exception:  # noqa: BLE001 - the line is saved; leftovers are retried or harmless
        log.exception("cleanup after resending %s", row.get("id"))
