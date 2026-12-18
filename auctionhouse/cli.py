"""Operator-only CLI. Confirm exact effective timestamps when official text is ambiguous."""
import argparse
from .config import load
from .db import initialize,connect,now
from .news import timestamp
from .events import STAGES_EFFECT
from datetime import timedelta

def main():
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest="command",required=True)
    sub.add_parser("init")
    confirm=sub.add_parser("confirm-effective")
    confirm.add_argument("event_id",type=int)
    confirm.add_argument("utc_timestamp",help="Verified ISO 8601 timestamp with timezone")
    args=parser.parse_args()
    s=load()
    if args.command=="init":
        initialize(s)
        return
    effective=timestamp(args.utc_timestamp)
    if effective>now():
        parser.error("Actual effective time must not be in the future")
    with connect(s) as c:
        event=c.execute("SELECT * FROM events WHERE id=%s AND market=%s FOR UPDATE",(args.event_id,s.market)).fetchone()
        if not event or event["effective_confirmed"]:
            parser.error("Unknown event or effective time already confirmed")
        if effective<event["announced_at"]:
            parser.error("Effective time precedes recorded announcement")
        c.execute("UPDATE events SET effective_at=%s,effective_confirmed=true WHERE id=%s",(effective,event["id"]))
        for stage,hours in STAGES_EFFECT.items():
            c.execute("INSERT INTO event_checks(event_id,stage,due_at) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",
                      (event["id"],stage,effective+timedelta(hours=hours)))
    print("Confirmed actual activation time; checkpoints scheduled.")

if __name__=="__main__":
    main()
