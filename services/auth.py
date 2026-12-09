"""Contributor sign-in with Google, through Supabase Auth (PKCE flow).

The browser goes to Supabase, which sends it to Google and back to our
/auth/callback with a one-time `code`. The server trades that code (plus the
secret verifier it kept in the session) for the user. Google tokens never
reach the browser; the session only keeps id, name, email and avatar.
"""
import base64
import hashlib
import json
import secrets
import urllib.error
import urllib.parse
import urllib.request

from services import db

PROVIDER = "google"
TIMEOUT = 10
NAME_MAX_LEN = 60


class AuthError(Exception):
    """Sign-in failed (bad/expired code, Supabase unreachable, provider off)."""


def new_verifier():
    return secrets.token_urlsafe(64)


def _challenge(verifier):
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def authorize_url(redirect_to, verifier):
    """Where to send the browser to start signing in with Google."""
    query = urllib.parse.urlencode({
        "provider": PROVIDER,
        "redirect_to": redirect_to,
        "code_challenge": _challenge(verifier),
        "code_challenge_method": "s256",
    })
    return f"{db.SUPABASE_URL}/auth/v1/authorize?{query}"


def _user(raw):
    meta = raw.get("user_metadata") or {}
    email = (raw.get("email") or meta.get("email") or "").strip()
    name = (meta.get("full_name") or meta.get("name") or email.split("@")[0] or "?").strip()
    return {
        "id": raw["id"],
        "email": email,
        "name": name[:NAME_MAX_LEN],
        "avatar": meta.get("avatar_url") or meta.get("picture") or "",
    }


def exchange(code, verifier):
    """Trade the callback `code` for the signed-in user {id, email, name, avatar}."""
    if not (code and verifier):
        raise AuthError("missing code or verifier")
    req = urllib.request.Request(
        f"{db.SUPABASE_URL}/auth/v1/token?grant_type=pkce",
        data=json.dumps({"auth_code": code, "code_verifier": verifier}).encode("utf-8"),
        headers={"apikey": db.SUPABASE_SERVICE_KEY, "Content-Type": "application/json",
                 "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as res:
            payload = json.load(res)
    except urllib.error.HTTPError as err:
        raise AuthError(f"HTTP {err.code}") from err
    except (urllib.error.URLError, OSError, ValueError) as err:
        raise AuthError(str(err)) from err
    raw = payload.get("user") or {}
    if not raw.get("id"):
        raise AuthError("no user in response")
    return _user(raw)
