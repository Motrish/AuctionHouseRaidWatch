"""Background-only icon retrieval, persistent bytes; HTTP reads never fetch remotely."""
import base64
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from .db import connect
from .http import request, TransportError
from .item_visuals import safe_icon_url, forever_icon_url, ITEM_ICON_IDS

# Local neutral placeholder, not a purported game icon.
PLACEHOLDER = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAADgAAAA4CAIAAAAn5KxJAAAAd0lEQVR4nO3WsQ2AMAwAwQxCRcsE9GzAJvSMwM7MQJQodjjpa/sqy2U/zhSV4YJv0GXdwgYKOjv0up+KQEFBs0CbrKybAwoKOgTaKlBQ0JmgIZ4SUFDQodAmY0FBQcNCOwUKChoWmuY8gYKC/u08gYJ2hMYvDfQFqQ03MqtpCF8AAAAASUVORK5CYII=")
MAX_BYTES = 256 * 1024

def icon_path(item_id):
    return f"/assets/items/{int(item_id)}"

def image_type(data, headers):
    mime=headers.get("Content-Type","").split(";")[0].strip().lower()
    if mime=="image/jpeg" and data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9"):
        return mime
    if mime=="image/png" and data.startswith(b"\x89PNG\r\n\x1a\n") and data.endswith(b"IEND\xaeB\x60\x82"):
        return mime
    if mime=="image/webp" and len(data)>=12 and data[:4]==b"RIFF" and data[8:12]==b"WEBP" and int.from_bytes(data[4:8],"little")==len(data)-8:
        return mime
    raise TransportError("Invalid raster icon response")

def download(item_id, source):
    # Source is selected by the worker, not a URL provided by a browser.
    if not source or not (safe_icon_url(source) or source==forever_icon_url(item_id)):
        raise TransportError("Invalid item icon source")
    data,headers=request(source,limit=MAX_BYTES,timeout=12)
    return data,image_type(data,headers),sha256(data).hexdigest()

def download_item_asset(ident, official_url):
    """Try verified same-ID official media, then a separately verified icon."""
    sources=list(dict.fromkeys(url for url in (safe_icon_url(official_url),forever_icon_url(ident)) if url))
    for source in sources:
        try:
            body,mime,digest=download(ident,source)
            return source,body,mime,digest
        except TransportError:
            continue
    return None


def refresh_assets(s, limit=120):
    if not s.blizzard_id or not s.blizzard_secret:
        return "Icon-Cache: Warte auf Blizzard-Konfiguration"
    with connect(s) as c:
        for i in ITEM_ICON_IDS:
            c.execute("INSERT INTO market_items(item_id) VALUES(%s) ON CONFLICT DO NOTHING",(int(i),))
        pending=c.execute("""SELECT i.item_id,i.icon_url FROM market_items i
          LEFT JOIN local_item_assets a USING(item_id)
          WHERE (i.icon_url IS NOT NULL OR i.item_id=ANY(%s))
            AND (a.item_id IS NULL OR a.last_attempt<now()-CASE WHEN a.body IS NULL THEN interval '1 day' ELSE interval '30 days' END
                 OR (i.icon_url IS NOT NULL AND i.icon_url<>a.source_url AND a.last_attempt<now()-interval '1 hour'))
          ORDER BY (a.body IS NOT NULL),a.last_attempt NULLS FIRST,i.item_id LIMIT %s""",(list(map(int,ITEM_ICON_IDS)),limit)).fetchall()
    def one(row):
        ident=row["item_id"]
        source=safe_icon_url(row["icon_url"]) or forever_icon_url(ident)
        if not source: return False
        asset=download_item_asset(ident,row["icon_url"])
        if asset is None:
            with connect(s) as c:
                c.execute("""INSERT INTO local_item_assets(item_id,source_url,last_attempt) VALUES(%s,%s,now())
                    ON CONFLICT(item_id) DO UPDATE SET last_attempt=now()""",(ident,source))
            return False
        source,body,mime,digest=asset
        with connect(s) as c:
            c.execute("""INSERT INTO local_item_assets(item_id,source_url,body,mime,digest,last_attempt)
               VALUES(%s,%s,%s,%s,%s,now()) ON CONFLICT(item_id) DO UPDATE SET source_url=excluded.source_url,
               body=excluded.body,mime=excluded.mime,digest=excluded.digest,last_attempt=now()""",(ident,source,body,mime,digest))
        return True
    with ThreadPoolExecutor(max_workers=4) as executor:
        done=sum(executor.map(one,pending))
    return f"Lokale Icons: {done} gespeichert, {len(pending)-done} nicht verfügbar"


def run():
    import time
    import logging
    import psycopg
    from .config import load
    from .db import initialize,record_task
    logging.basicConfig(level=logging.INFO)
    s=load()
    while True:
        try:
            initialize(s)
            with connect(s) as lock:
                acquired=lock.execute("SELECT pg_try_advisory_lock(31874014) AS locked").fetchone()["locked"]
                lock.commit()
                if acquired:
                    while True:
                        detail=refresh_assets(s)
                        with connect(s) as c:
                            record_task(c,s,"local_assets","ok",detail)
                        lock.execute("SELECT 1")
                        lock.commit()
                        time.sleep(30)
        except psycopg.Error:
            logging.warning("Local asset cache database unavailable")
        time.sleep(30)


if __name__=="__main__":
    run()
