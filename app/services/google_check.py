"""Checks a set of "Sign in with Google" credentials without needing a real user.

Each check returns ``{"id", "label", "status", "message"}`` where status is one of
``pass`` · ``fail`` · ``warn`` (works, but look at this) · ``info`` (cannot be verified from the server) · ``skip``.

What can be verified from the server, and how:
* Format of the Client ID / Client secret / Redirect URI — offline, instant.
* Google reachable — GET Google's public OpenID discovery document.
* Client ID exists — Google's authorization endpoint answers an unknown client with ``invalid_client`` ("OAuth client was not found").
* Client secret correct — POST a deliberately fake authorization code to Google's token endpoint with the client ID + secret.
  Google rejects wrong credentials with ``invalid_client`` *before* it looks at the code, and rejects a fake code with ``invalid_grant`` once
  the credentials are right. So ``invalid_grant`` means "Client ID and secret are accepted". No user is signed in and nothing is changed.
* The "Authorised JavaScript origins" list in Google Cloud cannot be read by anyone but the project owner, so it is reported as ``info``.

The HTTP layer is injectable (``Http``) so tests never touch the internet.
"""
from __future__ import annotations

import re
from typing import Callable, NamedTuple
from urllib.parse import urlparse

DISCOVERY_URL = "https://accounts.google.com/.well-known/openid-configuration"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
TIMEOUT = 10

CLIENT_ID_RE = re.compile(r"^[0-9]{6,}-[A-Za-z0-9_\-]{8,}\.apps\.googleusercontent\.com$")
SECRET_RE = re.compile(r"^[A-Za-z0-9_\-]{20,80}$")


class Reply(NamedTuple):
    status: int
    text: str
    json: dict | None = None
    location: str | None = None


class Unreachable(Exception):
    """Raised by an Http implementation when Google cannot be reached at all (DNS, timeout, TLS, offline)."""


class Http:
    """The two requests the checker needs. Replaced by a stub in tests."""

    def get(self, url: str, params: dict | None = None) -> Reply:  # pragma: no cover - real network
        import httpx
        try:
            r = httpx.get(url, params=params, timeout=TIMEOUT, follow_redirects=False)
        except httpx.HTTPError as e:
            raise Unreachable(str(e)) from e
        return Reply(r.status_code, r.text[:20000], None, r.headers.get("location"))

    def post(self, url: str, data: dict) -> Reply:  # pragma: no cover - real network
        import httpx
        try:
            r = httpx.post(url, data=data, timeout=TIMEOUT)
        except httpx.HTTPError as e:
            raise Unreachable(str(e)) from e
        try:
            body = r.json()
        except ValueError:
            body = None
        return Reply(r.status_code, r.text[:20000], body if isinstance(body, dict) else None)


def _c(id_: str, label: str, status: str, message: str) -> dict:
    return {"id": id_, "label": label, "status": status, "message": message}


# ----------------------------------------------------------------- offline format checks
def check_client_id_format(client_id: str) -> dict:
    if not client_id:
        return _c("client_id_format", "Client ID format", "fail", "Enter the Client ID from Google Cloud Console.")
    if CLIENT_ID_RE.match(client_id):
        return _c("client_id_format", "Client ID format", "pass", "Looks like a Google OAuth Client ID.")
    hint = " It ends in .apps.googleusercontent.com — you may have pasted the secret or a project ID." if ".apps.googleusercontent.com" not in client_id else ""
    return _c("client_id_format", "Client ID format", "fail", "This is not shaped like a Google Client ID (123456789-abc….apps.googleusercontent.com)." + hint)


