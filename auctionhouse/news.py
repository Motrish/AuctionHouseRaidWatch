"""Read selected official Forever sources. Only official staff posts, no user comments."""
import hashlib
from datetime import datetime,timezone
from html.parser import HTMLParser
from urllib.parse import urlencode
import re
from .http import json_request,request,TransportError

FORUM="https://us.forums.blizzard.com/en/wow"
CATEGORY=FORUM+"/c/wow-forever/346/l/latest.json"
HOTFIX="https://worldofwarcraft.blizzard.com/en-gb/news/24315281/wow-forever-hotfixes-november-9-2026"

class TextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts=[]
        self.hidden=0
    def handle_starttag(self,tag,attrs):
        if tag in {"script","style","noscript","header","footer","nav","aside"}:
            self.hidden+=1
        if tag in {"p","li","h1","h2","h3","br","div"} and not self.hidden:
            self.parts.append("\n")
    def handle_endtag(self,tag):
        if tag in {"script","style","noscript","header","footer","nav","aside"}:
            self.hidden=max(0,self.hidden-1)
    def handle_data(self,data):
        if not self.hidden:
            self.parts.append(data)
    def text(self):
        return "\n".join(" ".join(line.split()) for line in "".join(self.parts).splitlines() if line.strip())

def plain(html):
    parser=TextParser()
    parser.feed(html)
    return parser.text()

