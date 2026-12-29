import json
from dataclasses import replace
import unittest
from contextlib import contextmanager
from html.parser import HTMLParser
from unittest.mock import Mock,patch
from auctionhouse.app import create_app
from auctionhouse.blizzard import Blizzard
from auctionhouse.catalog import load_catalog,load_archived_catalog,present_catalog
from auctionhouse.config import load
from auctionhouse.http import TransportError
from auctionhouse.item_visuals import safe_icon_url,tooltip_metadata,representative_rows,FOREVER_ICONS,forever_icon_url,CATEGORY_REPRESENTATIVES

ICON='https://render.worldofwarcraft.com/eu/icons/56/inv_potion_76.jpg'

class Markup(HTMLParser):
    def __init__(self,body):
        super().__init__();self.tags=[];self.feed(body.decode())
    def handle_starttag(self,tag,attrs): self.tags.append((tag,dict(attrs)))

class ItemFilterTests(unittest.TestCase):
    def setUp(self):
        self.rows=[{**entry,'item_id':i,'market':None,'minimum':None,'units':0,'signal':'insufficient','delta':None,'samples':0} for i,entry in present_catalog(load_catalog(),'de_DE').items()]
        row=next(r for r in self.rows if r['item_id']==13444)
        row.update(icon_fallback_url=ICON,tooltip={'quality':'Gewöhnlich','lines':['Test <script>alert(1)</script>']})
        conn=Mock(); conn.execute.return_value.fetchall.return_value=[]
        @contextmanager
        def connect(_): yield conn
        for name,value in [('connect',connect),('overview',lambda *_:(None,self.rows)),('latest_analysis',lambda *_:None),('task_list',lambda *_:[]),('timing_profile',lambda *_:[])]:
            p=patch('auctionhouse.app.'+name,value);p.start();self.addCleanup(p.stop)
        self.client=create_app(load()).test_client()
    def table_items(self,body):
        # Only actual result table entries, not the available filter choices.
        return [v['href'] for t,v in Markup(body).tags if t=='a' and v.get('class')=='item-link']
    def test_category_item_and_reset(self):
        r=self.client.get('/items?category=Potions&item=13444');self.assertEqual(r.status_code,200)
        tags=Markup(r.data).tags
        self.assertNotIn('select',[t for t,_ in tags]);self.assertEqual(self.table_items(r.data),['/items/13444'])
        selected=[v for t,v in tags if t=='a' and v.get('aria-current')=='true']
        self.assertEqual(len(selected),2)
        cat=self.client.get('/items?category=Potions');self.assertGreater(len(self.table_items(cat.data)),1)
        self.assertEqual(len(self.table_items(cat.data)),sum(r['category']=='Potions' for r in self.rows))
        self.assertEqual(self.table_items(self.client.get('/items?category=Potions&item=13510').data),self.table_items(cat.data))
        self.assertEqual(len(self.table_items(self.client.get('/items').data)),len(self.rows))
    def test_market_navigation_and_blizzard_only_professions(self):
        for path, active in [('/items','/items'),('/items/13444','/items'),('/professions','/professions')]:
            r=self.client.get(path);self.assertEqual(r.status_code,200)
            tags=Markup(r.data).tags
            self.assertEqual([v['href'] for t,v in tags if t=='a' and v.get('aria-current')=='page'],[active])
            self.assertTrue(any(v.get('id')=='global-item-search' for t,v in tags))
            self.assertIn('EU · PvE · Allianz'.encode(),r.data)
        r=self.client.get('/professions')
        self.assertIn(b'Blizzard Game Data API',r.data)
        self.assertIn(b'Noch kein verifizierter Direktimport',r.data)
        self.assertEqual(self.table_items(r.data),[])
        for params in ('?profession=cooking', '?profession=cooking&q=unbekannt', '?profession=invalid'):
            response=self.client.get('/professions'+params)
            self.assertEqual(self.table_items(response.data),[])
            self.assertIn(b'Keine passenden Rezepte',response.data)
    def test_operator_controls_not_exposed_to_public_readers(self):
        from datetime import datetime, timezone
        from base64 import b64encode
        token = "fixture-only-operator-token-" * 2
        settings = replace(load(), operator_token=token, provider="openai", model="fixture", ai_key="not-real")
        row = next(r for r in self.rows if r["item_id"] == 13444)
        row["market"] = 10000
        shot = {"id": 1, "observed_at": datetime.now(timezone.utc), "source_at": None}
        with patch("auctionhouse.app.overview", return_value=(shot,self.rows)):
            client = create_app(settings).test_client()
            public = client.get("/items/13444")
            self.assertIn(b"Als Operator anmelden",public.data)
            self.assertNotIn(b'id="analyze"',public.data)
            self.assertNotIn(token.encode(),public.data)
            basic="Basic "+b64encode(("operator:"+token).encode()).decode()
            operator = client.get("/items/13444",headers={"Authorization": basic})
            self.assertEqual(operator.status_code,200)
            self.assertIn(b'id="analyze"',operator.data)
            self.assertNotIn(token.encode(),operator.data)
            unconfigured = create_app(replace(settings,operator_token="")).test_client().get("/items/13444")
            self.assertNotIn(b'id="analyze"',unconfigured.data)
            self.assertIn("ohne Operator-Konfiguration gesperrt".encode(),unconfigured.data)
    def test_search_and_tooltip_safe(self):
        for query in ('Major+Mana+Potion','Erheblicher+Manatrank','13444'):
            r=self.client.get('/items?q='+query);self.assertEqual(self.table_items(r.data),['/items/13444'])
        tags=Markup(r.data).tags
        payload=[json.loads(v['data-item-tooltip']) for _,v in tags if 'data-item-tooltip' in v]
        self.assertTrue(any(x['id']==13444 and x['icon']==forever_icon_url(13444) and x['lines']==['Test <script>alert(1)</script>'] for x in payload))
        self.assertNotIn(b'<script>alert(1)</script>',r.data)
        self.assertIn('https://render.worldofwarcraft.com',r.headers['Content-Security-Policy'])
    def test_dashboard_picker_and_details(self):
        r=self.client.get('/');self.assertEqual(r.status_code,200)
        tags=Markup(r.data).tags;self.assertNotIn('select',[t for t,_ in tags])
        self.assertEqual(len([v for t,v in tags if t=='button' and 'data-chart-item' in v]),len(self.rows))
        self.assertTrue(any(v.get('data-chart-item')=='13444' and v.get('aria-pressed')=='true' for t,v in tags))
        details=[v for t,v in tags if 'data-chart-detail' in v]
        self.assertEqual(len(details),len(self.rows))
        self.assertEqual([v['data-chart-detail'] for v in details if 'hidden' not in v],['13444'])
        self.assertNotIn(b'data-material-id=',r.data)
        # Explicit historical fixture still exercises the material markup.
        archived=load_archived_catalog()
        historical=[{**row, "recipes":archived[row["item_id"]].get("recipes",[])} for row in self.rows]
        with patch("auctionhouse.app.overview", return_value=(None,historical)):
            fixture=self.client.get("/")
        self.assertIn(b'data-material-id="13463" data-material-quantity="3"',fixture.data)
        self.assertIn(b'data-material-id="8925" data-material-quantity="1"',fixture.data)
        self.assertEqual(self.client.get('/items/13444').status_code,200)
    def test_wowhead_frame_isolation_and_locale(self):
        page=self.client.get('/items?category=Potions&item=13444')
        csp=page.headers['Content-Security-Policy']
        self.assertIn("script-src 'self';",csp)
        directives={part.split()[0]:part.split()[1:] for part in csp.split(';') if part.strip()}
        self.assertIn('https://wow.zamimg.com',directives['img-src'])
        self.assertFalse(any('zamimg.com' in value for key,values in directives.items() if key!='img-src' for value in values))
        self.assertNotIn('unsafe-inline',csp)
        self.assertIn('frame-src \'self\'',csp)
        self.assertEqual(page.headers['X-Frame-Options'],'DENY')
        self.assertTrue(any(v.get('data-wowhead-url')=='/tooltip/wowhead/13444' for _,v in Markup(page.data).tags))
        frame=self.client.get('/tooltip/wowhead/13444')
        self.assertEqual(frame.status_code,200)
        self.assertEqual(frame.headers['X-Frame-Options'],'SAMEORIGIN')
        frame_csp=frame.headers['Content-Security-Policy']
        self.assertIn('sandbox allow-scripts',frame_csp)
        self.assertNotIn('allow-same-origin',frame_csp)
        self.assertIn("form-action 'none'",frame_csp)
        self.assertIn("connect-src https://nether.wowhead.com https://www.wowhead.com",frame_csp)
        self.assertIn(b'data-locale="3"',frame.data)
        self.assertIn(b'https://wow.zamimg.com/js/tooltips.js',frame.data)
        self.assertNotIn(b'BLIZZARD_CLIENT_SECRET',frame.data)
        self.assertNotIn(b'app.js',frame.data)
        self.assertEqual(self.client.get('/tooltip/wowhead/999999999').status_code,404)
        english=create_app(replace(load(),item_locale='en_GB')).test_client()
        self.assertIn(b'data-locale="0"',english.get('/tooltip/wowhead/13444').data)
        disabled=create_app(replace(load(),wowhead_tooltips=False)).test_client()
        self.assertNotIn(b'data-wowhead-url=',disabled.get('/items?q=13444').data)
        self.assertEqual(disabled.get('/tooltip/wowhead/13444').status_code,404)
        self.assertIn("frame-src 'none'",disabled.get('/items').headers['Content-Security-Policy'])
    def test_forever_icons_complete_and_filter_state(self):
        catalog=load_catalog()
        self.assertEqual(set(map(int,FOREVER_ICONS)),set(catalog)|{4496})
        for i,entry in catalog.items():
            self.assertEqual(FOREVER_ICONS[str(i)]['name'],entry['name'])
            self.assertRegex(forever_icon_url(i),r'^https://wow\.zamimg\.com/images/wow/icons/large/[a-z0-9_-]+\.jpg$')
        self.assertIsNone(forever_icon_url(999999999))
        self.assertEqual(representative_rows(self.rows)['Food']['item_id'],18254)
        response=self.client.get('/items?category=Food')
        tags=Markup(response.data).tags
        choices=[v for t,v in tags if t=='a' and 'item-choice' in v.get('class','')]
        self.assertEqual(len(choices),3)
        self.assertTrue(all(v['data-item-active']=='true' for v in choices))
        self.assertNotIn(b'icon-fallback',response.data)
        self.assertIn(forever_icon_url(4496).encode(),response.data)
        for i in CATEGORY_REPRESENTATIVES.values():
            self.assertIn(forever_icon_url(i).encode(),response.data)
        selected=self.client.get('/items?category=Food&item=18254')
        choices=[v for t,v in Markup(selected.data).tags if t=='a' and 'item-choice' in v.get('class','')]
        self.assertEqual([v['data-item-active'] for v in choices].count('true'),1)
        self.assertIn('item=18254',next(v['href'] for v in choices if v['data-item-active']=='true'))
        self.assertEqual(self.table_items(selected.data),['/items/18254'])

    def test_media_validation_and_localized_tooltip(self):
        for invalid in ('http://render.worldofwarcraft.com/eu/icons/56/a.jpg','https://render.worldofwarcraft.com.evil.example/eu/icons/56/a.jpg','https://render.worldofwarcraft.com@evil.example/eu/icons/56/a.jpg','https://render.worldofwarcraft.com/eu/icons/56/a.svg','https://render.worldofwarcraft.com/eu/icons/56/a.jpg?token=x','https://render.worldofwarcraft.com:443/eu/icons/56/a.jpg'):
            self.assertIsNone(safe_icon_url(invalid))
        self.assertEqual(safe_icon_url(ICON),ICON)
        doc={'id':13444,'quality':{'name':{'de_DE':'Gewöhnlich'}},'preview_item':{'spells':[{'description':{'de_DE':'Stellt Mana wieder her.'}}]}}
        b=Blizzard(load())
        with patch.object(b,'get',side_effect=[(doc,{}),({'id':13444,'assets':[{'key':'icon','value':ICON}]},{})]) as get:
            self.assertEqual(b.item_visual(13444,'de_DE'),(ICON,{'quality':'Gewöhnlich','lines':['Stellt Mana wieder her.']}))
            self.assertEqual(get.call_args_list[1].args[0],'/data/wow/media/item/13444')
            self.assertEqual(get.call_args_list[1].kwargs['namespace'],'static')
        with patch.object(b,'get',side_effect=[(doc,{}),TransportError('Upstream HTTP 404')]):
            self.assertEqual(b.item_visual(13444,'de_DE')[0],None)
        with patch.object(b,'get',side_effect=[(doc,{}),({'id':1,'assets':[]},{})]):
            with self.assertRaises(TransportError): b.item_visual(13444,'de_DE')
        self.assertEqual(representative_rows(self.rows)['Potions']['item_id'],13444)
