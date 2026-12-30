"""Disposable Compose browser fixture; executed after legacy-page checks."""
from psycopg.types.json import Jsonb
from auctionhouse.config import load
from auctionhouse.db import connect,now
from auctionhouse.recipe_sync import publish,digest
from auctionhouse.recipe_discovery import plan_discovery

s=load()
definition={"blizzard_recipe_id":98765,"spell_id":None,"name":"Fixture recipe",
    "memberships":[{"profession_id":1,"skill_tier_id":2,"category":"Fixture"}],
    "outputs":{"crafted_item":13444},"crafted_quantity":{"minimum":1,"maximum":1},
    "reagents":[{"item_id":13463,"quantity":2}]}
enchant={"blizzard_recipe_id":98766,"spell_id":20009,"name":"Armschiene - Überragende Willenskraft",
    "memberships":[{"profession_id":333,"skill_tier_id":2,"category":"Verzauberkunst"}],
    "outputs":{},"crafted_quantity":None,"reagents":[{"item_id":13463,"quantity":2}]}
report={"source":"blizzard_api","namespace":"static-forever-eu","inventory_enumerated":True,"locale":"de_DE",
    "records":[definition,enchant],"inventory":[{"profession_id":1,"name":"Test","tiers":[]},{"profession_id":333,"name":"Verzauberkunst","tiers":[]}],
    "finished_at":now().isoformat(),"request_count":4,"content_sha256":digest(definition)}
with connect(s) as c:
    c.execute("INSERT INTO blizzard_recipe_state(singleton,status,detail) VALUES(true,'running','fixture') ON CONFLICT(singleton) DO NOTHING")
    publish(c,report,plan_discovery(now()))
    for ident,label in ((13444,"Erheblicher Manatrank"),(13463,"Traumblatt")):
        c.execute("UPDATE market_items SET name_de=%s,category='Material',quality='Rare',tooltip=%s WHERE item_id=%s",
                  (label,Jsonb({"lines":[f"Lokale Beschreibung {ident}"],**({"quality":"Ungewöhnlich"} if ident==13463 else {})}),ident))

    from auctionhouse.local_assets import PLACEHOLDER
    from hashlib import sha256
    c.execute("""INSERT INTO blizzard_recipe_visuals(recipe_id,spell_id,lines,body,mime,digest)
          VALUES(98766,20009,%s,%s,'image/png',%s)""",(Jsonb(["Wirken in 5 Sek.","Armschienen dauerhaft mit +9 Willenskraft verzaubern."]),PLACEHOLDER,sha256(PLACEHOLDER).hexdigest()))