def check_secret_format(secret: str) -> dict:
    if not secret:
        return _c("secret_format", "Client secret format", "skip", "No client secret provided. The popup “Sign in with Google” button only needs the Client ID.")
    if secret.endswith(".apps.googleusercontent.com"):
        return _c("secret_format", "Client secret format", "fail", "This looks like a Client ID, not a secret. The secret usually starts with GOCSPX-.")
    if not SECRET_RE.match(secret):
        return _c("secret_format", "Client secret format", "fail", "A Google client secret has 20–80 letters, digits, “-” or “_” and no spaces. Copy it again.")
    if not secret.startswith("GOCSPX-"):
        return _c("secret_format", "Client secret format", "warn", "Current Google secrets start with GOCSPX-. This one does not (older projects can differ) — the live check below tells for sure.")
    return _c("secret_format", "Client secret format", "pass", "Looks like a Google client secret.")


def check_redirect_format(uri: str) -> dict:
    if not uri:
        return _c("redirect_format", "Redirect URI", "skip", "Not set. It is optional — the popup button does not use a redirect.")
    u = urlparse(uri)
    local = (u.hostname or "") in ("localhost", "127.0.0.1", "[::1]", "::1")
    if u.scheme not in ("http", "https") or not u.netloc:
        return _c("redirect_format", "Redirect URI", "fail", "Must be a full web address such as https://yourdomain.com/auth/google/callback.")
    if u.fragment:
        return _c("redirect_format", "Redirect URI", "fail", "Google does not allow a “#fragment” in a redirect URI.")
    if u.scheme == "http" and not local:
        return _c("redirect_format", "Redirect URI", "fail", "Google only accepts http:// for localhost. Use https:// for a real domain.")
    if "*" in uri:
        return _c("redirect_format", "Redirect URI", "fail", "Wildcards are not allowed in a redirect URI.")
    return _c("redirect_format", "Redirect URI", "pass", "Valid format. It must also be listed under “Authorised redirect URIs” in Google Cloud.")


# ----------------------------------------------------------------- live checks
def _error_of(r: Reply) -> tuple[str, str]:
    """(error, description) from a Google JSON error body, or from the HTML/text of the authorization page."""
    if r.json:
        return str(r.json.get("error", "")), str(r.json.get("error_description", ""))
    t = r.text.lower()
    if "invalid_client" in t or "oauth client was not found" in t or "client was not found" in t:
        return "invalid_client", "client not found"
    if "redirect_uri_mismatch" in t:
        return "redirect_uri_mismatch", ""
    return "", ""


def check_google_reachable(http: Http) -> dict:
    try:
        r = http.get(DISCOVERY_URL)
    except Unreachable as e:
        return _c("reachable", "Google reachable", "fail", f"This server cannot reach Google ({str(e)[:120]}). Check its internet connection / firewall.")
    if r.status == 200:
        return _c("reachable", "Google reachable", "pass", "This server can talk to Google.")
    return _c("reachable", "Google reachable", "warn", f"Google answered with HTTP {r.status}; try again in a minute.")


def check_client_exists(http: Http, client_id: str, redirect_uri: str, app_origin: str) -> dict:
    label = "Client ID exists at Google"
    params = {"client_id": client_id, "response_type": "code", "scope": "openid email", "redirect_uri": redirect_uri or app_origin, "state": "tradelens-check"}
    try:
        r = http.get(AUTH_URL, params)
    except Unreachable:
        return _c("client_exists", label, "skip", "Skipped — Google could not be reached.")
    err, _ = _error_of(r)
    if err == "invalid_client":
        return _c("client_exists", label, "fail", "Google says this Client ID does not exist (“OAuth client was not found”). Check for typos, and that it is a Web application client.")
    if err == "redirect_uri_mismatch":
        msg = ("The Client ID exists, but this Redirect URI is not in its “Authorised redirect URIs”. Add it in Google Cloud Console." if redirect_uri
               else "The Client ID exists. (Google rejected the placeholder redirect used for this check — expected when none is set.)")
        return _c("client_exists", label, "fail" if redirect_uri else "pass", msg)
    if r.status in (200, 302, 303) and not err:
        return _c("client_exists", label, "pass", "Google recognises this Client ID.")
    return _c("client_exists", label, "warn", f"Google gave an unexpected answer (HTTP {r.status}), so this could not be confirmed.")


