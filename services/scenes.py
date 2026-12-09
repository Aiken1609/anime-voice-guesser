"""Turn a question's `scene` URL into something the frontend can embed."""
import math
import re

# Matches youtu.be/ID, youtube.com/watch?v=ID, youtube.com/embed/ID and
# youtube.com/shorts/ID, with or without extra query params (e.g. `?si=...`).
_YOUTUBE_RE = re.compile(
    r"(?:youtu\.be/|youtube\.com/(?:watch\?v=|embed/|shorts/))([A-Za-z0-9_-]{6,})"
)


def youtube_id(url):
    match = _YOUTUBE_RE.search(url or "")
    return match.group(1) if match else None


def scene_meta(scene, start=None, end=None):
    """Return (sceneType, sceneEmbedUrl) for a scene URL.

    sceneType is 'youtube', 'video' (direct file URL) or 'none'.
    With start/end (seconds) the URL plays only that part of the video:
    YouTube ?start=&end=, or a #t=start,end media fragment for video files.
    """
    if not scene:
        return "none", ""
    yt_id = youtube_id(scene)
    if yt_id:
        url = f"https://www.youtube.com/embed/{yt_id}"
        params = []
        if start is not None:
            params.append(f"start={int(start)}")
        if end is not None:
            params.append(f"end={math.ceil(end)}")
        return "youtube", url + ("?" + "&".join(params) if params else "")
    if start is not None:
        scene = f"{scene}#t={start:g}" + (f",{end:g}" if end is not None else "")
    return "video", scene

