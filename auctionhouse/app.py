"""Standalone HTTP adapter. No credentials in browser. All mutation narrowly scoped."""
from datetime import timedelta
from hmac import compare_digest
from flask import Flask,render_template,request,jsonify,abort,redirect,url_for
from . import __version__
from .catalog import load_catalog,CATEGORY_LABELS
from .config import load
from .item_visuals import MEDIA_HOSTS,WOWHEAD_ICON_HOST,forever_icon_url,representative_rows
from .db import connect,overview,history,latest_analysis,enqueue,task_list,now,timing_profile,localized_catalog

from .news import related_news
from .presentation import TASK_NAMES,EVENT_TYPES,STAGES,DIRECTIONS,PROVIDERS,FACTIONS,display_task

def create_app(settings=None):
    s=settings or load()
    catalog=load_catalog()
    app=Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"]=2048
    app.jinja_env.globals.update(version=__version__,market_label=f"{s.region.upper()} · {'PvE' if s.ruleset==2 else f'Ruleset {s.ruleset}'} · {FACTIONS[s.faction]}",ai_enabled=s.ai_enabled,
        wowhead_tooltips=s.wowhead_tooltips,category_labels=CATEGORY_LABELS,all_filter_icon={"icon_url":forever_icon_url(4496)},representative_rows=representative_rows,event_types=EVENT_TYPES,stages=STAGES,directions=DIRECTIONS)

    def operator_authenticated():
        # Authentication is independent of request Origin and proxy headers.
        auth = request.authorization
        if not s.operator_token or not auth:
            return False
        supplied = auth.token if auth.type == "bearer" else (
            auth.password if auth.type == "basic" and auth.username == "operator" else None)
        return bool(supplied and compare_digest(supplied.encode(), s.operator_token.encode()))

    @app.context_processor
    def operator_context():
        return {"operator_authenticated": operator_authenticated(),
                "operator_configured": bool(s.operator_token)}

    @app.before_request
    def protect_mutations():
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            if not operator_authenticated() or request.headers.get("Origin") != s.public_origin:
                abort(403)

    @app.get("/operator")
    def operator_login():
        if not s.operator_token:
            abort(403)
        if not operator_authenticated():
            return ("Operator-Anmeldung erforderlich", 401,
                    {"WWW-Authenticate": 'Basic realm="AuctionHouse Operator", charset="UTF-8"'})
        return redirect(url_for("dashboard"), code=303)

    @app.after_request
    def headers(response):
        # Only the sandboxed, read-only tooltip document can execute Wowhead's code.
        if request.endpoint=="wowhead_tooltip" and response.status_code==200:
            response.headers["Content-Security-Policy"]=("default-src 'none'; script-src 'self' https://wow.zamimg.com; "
                "style-src 'self' 'unsafe-inline' https://wow.zamimg.com; "
                "img-src data: https://wow.zamimg.com https://static.zamimg.com; font-src https://wow.zamimg.com https://static.zamimg.com; "
                "connect-src https://nether.wowhead.com https://www.wowhead.com; object-src 'none'; base-uri 'none'; "
                "frame-src 'none'; frame-ancestors 'self'; form-action 'none'; sandbox allow-scripts")
            response.headers["X-Frame-Options"]="SAMEORIGIN"
        else:
            response.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: "+" ".join("https://"+host for host in (*MEDIA_HOSTS,WOWHEAD_ICON_HOST))+"; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; frame-src "+("'self'" if s.wowhead_tooltips else "'none'")
            response.headers["X-Frame-Options"]="DENY"
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["Referrer-Policy"]="no-referrer"
        if not request.path.startswith("/static/"):
            response.headers["Cache-Control"]="no-store"
        return response

    def money(value):
        if value is None:
            return "—"
        return f"{value//10000:,}g {(value//100)%100:02d}s {value%100:02d}c".replace(",",".")

    def craft_text(row,fresh):
        status=row.get("craft_status","pending" if row.get("recipes") else "none")
        if status=="none": return "—"
        if status=="pending": return "Warte auf neuen AH-Snapshot"
        if status=="missing": return "Materialpreis oder Menge fehlt"
        return money(row.get("craft_cost"))+(" (veraltet)" if not fresh else "")

    def craft_verdict(row,fresh):
        saving=row.get("craft_saving")
        if not fresh or saving is None: return ""
        if saving>0: return "Selbst herstellen: "+money(saving)+" günstiger"
        if saving<0: return "Fertig kaufen: "+money(-saving)+" günstiger"
        return "Gleich teuer"

    app.jinja_env.globals.update(craft_text=craft_text,craft_verdict=craft_verdict,
        relation_labels={"topic":"Gleiches Forumthema","repeat":"Wiederholte Inhalte","revision":"Weitere Fassung"})
    app.jinja_env.filters["money"]=money
    app.jinja_env.filters["utc"]=lambda value: value.strftime("%d.%m.%Y %H:%M UTC") if value is not None else "—"
    app.jinja_env.globals["weekdays"]=["","Montag","Dienstag","Mittwoch","Donnerstag","Freitag","Samstag","Sonntag"]
    app.jinja_env.globals["signal_labels"]={"buy":"Günstig","wait":"Teuer","normal":"Normal","insufficient":"Zu wenig Daten"}

    def is_fresh(shot):
        return bool(shot and shot["observed_at"]>=now()-timedelta(hours=2) and
                    (not shot["source_at"] or shot["source_at"]>=now()-timedelta(hours=2)))

    @app.get("/tooltip/wowhead/<int:item_id>")
    def wowhead_tooltip(item_id):
        if not s.wowhead_tooltips or item_id not in catalog:
            abort(404)
        # No market data, session identifiers, credentials or application scripts in the frame.
        return render_template("wowhead_tooltip.html",item_id=item_id,locale=3 if s.item_locale=="de_DE" else 0)

    @app.get("/healthz")
    def health():
        try:
            with connect(s) as c:
                c.execute("SELECT 1 FROM snapshots LIMIT 1")
            return jsonify(status="ok",version=__version__)
        except Exception:
            return jsonify(status="database unavailable"),503

    @app.get("/")
    def dashboard():
        with connect(s) as c:
            shot,rows=overview(c,s,catalog)
            report=latest_analysis(c,s,"market","all")
            fresh=is_fresh(shot)
            deals=sorted([r for r in rows if r["signal"]=="buy"],key=lambda r:r["delta"]) if fresh else []
            alerts=[r for r in rows if r.get("cheap_units",0)>0] if fresh else []
            events=c.execute("""SELECT id,event_type,prediction,announced_at,effective_at,effective_confirmed FROM events
                WHERE market=%s ORDER BY created_at DESC LIMIT 5""",(s.market,)).fetchall()
            tasks=task_list(c,s)
        return render_template("dashboard.html",shot=shot,rows=rows,deals=deals,alerts=alerts,report=report,events=events,tasks=tasks,fresh=fresh,item_lookup={r["item_id"]:r for r in rows})

    @app.get("/items")
    def items():
        with connect(s) as c:
            shot,rows=overview(c,s,catalog)
        query=request.args.get("q","")[:100].casefold()
        cat=request.args.get("category","")
        categories=sorted({v["category"] for v in catalog.values()},key=lambda c:CATEGORY_LABELS.get(c,c))
        if cat not in categories: cat=""
        selected=request.args.get("item",type=int)
        filtered=[r for r in rows if (not query or query in r["name"].casefold() or query in r["name_en"].casefold() or query in r.get("name_de","").casefold() or query==str(r["item_id"]))
                  and (not cat or r["category"]==cat)]
        if selected not in {r["item_id"] for r in filtered}: selected=None
        return render_template("items.html",rows=[r for r in filtered if not selected or r["item_id"]==selected],
                               item_choices=filtered,representatives=representative_rows(rows),categories=categories,
                               category=cat,selected=selected,q=query,shot=shot,fresh=is_fresh(shot))

    @app.get("/professions")
    def professions():
        # Transitional, read-only view of the existing legacy catalog. The
        # versioned full recipe import and calculator are separate work packages.
        labels = {"alchemy": "Alchemie", "blacksmithing": "Schmiedekunst",
                  "cooking": "Kochkunst", "enchanting": "Verzauberkunst",
                  "first-aid": "Erste Hilfe", "engineering": "Ingenieurskunst",
                  "leatherworking": "Lederverarbeitung", "tailoring": "Schneiderei"}
        with connect(s) as c:
            shot, rows = overview(c, s, catalog)
        recipes = []
        counts = {}
        for row in rows:
            for recipe in row.get("recipes", []):
                profession = recipe["profession"]
                counts[profession] = counts.get(profession, 0) + 1
                recipes.append((recipe, row))
        selected = request.args.get("profession", "")
        if selected not in counts:
            selected = ""
        query = request.args.get("q", "")[:100].casefold()
        recipes = [(r, row) for r, row in recipes
                   if (not selected or r["profession"] == selected)
                   and (not query or query in r["name"].casefold()
                        or query in r.get("name_de", "").casefold()
                        or query in row["name"].casefold() or query == str(r["spell_id"]))]
        recipes.sort(key=lambda pair: (labels.get(pair[0]["profession"], pair[0]["profession"]), pair[0].get("name_de", pair[0]["name"])))
        return render_template("professions.html", recipes=recipes, counts=counts,
                               labels=labels, selected=selected, q=query, fresh=is_fresh(shot), shot=shot)

    @app.get("/items/<int:item_id>")
    def item(item_id):
        if item_id not in catalog:
            abort(404)
        with connect(s) as c:
            shot,rows=overview(c,s,catalog)
            lookup={r["item_id"]:r for r in rows}
            row=lookup[item_id]
            analysis=latest_analysis(c,s,"item",str(item_id))
            timing=timing_profile(c,s,item_id)
            recipe_quotes={q["spell_id"]:q for q in row.get("craft_quotes",[])}
            recipes=[{"definition":recipe,"quote":recipe_quotes.get(recipe["spell_id"]),
                      "materials":[(lookup[i["id"]],i["quantity"]) for i in recipe["ingredients"]]}
                     for recipe in row.get("recipes",[])]
            linked=c.execute("""SELECT id,event_type,prediction,announced_at FROM events WHERE market=%s
               AND prediction->'items' @> %s::jsonb ORDER BY created_at DESC LIMIT 30""",
               (s.market,'[{"item_id":'+str(item_id)+'}]')).fetchall()
        current=bool(analysis and shot and analysis["snapshot_id"]==shot["id"] and analysis["provider"]==s.provider and analysis["model"]==s.model)
        return render_template("item.html",row=row,shot=shot,analysis=analysis,analysis_current=current,
                               recipes=recipes,linked=linked,timing=timing,fresh=is_fresh(shot))

    @app.get("/api/v1/items")
    def api_items():
        with connect(s) as c:
            shot,rows=overview(c,s,catalog)
        return jsonify(market=s.market,snapshot=shot,items=rows,fresh=is_fresh(shot))

    @app.get("/api/v1/items/<int:item_id>/history")
    def api_history(item_id):
        if item_id not in catalog:
            abort(404)
        days=request.args.get("days",7,type=int)
        if days not in {1,7,30,90,365}:
            abort(400)
        with connect(s) as c:
            rows=history(c,s,item_id,days)
        return jsonify(points=[{**r,"at":r["at"].isoformat()} for r in rows])

    @app.post("/api/v1/items/<int:item_id>/analysis")
    def request_analysis(item_id):
        # The global mutation gate requires operator authentication and exact Origin.
        # Reading the JSON body enforces MAX_CONTENT_LENGTH; accept no arbitrary inputs.
        if not request.is_json:
            abort(403)
        if request.get_json() != {}:
            abort(400)
        if item_id not in catalog:
            abort(404)
        if not s.ai_enabled:
            return jsonify(status="disabled"),409
        with connect(s) as c:
            shot,rows=overview(c,s,catalog)
            row=next(r for r in rows if r["item_id"]==item_id)
            if not is_fresh(shot) or row["market"] is None:
                return jsonify(status="no data"),409
            added=enqueue(c,s,item_id,shot["id"])
        return jsonify(status="queued" if added else "cached"),202 if added else 200

    @app.get("/news")
    def news():
        with connect(s) as c:
            posts=c.execute("""SELECT * FROM (
                SELECT DISTINCT ON(source_key) source_key,revision,topic,title,url,published_at,observed_at
                FROM news ORDER BY source_key,observed_at DESC,revision DESC
                ) latest ORDER BY published_at DESC LIMIT 200""").fetchall()
            links=related_news(c,[(p["source_key"],p["revision"]) for p in posts],all_revisions=True)
            for post in posts:
                post["related"]=links.get((post["source_key"],post["revision"]),[])
            events=c.execute("""SELECT e.*,n.title,n.url FROM events e JOIN news n USING(source_key,revision)
                WHERE e.market=%s ORDER BY e.created_at DESC LIMIT 100""",(s.market,)).fetchall()
        return render_template("news.html",posts=posts,events=events)

    @app.get("/events/<int:event_id>")
    def event(event_id):
        with connect(s) as c:
            event=c.execute("""SELECT e.*,n.title,n.url FROM events e JOIN news n USING(source_key,revision)
                    WHERE e.id=%s AND e.market=%s""",(event_id,s.market)).fetchone()
            if not event:
                abort(404)
            checks=c.execute("SELECT * FROM event_checks WHERE event_id=%s ORDER BY due_at",(event_id,)).fetchall()
            shot,rows=overview(c,s,catalog)
            display_catalog={r["item_id"]:r for r in rows}
            related=related_news(c,[(event["source_key"],event["revision"])]).get((event["source_key"],event["revision"]),[])
        return render_template("event.html",event=event,checks=checks,catalog=display_catalog,related=related,shot=shot,fresh=is_fresh(shot))

    @app.get("/system")
    def system():
        with connect(s) as c:
            tasks=task_list(c,s)
            usage=c.execute("SELECT calls FROM ai_usage WHERE day=(now() AT TIME ZONE 'UTC')::date").fetchone()
            last_analysis=c.execute("SELECT max(created_at) AS at FROM analyses WHERE market=%s AND provider=%s AND model=%s",(s.market,s.provider,s.model)).fetchone()["at"]
            visual_count=c.execute("SELECT count(*) AS n FROM item_visual_metadata WHERE region=%s AND locale=%s AND icon_url IS NOT NULL",(s.region,s.item_locale)).fetchone()["n"]
            verified=c.execute("SELECT count(*) AS n FROM item_metadata WHERE region=%s AND locale=%s AND name IS NOT NULL",(s.region,s.item_locale)).fetchone()["n"]
        return render_template("system.html",tasks=[display_task(t,s.ai_enabled) for t in tasks],provider=PROVIDERS[s.provider],
            model=s.model,limit=s.ai_daily_limit,usage=usage,ai_issue=s.ai_issue,key_env=s.ai_key_env,
            last_analysis=last_analysis,verified_names=verified,tracked_count=len(catalog),
            item_locale=s.item_locale,visual_count=visual_count,forever_icon_count=sum(bool(forever_icon_url(i)) for i in catalog))

    return app