def check_secret_live(http: Http, client_id: str, secret: str, redirect_uri: str, app_origin: str) -> dict:
    label = "Client secret accepted"
    if not secret:
        return _c("secret_live", label, "skip", "No client secret to check.")
    data = {"grant_type": "authorization_code", "code": "tradelens-connection-check", "client_id": client_id, "client_secret": secret, "redirect_uri": redirect_uri or app_origin}
    try:
        r = http.post(TOKEN_URL, data)
    except Unreachable:
        return _c("secret_live", label, "skip", "Skipped — Google could not be reached.")
    err, desc = _error_of(r)
    if err == "invalid_grant":   # credentials accepted; only the fake code was refused — exactly what we expect
        return _c("secret_live", label, "pass", "Google accepted the Client ID and Client secret together.")
    if err == "invalid_client":
        if "not found" in desc.lower():
            return _c("secret_live", label, "fail", "Google does not know this Client ID, so the secret cannot be checked.")
        return _c("secret_live", label, "fail", "Google rejected the Client secret for this Client ID. Copy the secret again (or create a new one) in Google Cloud Console.")
    if err == "redirect_uri_mismatch":
        return _c("secret_live", label, "fail", "The Redirect URI is not registered for this Client ID in Google Cloud Console.")
    return _c("secret_live", label, "warn", f"Google gave an unexpected answer (HTTP {r.status}{', ' + err if err else ''}), so the secret could not be confirmed.")


def origin_reminder(app_origin: str) -> dict:
    return _c("origins", "Authorised JavaScript origin", "info",
              f"Cannot be checked from here. In Google Cloud Console → Credentials → your client, add {app_origin} under “Authorised JavaScript origins”. "
              "If it is missing, the Google button shows an “origin not allowed” error to users.")


def run_checks(client_id: str, secret: str, redirect_uri: str, app_origin: str, http: Http | None = None) -> dict:
    """Runs every check and returns ``{"ok": bool, "checks": [...], "message": str}``. ``ok`` is False when any check failed."""
    http = http or Http()
    client_id, secret, redirect_uri = client_id.strip(), secret.strip(), redirect_uri.strip()
    checks = [check_client_id_format(client_id), check_secret_format(secret), check_redirect_format(redirect_uri)]
    offline_fail = any(c["status"] == "fail" for c in checks)
    if offline_fail:   # no point asking Google about credentials that are visibly malformed
        checks += [_c("reachable", "Google reachable", "skip", "Skipped until the format problems above are fixed."),
                   _c("client_exists", "Client ID exists at Google", "skip", "Skipped until the format problems above are fixed.")]
        if secret:
            checks.append(_c("secret_live", "Client secret accepted", "skip", "Skipped until the format problems above are fixed."))
    else:
        reach = check_google_reachable(http)
        checks.append(reach)
        if reach["status"] == "fail":
            checks.append(_c("client_exists", "Client ID exists at Google", "skip", "Skipped — Google could not be reached."))
            if secret:
                checks.append(_c("secret_live", "Client secret accepted", "skip", "Skipped — Google could not be reached."))
        else:
            checks.append(check_client_exists(http, client_id, redirect_uri, app_origin))
            if secret:
                checks.append(check_secret_live(http, client_id, secret, redirect_uri, app_origin))
    checks.append(origin_reminder(app_origin))
    failed = [c for c in checks if c["status"] == "fail"]
    live_pass = any(c["id"] in ("client_exists", "secret_live") and c["status"] == "pass" for c in checks)
    if failed:
        message = failed[0]["message"]
    elif live_pass:
        message = "Google accepted these credentials. Google login should work once your site’s address is an authorised JavaScript origin."
    else:
        message = "The format is fine, but Google could not confirm the credentials right now. Try again."
    return {"ok": not failed and live_pass, "checks": checks, "message": message}
