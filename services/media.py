"""Validation of contributed media: uploaded audio / video / photos and direct links."""
import io
from urllib.parse import urlparse

import mutagen

from services.scenes import youtube_id
from services.video_length import video_seconds

AUDIO_MAX_BYTES = 12 * 1024 * 1024   # 1 minute of 48 kHz stereo WAV (lossless voice line)
VIDEO_MAX_BYTES = 25 * 1024 * 1024
VIDEO_MAX_SECONDS = 60   # the scene clip cut in the browser
AUDIO_MIN_SECONDS = 0.5
AUDIO_MAX_SECONDS = 60

# extension -> content type. webm audio is left out: browsers often can't
# read its duration, which the staged playback needs.
AUDIO_TYPES = {
    ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".ogg": "audio/ogg",
    ".opus": "audio/ogg", ".wav": "audio/wav", ".flac": "audio/flac",
}
VIDEO_TYPES = {".mp4": "video/mp4", ".webm": "video/webm"}
IMAGE_MAX_BYTES = 2 * 1024 * 1024
# extension -> (content type, how the file starts)
IMAGE_TYPES = {
    ".jpg": ("image/jpeg", (b"\xff\xd8\xff",)), ".jpeg": ("image/jpeg", (b"\xff\xd8\xff",)),
    ".png": ("image/png", (b"\x89PNG\r\n\x1a\n",)), ".webp": ("image/webp", (b"RIFF",)),
}


class MediaError(ValueError):
    """Invalid media. `code` is an i18n key shown to the contributor."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _extension(filename):
    name = (filename or "").lower()
    return name[name.rfind("."):] if "." in name else ""


def check_audio_file(filename, data):
    """Validate an uploaded voice line. Returns (extension, content_type, seconds)."""
    ext = _extension(filename)
    if ext not in AUDIO_TYPES:
        raise MediaError("errAudioType")
    if len(data) > AUDIO_MAX_BYTES:
        raise MediaError("errAudioSize")
    try:
        info = mutagen.File(io.BytesIO(data))
    except Exception:
        info = None
    seconds = getattr(getattr(info, "info", None), "length", 0) or 0
    if not seconds:
        raise MediaError("errAudioUnreadable")
    if not AUDIO_MIN_SECONDS <= seconds <= AUDIO_MAX_SECONDS:
        raise MediaError("errAudioLength")
    return ext, AUDIO_TYPES[ext], round(seconds, 2)


def _looks_like_video(ext, data):
    """MP4 has an 'ftyp' box at byte 4; WebM starts with the EBML header."""
    if ext == ".mp4":
        return data[4:8] == b"ftyp"
    return data.startswith(bytes([0x1A, 0x45, 0xDF, 0xA3]))


def check_video_file(filename, data):
    """Validate an uploaded scene clip. Returns (extension, content_type)."""
    ext = _extension(filename)
    if ext not in VIDEO_TYPES:
        raise MediaError("errVideoType")
    if len(data) > VIDEO_MAX_BYTES:
        raise MediaError("errVideoSize")
    if not _looks_like_video(ext, data):
        raise MediaError("errVideoType")   # renamed file (an MP3 called .mp4, ...)
    seconds = video_seconds(ext, data)
    if seconds is None or seconds > VIDEO_MAX_SECONDS + 0.5:   # unreadable counts as too long
        raise MediaError("errVideoLength")
    return ext, VIDEO_TYPES[ext]


def check_image_file(filename, data):
    """Validate an uploaded VA photo. Returns (extension, content_type)."""
    ext = _extension(filename)
    if ext not in IMAGE_TYPES:
        raise MediaError("errImageType")
    if len(data) > IMAGE_MAX_BYTES:
        raise MediaError("errImageSize")
    content_type, magic = IMAGE_TYPES[ext]
    if not data.startswith(magic) or (ext == ".webp" and data[8:12] != b"WEBP"):
        raise MediaError("errImageType")   # renamed file, not really this image type
    return ext, content_type


def check_direct_link(url, error_code, types=None, type_code=None):
    """A direct https link to a media file. YouTube links are not accepted.
    `types`: the file extensions this field takes (the link's path must end in
    one), so an audio link can't go in as the scene video and the other way round."""
    url = (url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc or len(url) > 1000:
        raise MediaError(error_code)
    if youtube_id(url) or "youtube" in parsed.netloc or "youtu.be" in parsed.netloc:
        raise MediaError("errYoutube")
    if types is not None and _extension(parsed.path.rsplit("/", 1)[-1]) not in types:
        raise MediaError(type_code or error_code)
    return url
