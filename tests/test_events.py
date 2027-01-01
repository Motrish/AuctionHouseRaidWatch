import unittest
from datetime import datetime,timezone,timedelta
from auctionhouse.events import checkpoint_plan,classify
from auctionhouse.news import extract_posts,digest,plain,hotfix_post,group_news,forum_posts
from auctionhouse.catalog import load_catalog
from auctionhouse.ai import market_report
from unittest.mock import patch

class EventTests(unittest.TestCase):
    def test_plan_actual_timestamp(self):
        dt=datetime(2026,1,1,tzinfo=timezone.utc)
        self.assertNotIn("effective_7d",checkpoint_plan(dt,dt+timedelta(days=2),False))
        p=checkpoint_plan(dt,dt+timedelta(days=2),True)
        self.assertEqual(p["announcement_before"],dt-timedelta(hours=1))
        self.assertEqual(p["effective_before"],dt+timedelta(hours=47))
        self.assertEqual(p["effective_7d"],dt+timedelta(days=9))
    def test_unknown_item_and_fake_evidence(self):
        data={"relevant":True,"event_type":"raid","items":[999999999],"evidence":"test"}
        self.assertIsNone(classify(data,"test",load_catalog()))
        data["items"]=[13444]
        with self.assertRaises(ValueError): classify(data,"different text",load_catalog())
    def test_effective_confirmation_needs_exact_evidence(self):
        data={"relevant":True,"event_type":"raid","items":[13444],"evidence":"Future change","effective_at":"2020-01-01T10:00:00Z","effective_confirmed":True}
        self.assertFalse(classify(data,"Future change",load_catalog())["confirmed"])
    def test_only_staff_and_revision(self):
        topic={"id":100,"title":"Test"}
        post={"id":1001,"topic_id":100,"post_number":1,"created_at":"2026-01-01T10:00:00Z","cooked":"<p>Text</p><script>do not retain</script>"}
        self.assertEqual(extract_posts(topic,[post]),[])
        post["staff"]=True
        a=extract_posts(topic,[post])[0]
        self.assertEqual(a["body"],"Text")
        post["cooked"]="<p>Edited</p>"
        post["updated_at"]="2026-01-02T10:00:00Z"
        updated=extract_posts(topic,[post])[0]
        self.assertNotEqual(a["revision"],updated["revision"])
        self.assertEqual(updated["source_created_at"],a["published_at"])
        self.assertEqual(updated["source_updated_at"],updated["published_at"])
    def test_hotfix_returns_news_collection(self):
        html=b"<html><p>Here you will find a list of hotfixes.</p><h2>Hotfixes</h2><p>Raid update</p></html>"
        with patch("auctionhouse.news.request",return_value=(html,{})):
            result=hotfix_post()
        self.assertIsInstance(result,list)
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]["source_key"],"blizzard:24315281")
        self.assertIn("Raid update",result[0]["body"])
        self.assertEqual(result[0]["revision"],digest(result[0]["body"]))
        self.assertIsNotNone(result[0]["published_at"].tzinfo)
    def test_group_by_topic_not_title_and_exact_text_only(self):
        day=datetime(2026,1,1,tzinfo=timezone.utc)
        common="A long verified announcement about a change to the raid encounter and its rewards."
        def row(pid,topic,body,offset=0):
            return {"source_key":f"forum:{pid}","revision":digest(body),"topic":f"forum:{topic}",
                    "title":"Same title","url":f"https://us.forums.blizzard.com/en/wow/t/{topic}/{pid}",
                    "body":body,"published_at":day+timedelta(days=offset),"first_observed":day,
                    "source_created_at":day+timedelta(days=offset),"source_updated_at":None,"revision_count":1}
        cards=group_news([row(1,10,common),row(2,10,"A genuine different reply",1),
                          row(3,20,common),row(4,30,"A different announcement with the same title")])
        self.assertEqual(len(cards),2)
        card=next(x for x in cards if x["topic"]=="forum:10")
        self.assertEqual(card["source_count"],2)
        self.assertEqual(card["posts"][0]["post_number"],2)
        self.assertEqual(card["posts"][1]["alternatives"][0]["source_key"],"forum:3")
        self.assertEqual(card["time_label"],"Veröffentlicht")
    def test_forum_scans_pinned_known_and_recent(self):
        post={"id":1001,"topic_id":99,"post_number":1,"created_at":"2026-01-01T10:00:00Z",
              "staff":True,"cooked":"<p>Verified update</p>"}
        def fetch(url,**kwargs):
            if "latest.json" in url:
                return {"topic_list":{"topics":[{"id":i} for i in range(1,15)]+[{"id":98,"pinned":True}]}},{}
            tid=int(url.rsplit("/",1)[1].split(".")[0])
            return {"id":tid,"title":"Fixture","post_stream":{"posts":[post] if tid==99 else [],"stream":[]}},{}
        with patch("auctionhouse.news.json_request",side_effect=fetch) as requested:
            result=forum_posts([99])
        self.assertEqual([x["source_key"] for x in result],["forum:1001"])
        self.assertTrue(any("/t/98.json" in call.args[0] for call in requested.call_args_list))
        self.assertLessEqual(requested.call_count,23)
        self.assertEqual(result.failed,0)
    def test_hotfix_metadata_and_footer_excluded(self):
        html=b'<meta property="article:published_time" content="2026-01-01T10:00:00Z"><article><p>Here you will find a list of hotfixes.</p><p>Change</p></article><footer>Unrelated footer</footer>'
        with patch("auctionhouse.news.request",return_value=(html,{})):
            result=hotfix_post()[0]
        self.assertNotIn("Unrelated footer",result["body"])
        self.assertEqual(result["source_created_at"],datetime(2026,1,1,10,tzinfo=timezone.utc))
        self.assertIsNone(result["source_updated_at"])
    def test_model_cannot_override_signal(self):
        with patch("auctionhouse.ai.ask",return_value={"summary":"Summary","items":[{"item_id":1,"advice":"buy","reason":"fake"},{"item_id":1,"advice":"normal","reason":"correct"},{"item_id":999,"advice":"normal","reason":"fake"}]}):
            out=market_report(None,[{"item_id":1,"signal":"normal"}],"item")
        self.assertEqual(out["items"],[{"item_id":1,"advice":"normal","reason":"correct"}])


    def test_ai_provider_failure_pauses_all_tasks_without_extra_quota(self):
        from types import SimpleNamespace
        from auctionhouse.ai import ask,provider_pause_remaining
        from auctionhouse.http import TransportError
        s=SimpleNamespace(provider="nvidia",model="fixture-only",ai_enabled=True,ai_key="fixture")
        with (patch("auctionhouse.ai._pause_until",{}),
              patch("auctionhouse.ai.time.monotonic",return_value=100),
              patch("auctionhouse.ai.spend",return_value=True) as spend,
              patch("auctionhouse.ai.json_request",side_effect=TransportError("Upstream HTTP 429",retry_after=600)) as request):
            with self.assertRaises(TransportError):
                ask(s,"market",{})
            self.assertEqual(provider_pause_remaining(s),600)
            with self.assertRaisesRegex(TransportError,"backoff active"):
                ask(s,"news",{})
            self.assertEqual(spend.call_count,1)
            self.assertEqual(request.call_count,1)

    def test_ai_input_limit_and_safe_connection_kind(self):
        from types import SimpleNamespace
        from auctionhouse.ai import ask
        from auctionhouse.http import TransportError
        s=SimpleNamespace(provider="nvidia",model="fixture-only",ai_enabled=True,ai_key="fixture")
        with (patch("auctionhouse.ai._pause_until",{}),
              patch("auctionhouse.ai.spend",return_value=True) as spend,
              patch("auctionhouse.ai.json_request",side_effect=TransportError("Upstream connection failed",connection_kind="timeout"))):
            with self.assertRaisesRegex(TransportError,"input exceeds"):
                ask(s,"market",{"large":"x"*300000})
            spend.assert_not_called()
            with self.assertRaisesRegex(TransportError,"connection failed \\(timeout\\)"):
                ask(s,"market",{})
            spend.assert_called_once()
