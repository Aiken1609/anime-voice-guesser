"""Quiz question bank, built from approved voice lines.

- game type 'character': one question = one voice line. The player hears it
  in growing stages (SAMPLE_STAGES, a fraction of the line's length measured
  by the browser), so a contributed clip of any length works.
- game type 'actor': one question = one voice actor. Each hint is another
  voice line by that VA (up to MAX_ACTOR_SAMPLES), spread over as many of
  their characters as possible, played in full.

Every line has a `language` (services/languages.py): Japanese is the
original, anything else a dub. 'character' sends every language and the
player switches voice in the game; 'actor' is built for one language.

Source: Supabase when configured (see services/db.py), otherwise the local
LOCAL_QUESTIONS list below (no audio, for offline UI work).
"""
import random

from services import db
from services.languages import ORIGINAL, sort_languages
from services.scenes import scene_meta

DEFAULT_SCENE_LABEL = "Scene / cuplikan sumber audio"
ROLES_PER_QUESTION = 2
APPROVED = "approved"

# Stage n plays the first SAMPLE_STAGES[n] of the line (never less than
# MIN_STAGE_SECONDS); answering at stage n scores MULTIPLIERS[n].
SAMPLE_STAGES = [0.10, 0.25, 0.45, 0.70, 1.00]
MIN_STAGE_SECONDS = 1.0
MULTIPLIERS = [1.0, 0.9, 0.8, 0.7, 0.6]
MAX_ACTOR_SAMPLES = len(MULTIPLIERS)


def _question(actor, jp, character, anime, roles, *, actor_image="", actor_blog="", audio="", duration=None,
              scene="", scene_start=None, scene_end=None,
              scene_label=DEFAULT_SCENE_LABEL, question_id=None, language=ORIGINAL, original_id=None):
    """Build a question dict in the shape the frontend expects."""
    scene_type, embed_url = scene_meta(scene, scene_start, scene_end)
    return {
        "id": question_id,
        "actor": actor,
        "jp": jp,
        "initials": "".join(part[0] for part in actor.split()[:2]).upper(),
        "actorImage": actor_image,
        "actorBlog": actor_blog or "",   # blog / situs pribadi (https), nama VA jadi link
        "character": character,
        "anime": anime,
        "language": language,
        # Dub: id voice line Jepang dari scene yang sama (ganti dub = kalimat yang sama)
        "originalId": original_id,
        "roles": [list(role) for role in roles][:ROLES_PER_QUESTION],
        "audio": audio,
        "duration": duration,   # detik (dihitung server saat upload); None = dibaca browser
        "scene": scene,
        "sceneLabel": scene_label,
        "sceneType": scene_type,
        "sceneEmbedUrl": embed_url,
    }


LOCAL_QUESTIONS = [
    _question(
        "Saori Hayami", "早見沙織", "Yor Forger", "SPY × FAMILY",
        roles=[("Shinobu Kocho", "Demon Slayer"), ("Yukino Yukinoshita", "Oregairu")],
    ),
    _question(
        "Yuki Kaji", "梶裕貴", "Eren Yeager", "Attack on Titan",
        roles=[("Kirito", "Sword Art Online"), ("Ken Kaneki", "Tokyo Ghoul")],
        scene="https://youtu.be/CxiF9Mahu8g?si=mTQQzUXaEAh5Bs8i",
    ),
    _question(
        "Aya Hirano", "平野綾", "Haruhi Suzumiya", "The Melancholy of Haruhi Suzumiya",
        roles=[("Lucy Heartfilia", "Fairy Tail"), ("Konata Izumi", "Lucky Star")],
    ),
    _question(
        "Mamoru Miyano", "宮野真守", "Light Yagami", "Death Note",
        roles=[("Rin Okumura", "Blue Exorcist"), ("Tamaki Suoh", "Ouran Host Club")],
    ),
    _question(
        "Rie Takahashi", "高橋李依", "Megumin", "KonoSuba",
        roles=[("Emilia", "Re:Zero"), ("Yuru Yamai", "Yofukashi no Uta")],
    ),
]


def _is_approved(row):
    return bool(row) and row.get("status") == APPROVED


