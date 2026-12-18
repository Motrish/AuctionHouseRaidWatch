from auctionhouse.config import load
from auctionhouse.catalog import load_catalog
from auctionhouse.db import save_snapshot, now
from auctionhouse.statistics import Offer

s=load()
catalog=load_catalog()
offers=[Offer(13444,1,10,50000,"commodity"),Offer(13463,2,3,1000,"commodity"),
        Offer(13467,3,2,2000,"commodity"),Offer(8925,4,1,500,"commodity"),
        Offer(13511,5,10,250000,"commodity")]
save_snapshot(s,offers,catalog,now())
