"""Standalone HTTP adapter. No credentials in browser. All mutation narrowly scoped."""
from datetime import timedelta
from hmac import compare_digest
from flask import Flask,render_template,request,jsonify,abort,redirect,url_for,Response
from . import __version__, market_read, recipe_read
from .craft_runtime import calculate
from .craft_opportunities import opportunities,direct_purchase_costs
from .diagnostics import recent
from .catalog import load_catalog,CATEGORY_LABELS
from .config import load
from .item_visuals import forever_icon_url,representative_rows
from .local_assets import icon_path,PLACEHOLDER
from .acquisition import wowhead_item,item_sources,recipe_source
from .vendor_prices import vendor_offer,vendor_sources,vendor_coverage,lowest_purchase
from .recipe_visuals import example_item_lines,example_item_name
from .db import connect,overview,history,latest_analysis,enqueue,task_list,now,timing_profile,localized_catalog

from .news import related_news
from .presentation import TASK_NAMES,EVENT_TYPES,STAGES,DIRECTIONS,PROVIDERS,FACTIONS,display_task,item_quality,quality_class

def create_app(settings=None):
    s=settings or load()
    catalog=load_catalog()
    from .market_read import MARKET
    vendor_lookup=vendor_offer if s.market==MARKET else lambda _: None
    app=Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"]=2048
    app.jinja_env.globals.update(version=__version__,market_label=f"{s.region.upper()} · {'PvE' if s.ruleset==2 else f'Ruleset {s.ruleset}'} · {FACTIONS[s.faction]}",ai_enabled=s.ai_enabled,
        icon_path=icon_path,item_quality=item_quality,quality_class=quality_class,example_item_lines=example_item_lines,example_item_name=example_item_name,wowhead_item=wowhead_item,item_sources=item_sources,vendor_offer=vendor_lookup,vendor_sources=vendor_sources if s.market==MARKET else lambda _: [],vendor_coverage=vendor_coverage if s.market==MARKET else lambda: {"known":0,"priced":0},lowest_purchase=lowest_purchase,category_labels=CATEGORY_LABELS,all_filter_icon={"item_id":4496,"icon_url":forever_icon_url(4496)},representative_rows=representative_rows,event_types=EVENT_TYPES,stages=STAGES,directions=DIRECTIONS)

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
        # No cross-site resource loading, even when an old .env enables Wowhead.
        response.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; frame-src 'none'"
        response.headers["X-Frame-Options"]="DENY"
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["Referrer-Policy"]="no-referrer"
        if not request.path.startswith("/static/") and request.endpoint not in {"local_icon","local_recipe_icon"}:
            response.headers["Cache-Control"]="no-store"
        return response

    def money(value):
        if value is None:
            return "—"
        sign="−" if value<0 else ""
        value=abs(value)
        return sign+f"{value//10000:,}g {(value//100)%100:02d}s {value%100:02d}c".replace(",",".")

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

    @app.get("/assets/items/<int:item_id>")
    def local_icon(item_id):
        if not 0<item_id<=2147483647:
            abort(404)
        with connect(s) as c:
            row=c.execute("SELECT body,mime,digest FROM local_item_assets WHERE item_id=%s AND body IS NOT NULL",(item_id,)).fetchone()
        if not isinstance(row,dict):
            return Response(PLACEHOLDER,mimetype="image/png",headers={"Cache-Control":"public, max-age=60"})
        response=Response(bytes(row["body"]),mimetype=row["mime"])
        response.set_etag(row["digest"])
        response.headers["Cache-Control"]="public, max-age=86400"
        return response.make_conditional(request)

    @app.get("/assets/recipes/<int:recipe_id>")
    def local_recipe_icon(recipe_id):
        if not 0<recipe_id<=2147483647:
            abort(404)
        with connect(s) as c:
            row=c.execute("SELECT body,mime,digest FROM blizzard_recipe_visuals WHERE recipe_id=%s AND body IS NOT NULL",(recipe_id,)).fetchone()
        if not isinstance(row,dict):
            return app.send_static_file("recipe-generic.png")
        response=Response(bytes(row["body"]),mimetype=row["mime"])
        response.set_etag(row["digest"])
        response.headers["Cache-Control"]="public, max-age=86400"
        return response.make_conditional(request)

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
            full=market_read.snapshot(c,s)
            if full:
                rows,total,_=market_read.page(c,s,full,{"sort":"units","min_units":"1"})
                state,run=recipe_read.current(c)
                from .full_market_ai import latest_report
                report=latest_report(c,s)
                historical_report=not report
                if historical_report:
                    report=latest_analysis(c,s,"market","all")
                report_cards=recipe_read.names(c,[entry["item_id"] for entry in report["payload"].get("items",[])] if report and not historical_report else [],
                    {"id":report["observation_id"]} if report and not historical_report else None)
                posts=c.execute("SELECT title,url,published_at FROM news ORDER BY published_at DESC LIMIT 5").fetchall()
                return render_template("market_dashboard.html",shot=full,fresh=market_read.fresh(full),
                    rows=rows[:15],total=total,state=state,run=run,report=report,historical_report=historical_report,report_cards=report_cards,posts=posts,
                    browse_tree=market_read.browse_tree(c,full),browse_args={})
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
            full=market_read.snapshot(c,s)
            if full:
                try:
                    rows,total,page=market_read.page(c,s,full,request.args)
                except ValueError:
                    abort(400)
                cats=c.execute("SELECT DISTINCT coalesce(category,'Unbekannt') AS name FROM market_items ORDER BY 1").fetchall()
                qualities=c.execute("SELECT DISTINCT coalesce(quality,'Unbekannt') AS name FROM market_items ORDER BY 1").fetchall()
                return render_template("market_full.html",shot=full,fresh=market_read.fresh(full),rows=rows,total=total,page=page,
                  pages=max(1,(total+market_read.PAGE_SIZE-1)//market_read.PAGE_SIZE),categories=cats,qualities=qualities,browse_tree=market_read.browse_tree(c,full),
                  browse_args=market_read.browse_args(request.args))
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

    @app.get("/crafting")
    def crafting():
        try:
            fee=int(request.args.get("fee_bps","500"))
            if not 0<=fee<=10000: raise ValueError()
            with connect(s) as c:
                c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                state,run=recipe_read.current(c)
                shot=market_read.snapshot(c,s)
                rows,total,page,prof,status,sort=opportunities(c,run,shot,request.args,fee,vendor_lookup=vendor_lookup)
                cards,_=recipe_read.recipe_cards(c,rows,shot,run["id"] if run else None,prefer_output_quality=True)
        except (ValueError,TypeError):
            abort(400)
        return render_template("crafting.html",run=run,shot=shot,fresh=market_read.fresh(shot),rows=rows,total=total,
            page=page,pages=max(1,(total+market_read.PAGE_SIZE-1)//market_read.PAGE_SIZE),prof=prof,status=status,sort=sort,fee=fee,cards=cards)

    @app.get("/professions")
    def professions():
        with connect(s) as c:
            c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            state,run=recipe_read.current(c)
            if run:
                records,total,page,prof=recipe_read.list_recipes(c,run["id"],request.args)
                counts=c.execute("""SELECT p AS profession_id,count(*) AS n FROM blizzard_recipe_records r,
                  unnest(r.profession_ids) p WHERE run_id=%s GROUP BY p""",(run["id"],)).fetchall()
                ids={i for r in records for i in [r["product"],*(m["item_id"] for m in r["definition"].get("reagents") or [])] if i}
                full=market_read.snapshot(c,s)
                cards,names=recipe_read.recipe_cards(c,records,full,run["id"])
                prices={}
                if full:
                    prices={r["item_id"]:r["minimum_unit_price"] for r in c.execute("""SELECT item_id,minimum_unit_price
                        FROM full_market_variant_history WHERE observation_id=%s AND variant='{}' AND item_id=ANY(%s)""",
                        (full["observation_id"],list(ids))).fetchall()}
                pairs=sorted({(m["item_id"],m["quantity"]) for r in records if not r["definition"].get("mechanics_issue")
                              for m in r["definition"].get("reagents") or []})
                costs,vendor_used=direct_purchase_costs(c,full,pairs,vendor_lookup)
                for r in records:
                    reagents=r["definition"].get("reagents")
                    material_pairs=[(m["item_id"],m["quantity"]) for m in reagents or []]
                    r["minimum_product"]=prices.get(r["product"])
                    r["material_cost"]=sum(costs[p] for p in material_pairs) if reagents and not r["definition"].get("mechanics_issue") and all(costs.get(p) is not None for p in material_pairs) else None
                    r["vendor_materials"]=sum(p in vendor_used for p in material_pairs) if r["material_cost"] is not None else 0
                return render_template("recipes_full.html",state=state,run=run,records=records,total=total,page=page,names=names,cards=cards,market_fresh=market_read.fresh(full),
                  pages=max(1,(total+market_read.PAGE_SIZE-1)//market_read.PAGE_SIZE),prof=prof,counts={r["profession_id"]:r["n"] for r in counts},
                  source_kinds=recipe_read.recipe_source_kinds(),
                  categories=sorted({cat["name"] for p in run["inventory"] if not prof or p["profession_id"]==prof
                                     for tier in p.get("tiers",[]) for cat in tier.get("categories",[]) if cat.get("name")}))
        # No archived third-party recipes in the active item catalog.
        # Direct Blizzard publication requires verified live inventory.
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
        if item_id>2147483647:
            abort(404)
        with connect(s) as c:
            c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            full=market_read.snapshot(c,s)
            current=market_read.detail(c,s,full,item_id)
            if current:
                variant=request.args.get("variant")
                if variant and (len(variant)!=64 or any(x not in "0123456789abcdef" for x in variant)):
                    abort(400)
                variants,offers=market_read.depth(c,full,item_id,variant)
                _,run=recipe_read.current(c)
                relations=recipe_read.item_relationships(c,run,item_id,full)
                return render_template("market_item.html",row=current,shot=full,fresh=market_read.fresh(full),
                    variants=variants,offers=offers,variant=variant,relations=relations,
                    browse_tree=market_read.browse_tree(c,full),browse_args=market_read.browse_args(request.args),
                    related=market_read.related_items(c,s,full,current))
        if item_id not in catalog:
            abort(404)
        with connect(s) as c:
            shot,rows=overview(c,s,catalog)
            lookup={r["item_id"]:r for r in rows}
            row=lookup[item_id]
            analysis=latest_analysis(c,s,"item",str(item_id))
            timing=timing_profile(c,s,item_id)
            _,run=recipe_read.current(c)
            relations=recipe_read.item_relationships(c,run,item_id)
            recipe_quotes={q["spell_id"]:q for q in row.get("craft_quotes",[])}
            recipes=[{"definition":recipe,"quote":recipe_quotes.get(recipe["spell_id"]),
                      "materials":[(lookup[i["id"]],i["quantity"]) for i in recipe["ingredients"]]}
                     for recipe in row.get("recipes",[])]
            linked=c.execute("""SELECT id,event_type,prediction,announced_at FROM events WHERE market=%s
               AND prediction->'items' @> %s::jsonb ORDER BY created_at DESC LIMIT 30""",
               (s.market,'[{"item_id":'+str(item_id)+'}]')).fetchall()
        current=bool(analysis and shot and analysis["snapshot_id"]==shot["id"] and analysis["provider"]==s.provider and analysis["model"]==s.model)
        return render_template("item.html",row=row,shot=shot,analysis=analysis,analysis_current=current,
                               recipes=recipes,linked=linked,timing=timing,fresh=is_fresh(shot),relations=relations)

    @app.get("/api/v1/items")
    def api_items():
        with connect(s) as c:
            shot,rows=overview(c,s,catalog)
        return jsonify(market=s.market,snapshot=shot,items=[{**r,"icon_url":icon_path(r["item_id"]),"icon_fallback_url":None} for r in rows],fresh=is_fresh(shot))

    @app.get("/api/v1/items/<int:item_id>/history")
    def api_history(item_id):
        if item_id>2147483647:
            abort(404)
        days=request.args.get("days",7,type=int)
        if days not in {1,7,30,90,365}:
            abort(400)
        with connect(s) as c:
            known=item_id in catalog
            full=market_read.snapshot(c,s)
            if full:
                known=known or isinstance(c.execute("SELECT item_id FROM market_items WHERE item_id=%s",(item_id,)).fetchone(),dict)
                rows=market_read.history(c,item_id,days)
                if rows:
                    legacy=history(c,s,item_id,days) if item_id in catalog else []
                    earlier=[r for r in legacy if r["at"]<rows[0]["at"]]
                    return jsonify(points=[{**r,"at":r["at"].isoformat()} for r in earlier+rows],
                                   coverage="mixed" if earlier else "full_market")
            if not known:
                abort(404)
            rows=history(c,s,item_id,days)
        return jsonify(points=[{**r,"at":r["at"].isoformat()} for r in rows],coverage="tracked_catalog")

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

    @app.get("/api/v2/items")
    def api_full_items():
        with connect(s) as c:
            full=market_read.snapshot(c,s)
            if not full:
                return jsonify(status="pending",items=[],fresh=False)
            try:
                rows,total,page=market_read.page(c,s,full,request.args)
            except ValueError:
                abort(400)
            return jsonify(snapshot=full,items=rows,total=total,page=page,limit=market_read.PAGE_SIZE,fresh=market_read.fresh(full))

    @app.get("/api/v2/items/<int:item_id>")
    def api_full_detail(item_id):
        if item_id>2147483647:
            abort(404)
        with connect(s) as c:
            c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            full=market_read.snapshot(c,s)
            row=market_read.detail(c,s,full,item_id)
            if row is None:
                abort(404)
            variants,offers=market_read.depth(c,full,item_id)
            return jsonify(item=row,variants=variants,offers=offers,snapshot=full,fresh=market_read.fresh(full))

    @app.get("/api/v2/watchlist")
    def api_watchlist():
        try:
            ids=[int(x) for x in request.args.get("ids","").split(",") if x]
        except ValueError:
            abort(400)
        if len(ids)>60 or any(i<=0 or i>2147483647 for i in ids):
            abort(400)
        with connect(s) as c:
            c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            full=market_read.snapshot(c,s)
            # Batched local-market prices and bounded historical comparisons.
            rows=market_read.watchlist_rows(c,s,full,ids)
            variants={}
            if full and ids:
                for v in c.execute("""SELECT item_id,variant_key,minimum_unit_price,buyable_units
                     FROM full_market_variant_history WHERE observation_id=%s AND item_id=ANY(%s) ORDER BY item_id,variant_key LIMIT 3000""",(full["id"],ids)).fetchall():
                    v["buyable_units"]=int(v["buyable_units"])
                    variants.setdefault(v["item_id"],[]).append(v)
            return jsonify(items=[{**r,"display_quality":item_quality(r),"quality_class":quality_class(item_quality(r)),"tooltip":{**(r["tooltip"] or {}),"lines":example_item_lines(r["item_id"],(r["tooltip"] or {}).get("lines",[]))},"units":int(r["units"] or 0),"variants":variants.get(r["item_id"],[])} for r in rows],
                snapshot_id=full["id"] if full else None,fresh=market_read.fresh(full),
                source_at=full["source_at"].isoformat() if full else None)

    @app.get("/watchlist")
    def watchlist():
        return render_template("watchlist.html")

    @app.get("/api/v2/recipes")
    def api_recipes():
        with connect(s) as c:
            state,run=recipe_read.current(c)
            if not run:
                return jsonify(status="pending",recipes=[])
            rows,total,page,_=recipe_read.list_recipes(c,run["id"],request.args)
            return jsonify(source="blizzard_api",run_id=run["id"],recipes=rows,total=total,page=page,limit=market_read.PAGE_SIZE)

    @app.get("/api/v2/recipes/<int:recipe_id>")
    @app.get("/recipes/<int:recipe_id>")
    def recipe_detail(recipe_id):
        if recipe_id>2147483647:
            abort(404)
        try:
            quantity=int(request.args.get("quantity","1"))
            fee=int(request.args.get("fee_bps","500"))
            mode=request.args.get("mode","best")
            basis=request.args.get("basis","minimum")
            if not 1<=quantity<=10000 or not 0<=fee<=10000 or mode not in {"best","buy"} or basis not in {"minimum","market"}:
                raise ValueError()
        except ValueError:
            abort(400)
        with connect(s) as c:
            c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            _,run=recipe_read.current(c)
            row=recipe_read.recipe(c,run["id"],recipe_id) if run else None
            if row is None:
                abort(404)
            full=market_read.snapshot(c,s)
            result=calculate(c,full,row["definition"],run["id"],quantity,mode,fee,basis,vendor_lookup=vendor_lookup)
            ids=set(row["item_ids"])
            ids.update(recipe_read.calculation_item_ids(result))
            cards,visual_names=recipe_read.recipe_cards(c,[row],full,run["id"])
            names=recipe_read.names(c,ids|set(visual_names),full)
            revisions=c.execute("""SELECT r.run_id,b.captured_at,r.digest FROM blizzard_recipe_records r
                JOIN blizzard_recipe_runs b ON b.id=r.run_id WHERE r.recipe_id=%s ORDER BY b.captured_at DESC LIMIT 20""",(recipe_id,)).fetchall()
            if request.path.startswith("/api/"):
                return jsonify(recipe=row["definition"],calculation=result,items=names,revision_history=revisions)
            return render_template("recipe_detail.html",row=row,run=run,shot=full,fresh=market_read.fresh(full),
                result=result,names=names,quantity=quantity,fee=fee,mode=mode,basis=basis,revisions=revisions,acquisition=recipe_source(row["definition"]),card=cards[recipe_id])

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

    @app.get("/system/diagnostics")
    def system_diagnostics():
        with connect(s) as c:
            records=recent(c,s.market,100)
        return jsonify(version=__version__,market=s.market,events=records)

    @app.get("/system/recipe-coverage")
    def system_recipe_coverage():
        from .recipe_coverage import coverage
        with connect(s) as c:
            c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            return jsonify(coverage(c))

    @app.get("/system")
    def system():
        with connect(s) as c:
            tasks=task_list(c,s)
            usage=c.execute("SELECT calls FROM ai_usage WHERE day=(now() AT TIME ZONE 'UTC')::date").fetchone()
            last_analysis=c.execute("""SELECT greatest(
                (SELECT max(created_at) FROM analyses WHERE market=%s AND provider=%s AND model=%s),
                (SELECT max(created_at) FROM full_market_ai_reports WHERE market=%s AND provider=%s AND model=%s)
                ) AS at""",(s.market,s.provider,s.model,s.market,s.provider,s.model)).fetchone()["at"]
            full_ai=c.execute("""SELECT observation_id,source_at,created_at,eligible_count,selected_count,
                    payload->>'selection_policy' AS selection_policy,payload->'common_count' AS common_count,
                    payload->'focus_pool' AS focus_pool
                FROM full_market_ai_reports WHERE market=%s AND provider=%s AND model=%s
                ORDER BY created_at DESC LIMIT 1""",(s.market,s.provider,s.model)).fetchone()
            visual_count=c.execute("SELECT count(*) AS n FROM item_visual_metadata WHERE region=%s AND locale=%s AND icon_url IS NOT NULL",(s.region,s.item_locale)).fetchone()["n"]
            verified=c.execute("SELECT count(*) AS n FROM item_metadata WHERE region=%s AND locale=%s AND name IS NOT NULL",(s.region,s.item_locale)).fetchone()["n"]
            full=market_read.snapshot(c,s)
            from .full_job import job_state
            from .recipe_sync import state
            market_job=job_state(c) if s.market=="eu:2:111" else None
            recipe_job=state(c)
            direct_run=c.execute("SELECT recipe_count,captured_at FROM blizzard_recipe_runs WHERE id=%s",(recipe_job["run_id"],)).fetchone() if isinstance(recipe_job,dict) and recipe_job.get("run_id") else None
            diagnostics=recent(c,s.market)
            recipe_coverage=c.execute("""SELECT count(*) FILTER (WHERE definition->>'name' IS NULL) AS unnamed,
              count(*) FILTER (WHERE definition->'outputs'='{}'::jsonb) AS no_output,
              count(*) FILTER (WHERE definition->'crafted_quantity'='null'::jsonb) AS no_yield,
              count(*) FILTER (WHERE definition->'reagents'='null'::jsonb) AS no_reagents,
              count(*) FILTER (WHERE definition->>'mechanics_issue'='true') AS quarantined
              FROM blizzard_recipe_records WHERE run_id=%s""",(recipe_job["run_id"] if recipe_job else None,)).fetchone()
            local_assets=c.execute("SELECT count(*) AS n FROM local_item_assets WHERE body IS NOT NULL").fetchone()["n"]
            recipe_visual_coverage=c.execute("""SELECT count(v.recipe_id) AS checked,count(*) FILTER (WHERE v.body IS NOT NULL) AS icons,
              count(*) FILTER (WHERE v.lines<>'[]'::jsonb) AS descriptions
              FROM blizzard_recipe_records r LEFT JOIN blizzard_recipe_visuals v USING(recipe_id)
              WHERE r.run_id=%s""",(recipe_job["run_id"] if recipe_job else None,)).fetchone()
            metadata_counts=c.execute("""SELECT count(*) AS total,count(*) FILTER (WHERE name_de IS NOT NULL) AS de,
              count(*) FILTER (WHERE name_en IS NOT NULL) AS en,count(*) FILTER (WHERE icon_url IS NOT NULL) AS icons,
              count(*) FILTER (WHERE tooltip->>'version'='2') AS rich_tooltips,count(*) FILTER (WHERE last_attempt IS NULL) AS pending,count(*) FILTER (WHERE status='missing') AS missing,
              count(*) FILTER (WHERE status='missing' AND icon_url IS NOT NULL) AS media_only,
              count(*) FILTER (WHERE EXISTS(SELECT 1 FROM local_item_assets a WHERE a.item_id=market_items.item_id AND a.body IS NOT NULL)) AS cached
              FROM market_items""").fetchone()
        return render_template("system.html",local_assets=local_assets,recipe_visual_coverage=recipe_visual_coverage,settings=s,recipe_coverage=recipe_coverage,metadata_counts=metadata_counts,tasks=[display_task(t,s.ai_enabled) for t in tasks],provider=PROVIDERS[s.provider],
            model=s.model,limit=s.ai_daily_limit,usage=usage,ai_issue=s.ai_issue,key_env=s.ai_key_env,
            last_analysis=last_analysis,full_ai=full_ai,verified_names=verified,tracked_count=len(catalog),
            item_locale=s.item_locale,visual_count=visual_count,full=full,market_job=market_job,recipe_job=recipe_job,direct_run=direct_run,diagnostics=diagnostics,full_enabled=s.full_market_enabled,recipe_enabled=s.recipes_enabled,forever_icon_count=sum(bool(forever_icon_url(i)) for i in catalog))

    return app
