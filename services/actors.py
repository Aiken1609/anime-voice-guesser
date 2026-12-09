"""Voice actor profiles for the admin: photo from a CDN link or an upload."""
import uuid
from urllib.parse import urlparse

from services import db
from services.languages import ORIGINAL, sort_languages
from services.media import MediaError, check_direct_link, check_image_file


class PhotoError(ValueError):
    """Photo could not be set. `message` is shown to the admin."""


ROLES_IN_CARD = 3
NAME_JP_MAX_LEN = 80
BLOG_URL_MAX_LEN = 500


def list_actors(missing_only=False):
    """Every voice actor, name order; `missing_only` = only those without a photo.
    Each row also gets the voice languages (Japanese = original, others = dub)
    and a few of their characters, for the profile card."""
    client = db.get_client()
    rows = (client.table("voice_actors")
            .select("id, name, name_jp, image_url, blog_url, status")
            .order("name").execute().data)
    chars = (client.table("characters")
             .select("voice_actor_id, name, anime, language")
             .order("name").execute().data)
    by_actor = {}
    for c in chars:
        by_actor.setdefault(c["voice_actor_id"], []).append(c)
    for row in rows:
        row["initials"] = "".join(p[0] for p in row["name"].split()[:2]).upper()
        mine = by_actor.get(row["id"], [])
        row["languages"] = sort_languages(c.get("language") or ORIGINAL for c in mine)
        row["roles"] = [(c["name"], c["anime"]) for c in mine][:ROLES_IN_CARD]
        row["role_count"] = len(mine)
    if missing_only:
        rows = [r for r in rows if not r.get("image_url")]
    return rows


def filter_actors(rows, query="", language="", missing_only=False):
    """Name search (romaji or Japanese) and voice-language filter."""
    needle = (query or "").strip().lower()
    return [r for r in rows
            if (not needle or needle in r["name"].lower() or needle in (r.get("name_jp") or "").lower())
            and (not language or language in r["languages"])
            and (not missing_only or not r.get("image_url"))]


def _get(actor_id):
    rows = (db.get_client().table("voice_actors").select("id, name, name_jp, image_url")
            .eq("id", actor_id).execute().data)
    if not rows:
        raise LookupError(actor_id)
    return rows[0]


def _own_upload_path(url):
    """Storage path if `url` is a photo we uploaded earlier, else None."""
    prefix = db.public_url(db.PHOTO_BUCKET, "x")[:-1]
    return url[len(prefix):] if url and url.startswith(prefix) else None


def _save(actor, image_url, extra=None):
    old = _own_upload_path(actor.get("image_url"))
    db.get_client().table("voice_actors").update({"image_url": image_url, **(extra or {})}) \
        .eq("id", actor["id"]).execute()
    if old and old != _own_upload_path(image_url):
        try:
            db.remove(db.PHOTO_BUCKET, old)   # the replaced upload is not used anywhere else
        except Exception:  # noqa: BLE001 - a leftover file is harmless
            pass


def set_photo(actor_id, url="", file=None):
    """Set the photo from a CDN link (wins) or an uploaded image."""
    actor = _get(actor_id)
    try:
        if (url or "").strip():
            _save(actor, check_direct_link(url, "errImageUrl"))
            return
        if not file or not file.filename:
            raise PhotoError("Isi link CDN atau pilih file foto.")
        raw = file.read()
        ext, content_type = check_image_file(file.filename, raw)
    except MediaError as err:
        raise PhotoError({
            "errImageUrl": "Link harus https langsung ke file gambar.",
            "errYoutube": "Link YouTube tidak bisa dipakai sebagai foto.",
            "errImageType": "Foto harus JPG, PNG, atau WebP.",
            "errImageSize": "Foto maksimal 2 MB.",
        }.get(err.code, err.code)) from err
    path = f"{actor['id']}/{uuid.uuid4().hex}{ext}"
    _save(actor, db.upload(db.PHOTO_BUCKET, path, raw, content_type))


def clear_photo(actor_id):
    _save(_get(actor_id), None)


def set_profile(actor_id, name_jp="", blog_url=""):
    """Japanese name and personal blog / site link (https; empty clears)."""
    _get(actor_id)
    name_jp = (name_jp or "").strip()
    blog_url = (blog_url or "").strip()
    if len(name_jp) > NAME_JP_MAX_LEN:
        raise PhotoError(f"Nama Jepang maksimal {NAME_JP_MAX_LEN} karakter.")
    if blog_url:
        parsed = urlparse(blog_url)
        if parsed.scheme != "https" or not parsed.netloc or any(c.isspace() for c in blog_url):
            raise PhotoError("Link blog harus https, misalnya https://ameblo.jp/nama-akun.")
        if len(blog_url) > BLOG_URL_MAX_LEN:
            raise PhotoError(f"Link blog maksimal {BLOG_URL_MAX_LEN} karakter.")
    db.get_client().table("voice_actors").update(
        {"name_jp": name_jp or None, "blog_url": blog_url or None}).eq("id", actor_id).execute()
