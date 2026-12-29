"""Repeatable synthetic collector benchmark, not a live Forever snapshot."""
import argparse
import json
import time
import tracemalloc
from auctionhouse.full_market import normalize_full_market, full_market_fingerprint

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--offers",type=int,default=100000)
    args=parser.parse_args()
    if not 1 <= args.offers <= 1_000_000:
        parser.error("offers must be between 1 and 1000000")
    half=args.offers//2
    regular={"auctions":[{"id":i+1,"item":{"id":20000+i%8000,"bonus_lists":[9,3+i%3]},
                         "quantity":1+i%20,"buyout":50000+i%1000} for i in range(half)]}
    commodities={"auctions":[{"id":half+i+1,"item":{"id":30000+i%1000},"quantity":1+i%50,
                              "unit_price":100+i%300} for i in range(args.offers-half)]}
    tracemalloc.start()
    start=time.perf_counter()
    offers=normalize_full_market(regular,commodities)
    normalized=time.perf_counter()
    digest=full_market_fingerprint(offers)
    finished=time.perf_counter()
    _,peak=tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert len(offers)==args.offers
    print(json.dumps({"synthetic":True,"offers":len(offers),"distinct_items":len({o.item_id for o in offers}),
                      "normalize_seconds":round(normalized-start,3),"fingerprint_seconds":round(finished-normalized,3),
                      "incremental_peak_mib":round(peak/1024**2,2),"fingerprint":digest}))

if __name__=="__main__":
    main()
