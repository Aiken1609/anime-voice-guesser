"""Anime series and characters: one identity whatever spelling is typed.

Our own data only, no external API. An anime on the site is one row in
`anime`: a display name (short, chosen by the admin: "KonoSuba") plus every
other name it goes by (`synonyms`: "Kono Subarashii Sekai ni Shukufuku wo!",
"KonoSuba 2", ...). Typing any of them lands on the same series. A character
is its series plus its name, compared loosely ('Kazuma' = 'Kazuma Satou').

`characters.name` / `characters.anime` stay as the display text everything else
reads (game, carousel, leaderboard); this module keeps them in step with the
series' display name.
"""
import re

from services import db
from services.names import match_character, normalize_title, same_character

DISPLAY_MAX_LEN = 80
ALIASES_MAX = 30
ANIME_COLS = "id, title, synonyms, display_name"
CHAR_COLS = "id, voice_actor_id, name, anime, anime_id, language, status"

norm = normalize_title


class CatalogError(ValueError):
    """A message for the admin."""


# ---------------------------------------------------------------- series

def series_titles(row):
    return [t for t in (row.get("display_name"), row.get("title"), *(row.get("synonyms") or [])) if t]


def all_series(client=None):
    client = client or db.get_client()
    return client.table("anime").select(ANIME_COLS).order("display_name").execute().data


def get_series(series_id, client=None):
    client = client or db.get_client()
    rows = client.table("anime").select(ANIME_COLS).eq("id", series_id).execute().data
    return rows[0] if rows else None


def find_by_text(rows, text):
    """The series one of whose names is `text` (ignoring case and punctuation)."""
    want = norm(text)
    if not want:
        return None
    return next((r for r in rows if want in {norm(t) for t in series_titles(r)}), None)


def search_local(rows, query, limit=8):
    """Series whose names contain the typed text, names that start with it first."""
    want = norm(query)
    if not want:
        return []
    hits = [r for r in rows if any(want in norm(t) for t in series_titles(r))]
    hits.sort(key=lambda r: not any(norm(t).startswith(want) for t in series_titles(r)))
    return hits[:limit]


def _merge_names(*lists):
    seen, out = set(), []
    for title in (t for names in lists for t in names if t):
        key = norm(title)
        if key not in seen:
            seen.add(key)
            out.append(title)
    return out


def resolve_series(client, text, *, anime_id=None):
    """The series a contributor means: the one they picked, else the one with
    that name (any known spelling), else a new series named as typed."""
    if anime_id:
        row = get_series(anime_id, client)
        if row:
            return row
    text = (text or "").strip()[:DISPLAY_MAX_LEN]
    row = find_by_text(all_series(client), text)
    if row:
        return row
    return client.table("anime").insert({"title": text, "display_name": text, "synonyms": []}).execute().data[0]


# ---------------------------------------------------------------- characters

def series_characters(client, series):
    """Character rows of a series, plus older rows not linked yet whose anime
    text is one of the series' names (they get linked when used)."""
    rows = client.table("characters").select(CHAR_COLS).eq("anime_id", series["id"]).execute().data
    names = {norm(t) for t in series_titles(series)}
    legacy = client.table("characters").select(CHAR_COLS).is_("anime_id", "null").execute().data
    return rows + [r for r in legacy if norm(r.get("anime")) in names]


def resolve_character(client, series, name):
    """Display name for a typed character name: a character already in the
    series keeps its spelling ('kazuma' -> 'Kazuma Satou'), otherwise as typed."""
    name = (name or "").strip()
    known = match_character(name, series_characters(client, series))
    return known["name"] if known else name


def character_rows(client, series, name):
    """Every row (any VA, any language) of one character of a series."""
    return [r for r in series_characters(client, series) if same_character(r["name"], name)]


# ---------------------------------------------------------------- admin edits

def _relabel(client, row, **changes):
    """Change a character row. If the new spelling makes it a copy of another
    row (same VA, name, anime, language), move its voice lines and videos there
    and drop it."""
    target = {**row, **changes}
    twins = [r for r in (client.table("characters").select(CHAR_COLS)
                         .eq("voice_actor_id", row["voice_actor_id"]).eq("language", row["language"])
                         .eq("name", target["name"]).eq("anime", target["anime"]).execute().data)
             if r["id"] != row["id"]]
    if not twins:
        client.table("characters").update(changes).eq("id", row["id"]).execute()
        return
    keep = twins[0]
    for table in ("audio_samples", "videos"):
        client.table(table).update({"character_id": keep["id"]}).eq("character_id", row["id"]).execute()
    extra = {"anime_id": changes["anime_id"]} if changes.get("anime_id") and not keep.get("anime_id") else {}
    if row.get("status") == "approved" and keep.get("status") != "approved":
        extra["status"] = "approved"
    if extra:
        client.table("characters").update(extra).eq("id", keep["id"]).execute()
    client.table("characters").delete().eq("id", row["id"]).execute()


def _taken_by_other(client, series_id, names):
    """The first other series that already goes by one of `names`."""
    for other in all_series(client):
        if other["id"] != series_id:
            theirs = {norm(t) for t in series_titles(other)}
            clash = next((n for n in names if norm(n) in theirs), None)
            if clash:
                return other, clash
    return None, None


