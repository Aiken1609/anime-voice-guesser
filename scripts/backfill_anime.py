"""Tie existing characters to an anime series (our own data, no external API).

Characters whose anime text is the same title
(ignoring case and punctuation, or one of a series' other names) are put in
one series; the same character spelled differently in one series
('Kazuma' / 'Kazuma Satou') gets one spelling. Rows that turn out to be
copies are merged. Different titles for the same anime ("KonoSuba" and the
full title) stay separate series here: merge them on /admin/anime.

Shows what it would change; pass --apply to write it to Supabase.

    python -m scripts.backfill_anime            # preview
    python -m scripts.backfill_anime --apply    # write
"""
import argparse

from services import catalog, db
from services.names import match_character

norm = catalog.norm


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="write the changes to Supabase")
    args = parser.parse_args()

    if not db.is_enabled():
        raise SystemExit("Database belum terhubung.")
    client = db.get_client()
    rows = client.table("characters").select(catalog.CHAR_COLS).is_("anime_id", "null").execute().data
    if not rows:
        print("Semua karakter sudah terhubung ke seri.")
        return
    by_title = {}
    for row in rows:
        by_title.setdefault(norm(row["anime"]), []).append(row)

    series_rows = catalog.all_series(client)
    for group in by_title.values():
        text = group[0]["anime"]
        found = catalog.find_by_text(series_rows, text)
        print(f"\n{text!r} -> " + (f"seri yang sudah ada: {found['display_name']}" if found else "seri baru"))

        series = found
        if args.apply:
            series = catalog.resolve_series(client, text)
            series_rows = catalog.all_series(client)
        # Spellings already in the series win; inside the group the longest spelling wins
        known = [r for r in (catalog.series_characters(client, series) if series else []) if r.get("anime_id")]
        for row in sorted(group, key=lambda r: -len(r["name"])):
            match = match_character(row["name"], known)
            name = match["name"] if match else row["name"]
            change = f"{row['name']!r} -> {name!r}" if name != row["name"] else repr(row["name"])
            print(f"   {'+' if args.apply else '?'} {change}  [{row['language']}]")
            if args.apply:
                catalog._relabel(client, row, anime=series["display_name"], anime_id=series["id"], name=name)
            known.append({**row, "name": name})

    if not args.apply:
        print("\nPreview saja. Jalankan: python -m scripts.backfill_anime --apply")


if __name__ == "__main__":
    main()
