"""URL safety helpers. The app never fetches arbitrary URLs; it only renders links,
and only after they pass these checks."""
from __future__ import annotations

from typing import Optional
from urllib.parse import urlparse


def safe_http_url(url: Optional[str], *, https_only: bool = True) -> Optional[str]:
    """Return the URL if it is a well-formed http(s) URL, else None."""
    if not url or not isinstance(url, str) or len(url) > 2000:
        return None
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return None
    allowed = {"https"} if https_only else {"http", "https"}
    if parsed.scheme not in allowed or not parsed.netloc or " " in url.strip():
        return None
    return url.strip()