def set_display_name(series_id, name):
    """Shorter name shown on the site ('KonoSuba'); every character follows.
    The old display name stays as another name of the series."""
    name = (name or "").strip()
    if not name or len(name) > DISPLAY_MAX_LEN:
        raise CatalogError(f"Nama tampilan wajib diisi, maksimal {DISPLAY_MAX_LEN} karakter.")
    client = db.get_client()
    series = get_series(series_id, client)
    if not series:
        raise LookupError(series_id)
    other, _ = _taken_by_other(client, series_id, [name])
    if other:
        raise CatalogError(f"\"{name}\" sudah dipakai seri {other['display_name']}. Kalau sama, gabungkan saja.")
    synonyms = [t for t in _merge_names(series.get("synonyms") or [], [series["display_name"]])
                if norm(t) not in {norm(name), norm(series["title"])}]
    client.table("anime").update({"display_name": name, "synonyms": synonyms}).eq("id", series_id).execute()
    for row in series_characters(client, series):
        if row["anime"] != name or row.get("anime_id") != series_id:
            _relabel(client, row, anime=name, anime_id=series_id)


def parse_aliases(text):
    """'KonoSuba, Kono Subarashii…' (comma or new line) -> list, trimmed, no repeats."""
    parts = [p.strip() for p in re.split(r"[,\n]", text or "")]
    return _merge_names([p for p in parts if p])


def set_aliases(series_id, text):
    """Other names of a series (abbreviations, full / English / Japanese titles).
    A contributor typing any of them lands on this series."""
    names = parse_aliases(text)
    if len(names) > ALIASES_MAX or any(len(n) > DISPLAY_MAX_LEN for n in names):
        raise CatalogError(f"Maksimal {ALIASES_MAX} judul lain, masing-masing maksimal {DISPLAY_MAX_LEN} karakter.")
    client = db.get_client()
    series = get_series(series_id, client)
    if not series:
        raise LookupError(series_id)
    other, clash = _taken_by_other(client, series_id, names)
    if other:
        raise CatalogError(f"\"{clash}\" sudah dipakai seri {other['display_name']}. Kalau itu anime yang sama, gabungkan.")
    own = {norm(series["display_name"]), norm(series["title"])}
    client.table("anime").update({"synonyms": [n for n in names if norm(n) not in own]}).eq("id", series_id).execute()


def merge_series(source_id, target_id):
    """Fold a duplicate series into another: its names and characters."""
    if source_id == target_id:
        raise CatalogError("Pilih seri lain untuk digabungkan.")
    client = db.get_client()
    source, target = get_series(source_id, client), get_series(target_id, client)
    if not source or not target:
        raise LookupError(source_id if not source else target_id)
    mine = {norm(x) for x in (target["display_name"], target["title"])}
    synonyms = [t for t in _merge_names(target.get("synonyms") or [], series_titles(source)) if norm(t) not in mine]
    for row in series_characters(client, source):
        _relabel(client, row, anime=target["display_name"], anime_id=target_id)
    client.table("anime").delete().eq("id", source_id).execute()
    client.table("anime").update({"synonyms": synonyms}).eq("id", target_id).execute()


def rename_character(series_id, old_name, new_name):
    """Rename a character in every row (all VAs and languages). Using the name
    of another character of the series merges the two."""
    new_name = (new_name or "").strip()
    if not new_name or len(new_name) > DISPLAY_MAX_LEN:
        raise CatalogError(f"Nama karakter wajib diisi, maksimal {DISPLAY_MAX_LEN} karakter.")
    client = db.get_client()
    series = get_series(series_id, client)
    if not series:
        raise LookupError(series_id)
    group = [r for r in series_characters(client, series) if r["name"] == old_name]
    if not group:
        raise LookupError(old_name)
    for row in group:
        _relabel(client, row, name=new_name, anime=series["display_name"], anime_id=series_id)


def overview(query="", unlinked=False):
    """Admin page: every series with its characters (name -> rows), and how
    many older character rows are not tied to a series yet.
    `unlinked`: only series without other names (likely to get duplicates)."""
    client = db.get_client()
    series = all_series(client)
    chars = client.table("characters").select(
        CHAR_COLS + ", voice_actor:voice_actors(name)").execute().data
    by_series = {}
    for row in chars:
        by_series.setdefault(row.get("anime_id"), []).append(row)
    out = []
    for s in series:
        groups = {}
        for row in by_series.get(s["id"], []):
            groups.setdefault(row["name"], {"name": row["name"], "rows": []})["rows"].append(row)
        out.append({**s, "characters": sorted(groups.values(), key=lambda g: g["name"].lower())})
    if unlinked:
        out = [s for s in out if not s.get("synonyms")]
    if query:
        want = norm(query)
        out = [s for s in out if any(want in norm(t) for t in series_titles(s))
               or any(want in norm(g["name"]) for g in s["characters"])]
    return out, len(by_series.get(None, []))


# ---------------------------------------------------------------- contributor suggestions

def suggest_anime(query, limit=8):
    """For the form's anime field: series on the site whose names match."""
    query = (query or "").strip()
    if len(query) < 2:
        return []
    want = norm(query)
    out = []
    for r in search_local(all_series(), query, limit):
        # Show which other name matched when it is not the display name
        other = next((t for t in series_titles(r)[1:] if want in norm(t)), "") \
            if want not in norm(r["display_name"]) else ""
        detail = other or (r["title"] if norm(r["title"]) != norm(r["display_name"]) else "")
        out.append({"id": r["id"], "label": r["display_name"], "detail": detail})
    return out


def suggest_characters(anime_id):
    """Character names already on the site for the picked anime."""
    client = db.get_client()
    series = get_series(anime_id, client)
    if not series:
        return []
    out = []
    for r in series_characters(client, series):
        if r["name"] not in out:
            out.append(r["name"])
    return sorted(out, key=str.lower)
