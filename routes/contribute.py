"""Submission form: signed-in contributors (Google) send voice lines for review,
and their inbox ("Kiriman saya"): status, the admin's reason for a rejection,
send again, delete."""
import time
from datetime import datetime, timezone

from flask import Blueprint, abort, jsonify, redirect, render_template, request, session, url_for

from routes.auth import current_user
from services import catalog, csrf, db, inbox, rate_limit, resubmit
from services.languages import LANGUAGES, ORIGINAL
from services.media import AUDIO_MAX_BYTES, AUDIO_MAX_SECONDS, VIDEO_MAX_BYTES, VIDEO_MAX_SECONDS
from services.submissions import (
    SOURCE_KINDS, UUID_RE, SubmissionError, japanese_lines, known_names, save, validate)

SUBMISSIONS_PER_HOUR = 10   # per account and per IP

contribute_bp = Blueprint("contribute", __name__)


@contribute_bp.app_context_processor
def _inbox_badge():
    """Rejected voice lines the contributor has not seen yet (navbar badge).
    Cached in the session for a few minutes: not one query per page."""
    user = current_user()
    if not user or not db.is_enabled():
        return {"inbox_unseen": 0}
    cached = session.get("inbox_badge")
    if cached and time.time() - cached[1] < inbox.BADGE_REFRESH:
        return {"inbox_unseen": cached[0]}
    try:
        count = inbox.unseen_rejected(user["id"], session.get("inbox_seen"))
    except Exception:  # noqa: BLE001 - a badge is never worth a broken page
        count = cached[0] if cached else 0
    session["inbox_badge"] = [count, time.time()]
    return {"inbox_unseen": count}


def _client_ip():
    # The first X-Forwarded-For hop is the visitor.
    forwarded = request.headers.get("X-Forwarded-For", "")
    return forwarded.split(",")[0].strip() or request.remote_addr or "?"


def _resubmit_row(form):
    """The rejected line this form sends again (for the reason banner), or None."""
    user = current_user()
    rid = form.get("resubmit_of") if form else None
    if not rid or not user or not db.is_enabled():
        return None
    try:
        return inbox.get_rejected(user["id"], rid)
    except Exception:  # noqa: BLE001
        return None


def _render(errors=(), status=200, form=None):
    form = request.form if form is None else form
    return render_template(
        "contribute.html",
        enabled=db.is_enabled(),
        sent=request.args.get("sent") == "1",
        auth_status=request.args.get("auth", ""),
        errors=list(errors),
        form=form,
        resubmit=_resubmit_row(form),
        known=known_names() if db.is_enabled() and current_user() else {},
        languages=LANGUAGES,
        source_kinds=SOURCE_KINDS,
        original=ORIGINAL,
        limits={
            "audio_mb": AUDIO_MAX_BYTES // (1024 * 1024),
            "audio_seconds": AUDIO_MAX_SECONDS,
            "video_mb": VIDEO_MAX_BYTES // (1024 * 1024),
            "video_seconds": VIDEO_MAX_SECONDS,
        },
    ), status


@contribute_bp.get("/contribute")
def form():
    """The form; `?resubmit=<id>` fills it with a rejected line of this contributor."""
    rid = request.args.get("resubmit")
    user = current_user()
    if rid and user and db.is_enabled():
        row = inbox.get_rejected(user["id"], rid)
        if row:
            return _render(form=inbox.prefill(row))
    return _render()


@contribute_bp.get("/contribute/mine")
def mine():
    user = current_user()
    if not user:
        return redirect(url_for("auth.google", next=url_for("contribute.mine")))
    rows = inbox.list_mine(user["id"]) if db.is_enabled() else []
    # Opening the inbox = the rejections are seen: the navbar badge goes away
    session["inbox_seen"] = datetime.now(timezone.utc).isoformat()
    session["inbox_badge"] = [0, time.time()]
    return render_template("mine.html", enabled=db.is_enabled(), rows=rows,
                           retention_days=inbox.RETENTION_DAYS,
                           deleted=request.args.get("deleted") == "1")


@contribute_bp.post("/contribute/mine/<sample_id>/delete")
def delete_mine(sample_id):
    user = current_user()
    if not user or not db.is_enabled():
        abort(404)
    csrf.check()
    if not inbox.discard(user["id"], sample_id):
        abort(404)
    return redirect(url_for("contribute.mine", deleted=1))


@contribute_bp.get("/contribute/originals")
def originals():
    """Japanese voice lines of a character, for the dub form's scene picker."""
    if not db.is_enabled() or not current_user():
        return jsonify(lines=[]), 403
    return jsonify(lines=japanese_lines(request.args.get("character"), request.args.get("anime"),
                                        request.args.get("anime_id")))


@contribute_bp.get("/contribute/anime-search")
def anime_search():
    """Anime suggestions while typing: series already on the site, any known name."""
    if not db.is_enabled() or not current_user():
        return jsonify(results=[]), 403
    try:
        results = catalog.suggest_anime((request.args.get("q") or "")[:80])
    except Exception:  # noqa: BLE001 - suggestions are optional; typing still works
        results = []
    return jsonify(results=results)


@contribute_bp.get("/contribute/anime-characters")
def anime_characters():
    """Character names already on the site for the picked anime."""
    if not db.is_enabled() or not current_user():
        return jsonify(characters=[]), 403
    anime_id = (request.args.get("anime_id") or "").strip().lower()
    try:
        chars = catalog.suggest_characters(anime_id) if UUID_RE.match(anime_id) else []
    except Exception:  # noqa: BLE001
        chars = []
    return jsonify(characters=chars)


@contribute_bp.post("/contribute")
def submit():
    if not db.is_enabled():
        return _render(status=503)
    user = current_user()
    if not user:
        return redirect(url_for("contribute.form"))
    csrf.check()
    if request.form.get("website"):   # honeypot: only bots fill this hidden field
        return redirect(url_for("contribute.form", sent=1))
    if not (rate_limit.allow(("contribute-user", user["id"]), SUBMISSIONS_PER_HOUR, 3600)
            and rate_limit.allow(("contribute", _client_ip()), SUBMISSIONS_PER_HOUR, 3600)):
        return _render(["errRateLimit"], status=429)
    rejected = None
    if request.form.get("resubmit_of"):
        # Only the contributor's own rejected, unexpired line; never trust the id alone
        rejected = inbox.get_rejected(user["id"], request.form["resubmit_of"])
        if not rejected:
            return _render(["errResubmitGone"], status=400)
    try:
        data = validate(request.form, request.files, resubmit=bool(rejected))
        if rejected:
            resubmit.resave(data, user, rejected)
        else:
            save(data, user)
    except SubmissionError as e:
        return _render(e.codes, status=400)
    return redirect(url_for("contribute.form", sent=1))


@contribute_bp.app_errorhandler(413)
def too_large(_error):
    if request.path == "/contribute":
        return _render(["errTooLarge"], status=413)
    return "File too large", 413