def _load_from_supabase():
    """One question per approved voice line whose character and VA are approved."""
    client = db.get_client()
    lines = (
        client.table("audio_samples")
        .select(
            "id, original_id, storage_path, audio_url, duration_sec, video_start_sec, video_end_sec,"
            "video:videos(url, label, status),"
            "character:characters(id, voice_actor_id, name, anime, language, status,"
            " voice_actor:voice_actors(name, name_jp, image_url, blog_url, status))"
        )
        .eq("status", APPROVED)
        .execute()
        .data
    )
    lines = [l for l in lines
             if _is_approved(l["character"]) and _is_approved(l["character"]["voice_actor"])]
    if not lines:
        return []

    # Other characters voiced by the same VAs -> "roles" hints.
    va_ids = list({l["character"]["voice_actor_id"] for l in lines})
    all_roles = (
        client.table("characters")
        .select("id, voice_actor_id, name, anime, language")
        .eq("status", APPROVED)
        .in_("voice_actor_id", va_ids)
        .execute()
        .data
    )

    questions = []
    for line in lines:
        char = line["character"]
        va = char["voice_actor"]
        video = line["video"] if _is_approved(line["video"]) else None
        roles = [(r["name"], r["anime"]) for r in all_roles
                 if r["voice_actor_id"] == char["voice_actor_id"] and r["id"] != char["id"]]
        questions.append(_question(
            va["name"], va["name_jp"] or "", char["name"], char["anime"],
            roles=roles,
            actor_image=va["image_url"] or "",
            actor_blog=va.get("blog_url") or "",
            audio=db.audio_source(line),
            duration=line["duration_sec"],
            scene=video["url"] if video else "",
            scene_start=line["video_start_sec"] if video else None,
            scene_end=line["video_end_sec"] if video else None,
            scene_label=(video and video["label"]) or DEFAULT_SCENE_LABEL,
            question_id=line["id"],
            language=char.get("language") or ORIGINAL,
            original_id=line.get("original_id"),
        ))
    return questions


def _sample(line):
    """The part of a voice line the 'actor' game needs per sample."""
    keys = ("audio", "duration", "character", "anime", "language", "sceneType", "sceneEmbedUrl")
    return {k: line[k] for k in keys}


def _spread_over_characters(lines):
    """Shuffle lines, then interleave them by character (A, B, C, A, B, ...)."""
    by_char = {}
    for line in random.sample(lines, len(lines)):
        by_char.setdefault(line["character"], []).append(line)
    groups = list(by_char.values())
    random.shuffle(groups)
    spread = []
    while any(groups):
        for group in groups:
            if group:
                spread.append(group.pop())
    return spread


def _actor_questions(lines):
    """Group voice lines by voice actor: one question per VA."""
    by_actor = {}
    for line in lines:
        by_actor.setdefault(line["actor"], []).append(line)

    questions = []
    for actor_lines in by_actor.values():
        picked = _spread_over_characters(actor_lines)[:MAX_ACTOR_SAMPLES]
        heard = {line["character"] for line in picked}
        other_roles = {tuple(role) for line in actor_lines for role in line["roles"]
                       if role[0] not in heard}
        first = actor_lines[0]
        questions.append({
            "id": first["actor"],
            "actor": first["actor"],
            "jp": first["jp"],
            "initials": first["initials"],
            "actorImage": first["actorImage"],
            "actorBlog": first.get("actorBlog", ""),
            "language": first["language"],
            "roles": [list(r) for r in sorted(other_roles)][:ROLES_PER_QUESTION],
            "samples": [_sample(line) for line in picked],
        })
    return questions


def answer_names(game_type="character", language=ORIGINAL):
    """Autocomplete list for the answer box: every approved character (with its
    anime as hint) or voice actor (with Japanese name as hint), whether or not
    they have voice lines yet. A long list keeps the answer from standing out.
    For 'actor' only the VAs who voice someone in `language`."""
    if db.is_enabled():
        client = db.get_client()
        if game_type == "actor":
            rows = (client.table("characters")
                    .select("voice_actor:voice_actors(name, name_jp, status)")
                    .eq("status", APPROVED).eq("language", language).execute().data)
            pairs = {(r["voice_actor"]["name"], r["voice_actor"]["name_jp"] or "") for r in rows
                     if _is_approved(r.get("voice_actor"))}
        else:
            rows = client.table("characters").select("name, anime").eq("status", APPROVED).execute().data
            pairs = {(r["name"], r["anime"]) for r in rows}
    elif game_type == "actor":
        pairs = {(q["actor"], q["jp"]) for q in LOCAL_QUESTIONS}
    else:
        pairs = {(q["character"], q["anime"]) for q in LOCAL_QUESTIONS}
        pairs |= {tuple(role) for q in LOCAL_QUESTIONS for role in q["roles"]}
    return [{"name": name, "hint": hint} for name, hint in sorted(pairs)]


def _lines():
    return _load_from_supabase() if db.is_enabled() else LOCAL_QUESTIONS


def get_questions(game_type="character", language=ORIGINAL):
    """Quiz questions for one game type, ready for the frontend.
    'character': every language (the game filters); 'actor': `language` only."""
    lines = _lines()
    if game_type == "actor":
        return _actor_questions([l for l in lines if l["language"] == language])
    return lines


def languages_of(questions):
    """Languages that have at least one question, Japanese first."""
    return sort_languages(q["language"] for q in questions)


def dub_languages():
    """Dub languages with at least one approved voice line (for the game picker)."""
    try:
        return [lang for lang in languages_of(_lines()) if lang != ORIGINAL]
    except Exception:  # noqa: BLE001 - the homepage must never break on this
        return []

