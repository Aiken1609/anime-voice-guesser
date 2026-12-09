"""Admin review dashboard. Only for the Google accounts in ADMIN_EMAILS
(routes/auth.py); everyone else, signed in or not, gets a plain 404 so the
page does not show it exists."""
import logging
from functools import wraps

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from routes.auth import is_admin
from services import actors, catalog, csrf, db, inbox, review
from services.languages import LANGUAGES, clean_language
from services.submissions import SOURCE_KINDS, format_timecode

STATUSES = ("pending", "approved", "rejected")
log = logging.getLogger(__name__)

# Quick reasons for a rejection (the admin can still type their own)
REJECT_REASONS = (
    "Musik latar atau efek suara menutupi suaranya.",
    "Karakter atau voice actor-nya salah.",
    "Voice line terpotong atau tidak lengkap.",
    "Kualitas audio atau video terlalu buruk.",
    "Voice line ini sudah ada di game.",
    "Bukan dari anime resmi.",
)

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.app_context_processor
def _inject_csrf():
    return {"csrf_token": csrf.token}


def admin_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not is_admin():
            abort(404)
        if request.method == "POST":
            csrf.check()
        return view(*args, **kwargs)
    return wrapper


@admin_bp.get("/")
@admin_required
def dashboard():
    if not db.is_enabled():
        return render_template("admin/dashboard.html", enabled=False)
    status = request.args.get("status", "pending")
    if status not in STATUSES:
        status = "pending"
    try:   # rejected lines past their removal date (throttled, see services/inbox.py)
        inbox.purge_expired()
    except Exception:  # noqa: BLE001 - the dashboard still opens
        log.exception("cleanup of rejected voice lines failed")
    query = (request.args.get("q") or "").strip()[:80]
    unpaired = request.args.get("unpaired") == "1"
    return render_template(
        "admin/dashboard.html",
        enabled=True,
        status=status,
        q=query,
        unpaired=unpaired,
        counts=review.count_by_status(),
        samples=review.list_samples(status, query=query, unpaired=unpaired),
        source_kinds=SOURCE_KINDS,
        timecode=format_timecode,
        reject_reasons=REJECT_REASONS,
        retention_days=inbox.RETENTION_DAYS,
        days_left=inbox.days_left,
    )


def _back_to(sample_id):
    """The dashboard with the same tab and filters, scrolled to this voice line."""
    status = request.form.get("status")
    return url_for("admin.dashboard", status=status if status in STATUSES else None,
                   q=(request.form.get("q") or "").strip()[:80] or None,
                   unpaired="1" if request.form.get("unpaired") == "1" else None,
                   _anchor=f"sample-{sample_id}")


@admin_bp.post("/samples/<sample_id>/original")
@admin_required
def set_original(sample_id):
    """Pair a dub with the Japanese line of the same scene ('' = unpair)."""
    back = _back_to(sample_id)
    original_id = (request.form.get("original_id") or "").strip() or None
    try:
        review.set_original(sample_id, original_id)
    except LookupError:
        abort(404)
    except ValueError as err:
        flash(str(err), "pair-error")
        return redirect(back)
    flash("Dub dipasangkan ke scene Jepang." if original_id else "Pasangan scene dilepas.", "pair-ok")
    return redirect(back)


@admin_bp.post("/samples/<sample_id>/details")
@admin_required
def save_details(sample_id):
    """Correct the title, scene source, timestamps and transcript (status stays)."""
    try:
        review.update_details(sample_id, review.clean_details(request.form))
    except LookupError:
        abort(404)
    except ValueError as err:
        flash(str(err), "pair-error")
        return redirect(_back_to(sample_id))
    flash("Perubahan disimpan.", "pair-ok")
    return redirect(_back_to(sample_id))


@admin_bp.post("/samples/<sample_id>/approve")
@admin_required
def approve(sample_id):
    try:
        details = review.clean_details(request.form)
    except ValueError as err:
        flash(str(err), "pair-error")
        return redirect(_back_to(sample_id))
    try:
        review.approve(sample_id, details=details)
    except LookupError:
        abort(404)
    flash("approved")
    return redirect(url_for("admin.dashboard"))


@admin_bp.post("/samples/<sample_id>/reject")
@admin_required
def reject(sample_id):
    try:
        review.reject(sample_id, (request.form.get("note") or "").strip()[:300],
                      final=request.form.get("final") == "1")
    except LookupError:
        abort(404)
    except ValueError as err:
        flash(str(err), "pair-error")
        return redirect(_back_to(sample_id))
    flash("rejected-final" if request.form.get("final") == "1" else "rejected")
    return redirect(url_for("admin.dashboard"))


# ---------------------------------------------------------------- voice actors (photo, Japanese name, blog)

def _actor_filters(source):
    """missing / q / lang, from the query string or a form (to come back to the same view)."""
    return {
        "missing": 1 if source.get("missing") == "1" else None,
        "q": (source.get("q") or "").strip()[:80] or None,
        "lang": clean_language(source.get("lang"), default=None),
    }


