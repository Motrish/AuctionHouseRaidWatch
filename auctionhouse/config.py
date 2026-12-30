"""Environment-backed settings. Secrets never enter client-side configuration."""
from dataclasses import dataclass, field
import os
import re
from urllib.parse import urlsplit

def integer(name, default, minimum, maximum):
    value = int(os.getenv(name, str(default)))
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} outside supported range")
    return value

@dataclass(frozen=True)
class Settings:
    database_url: str = field(repr=False)
    region: str
    ruleset: int
    house: int
    faction: str
    public_origin: str
    poll_minutes: int
    ai_minutes: int
    news_minutes: int
    provider: str
    model: str
    ai_key: str = field(repr=False)
    blizzard_id: str = field(repr=False)
    blizzard_secret: str = field(repr=False)
    ai_daily_limit: int
    news_enabled: bool
    item_locale: str = "de_DE"
    wowhead_tooltips: bool = False  # legacy setting; browser widget removed
    operator_token: str = field(default="", repr=False)
    full_market_enabled: bool = True
    recipes_enabled: bool = True
    recipe_request_budget: int = 5000
    metadata_workers: int = 8
    metadata_batch: int = 160
    metadata_rps: int = 8
    recipe_workers: int = 6
    recipe_rps: int = 6
    recipe_refresh_hours: int = 6

    @property
    def market(self):
        return f"{self.region}:{self.ruleset}:{self.house}"

    @property
    def ai_key_env(self):
        return {"nvidia":"NVIDIA_API_KEY","google":"GOOGLE_API_KEY","openai":"OPENAI_API_KEY"}.get(self.provider)

    @property
    def ai_issue(self):
        if self.provider=="none":
            return "Kein KI-Anbieter ausgewählt"
        if not self.model.strip():
            return "AI_MODEL fehlt"
        if not self.ai_key.strip():
            return f"{self.ai_key_env} fehlt oder ist leer"
        return None

    @property
    def ai_enabled(self):
        return self.ai_issue is None

def load():
    region = os.getenv("WOW_REGION", "eu").lower()
    if region != "eu":
        raise ValueError("AuctionHouse supports only EU PvE Allianz (WOW_REGION=eu)")
    faction = os.getenv("WOW_FACTION", "alliance").lower()
    if faction != "alliance":
        raise ValueError("AuctionHouse supports only EU PvE Allianz (WOW_FACTION=alliance)")
    ruleset = integer("WOW_RULESET_ID", 2, 1, 1000)
    house = integer("WOW_AUCTION_HOUSE_ID", 111, 1, 10000)
    if (ruleset, house) != (2, 111):
        raise ValueError("AuctionHouse requires configured EU PvE Allianz ruleset 2 / AH 111; live index verification still required")
    provider = os.getenv("AI_PROVIDER", "none").lower()
    keys = {"nvidia": "NVIDIA_API_KEY", "google": "GOOGLE_API_KEY", "openai": "OPENAI_API_KEY", "none": ""}
    if provider not in keys:
        raise ValueError("Unsupported AI_PROVIDER")
    origin = os.getenv("APP_PUBLIC_ORIGIN", "https://ah.motrish.de").rstrip("/")
    parsed = urlsplit(origin)
    if parsed.scheme not in {"https", "http"} or not parsed.hostname or parsed.path or parsed.query or parsed.fragment or parsed.username:
        raise ValueError("APP_PUBLIC_ORIGIN must be an origin")
    database_url = os.getenv("DATABASE_URL", "")
    if not database_url:
        # Use libpq keyword connection info to avoid URL-escaping passwords.
        from psycopg.conninfo import make_conninfo
        database_url = make_conninfo(host=os.getenv("PGHOST","postgres"), port=5432, dbname=os.getenv("POSTGRES_DB","raidwatch"),
                                     user=os.getenv("POSTGRES_USER","raidwatch"), password=os.getenv("POSTGRES_PASSWORD",""),
                                     connect_timeout=5)
    item_locale=os.getenv("WOW_ITEM_LOCALE","de_DE")
    if item_locale not in {"de_DE","en_GB"}:
        raise ValueError("WOW_ITEM_LOCALE must be de_DE or en_GB")
    operator_token = os.getenv("AH_OPERATOR_TOKEN", "")
    if operator_token and not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", operator_token):
        raise ValueError("AH_OPERATOR_TOKEN must be a random URL-safe token of 32–128 characters")
    return Settings(database_url, region, ruleset, house,
                    faction, origin, integer("AH_MARKET_REFRESH_MINUTES",5 if os.getenv("AH_POLL_INTERVAL_MINUTES","15")=="15" else integer("AH_POLL_INTERVAL_MINUTES",5,5,1440),5,1440),
                    integer("AI_ANALYSIS_INTERVAL_MINUTES",30,10,1440), integer("NEWS_POLL_INTERVAL_MINUTES",15,10,1440),
                    provider, os.getenv("AI_MODEL","").strip(), os.getenv(keys[provider],"").strip() if keys[provider] else "",
                    os.getenv("BLIZZARD_CLIENT_ID",""), os.getenv("BLIZZARD_CLIENT_SECRET",""),
                    integer("AI_MAX_CALLS_PER_UTC_DAY",120,1,2000), os.getenv("NEWS_ENABLED","true").lower()=="true", item_locale,
                    False, operator_token,
                    os.getenv("AH_FULL_MARKET_ENABLED","true").lower()=="true",
                    os.getenv("AH_RECIPES_ENABLED","true").lower()=="true",
                    integer("AH_RECIPE_REQUEST_BUDGET",5000,10,10000),
                    integer("AH_METADATA_WORKERS",8,1,16), integer("AH_METADATA_BATCH",160,16,500),
                    integer("AH_METADATA_RPS",8,1,12), integer("AH_RECIPE_WORKERS",6,1,12),
                    integer("AH_RECIPE_RPS",6,1,10), integer("AH_RECIPE_REFRESH_HOURS",6,2,24))
