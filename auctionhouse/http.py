"""Bounded HTTP transport. Refuse redirects, never log credentials or bodies."""
import json
from urllib.request import build_opener, HTTPRedirectHandler, Request
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit

class TransportError(RuntimeError):
    pass

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

UPSTREAM_HOSTS = frozenset({
    "oauth.battle.net", "eu.api.blizzard.com", "us.forums.blizzard.com",
    "worldofwarcraft.blizzard.com", "api.openai.com",
    "generativelanguage.googleapis.com", "integrate.api.nvidia.com",
})

def allowed_upstream(url):
    try:
        parts = urlsplit(url)
        return (parts.scheme == "https" and parts.hostname in UPSTREAM_HOSTS
                and parts.port in (None, 443) and parts.username is None
                and parts.password is None and not parts.fragment
                and "\\" not in url and not any(ord(ch) < 33 for ch in url))
    except (TypeError, ValueError):
        return False

def request(url, *, headers=None, data=None, limit=64*1024*1024, timeout=30):
    if not allowed_upstream(url):
        raise TransportError("Upstream URL is not allowed")
    values = {"User-Agent":"AuctionHouse/0.1 (operator-hosted market research)", "Accept-Encoding":"identity"}
    values.update(headers or {})
    req = Request(url, headers=values, data=data)
    try:
        with build_opener(NoRedirect()).open(req, timeout=timeout) as response:
            payload = response.read(limit+1)
            if len(payload)>limit:
                raise TransportError("Response exceeds configured limit")
            return payload, response.headers
    except HTTPError as exc:
        raise TransportError(f"Upstream HTTP {exc.code}") from None
    except (URLError, TimeoutError, OSError):
        raise TransportError("Upstream connection failed") from None

def json_request(url, **kwargs):
    payload, headers = request(url, **kwargs)
    try:
        return json.loads(payload), headers
    except (ValueError, UnicodeError):
        raise TransportError("Invalid upstream JSON") from None
