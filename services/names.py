"""Comparing names typed by different people (no network, no external API).

Titles: 'KonoSuba!' == 'konosuba' (case, spacing, punctuation ignored).
People / characters: 'Hayami, Saori' == 'Saori Hayami', 'Kocho' == 'Kochou'.
"""
import re


def normalize_title(text):
    """Compare titles ignoring case, spacing and punctuation: 'KonoSuba!' == 'konosuba'."""
    return "".join(re.findall(r"[a-z0-9]+", (text or "").lower())) or (text or "").strip().lower()


def name_tokens(name):
    """'Hayami, Saori' and 'Saori Hayami' -> {'hayami', 'saori'}.
    Long vowels are folded, so 'Kochou' matches 'Kocho'."""
    words = re.findall(r"[a-z0-9]+", (name or "").lower())
    return {w.replace("ou", "o").replace("uu", "u").replace("oo", "o") for w in words}


def same_character(a, b):
    """True when two spellings name the same character ('Forger, Yor' / 'Yor Forger',
    'Kazuma' / 'Kazuma Satou')."""
    ta, tb = name_tokens(a), name_tokens(b)
    return bool(ta) and (ta == tb or ta <= tb or tb <= ta)


def match_character(name, characters):
    """The one entry of `characters` ({'name': ...}) a typed name means
    ('Kazuma' -> 'Kazuma Satou'), or None when there is no match or more than one.
    Several entries spelled the same (one per voice actor / language) count once."""
    want = name_tokens(name)
    if not want:
        return None
    for fits in (lambda c: name_tokens(c["name"]) == want, lambda c: same_character(c["name"], name)):
        found = {}
        for c in characters:
            if fits(c):
                found.setdefault(frozenset(name_tokens(c["name"])), c)
        if len(found) == 1:
            return next(iter(found.values()))
        if found:
            return None
    return None
