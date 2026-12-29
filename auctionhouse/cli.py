"""Operator-only CLI. Confirm exact effective timestamps when official text is ambiguous."""
import argparse
from .config import load
from .db import initialize,connect,now,record_task
from .ai import ask
from .http import TransportError
from .news import timestamp
from .events import STAGES_EFFECT
from datetime import timedelta

def main():
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest="command",required=True)
    sub.add_parser("init")
    sub.add_parser("ai-status",help="Show non-secret KI configuration")
    sub.add_parser("ai-test",help="Perform one quota-accounted KI API test")
    recipes=sub.add_parser("recipe-audit",help="Validate and compare authorized local Forever recipe exports (read-only)")
    recipes.add_argument("exports",nargs="+",help="Local JSON manifests; not URLs")
    staged=sub.add_parser("recipe-stage",help="Stage authorized local recipe exports; never publish")
    staged.add_argument("exports",nargs="+")
    staged.add_argument("--confirm-authorized-staging",action="store_true",help="Operator confirms source storage authorization and target database")
    client=sub.add_parser("recipe-convert-profit",help="Convert a local client-derived export into a partial source manifest")
    client.add_argument("export")
    client.add_argument("--captured-at",required=True)
    client.add_argument("--authorization-ref",required=True)
    client.add_argument("--build-key",help="Verified build+hotfix revision; omit if unknown")
    diff=sub.add_parser("recipe-diff",help="Read-only diff of two staged recipe import runs")
    diff.add_argument("current_run",type=int)
    diff.add_argument("--previous-run",type=int)
    direct=sub.add_parser("recipe-sync",help="Inspect or execute the due official Blizzard recipe job")
    direct.add_argument("--apply",action="store_true",help="Run only when due; obey live lock and upstream retry delay")
    confirm=sub.add_parser("confirm-effective")
    confirm.add_argument("event_id",type=int)
    confirm.add_argument("utc_timestamp",help="Verified ISO 8601 timestamp with timezone")
    args=parser.parse_args()
    if args.command=="recipe-audit":
        import json
        from .recipe_import import read_manifest, reconcile
        try:
            report=reconcile([read_manifest(path) for path in args.exports])
        except (OSError, ValueError, TypeError) as exc:
            parser.exit(2,f"Recipe audit rejected: {exc}\n")
        print(json.dumps(report,ensure_ascii=False,indent=2,sort_keys=True,allow_nan=False))
        return
    if args.command=="recipe-convert-profit":
        import json
        from .recipe_import import read_manifest
        from .recipe_client_export import convert_profit
        try:
            result=convert_profit(read_manifest(args.export),captured_at=args.captured_at,authorization_ref=args.authorization_ref,build_key=args.build_key)
        except (OSError,ValueError,TypeError,KeyError) as exc:
            parser.exit(2,f"Client candidate rejected: {exc}\n")
        print(json.dumps(result,ensure_ascii=False,indent=2,sort_keys=True,allow_nan=False))
        return
    if args.command=="recipe-diff":
        import json
        from .recipe_store import staged_run
        from .recipe_discovery import compare_runs
        if args.current_run<=0 or (args.previous_run is not None and args.previous_run<=0):
            parser.error("Run IDs must be positive")
        with connect(load()) as c:
            c.execute("SET TRANSACTION READ ONLY")
            previous=staged_run(c,args.previous_run) if args.previous_run is not None else None
            current=staged_run(c,args.current_run)
            if current is None or (args.previous_run is not None and previous is None):
                parser.error("Unknown staged recipe run")
            report=compare_runs(previous,current)
        print(json.dumps(report,indent=2,sort_keys=True))
        return
    if args.command=="recipe-stage":
        import json
        from dataclasses import asdict
        from .recipe_import import read_manifest
        from .recipe_store import stage_recipe_bundle
        if not args.confirm_authorized_staging:
            parser.error("Staging requires --confirm-authorized-staging; use recipe-audit for dry-run")
        try:
            staged=stage_recipe_bundle(load(),[read_manifest(path) for path in args.exports],approved=True)
        except (OSError,ValueError,TypeError) as exc:
            parser.exit(2,f"Recipe staging rejected: {exc}\n")
        print(json.dumps({**asdict(staged),"published":False,"authorization_verified":False},sort_keys=True))
        return
    s=load()
    if args.command=="init":
        initialize(s)
        return
    if args.command=="recipe-sync":
        import json
        from .recipe_sync import state,sync_once
        from .recipe_discovery import plan_discovery
        from .blizzard import Blizzard
        if args.apply:
            if not s.recipes_enabled or not s.blizzard_id or not s.blizzard_secret:
                parser.error("Direct Blizzard recipe synchronization is not configured")
            initialize(s)
            result=sync_once(s,Blizzard(s))
            print(json.dumps({"status":result,"source":"blizzard_api"}))
            if result=="error": parser.exit(1)
        else:
            with connect(s) as c:
                c.execute("SET TRANSACTION READ ONLY")
                prior=state(c)
                at=now()
                plan=plan_discovery(at,last_daily_slot=prior["daily_slot"] if prior else None,
                                    last_full_slot=prior["weekly_slot"] if prior else None)
                print(json.dumps({"dry_run":True,"source":"blizzard_api","enabled":s.recipes_enabled,
                                  "configured":bool(s.blizzard_id and s.blizzard_secret),
                                  "last_status":prior["status"] if prior else None,
                                  "retry_after":prior["next_attempt"] if prior else None,"plan":plan},default=str))
        return
    if args.command=="ai-status":
        print(f"Anbieter: {s.provider}; Modell: {s.model or '—'}")
        print(f"Status: {s.ai_issue or 'Konfiguriert; API-Verbindung noch nicht nachgewiesen'}")
        return
    if args.command=="ai-test":
        if not s.ai_enabled:
            parser.exit(2,"KI nicht konfiguriert: "+s.ai_issue+"\n")
        initialize(s)
        try:
            answer=ask(s,'Gib genau ein JSON-Objekt mit der Eigenschaft ok=true zurück.',{"test":"auctionhouse"})
            if answer.get("ok") is not True:
                raise TransportError("KI-Verbindungstest: erwartetes JSON fehlt")
        except TransportError as exc:
            with connect(s) as c:
                record_task(c,s,"ai_probe","error",str(exc))
            parser.exit(1,f"KI-Verbindungstest fehlgeschlagen: {exc}\n")
        with connect(s) as c:
            record_task(c,s,"ai_probe","ok","KI-Verbindungstest erfolgreich")
        print("KI-Verbindungstest erfolgreich: Anbieter hat gültiges JSON geliefert.")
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