def _back_to_actors(actor_id=None):
    url = url_for("admin.actors_page", **_actor_filters(request.form))
    return redirect(url + (f"#va-{actor_id}" if actor_id else ""))


@admin_bp.get("/actors")
@admin_required
def actors_page():
    if not db.is_enabled():
        return render_template("admin/actors.html", enabled=False)
    filters = _actor_filters(request.args)
    everyone = actors.list_actors()
    return render_template(
        "admin/actors.html",
        enabled=True,
        filters=filters,
        missing=bool(filters["missing"]),
        q=filters["q"] or "",
        lang=filters["lang"] or "",
        # Every MAL voice language (services/languages.py), with how many VAs use it
        languages=[(l, sum(l in a["languages"] for a in everyone)) for l in LANGUAGES],
        total=len(everyone),
        actors=actors.filter_actors(everyone, filters["q"], filters["lang"], bool(filters["missing"])),
    )


@admin_bp.post("/actors/<actor_id>/photo")
@admin_required
def actor_photo(actor_id):
    try:
        actors.set_photo(actor_id, request.form.get("photo_url", ""), request.files.get("photo_file"))
    except LookupError:
        abort(404)
    except actors.PhotoError as err:
        flash(str(err), "actor-error")
        return _back_to_actors(actor_id)
    flash("Foto voice actor disimpan.", "actor-ok")
    return _back_to_actors(actor_id)


@admin_bp.post("/actors/<actor_id>/profile")
@admin_required
def actor_profile(actor_id):
    """Japanese name and personal blog link."""
    try:
        actors.set_profile(actor_id, request.form.get("name_jp", ""), request.form.get("blog_url", ""))
    except LookupError:
        abort(404)
    except actors.PhotoError as err:
        flash(str(err), "actor-error")
        return _back_to_actors(actor_id)
    flash("Profil voice actor disimpan.", "actor-ok")
    return _back_to_actors(actor_id)


@admin_bp.post("/actors/<actor_id>/photo/clear")
@admin_required
def actor_photo_clear(actor_id):
    try:
        actors.clear_photo(actor_id)
    except LookupError:
        abort(404)
    flash("Foto dihapus.", "actor-ok")
    return _back_to_actors(actor_id)


# ---------------------------------------------------------------- anime series + characters

def _anime_filters(source):
    return {"q": (source.get("q") or "").strip()[:80] or None,
            "unlinked": 1 if source.get("unlinked") == "1" else None}


def _back_to_anime(series_id=None):
    url = url_for("admin.anime_page", **_anime_filters(request.form))
    return redirect(url + (f"#anime-{series_id}" if series_id else ""))


@admin_bp.get("/anime")
@admin_required
def anime_page():
    if not db.is_enabled():
        return render_template("admin/anime.html", enabled=False)
    filters = _anime_filters(request.args)
    try:
        series, legacy = catalog.overview(filters["q"] or "", bool(filters["unlinked"]))
        everything = catalog.all_series()
    except Exception:  # noqa: BLE001
        return render_template("admin/anime.html", enabled=True, missing_table=True)
    return render_template("admin/anime.html", enabled=True, missing_table=False, series=series,
                           everything=everything, legacy=legacy, q=filters["q"] or "",
                           unlinked=bool(filters["unlinked"]))


def _anime_action(series_id, action, ok_message):
    try:
        result = action()
    except LookupError:
        abort(404)
    except catalog.CatalogError as err:
        flash(str(err), "anime-error")
        return _back_to_anime(series_id)
    flash(ok_message, "anime-ok")
    return _back_to_anime(result if isinstance(result, str) else series_id)


@admin_bp.post("/anime/<series_id>/display")
@admin_required
def anime_display(series_id):
    return _anime_action(series_id, lambda: catalog.set_display_name(series_id, request.form.get("display_name")),
                         "Nama tampilan disimpan. Semua karakter seri ini ikut memakai nama itu.")


@admin_bp.post("/anime/<series_id>/aliases")
@admin_required
def anime_aliases(series_id):
    return _anime_action(series_id, lambda: catalog.set_aliases(series_id, request.form.get("aliases")),
                         "Judul lain disimpan. Kontributor yang mengetik salah satunya masuk ke seri ini.")


@admin_bp.post("/anime/<series_id>/merge")
@admin_required
def anime_merge(series_id):
    target = (request.form.get("target") or "").strip()
    return _anime_action(series_id, lambda: (catalog.merge_series(series_id, target), target)[1],
                         "Seri digabungkan.")


@admin_bp.post("/anime/<series_id>/character")
@admin_required
def anime_character(series_id):
    return _anime_action(series_id, lambda: catalog.rename_character(
        series_id, request.form.get("old_name") or "", request.form.get("new_name")),
        "Nama karakter diperbarui di semua voice actor dan bahasa.")
