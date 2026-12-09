"""Upload one voice line to Supabase as an approved quiz question.

The character must already be in the database.

    python -m scripts.add_voice_line --character "Eren Yeager" --file eren.mp3
    python -m scripts.add_voice_line --character "Eren Yeager" --file eren.mp3 \
        --video-url "https://youtu.be/CxiF9Mahu8g" --start 12.5 --end 15

--start/--end: seconds in the video where this line is spoken (shown after
the player answers).
"""
import argparse
import io
import mimetypes
import uuid
from pathlib import Path

import mutagen

from services import db

APPROVED = "approved"


def find_character(client, name):
    rows = client.table("characters").select("id, name, anime").ilike("name", name).execute().data
    if not rows:
        raise SystemExit(f"Karakter '{name}' tidak ditemukan di tabel characters.")
    if len(rows) > 1:
        options = ", ".join(f"{r['name']} ({r['anime']})" for r in rows)
        raise SystemExit(f"Ada beberapa karakter bernama '{name}': {options}")
    return rows[0]


def find_or_add_video(client, character_id, url):
    rows = (client.table("videos").select("id")
            .eq("character_id", character_id).eq("url", url).execute().data)
    if rows:
        return rows[0]["id"]
    return (client.table("videos")
            .insert({"character_id": character_id, "url": url,
                     "status": APPROVED, "reviewed_by": "manual"})
            .execute().data[0]["id"])


def audio_seconds(file_path):
    info = mutagen.File(io.BytesIO(file_path.read_bytes()))
    return round(info.info.length, 2) if info and info.info.length else None


def upload_audio(client, character_id, file_path):
    storage_path = f"{character_id}/{uuid.uuid4().hex}{file_path.suffix.lower()}"
    content_type = mimetypes.guess_type(file_path.name)[0] or "audio/mpeg"
    client.storage.from_(db.AUDIO_BUCKET).upload(
        storage_path, file_path.read_bytes(), {"content-type": content_type})
    return storage_path


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--character", required=True, help="nama karakter (sudah ada di DB)")
    parser.add_argument("--file", required=True, type=Path, help="file audio (.mp3/.ogg/.wav/.m4a)")
    parser.add_argument("--video-url", help="link YouTube / file video scene-nya")
    parser.add_argument("--start", type=float, help="detik mulai voice line di video")
    parser.add_argument("--end", type=float, help="detik selesai voice line di video")
    parser.add_argument("--transcript", help="teks voice line (opsional)")
    args = parser.parse_args()

    if not db.is_enabled():
        raise SystemExit("Database belum terhubung.")
    if not args.file.is_file():
        raise SystemExit(f"File tidak ditemukan: {args.file}")

    client = db.get_client()
    char = find_character(client, args.character)
    video_id = find_or_add_video(client, char["id"], args.video_url) if args.video_url else None
    storage_path = upload_audio(client, char["id"], args.file)

    client.table("audio_samples").insert({
        "character_id": char["id"],
        "video_id": video_id,
        "storage_path": storage_path,
        "duration_sec": audio_seconds(args.file),
        "video_start_sec": args.start,
        "video_end_sec": args.end,
        "transcript": args.transcript,
        "status": APPROVED,
        "reviewed_by": "manual",
    }).execute()
    print(f"✓ Voice line {char['name']} ({char['anime']}) ditambahkan: {storage_path}")
    print(f"  {db.public_audio_url(storage_path)}")


if __name__ == "__main__":
    main()
