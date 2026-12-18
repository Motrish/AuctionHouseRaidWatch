"""Read selected official Forever sources. Only official staff posts, no user comments."""
import hashlib
from datetime import datetime,timezone
from html.parser import HTMLParser
from urllib.parse import urlencode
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
        if tag in {"script","style","noscript"}:
            self.hidden+=1
        if tag in {"p","li","h1","h2","h3","br","div"} and not self.hidden:
            self.parts.append("\n")
    def handle_endtag(self,tag):
        if tag in {"script","style","noscript"}:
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
        published=timestamp(post["created_at"])
        # Edits are new revisions, with their own observation clock; never rewrite history.
        if post.get("updated_at"):
            published=max(published,timestamp(post["updated_at"]))
        result.append(dict(source_key=f"forum:{pid}",revision=digest(body),topic=f"forum:{ident}",
           title=str(topic.get("title","Forever Bluepost"))[:250],url=f"{FORUM}/t/{ident}/{number}",
           published_at=published,body=body))
    return result

def forum_posts():
    index,_=json_request(CATEGORY,limit=4*1024*1024)
    topics=index["topic_list"]["topics"]
    if not isinstance(topics,list):
        raise TransportError("Unexpected forum index")
    result=[]
    # Restrict requests to a small rotating list of recent topics.
    for entry in topics[:12]:
        ident=entry.get("id")
        if type(ident) is not int:
            continue
        # The Discourse API includes staff in the topic stream metadata; only retain authenticated staff flags.
        topic,_=json_request(f"{FORUM}/t/{ident}.json",limit=4*1024*1024)
        stream=topic["post_stream"]
        posts=stream["posts"]
        result.extend(extract_posts(topic,posts))
        loaded={p.get("id") for p in posts}
        tail=[i for i in stream.get("stream",[])[-20:] if type(i) is int and i not in loaded]
        if tail:
            extra,_=json_request(f"{FORUM}/t/{ident}/posts.json?"+urlencode({"post_ids[]":tail},doseq=True),limit=4*1024*1024)
            result.extend(extract_posts(topic,extra["post_stream"]["posts"]))
    return result

def hotfix_post():
    payload,headers=request(HOTFIX,limit=4*1024*1024)
    text=plain(payload.decode("utf-8","replace"))
    # Limit to the article's hotfix content rather than navigation/footer.
    start=text.lower().find("here you will find a list of hotfixes")
    if start==-1:
        raise TransportError("Official hotfix article parser could not locate article")
    body=text[start:start+20000]
    # The article is rolling; observed time is not a claimed deployment time.
    return [dict(source_key="blizzard:24315281",revision=digest(body),topic="blizzard:24315281",
                title="WoW: Forever — offizielle Hotfixes",url=HOTFIX,
                published_at=datetime.now(timezone.utc),body=body)]
