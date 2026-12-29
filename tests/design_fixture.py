"""Isolated screenshot fixture for the as-yet untracked Nexus Crystal (#11).
No DB connection, production Secrets, API calls or implied real market prices.
"""
from contextlib import contextmanager
from dataclasses import replace
from unittest.mock import Mock, patch
from auctionhouse.app import create_app
from auctionhouse.catalog import load_catalog, present_catalog
from auctionhouse.config import load

catalog = load_catalog()
catalog[20725] = {"id": 20725, "name": "Nexus Crystal", "name_de": "Nexuskristall",
                  "category": "Enchanting", "source": "https://www.wowhead.com/forever/item=20725"}
rows = [{**entry, "item_id": i, "market": None, "minimum": None, "units": 0,
         "signal": "insufficient", "delta": None, "samples": 0}
        for i, entry in present_catalog(catalog, "de_DE").items()]
conn = Mock()
conn.execute.return_value.fetchall.return_value = []

@contextmanager
def connect(_):
    yield conn

if __name__ == "__main__":
    with patch("auctionhouse.app.load_catalog", return_value=catalog), \
         patch("auctionhouse.app.connect", connect), \
         patch("auctionhouse.app.overview", return_value=(None, rows)), \
         patch("auctionhouse.app.history", return_value=[]), \
         patch("auctionhouse.app.latest_analysis", return_value=None), \
         patch("auctionhouse.app.timing_profile", return_value=[]):
        create_app(replace(load(), provider="none", database_url="fixture-only")).run(host="127.0.0.1", port=8092)