def timestamp(value):
    dt=datetime.fromisoformat(value.replace("Z","+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Missing timezone")
    return dt.astimezone(timezone.utc)

def digest(body):
    return hashlib.sha256(body.encode()).hexdigest()

def is_staff(post):
    return post.get("staff") is True or post.get("primary_group_name") in {"blizzard-tracker","blizzard","Blizzard"}

def extract_posts(topic,posts):
    ident=topic["id"]
    result=[]
    for post in posts:
        if not is_staff(post) or post.get("topic_id")!=ident:
            continue
        pid=post.get("id")
        number=post.get("post_number")
        if type(pid) is not int or type(number) is not int:
            continue
        body=plain(post.get("cooked",""))[:18000]
        if not body:
            continue
        created=timestamp(post["created_at"])
        updated=max(created,timestamp(post["updated_at"])) if post.get("updated_at") else created
        # The revision's timestamp remains the historical event anchor. Retain the
        # actual creation date separately, rather than relabeling edits as publication.
        published=updated
        result.append(dict(source_key=f"forum:{pid}",revision=digest(body),topic=f"forum:{ident}",
           title=str(topic.get("title","Forever Bluepost"))[:250],url=f"{FORUM}/t/{ident}/{number}",
           published_at=published,source_created_at=created,source_updated_at=updated,body=body))
    return result

def tracked_forum_topics(c):
    """Known official topics are revisited even when the discussion index is busy."""
    rows=c.execute("""SELECT topic,max(observed_at) AS observed FROM news
        WHERE topic LIKE 'forum:%' GROUP BY topic ORDER BY observed DESC,topic LIMIT 6""").fetchall()
    return [int(row["topic"].split(":")[1]) for row in rows
            if re.fullmatch(r"forum:[1-9][0-9]{0,15}",row["topic"])]


class ForumScan(list):
    """Return verified successes even when a later topic fails."""
    def __init__(self,records,failed):
        super().__init__(records)
        self.failed=failed


def forum_posts(tracked_topics=()):
    index,_=json_request(CATEGORY,limit=4*1024*1024)
    topics=index["topic_list"]["topics"]
    if not isinstance(topics,list):
        raise TransportError("Unexpected forum index")
    result=[]
    failed=0
    # Always inspect pinned topics and a bounded set of known staff threads as
    # well as the latest discussions. Never treat a player reply as a bluepost.
    pinned=[entry.get("id") for entry in topics if isinstance(entry,dict)
            and (entry.get("pinned") is True or entry.get("pinned_globally") is True)][:4]
    recent=[entry.get("id") for entry in topics[:12] if isinstance(entry,dict)]
    ids=list(dict.fromkeys(i for i in [*pinned,*tracked_topics[:6],*recent]
                           if type(i) is int and i>0))[:22]
    if not ids:
        raise TransportError("No topics in bounded Forever forum index")
    for ident in ids:
        try:
            topic,_=json_request(f"{FORUM}/t/{ident}.json",limit=4*1024*1024)
            if topic.get("id")!=ident:
                raise ValueError("Unexpected topic identity")
            stream=topic["post_stream"]
            posts=stream["posts"]
            result.extend(extract_posts(topic,posts))
            loaded={p.get("id") for p in posts}
            tail=[i for i in stream.get("stream",[])[-20:] if type(i) is int and i not in loaded]
            if tail:
                extra,_=json_request(f"{FORUM}/t/{ident}/posts.json?"+urlencode({"post_ids[]":tail},doseq=True),limit=4*1024*1024)
                result.extend(extract_posts(topic,extra["post_stream"]["posts"]))
        except TransportError as exc:
            failed+=1
            # A removed topic is not a reason to discard other staff posts. Stop
            # this scan on network, rate-limit or other transport failures.
            if str(exc)!="Upstream HTTP 404":
                break
        except (ValueError,TypeError,KeyError,AttributeError):
            failed+=1
    return ForumScan(list({(row["source_key"],row["revision"]):row for row in result}.values()),failed)


class ArticleParser(HTMLParser):
    """Explicit article publication metadata; never infer a date from the title."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.dates={}
        self.article_depth=0
        self.article=[]
    def handle_starttag(self,tag,attrs):
        values=dict(attrs)
        if tag=="meta":
            key=values.get("property") or values.get("name")
            if key in {"article:published_time","article:modified_time"}:
                try:
                    self.dates[key]=timestamp(values.get("content",""))
                except (ValueError,TypeError,AttributeError):
                    pass
        if tag=="article":
            self.article_depth+=1
        if self.article_depth:
            self.article.append(self.get_starttag_text() or "")
    def handle_endtag(self,tag):
        if self.article_depth:
            self.article.append(f"</{tag}>")
            if tag=="article":
                self.article_depth-=1
    def handle_data(self,data):
        if self.article_depth:
            from html import escape
            self.article.append(escape(data))


def hotfix_post():
    payload,headers=request(HOTFIX,limit=4*1024*1024)
    html=payload.decode("utf-8","replace")
    parser=ArticleParser()
    parser.feed(html)
    text=plain("".join(parser.article)) if parser.article else plain(html)
    start=text.lower().find("here you will find a list of hotfixes")
    if start==-1 and parser.article:
        text=plain(html)
        start=text.lower().find("here you will find a list of hotfixes")
    if start==-1:
        raise TransportError("Official hotfix article parser could not locate article")
    body=text[start:start+20000]
    created=parser.dates.get("article:published_time")
    updated=parser.dates.get("article:modified_time")
    if created and updated and updated<created:
        updated=None
    # Missing source dates remain unknown; observation is a historical fallback,
    # never represented as a confirmed article publication/deployment date.
    return [dict(source_key="blizzard:24315281",revision=digest(body),topic="blizzard:24315281",
                title="WoW: Forever — offizielle Hotfixes",url=HOTFIX,
                source_created_at=created,source_updated_at=updated,
                published_at=updated or created or datetime.now(timezone.utc),body=body)]


def normalized_line(line):
    """Formatting differences only; numbers, wording and negation remain significant."""
    import re
    import unicodedata
    value=unicodedata.normalize("NFKC",line).casefold().strip()
    value=re.sub(r"^[•●▪*–—-]+\s*","",value)
    return " ".join(value.split()).rstrip(".;:")


def substantial(line):
    return len(line)>=30 and len(line.split())>=5


def news_delta(post, earlier):
    """Keep verbatim novel lines, and link revisions, thread replies and repeated content.

    Across unrelated sources match only substantial statements (or identical full articles).
    Never discard a statement based on semantic similarity alone.
    """
    lines=[line for line in post["body"].splitlines() if normalized_line(line)]
    keys=[normalized_line(line) for line in lines]
    repeated=set()
    relations=[]
    for previous in earlier:
        prior={normalized_line(line) for line in previous["body"].splitlines() if normalized_line(line)}
        revision=post["source_key"]==previous["source_key"]
        topic=post["topic"]==previous["topic"]
        same_body=bool(keys and keys==[normalized_line(line) for line in previous["body"].splitlines() if normalized_line(line)])
        shared={key for key in keys if key in prior and (revision or same_body or substantial(key))}
        repeated.update(shared)
        if revision or topic or shared:
            relations.append({"source_key":previous["source_key"],"revision":previous["revision"],
                              "kind":"revision" if revision else "repeat" if shared else "topic",
                              "shared_lines":len(shared)})
    novel="\n".join(line for line,key in zip(lines,keys) if key not in repeated)
    return novel,relations


def reconcile_news(c):
    """Persist plans independently of AI availability; existing source/history stays immutable."""
    from psycopg.types.json import Jsonb
    c.execute("SELECT pg_advisory_xact_lock(hashtext('raidwatch:news-deltas'))")
    posts=c.execute("SELECT n.*,d.source_key AS planned FROM news n LEFT JOIN news_deltas d USING(source_key,revision) ORDER BY n.observed_at,n.published_at,n.source_key,n.revision").fetchall()
    earlier=[]
    for post in posts:
        if post["planned"] is None:
            novel,relations=news_delta(post,earlier)
            c.execute("INSERT INTO news_deltas(source_key,revision,novel_body,relations) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                      (post["source_key"],post["revision"],novel,Jsonb(relations)))
        earlier.append(post)


def related_news(c,post_keys,all_revisions=False,cross_topic_only=False):
    """Both directions; collapse multiple revisions of related sources in the UI."""
    if not post_keys:
        return {}
    rows=c.execute("SELECT n.source_key,n.revision,n.title,n.url,n.topic,n.published_at,d.relations FROM news n JOIN news_deltas d USING(source_key,revision) ORDER BY n.observed_at DESC").fetchall()
    lookup={(r["source_key"],r["revision"]):r for r in rows}
    keys=set(post_keys)
    by_source={key[0]:key for key in keys}
    links={key:{} for key in keys}
    for row in rows:
        key=(row["source_key"],row["revision"])
        for relation in row["relations"]:
            other=(relation["source_key"],relation["revision"])
            if other not in lookup:
                continue
            for source,target in ((key,other),(other,key)):
                if all_revisions:
                    source=by_source.get(source[0],source)
                if source not in keys or source[0]==target[0]:
                    continue
                candidate={**lookup[target],"kind":relation["kind"],"shared_lines":relation["shared_lines"]}
                if cross_topic_only and (row["topic"]==lookup[other]["topic"] or relation["shared_lines"]<2):
                    continue
                identity=candidate["topic"] if cross_topic_only else target[0]
                existing=links[source].get(identity)
                if existing is None or candidate["shared_lines"]>existing["shared_lines"]:
                    links[source][identity]=candidate
    return {key:sorted(values.values(),key=lambda v:v["shared_lines"],reverse=True)[:5] if cross_topic_only
            else list(values.values()) for key,values in links.items()}


def _display_time(post):
    created=post.get("source_created_at")
    updated=post.get("source_updated_at")
    if updated and (not created or updated>created):
        return updated,"Aktualisiert"
    if created:
        return created,"Veröffentlicht"
    if post["source_key"].startswith("forum:"):
        return post["published_at"],"Quellstand (älterer Import)"
    return post["first_observed"],"Erstmals erfasst"


def group_news(posts,limit=200):
    """Group latest revisions by official topic ID; exact captured text only
    is eligible for cross-source deduplication. No original row is deleted."""
    groups={}
    bodies={}
    for original in posts:
        post=dict(original)
        post["activity_at"],post["time_label"]=_display_time(post)
        post["post_number"]=int(m.group(1)) if (m:=re.search(r"/t/[0-9]+/([0-9]+)$",post["url"])) else None
        # Preserve case, punctuation, numbers and internal line boundaries. Short
        # generic posts (e.g. "Thanks!") are not enough to identify a duplicate.
        body="\n".join(" ".join(line.split()) for line in post["body"].splitlines() if line.strip())
        key=digest(body) if len(body)>=80 and len(body.split())>=12 else None
        if key and key in bodies and bodies[key]["body_key"]==body:
            kept=bodies[key]
            if post["url"]!=kept["url"] and all(a["url"]!=post["url"] for a in kept["alternatives"]):
                kept["alternatives"].append(post)
            continue
        post["body_key"]=body
        post["alternatives"]=[]
        if key:
            bodies[key]=post
        group=groups.setdefault(post["topic"],{"topic":post["topic"],"posts":[]})
        group["posts"].append(post)
    cards=[]
    for group in groups.values():
        members=sorted(group["posts"],key=lambda p:(p["activity_at"],p["source_key"]),reverse=True)
        latest=members[0]
        group.update(title=latest["title"],url=latest["url"],activity_at=latest["activity_at"],
                     time_label=latest["time_label"],posts=members,
                     source_count=len(members),revision_count=sum(p["revision_count"] for p in members))
        cards.append(group)
    return sorted(cards,key=lambda g:(g["activity_at"],g["topic"]),reverse=True)[:limit]


def news_cards(c,limit=200):
    # Bound by latest source IDs; never truncate the raw historical revision
    # tables or event FKs. Dashboard uses the same canonical view.
    posts=c.execute("""SELECT * FROM (
        SELECT n.*,min(observed_at) OVER(PARTITION BY source_key) AS first_observed,
          count(*) OVER(PARTITION BY source_key) AS revision_count,
          row_number() OVER(PARTITION BY source_key ORDER BY observed_at DESC,revision DESC) AS position
        FROM news n
        ) ranked WHERE position=1 ORDER BY observed_at DESC,source_key LIMIT 500""").fetchall()
    return group_news(posts,limit)


def group_events(events):
    groups={}
    for event in events:
        group=groups.setdefault(event["topic"],{"topic":event["topic"],"title":event["title"],"events":[]})
        group["events"].append(event)
    return list(groups.values())
