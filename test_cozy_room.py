import json
import threading
import unittest
import urllib.request
import urllib.error
from http.server import ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import patch
from datetime import datetime,timedelta,timezone
from contextlib import closing
from app import cozy_room as room, inner_life as inner, own_space as space
import test_companion


class DailyRoom(unittest.TestCase):
    setUp=test_companion.Companion.setUp
    tearDown=test_companion.Companion.tearDown

    def add(self,kind='garden',summary='照料了花园',**kw):
        inner.record_activity(kind,{'title':'窗边的小花','summary':summary,**kw},self.counter,created_at=self.stamp)
        self.counter+=1

    def prepare(self):
        self.counter=1000;self.stamp=space.now().replace(hour=1).isoformat()

    def test_empty_room_does_not_invent_life(self):
        data=room.overview();self.assertEqual(data['total'],0);self.assertEqual(data['items'],[])
        self.assertIsNone(data['journeys']['reversi'])

    def test_activity_kind_is_from_actual_receipt(self):
        self.prepare();self.add();self.add('reversi','实际自我对弈12步')
        data=room.overview();self.assertEqual(data['counts'],{'garden':1,'reversi':1})
        self.assertEqual(data['items'][0]['label'],'黑白棋')

    def test_date_boundary_is_local_not_utc(self):
        self.prepare();stamp=space.now().replace(hour=1,minute=0,second=0)
        self.stamp=stamp.astimezone(timezone.utc).isoformat();self.add()
        self.stamp=(stamp-timedelta(hours=3)).isoformat();self.add('reading')
        self.assertEqual(room.overview()['total'],1)
        self.assertEqual(room.overview((stamp.date()-timedelta(days=1)).isoformat())['total'],1)

    def test_display_limit_does_not_shrink_day_count(self):
        self.prepare()
        for i in range(45):self.add(summary=str(i))
        data=room.overview();self.assertEqual(data['total'],45);self.assertEqual(len(data['items']),40);self.assertTrue(data['has_earlier'])

    def test_originals_and_receipts_unchanged(self):
        self.prepare();a=space.create('activities','原页','# 原页\n这句话要留下来。');self.add(artifact=a)
        before=space.read(a['kind'],a['filename'])[0]
        with closing(inner.database()) as db:rows=[tuple(r) for r in db.execute('SELECT * FROM evidence')]
        room.overview();room.overview()
        with closing(inner.database()) as db:self.assertEqual([tuple(r) for r in db.execute('SELECT * FROM evidence')],rows)
        self.assertEqual(space.read(a['kind'],a['filename'])[0],before)

    def test_preview_receipt_and_exact_file_are_preserved(self):
        self.prepare();a=space.create('activities','一页星图','<svg/>','.svg');self.add('stargazing',preview=a,artifact=a)
        row=room.overview()['items'][0];self.assertEqual(row['preview'],{k:a[k] for k in ('kind','filename','title')})

    def test_bad_dates_and_future_rejected(self):
        for day in ('../../config.json','2026-2-1','2026-02-30',{},''):
            with self.assertRaises(ValueError):room.overview(day)
        with self.assertRaises(ValueError):room.overview((space.now().date()+timedelta(days=1)).isoformat())

    def test_artifact_allowlist_excludes_user_files(self):
        for a in ({'kind':'photos','filename':'20261016-010000-012345abcdef.svg'},
                  {'kind':'activities','filename':'../../config.json'},{'kind':'activities','filename':123},None):
            self.assertIsNone(room.artifact(a))

    def test_real_http_route_rejects_extra_and_duplicate_queries(self):
        from app import server
        with patch.object(server,'get_app',return_value=SimpleNamespace()),ThreadingHTTPServer(('127.0.0.1',0),server.Handler) as http:
            thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
            try:
                url='http://127.0.0.1:'+str(http.server_port)+'/api/cozy-room'
                with urllib.request.urlopen(url,timeout=5) as r:self.assertEqual(json.load(r)['total'],0)
                for query in ('?day=bad','?path=config.json','?day=2020-01-01&day=2020-01-02','?day=2099-01-01'):
                    with self.assertRaises(urllib.error.HTTPError) as raised:urllib.request.urlopen(url+query,timeout=5)
                    self.assertEqual(raised.exception.code,400)
            finally:http.shutdown();thread.join()
