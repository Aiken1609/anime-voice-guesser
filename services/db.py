"""Supabase connection.

When the connection settings are not set, `is_enabled()` is False and the app falls back to local data.
"""
import os
from functools import lru_cache

from dotenv import load_dotenv

load_dotenv()

SUPABASE_URL = (os.getenv("SUPABASE_URL") or "").rstrip("/")
SUPABASE_SERVICE_KEY = os.getenv("SUPABASE_SERVICE_KEY") or ""
AUDIO_BUCKET = "voice-lines"
VIDEO_BUCKET = "scene-videos"
PHOTO_BUCKET = "va-photos"


def is_enabled():
    return bool(SUPABASE_URL and SUPABASE_SERVICE_KEY)


@lru_cache(maxsize=1)
def get_client():
    from supabase import create_client
    return create_client(SUPABASE_URL, SUPABASE_SERVICE_KEY)


def public_url(bucket, storage_path):
    """Public URL of a file in a public bucket ('' for empty path)."""
    if not storage_path:
        return ""
    return f"{SUPABASE_URL}/storage/v1/object/public/{bucket}/{storage_path}"


def public_audio_url(storage_path):
    return public_url(AUDIO_BUCKET, storage_path)


def audio_source(row):
    """Playable URL of an audio_samples row: uploaded file or direct link."""
    return public_audio_url(row.get("storage_path")) or row.get("audio_url") or ""


def remove(bucket, storage_path):
    get_client().storage.from_(bucket).remove([storage_path])


def upload(bucket, storage_path, data, content_type):
    get_client().storage.from_(bucket).upload(
        storage_path, data, {"content-type": content_type})
    return public_url(bucket, storage_path)
