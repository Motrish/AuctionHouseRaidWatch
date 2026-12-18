import json
import unittest
from contextlib import contextmanager
from html.parser import HTMLParser
from unittest.mock import Mock,patch
from auctionhouse.app import create_app
from auctionhouse.blizzard import Blizzard
from auctionhouse.catalog import load_catalog,present_catalog
from auctionhouse.config import load
from auctionhouse.http import TransportError
from auctionhouse.item_visuals import safe_icon_url,tooltip_metadata,representative_rows

ICON='https://render.worldofwarcraft.com/eu/icons/56/inv_potion_76.jpg'

class Markup(HTMLParser):
    def __init__(self,body):
        super().__init__();self.tags=[];self.feed(body.decode())
    def handle_starttag(self,tag,attrs): self.tags.append((tag,dict(attrs)))

class ItemFilterTests(unittest.TestCase):
    def setUp(self):
        self.rows=[{**entry,'item_id':i,'market':None,'minimum':None,'units':0,'signal':'insufficient','delta':None,'samples':0} for i,entry in present_catalog(load_catalog(),'de_DE').items()]
        row=next(r for r in self.rows if r['item_id']==13444)
        row.update(icon_url=ICON,tooltip={'quality':'Gewöhnlich','lines':['Test <script>alert(1)</script>']})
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
    def test_search_and_tooltip_safe(self):
        for query in ('Major+Mana+Potion','Erheblicher+Manatrank','13444'):
            r=self.client.get('/items?q='+query);self.assertEqual(self.table_items(r.data),['/items/13444'])
        tags=Markup(r.data).tags
        payload=[json.loads(v['data-item-tooltip']) for _,v in tags if 'data-item-tooltip' in v]
        self.assertTrue(any(x['id']==13444 and x['icon']==ICON and x['lines']==['Test <script>alert(1)</script>'] for x in payload))
        self.assertNotIn(b'<script>alert(1)</script>',r.data)
        self.assertIn('https://render.worldofwarcraft.com',r.headers['Content-Security-Policy'])
    def test_dashboard_picker_and_details(self):
        r=self.client.get('/');self.assertEqual(r.status_code,200)
        tags=Markup(r.data).tags;self.assertNotIn('select',[t for t,_ in tags])
        self.assertEqual(len([v for t,v in tags if t=='button' and 'data-chart-item' in v]),len(self.rows))
        self.assertTrue(any(v.get('data-chart-item')=='13444' and v.get('aria-pressed')=='true' for t,v in tags))
        self.assertEqual(self.client.get('/items/13444').status_code,200)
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
