"""Forever community-documented endpoint adapter; verify house identity before capture."""
import base64
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode
import time
from .http import json_request, TransportError
from .statistics import normalize

class Blizzard:
    def __init__(self, settings):
        self.s=settings
        self.token=None
        self.expires=0
        self.validated=False

    def authenticate(self):
        if not self.s.blizzard_id or not self.s.blizzard_secret:
            raise TransportError("Blizzard credentials not configured")
        if self.token and time.monotonic()<self.expires:
            return
        credentials=base64.b64encode(f"{self.s.blizzard_id}:{self.s.blizzard_secret}".encode()).decode()
        data,_=json_request("https://oauth.battle.net/token",headers={"Authorization":"Basic "+credentials,"Content-Type":"application/x-www-form-urlencoded"},data=b"grant_type=client_credentials",limit=65536)
        if not isinstance(data.get("access_token"),str):
            raise TransportError("Missing Blizzard token")
        self.token=data["access_token"]
        self.expires=time.monotonic()+max(30,int(data.get("expires_in",3600))-60)

    def get(self,path):
        self.authenticate()
        query=urlencode({"namespace":f"dynamic-forever-{self.s.region}","locale":"en_GB" if self.s.region=="eu" else "en_US"})
        try:
            return json_request(f"https://{self.s.region}.api.blizzard.com{path}?{query}",headers={"Authorization":"Bearer "+self.token})
        except TransportError as exc:
            if str(exc)=="Upstream HTTP 401":
                self.token=None
            raise

    def fetch(self, tracked):
        base=f"/data/wow/ruleset/{self.s.ruleset}/auctions"
        if not self.validated:
            doc,_=self.get(base+"/")
            houses=doc.get("auctions")
            if not isinstance(houses,list):
                raise TransportError("Auction index missing house list")
            matches=[x for x in houses if x.get("id")==self.s.house]
            if len(matches)!=1 or self.s.faction not in str(matches[0].get("name","")).lower():
                raise TransportError("Configured house/faction not found in Forever index")
            self.validated=True
        regular,h1=self.get(f"{base}/{self.s.house}")
        commodities,h2=self.get(f"{base}/{self.s.house}/commodities")
        for document in (regular,commodities):
            if "id" in document and document["id"]!=self.s.house:
                raise TransportError("Unexpected auction house response")
        offers=normalize(regular,commodities,tracked)
        dates=[]
        for headers in (h1,h2):
            try:
                dates.append(parsedate_to_datetime(headers["Last-Modified"]).astimezone(timezone.utc))
            except (TypeError,ValueError,KeyError,AttributeError):
                dates.append(None)
        # Only claim upstream freshness when both resources publish dates.
        return offers, min(dates) if all(dates) else None
