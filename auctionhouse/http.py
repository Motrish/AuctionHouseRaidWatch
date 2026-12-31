"""Bounded HTTP transport. Refuse redirects, never log credentials or bodies."""
import json
import socket
import ssl
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.request import build_opener, HTTPRedirectHandler, Request
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from .item_visuals import safe_icon_url, WOWHEAD_ICON_HOST
import re

class TransportError(RuntimeError):
    def __init__(self, message, *, retry_after=0, connection_kind=None):
        super().__init__(message)
        self.retry_after=retry_after
        self.connection_kind=connection_kind

def retry_after_seconds(headers, current=None):
    """Bounded HTTP Retry-After (delta seconds or aware HTTP date)."""
    try:
        value=headers.get("Retry-After")
        if not isinstance(value,str):
            return 0
        if value.isascii() and value.isdigit() and len(value)<=9:
            delay=int(value)
        else:
            at=parsedate_to_datetime(value)
            if at.tzinfo is None:
                return 0
            delay=int((at-(current or datetime.now(timezone.utc))).total_seconds())
        return max(0,min(delay,7*24*3600))
    except (TypeError,ValueError,OverflowError,AttributeError):
        return 0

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
        return (parts.scheme == "https" and (parts.hostname in UPSTREAM_HOSTS or safe_icon_url(url) or
                (parts.netloc==WOWHEAD_ICON_HOST and re.fullmatch(r"/images/wow/icons/large/[a-z0-9_-]{1,128}\.jpg",parts.path) and not parts.query))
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
        raise TransportError(f"Upstream HTTP {exc.code}",retry_after=retry_after_seconds(exc.headers) if exc.code in (429,500,502,503,504) else 0) from None
    except (URLError, TimeoutError, OSError) as exc:
        reason=exc.reason if isinstance(exc,URLError) else exc
        kind=("timeout" if isinstance(reason,TimeoutError) else
              "dns" if isinstance(reason,socket.gaierror) else
              "tls" if isinstance(reason,ssl.SSLError) else
              "refused" if isinstance(reason,ConnectionRefusedError) else
              "reset" if isinstance(reason,ConnectionResetError) else "network")
        raise TransportError("Upstream connection failed",connection_kind=kind) from None

def json_request(url, **kwargs):
    payload, headers = request(url, **kwargs)
    try:
        return json.loads(payload), headers
    except (ValueError, UnicodeError):
        raise TransportError("Invalid upstream JSON") from None
