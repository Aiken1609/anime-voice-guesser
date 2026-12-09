"""Copy the local data (LOCAL_QUESTIONS + data/leaderboard.json) into Supabase.

    python -m scripts.seed_supabase

Safe to re-run: voice actors and characters are upserted, videos and
leaderboard rows are only inserted when they are not there yet.
Everything seeded here is marked 'approved'.
"""
import json

from services import db
from services.leaderboard import LEADERBOARD_FILE
from services.questions import LOCAL_QUESTIONS

APPROVED = "approved"


def upsert_voice_actor(client, q):
    row = {"name": q["actor"], "name_jp": q["jp"] or None,
           "image_url": q["actorImage"] or None, "status": APPROVED}
    return client.table("voice_actors").upsert(row, on_conflict="name").execute().data[0]["id"]


def upsert_character(client, va_id, name, anime):
    row = {"voice_actor_id": va_id, "name": name, "anime": anime, "status": APPROVED}
    return (client.table("characters")
            .upsert(row, on_conflict="voice_actor_id,name,anime")
            .execute().data[0]["id"])


def ensure_video(client, char_id, url, label):
    exists = (client.table("videos").select("id")
              .eq("character_id", char_id).eq("url", url).execute().data)
    if not exists:
        client.table("videos").insert({"character_id": char_id, "url": url,
                                       "label": label, "status": APPROVED,
                                       "reviewed_by": "manual"}).execute()


def seed_questions(client):
    for q in LOCAL_QUESTIONS:
        va_id = upsert_voice_actor(client, q)
        char_id = upsert_character(client, va_id, q["character"], q["anime"])
        for name, anime in q["roles"]:
            upsert_character(client, va_id, name, anime)
        if q["scene"]:
            ensure_video(client, char_id, q["scene"], q["sceneLabel"])
        print(f"  ✓ {q['actor']} — {q['character']}")


def seed_leaderboard(client):
    if client.table("leaderboard").select("id").limit(1).execute().data:
        print("  leaderboard sudah berisi data, dilewati")
        return
    if not LEADERBOARD_FILE.exists():
        return
    rows = json.loads(LEADERBOARD_FILE.read_text(encoding="utf-8"))
    rows = [{"game_type": r.get("game_type", "actor"),
             "player": r["player"][:24] or "Anonymous",
             "streak": int(r.get("streak", 0)), "score": int(r.get("score", 0))}
            for r in rows]
    if rows:
        client.table("leaderboard").insert(rows).execute()
    print(f"  ✓ {len(rows)} baris leaderboard")


def main():
    if not db.is_enabled():
        raise SystemExit("Database belum terhubung.")
    client = db.get_client()
    print("Seeding questions...")
    seed_questions(client)
    print("Seeding leaderboard...")
    seed_leaderboard(client)
    print("Selesai.")


if __name__ == "__main__":
    main()
