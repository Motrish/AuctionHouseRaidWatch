"""Source-verified full market capture envelope, independent of production worker.

Exact upstream timestamps are mandatory for both routes. Missing or partial
responses cannot become an empty market. No automatic live activation.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import re
from .full_market import MarketOffer, normalize_full_market
from .http import TransportError

MARKET = "eu:2:111"
SCOPE = ("eu", 2, 111, "alliance")
UTC = timezone.utc

@dataclass(frozen=True, slots=True)
class RouteObservation:
    source_at: datetime
    fetched_at: datetime

@dataclass(frozen=True, slots=True)
class FullCapture:
    market: str
    regular: RouteObservation
    commodities: RouteObservation
    offers: tuple[MarketOffer, ...]

    @property
    def observed_at(self):
        return max(self.regular.fetched_at, self.commodities.fetched_at)

def check_scope(settings):
    if (settings.region, settings.ruleset, settings.house, settings.faction) != SCOPE:
        raise TransportError("Full-market capture requires EU PvE Alliance (2/111)")

def verify_index(document):
    """Match fixed ruleset index, house ID and unambiguous English faction label.

    The dynamic-forever-eu path and en_GB locale are imposed by the adapter.
    This validation is not a substitute for the outstanding live mapping proof.
    """
    if not isinstance(document, dict) or not isinstance(document.get("auctions"), list):
        raise TransportError("Forever index lacks auction house list")
    if "ruleset_id" in document and (type(document["ruleset_id"]) is not int or document["ruleset_id"] != 2):
        raise TransportError("Unexpected Forever ruleset")
    matches = [row for row in document["auctions"]
               if isinstance(row, dict) and type(row.get("id")) is int and row["id"] == 111]
    if len(matches) != 1 or not isinstance(matches[0].get("name"), str):
        raise TransportError("Configured Forever house not uniquely identified")
    words = set(re.findall(r"[a-z]+", matches[0]["name"].casefold()))
    if "alliance" not in words or words.intersection({"horde", "neutral", "pvp", "hardcore"}):
        raise TransportError("Configured Forever house has unexpected faction or realm type")

def check_house(document):
    if not isinstance(document, dict):
        raise TransportError("Invalid auction house response")
    if "id" in document and (type(document["id"]) is not int or document["id"] != 111):
        raise TransportError("Unexpected auction house response")
    if "ruleset_id" in document and (type(document["ruleset_id"]) is not int or document["ruleset_id"] != 2):
        raise TransportError("Unexpected auction ruleset response")

def source_observation(headers, fetched_at):
    # HTTPMessage is case-insensitive; synthetic dicts need the same semantics.
    try:
        values = [value for key, value in headers.items() if key.lower() == "last-modified"]
        if len(values) != 1 or not isinstance(values[0], str):
            raise ValueError("missing or ambiguous Last-Modified")
        source_at = parsedate_to_datetime(values[0])
        if source_at.tzinfo is None or fetched_at.tzinfo is None:
            raise ValueError("timestamp without timezone")
        source_at = source_at.astimezone(UTC)
        fetched_at = fetched_at.astimezone(UTC)
        if source_at > fetched_at + timedelta(minutes=5):
            raise ValueError("source timestamp in the future")
    except (AttributeError, TypeError, ValueError, OverflowError) as exc:
        raise TransportError("Invalid or missing Last-Modified for full-market route") from None
    return RouteObservation(source_at, fetched_at)

def make_capture(regular, regular_headers, regular_fetched, commodities, commodity_headers, commodity_fetched):
    check_house(regular)
    check_house(commodities)
    r = source_observation(regular_headers, regular_fetched)
    c = source_observation(commodity_headers, commodity_fetched)
    try:
        offers = tuple(normalize_full_market(regular, commodities))
    except ValueError:
        raise TransportError("Invalid or ambiguous full-market listing payload") from None
    return FullCapture(MARKET, r, c, offers)

def fetch_full_market(blizzard, *, clock=lambda: datetime.now(UTC), observer=None):
    """Revalidate index per capture; retry authentication on 401 only once.

    Non-auth errors propagate without fast retries (429/5xx/transport);
    the future worker must enforce persistent retry/backoff scheduling.
    """
    check_scope(blizzard.s)
    base = "/data/wow/ruleset/2/auctions"
    def get(path,phase):
        try:
            try:
                result=blizzard.get(path, locale="en_GB")
            except TransportError as exc:
                if str(exc) != "Upstream HTTP 401":
                    raise
                blizzard.token = None
                result=blizzard.get(path, locale="en_GB")
        except TransportError as exc:
            if observer:
                observer(phase,"error",exc,None)
            raise
        if observer:
            body=result[0]
            count=len(body["auctions"]) if isinstance(body,dict) and isinstance(body.get("auctions"),list) else None
            observer(phase,"ok",None,count)
        return result
    index, _ = get(base + "/", "index")
    verify_index(index)
    regular, rh = get(base + "/111", "regular")
    r_at = clock()
    commodities, ch = get(base + "/111/commodities", "commodities")
    c_at = clock()
    return make_capture(regular, rh, r_at, commodities, ch, c_at)
